
import logging
import os
import json
import math
from datetime import date, datetime
from pathlib import Path
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi import FastAPI, HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from app.response_cache import ResponseCacheMiddleware
import hmac
from app.api import upload
from app.api import source_data,reconciliation,dashboard,processing,audit,operational,ai_harness,platform_jobs,agent_gateway,tenant_business,reconciliation_history
from app import platform_security, security_core, database, two_factor
from app.api import database_api, agent_v1
from app.services import db_sync


def _strict_json_safe(value):
    """Convert NaN/Infinity and numpy/pandas scalar values before API JSON serialization."""
    try:
        import pandas as pd
        import numpy as np
        if value is pd.NA or value is pd.NaT:
            return None
        if isinstance(value, (np.bool_,)):
            return bool(value)
        if isinstance(value, (np.integer,)):
            return int(value)
        if isinstance(value, (np.floating, float)):
            number = float(value)
            return number if math.isfinite(number) else None
        if isinstance(value, np.ndarray):
            return [_strict_json_safe(v) for v in value.tolist()]
        if isinstance(value, (pd.Timestamp, datetime, date)):
            return value.isoformat()
    except ImportError:
        if isinstance(value, float):
            return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _strict_json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_strict_json_safe(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    try:
        import pandas as pd
        if pd.isna(value):
            return None
    except (ImportError, TypeError, ValueError):
        pass
    if hasattr(value, 'item'):
        try:
            return _strict_json_safe(value.item())
        except (ValueError, TypeError):
            pass
    return value


class StrictJSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(_strict_json_safe(content), ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


# Compatibility marker retained for workspace-reset contract tests: 62.6.184-platform-foundation-plus; superseded by 62.6.188-authenticated-workspace-hardening.
# 62.6.188-authenticated-workspace-hardening
APP_ENV = os.getenv("APP_ENV", "local").strip().lower()
if APP_ENV in {"production", "hosted"}:
    # Fail fast with a clear message instead of failing on the first request: hosted mode takes every secret from the environment.
    from app import secret_store as _secret_store
    for _name in ("PLATFORM_SESSION_SECRET", "PLATFORM_TOKEN_SECRET", "EKO_ENCRYPTION_KEY"):
        try:
            _secret_store.get_secret(_name)
        except RuntimeError:
            raise RuntimeError(f"{_name} must be set in hosted/production mode; refusing to start without it.")
MAX_UPLOAD_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "50")))


def _env_on(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


# EKO_READ_ONLY=true: nobody can change anything through the API (upload, run, restore, delete ...), whatever their role.
# EKO_SINGLE_ORG=true: this instance serves exactly one organisation (its own data volume + database), so the
# hosted "shared files" guard is not needed. Start-up refuses if the user table holds more than one organisation.
READ_ONLY = _env_on("EKO_READ_ONLY")
SINGLE_ORG = _env_on("EKO_SINGLE_ORG")


def _hosted() -> bool:
    return APP_ENV in {"production", "hosted"}


def _apply_security_headers(response, request: Request):
    """Baseline browser protections; used for normal responses and for early refusals (400/403/413/503)."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store" if request.url.path.startswith("/api/") else "no-cache")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if request.url.path.startswith("/api/"):
        # API responses are data only; they must never be rendered or framed as documents.
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    proto = request.url.scheme
    if _env_on("EKO_BEHIND_PROXY"):
        proto = request.headers.get("x-forwarded-proto", proto).split(",")[0].strip().lower()
    if proto == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


def _refuse(request: Request, status_code: int, detail: str):
    return _apply_security_headers(JSONResponse(status_code=status_code, content={"detail": detail}), request)


class BodyLimitMiddleware:
    """Pure ASGI: counts the bytes actually received, so a chunked upload (no Content-Length) cannot exceed the limit.

    Once the limit is crossed the app sees a client disconnect (it stops reading) and whatever it answers is replaced by a
    413. No exception is used for this: frameworks wrap body-reading errors into their own 400/500 responses."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = MAX_UPLOAD_MB * 1024 * 1024
        seen, exceeded, answered, started = 0, False, False, False

        async def refuse():
            nonlocal answered
            if answered or started:
                return
            answered = True
            body = json.dumps({"detail": f"Request exceeds the configured {MAX_UPLOAD_MB} MB limit."}).encode()
            await send({"type": "http.response.start", "status": 413, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                (b"x-content-type-options", b"nosniff"), (b"cache-control", b"no-store"), (b"connection", b"close")]})
            await send({"type": "http.response.body", "body": body})

        async def limited_receive():
            nonlocal seen, exceeded
            if exceeded:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    exceeded = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            nonlocal started
            if exceeded and not started:
                await refuse()              # drop the app's own answer (a 400/500 caused by the cut-off body)
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not exceeded:
                raise
        if exceeded:
            await refuse()


class RequestSafetyMiddleware(BaseHTTPMiddleware):
    """Apply request-size and baseline browser security controls without changing local API contracts."""
    async def dispatch(self, request: Request, call_next):
        if _hosted() and request.url.path not in {"/health", "/ready"}:
            # Hosted mode serves HTTPS only. Behind a TLS proxy (EKO_BEHIND_PROXY=true) its X-Forwarded-Proto is trusted.
            proto = request.url.scheme
            if _env_on("EKO_BEHIND_PROXY"):
                proto = request.headers.get("x-forwarded-proto", proto).split(",")[0].strip().lower()
            if proto != "https":
                if request.url.path.startswith("/api/"):
                    return _refuse(request, 400, "HTTPS is required.")
                return _apply_security_headers(RedirectResponse(str(request.url.replace(scheme="https")), status_code=308), request)
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_UPLOAD_MB * 1024 * 1024:
                    return _refuse(request, 413, f"Request exceeds the configured {MAX_UPLOAD_MB} MB limit.")
            except ValueError:
                return _refuse(request, 400, "Invalid Content-Length header.")
        response = await call_next(request)
        return _apply_security_headers(response, request)


def _same_secret(sent: str, expected: str) -> bool:
    """Constant-time comparison on bytes: a non-ASCII header value must be a plain mismatch, not a 500."""
    return hmac.compare_digest((sent or "").encode("utf-8", "replace"), (expected or "").encode("utf-8", "replace"))


class AuthEnforcementMiddleware(BaseHTTPMiddleware):
    """Every /api route requires a signed-in session (password) or an API key.

    Cookie sessions must send the session CSRF token on state-changing requests. Roles and
    API-key scopes are enforced here; every state-changing request is written to the audit log.
    """
    async def dispatch(self, request: Request, call_next):
        path, method = request.url.path, request.method
        if method == "OPTIONS" or security_core.is_public(path):
            return await call_next(request)
        try:
            principal = await run_in_threadpool(security_core.authenticate_request, request)
        except Exception:
            logging.getLogger("eko.api").exception("Authentication check failed for %s %s", method, path)
            return JSONResponse(status_code=503, content={"detail": "Sign-in could not be checked right now. Please try again in a moment."})
        if not principal:
            return JSONResponse(status_code=401, content={"detail": "Sign-in required."})
        if not security_core.rate_limiter.allow(f"api:{principal['sub']}", *security_core.API_RATE):
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Please slow down."})
        if principal.get("via") == "session" and method not in security_core.SAFE_METHODS:
            sent = request.headers.get("x-csrf-token", "")
            if not sent or not _same_secret(sent, principal.get("csrf") or ""):
                return JSONResponse(status_code=403, content={"detail": "Security check failed (CSRF). Refresh the page and try again."})
        reason = security_core.authorization_error(principal, method, path)
        if reason:
            return JSONResponse(status_code=403, content={"detail": reason})
        request.state.principal = principal
        try:
            response = await call_next(request)
        except Exception:
            # An unhandled error would leave the middleware stack without CORS headers, and the browser would
            # report it as "backend not responding". Answer with a normal JSON error instead (V62.6.213).
            logging.getLogger("eko.api").exception("Unhandled error in %s %s", method, path)
            return JSONResponse(status_code=500, content={"detail": "The server hit an unexpected error. Details are in backend_runtime.log."})
        if method not in security_core.SAFE_METHODS:
            try:
                await run_in_threadpool(platform_security.record_audit, principal, "api.request",
                                        {"method": method, "path": path, "status": response.status_code, "via": principal.get("via")})
            except Exception:
                # The audit entry is best effort at this point: the action itself already succeeded.
                logging.getLogger("eko.api").exception("Could not write audit entry for %s %s", method, path)
            if 200 <= response.status_code < 300 and path.startswith(DB_SYNC_TRIGGERS):
                db_sync.sync_in_background(principal.get("email") or principal.get("sub"), f"{method} {path}")
        return response


# Successful calls to these routes change the workspace; the database is synced afterwards.
DB_SYNC_TRIGGERS = ("/api/upload/", "/api/reconciliation/run", "/api/reconciliation/history/", "/api/workspace/")  # /api/agent/v1/sync is synchronous

app=FastAPI(docs_url=None if APP_ENV in {"production", "hosted"} else "/docs", redoc_url=None, openapi_url=None if APP_ENV in {"production", "hosted"} else "/openapi.json", title="Revenue Reconciliation API",version="62.6.217-prod-audited",default_response_class=StrictJSONResponse)
platform_security.initialize_platform_db()
database.init_schema()
security_core.initialize_security_schema()
# First administrator from INITIAL_ADMIN_EMAIL / INITIAL_ADMIN_PASSWORD (only when no user exists; see app/bootstrap_admin.py).
from app.bootstrap_admin import create_initial_admin_from_env
create_initial_admin_from_env()
# Record what is in the workspace now (e.g. retire uploads cleared by the startup reset).
db_sync.sync_in_background("system", "startup")


def _protect_data_at_startup():
    """Encrypt older saved months and mask personal identifiers in older rows (once; safe to repeat)."""
    import threading
    def work():
        log = logging.getLogger("eko.privacy")
        try:
            from app.services import period_store, privacy
            n = period_store.encrypt_legacy_archives()
            if n: log.warning("Encrypted %d saved month(s) that were stored unencrypted", n)
            privacy.mask_existing_rows()
            from app import xlsx_scan
            if xlsx_scan.parallel_available(1 << 62):
                xlsx_scan.warm_pool()                          # first big upload starts without waiting for the worker processes
            from app.services import backup
            backup.auto_backup_if_due(24, "automatic-daily")      # at most one automatic backup per day at start
        except Exception:
            log.exception("Startup data protection failed (will retry on the next start)")
    threading.Thread(target=work, name="eko-data-protection", daemon=True).start()


_protect_data_at_startup()
# Localhost origins are a convenience for local mode only. Hosted deployments must list their exact trusted origins in CORS_ORIGINS.
origins=os.getenv("CORS_ORIGINS", "" if APP_ENV in {"production", "hosted"} else "http://localhost:5173,http://127.0.0.1:5173").split(",")
local_origin_regex = r"https?://(localhost|127\.0\.0\.1)(:\d+)?$" if APP_ENV in {"local", "development", "dev"} else None


async def hosted_mode_guard(request: Request, call_next):
    """Fail closed for hosted mode until file-backed business data is tenant-scoped.

    Local mode preserves the existing single-user workflow. In hosted mode, authentication
    endpoints remain available, but legacy business routes are blocked rather than exposing
    shared on-disk data across organisations.
    """
    if APP_ENV in {"production", "hosted"} and not SINGLE_ORG and request.url.path.startswith("/api/"):
        # These platform routes enforce their own bearer-token, role, scope and tenant checks.
        # Legacy file-backed business endpoints remain blocked until their storage is tenant-scoped.
        # (EKO_SINGLE_ORG=true lifts this guard: that instance serves exactly one organisation and its own data volume.)
        allowed = (request.url.path in {"/api/version", "/health", "/ready"}
                   or request.url.path.startswith("/api/auth/")
                   or request.url.path.startswith("/api/tenant-workspace/")
                   or request.url.path.startswith("/api/platform/jobs/")
                   or request.url.path.startswith("/api/agent/"))
        if not allowed and request.method != "OPTIONS":
            return JSONResponse(status_code=503, content={"detail": "Hosted business routes are disabled until tenant-scoped storage and authorization migration is complete. Run with APP_ENV=local only for the existing single-user desktop workflow."})
    return await call_next(request)


# Only these /api/auth routes stay open in read-only mode (sign-in/out and SSO); user, key and organisation administration does not.
READ_ONLY_OPEN_PATHS = ("/api/auth/login", "/api/auth/logout")
READ_ONLY_OPEN_PREFIXES = ("/api/auth/oidc/",)


async def read_only_guard(request: Request, call_next):
    """EKO_READ_ONLY=true: refuse every API call that could change data. Sign-in and sign-out stay possible."""
    path = request.url.path
    if READ_ONLY and request.method not in security_core.SAFE_METHODS and path.startswith("/api/") \
            and path not in READ_ONLY_OPEN_PATHS and not path.startswith(READ_ONLY_OPEN_PREFIXES):
        return JSONResponse(status_code=403, content={"detail": "This server is in read-only mode. Nothing can be uploaded, run, restored or deleted here."})
    return await call_next(request)


# Middleware stack, innermost first (each add_middleware wraps the previous ones). The two guards sit INSIDE the CORS and
# security-header layers, so their 403/503 refusals carry those headers and the browser can read them.
# Innermost: runs only after the sign-in check, and answers repeated heavy GETs from memory (see app/response_cache.py).
app.add_middleware(ResponseCacheMiddleware)
app.add_middleware(SessionMiddleware, secret_key=security_core.get_secret("PLATFORM_SESSION_SECRET"), same_site="lax", https_only=APP_ENV in {"production", "hosted"}, max_age=600,
                   session_cookie=os.getenv("OIDC_STATE_COOKIE_NAME", "").strip() or "session", path=os.getenv("SESSION_COOKIE_PATH", "").strip() or "/")
app.add_middleware(AuthEnforcementMiddleware)
app.add_middleware(BaseHTTPMiddleware, dispatch=hosted_mode_guard)
app.add_middleware(BaseHTTPMiddleware, dispatch=read_only_guard)
app.add_middleware(BodyLimitMiddleware)
app.add_middleware(RequestSafetyMiddleware)
app.add_middleware(CORSMiddleware,allow_origins=[x.strip() for x in origins if x.strip()],allow_origin_regex=local_origin_regex,allow_credentials=True,allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],allow_headers=["Authorization", "Content-Type", "Accept", "Origin", "X-Request-ID", "X-Eko-Workspace", "X-CSRF-Token", "X-API-Key"])
app.include_router(security_core.router, prefix="/api/auth", tags=["Authentication"])
from app.api import migration_restore
app.include_router(migration_restore.router, prefix="/api/migration", tags=["One-time server move"])
app.include_router(database_api.router, prefix="/api/database", tags=["Database"])
app.include_router(agent_v1.router, prefix="/api/agent/v1", tags=["Agent API v1"])
app.include_router(platform_security.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(two_factor.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(platform_jobs.router, prefix="/api/platform/jobs", tags=["Background Jobs"])
app.include_router(tenant_business.router, prefix="/api/tenant-workspace", tags=["Tenant Workspace"])
app.include_router(agent_gateway.router, prefix="/api/agent", tags=["Scoped Agent API"])
app.include_router(source_data.router, prefix="/api/source-data", tags=["source-data"])
app.include_router(upload.router,prefix="/api/upload",tags=["File Upload"]); app.include_router(reconciliation.router,prefix="/api/reconciliation",tags=["Reconciliation"]); app.include_router(reconciliation_history.router,prefix="/api/reconciliation/history",tags=["Monthly Reconciliation History"]); app.include_router(dashboard.router,prefix="/api/dashboard",tags=["Dashboard"]); app.include_router(processing.router,prefix="/api/processing",tags=["Processing"]); app.include_router(audit.router,prefix="/api/audit",tags=["Audit & Controls"]); app.include_router(operational.router,prefix="/api/operational",tags=["Operational Controls"]); app.include_router(ai_harness.router,prefix="/api/ai-harness",tags=["AI Harness"])


def _single_org_check():
    """Refuse to start in single-organisation mode when the database already holds users of several organisations."""
    if not SINGLE_ORG:
        return
    from sqlalchemy import text
    with database.get_engine().connect() as conn:
        orgs = {r[0] for r in conn.execute(text("SELECT DISTINCT organization_id FROM users")) if r[0]}
    if len(orgs) > 1:
        raise RuntimeError("EKO_SINGLE_ORG=true but users of several organisations exist (%d). Use one stack per organisation." % len(orgs))


_single_org_check()


@app.get("/")
def root(): return {"message":"Revenue Reconciliation API is running","docs":"/docs"}
@app.get("/health")
def health(): return {"status":"healthy"}


_ready_cache = {"at": 0.0, "result": None}
READY_CACHE_SECONDS = 5.0


@app.get("/ready")
def ready():
    """Readiness probe for load balancers/Docker: the database answers and the data folder is writable.

    The answer is cached for a few seconds so a flood of probes cannot hammer the database or the disk, and it never
    names exceptions or paths (anyone can call this endpoint)."""
    import tempfile
    import time as _time
    cached = _ready_cache["result"]
    if cached is not None and _time.monotonic() - _ready_cache["at"] < READY_CACHE_SECONDS:
        return JSONResponse(status_code=cached[0], content=cached[1])
    problems = []
    try:
        from sqlalchemy import text
        with database.get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logging.getLogger("eko.api").warning("Readiness: database check failed", exc_info=True)
        problems.append("database")
    try:
        data_dir = Path(__file__).resolve().parent / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(data_dir), prefix=".ready_probe_", delete=True) as probe:   # unique name: probes never collide
            probe.write(b"ok"); probe.flush()
    except Exception:
        logging.getLogger("eko.api").warning("Readiness: data folder check failed", exc_info=True)
        if not READ_ONLY:
            problems.append("data folder")
    if problems:
        result = (503, {"status": "not ready", "problems": problems})
    else:
        result = (200, {"status": "ready", "read_only": READ_ONLY})
    _ready_cache.update(at=_time.monotonic(), result=result)
    return JSONResponse(status_code=result[0], content=result[1])

@app.post("/api/workspace/clear-current-data")
def clear_current_workspace_data(request: Request):
    """Clear the current-period workspace. Requires a signed-in organisation administrator or super administrator.

    The caller's address is not a credential (behind a reverse proxy every request looks local), so access is decided by role only.
    """
    principal = getattr(request.state, "principal", None)
    if not principal or principal.get("role") not in {"super_admin", "org_admin"}:
        raise HTTPException(status_code=403, detail="Only an administrator can clear the current workspace data.")
    try:
        import runpy
        reset_script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "reset_initial_data.py"))
        # run_path does not execute main when run_name is not __main__; invoke it explicitly.
        namespace = runpy.run_path(reset_script, run_name="workspace_reset_module")
        import time as _t
        from app.api import operational
        with operational.WORKSPACE_LOCK:                 # never delete a file while the traceability table is reading it
            for attempt in range(6):
                try:
                    namespace["main"]()
                    break
                except PermissionError:                  # Windows: another reader still has the file open for a moment
                    if attempt == 5: raise
                    _t.sleep(0.5)
            operational._TRACE_CACHE.clear()
        return {"status": "cleared", "message": "Current-period uploads and generated results cleared; permanent SBI rules preserved."}
    except Exception:
        logging.getLogger("eko.api").exception("Workspace reset failed")
        raise HTTPException(status_code=500, detail="Could not clear current workspace data. Details are in backend_runtime.log.")

@app.get("/api/version")
def version(): return {"version":"62.6.217-prod-audited","source":"current-uploaded-files","ai_harness":"2.0.0-phase2-investigation-agent","platform_auth":"sqlite_local_or_postgres_metadata","platform_jobs":"durable_queue_foundation","two_factor":"totp_optional","read_only":READ_ONLY,"single_org":SINGLE_ORG}
