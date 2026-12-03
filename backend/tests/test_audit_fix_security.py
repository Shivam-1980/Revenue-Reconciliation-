"""Security audit fixes (backend part). Everything runs on throw-away paths: no real database, no backend/app/data."""
import hashlib
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import main as app_module
from app import platform_security as ps
from app import security_core as sc
from app.main import app

PASSWORD = "A-Very-Long-Pass-123"
CRLF = bytes([13, 10])


def _request(headers=None, client=("10.0.0.5", 1234), path="/x"):
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "method": "GET", "path": path, "headers": raw, "client": client, "server": ("t", 80),
                    "scheme": "http", "query_string": b"", "root_path": "", "http_version": "1.1"})


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Throw-away platform database with one organisation and users of every role."""
    monkeypatch.setattr(ps, "DB_PATH", tmp_path / "platform.sqlite3")
    monkeypatch.setattr(ps, "USE_POSTGRES", False)
    monkeypatch.delenv("EKO_BEHIND_PROXY", raising=False)
    sc.initialize_security_schema()
    conn = ps._db()
    now = int(time.time())
    conn.execute("INSERT INTO organizations(id,name,created_at,active) VALUES('eko','Eko',?,1)", (now,))
    conn.execute("INSERT INTO organizations(id,name,created_at,active) VALUES('other','Other',?,1)", (now,))
    h = ps._password_hash(PASSWORD)
    for uid, email, role, org in [("u-admin", "admin@eko.test", "org_admin", "eko"), ("u-op", "op@eko.test", "operator", "eko"),
                                  ("u-other", "o@eko.test", "operator", "other"), ("u-super", "super@eko.test", "super_admin", None)]:
        conn.execute("INSERT INTO users(id,email,password_hash,role,organization_id,active,created_at) VALUES(?,?,?,?,?,1,?)", (uid, email, h, role, org, now))
    conn.commit(); conn.close()
    sc.rate_limiter.reset()
    return {"db": tmp_path / "platform.sqlite3"}


def _sql(env, sql, args=()):
    conn = ps._db()
    try:
        rows = conn.execute(sql, args).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def _login(client, email="admin@eko.test", headers=None):
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}, headers=headers or {})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf_token"]}


# ----------------------------------------------------------------------------- H1 API keys
@pytest.mark.real_auth
def test_org_admin_cannot_mint_full_access_key_but_super_admin_can(env):
    c = TestClient(app)
    csrf = _login(c)
    for scopes in (["*"], ["read", "*"]):
        r = c.post("/api/auth/api-keys", headers=csrf, json={"name": "evil", "scopes": scopes, "organization_id": "eko"})
        assert r.status_code == 403, r.text
    assert c.post("/api/auth/api-keys", headers=csrf, json={"name": "ok", "scopes": ["read", "write"], "organization_id": "eko"}).status_code == 201
    assert c.post("/api/auth/api-keys", headers=csrf, json={"name": "ok2", "scopes": ["uploads:write"], "organization_id": "eko"}).status_code == 201
    c2 = TestClient(app)
    csrf2 = _login(c2, "super@eko.test")
    assert c2.post("/api/auth/api-keys", headers=csrf2, json={"name": "full", "scopes": ["*"], "organization_id": "eko"}).status_code == 201


def test_scope_aliases_never_resolve_to_full_access():
    from app.auth_scopes import SCOPE_ALIASES
    assert "*" not in SCOPE_ALIASES.values()


# ----------------------------------------------------------------------------- H2 agent API
def test_agent_data_routes_closed_in_hosted_multi_org_and_open_with_single_org(monkeypatch):
    monkeypatch.setattr(app_module, "APP_ENV", "hosted")
    monkeypatch.setattr(app_module, "SINGLE_ORG", False)
    client = TestClient(app, base_url="https://testserver")
    assert client.get("/api/agent/v1/summary").status_code == 403
    assert client.get("/api/agent/v1/uploads").status_code == 403
    assert client.get("/api/agent/v1/capabilities").status_code == 200
    monkeypatch.setattr(app_module, "SINGLE_ORG", True)
    assert client.get("/api/agent/v1/capabilities").status_code == 200
    assert client.get("/api/agent/v1/summary").status_code != 403


def test_agent_responses_hide_server_file_paths():
    from app.api import agent_v1
    assert agent_v1._out({"id": "u", "source_file": r"C:\srv\data\x.csv", "nested": [{"source_file": "/a", "k": 1}]}) == {"id": "u", "nested": [{"k": 1}]}


def test_audit_events_need_an_administrator(monkeypatch):
    operator = {"sub": "u1", "email": "o@x", "role": "operator", "org": "eko", "via": "test"}
    monkeypatch.setattr(sc, "authenticate_request", lambda req: dict(operator))
    assert TestClient(app).get("/api/agent/v1/audit-events").status_code == 403
    monkeypatch.setattr(sc, "authenticate_request", lambda req: dict(operator, role="org_admin"))
    assert TestClient(app).get("/api/agent/v1/audit-events").status_code == 200


# ----------------------------------------------------------------------------- H3 client IP, clear-current-data
def test_client_ip_ignores_forwarded_headers_unless_behind_proxy(monkeypatch):
    monkeypatch.delenv("EKO_BEHIND_PROXY", raising=False)
    assert sc.client_ip(_request({"x-forwarded-for": "1.1.1.1", "x-real-ip": "2.2.2.2"})) == "10.0.0.5"
    monkeypatch.setenv("EKO_BEHIND_PROXY", "true")
    assert sc.client_ip(_request({"x-forwarded-for": "6.6.6.6, 9.9.9.9", "x-real-ip": "2.2.2.2"})) == "2.2.2.2"
    assert sc.client_ip(_request({"x-forwarded-for": "6.6.6.6, 9.9.9.9"})) == "9.9.9.9"          # never the spoofable leftmost entry
    assert sc.client_ip(_request({})) == "10.0.0.5"


def test_clear_current_data_needs_an_admin_role_not_a_local_address(monkeypatch):
    import runpy
    called = []
    monkeypatch.setattr(runpy, "run_path", lambda *a, **k: {"main": lambda: called.append(1)})
    operator = {"sub": "u1", "email": "o@x", "role": "operator", "org": "eko", "via": "test"}
    monkeypatch.setattr(sc, "authenticate_request", lambda req: dict(operator))
    assert TestClient(app).post("/api/workspace/clear-current-data").status_code == 403 and not called
    monkeypatch.setattr(sc, "authenticate_request", lambda req: dict(operator, role="org_admin"))
    assert TestClient(app, client=("203.0.113.9", 5)).post("/api/workspace/clear-current-data").status_code == 200 and called   # remote address is fine for an admin
    import inspect
    assert "client.host" not in inspect.getsource(app_module.clear_current_workspace_data)


def test_clear_current_data_error_does_not_leak_exception_text(monkeypatch):
    import runpy
    def boom(*a, **k):
        raise RuntimeError("SECRET-PATH-C:/internal")
    monkeypatch.setattr(runpy, "run_path", boom)
    r = TestClient(app).post("/api/workspace/clear-current-data")
    assert r.status_code == 500 and "SECRET-PATH" not in r.text and "RuntimeError" not in r.text


# ----------------------------------------------------------------------------- read-only guard, single org
def test_read_only_keeps_only_login_logout_and_sso_open(monkeypatch):
    monkeypatch.setattr(app_module, "READ_ONLY", True)
    client = TestClient(app)
    for path in ("/api/auth/users", "/api/auth/api-keys", "/api/auth/organizations"):
        r = client.post(path, json={})
        assert r.status_code == 403 and "read-only" in r.json()["detail"].lower(), path
    for path in ("/api/auth/login", "/api/auth/logout", "/api/auth/oidc/exchange"):
        r = client.post(path, json={})
        assert "read-only" not in str(r.json()).lower(), path


def test_single_org_refuses_second_organisation_and_second_org_users(monkeypatch, env):
    monkeypatch.setattr(app_module, "SINGLE_ORG", True)
    client = TestClient(app)    # default test principal is super_admin
    assert client.post("/api/auth/organizations", json={"id": "third", "name": "Third org"}).status_code == 409
    r = client.post("/api/auth/users", json={"email": "n@x.test", "password": "A-Very-Long-Pass-123", "role": "viewer", "organization_id": "other"})
    assert r.status_code == 409
    r = client.post("/api/auth/users", json={"email": "n2@x.test", "password": "A-Very-Long-Pass-123", "role": "viewer", "organization_id": "eko"})
    assert r.status_code == 409          # 'other' already has a user, so a second organisation exists in the user table
    monkeypatch.setattr(app_module, "SINGLE_ORG", False)
    assert client.post("/api/auth/organizations", json={"id": "third", "name": "Third org"}).status_code == 201


# ----------------------------------------------------------------------------- /ready
def test_ready_names_no_exceptions_and_caches_briefly(monkeypatch):
    monkeypatch.setattr(app_module, "READY_CACHE_SECONDS", 0)
    def broken():
        raise RuntimeError("password=hunter2 host=10.1.1.1")
    monkeypatch.setattr(app_module.database, "get_engine", broken)
    r = TestClient(app).get("/ready")
    assert r.status_code == 503 and r.json() == {"status": "not ready", "problems": ["database"]}
    assert "hunter2" not in r.text and "RuntimeError" not in r.text


def test_ready_result_is_cached_for_a_few_seconds(monkeypatch):
    monkeypatch.setattr(app_module, "READY_CACHE_SECONDS", 60)
    monkeypatch.setitem(app_module._ready_cache, "result", None)
    client = TestClient(app)
    assert client.get("/ready").status_code == 200
    monkeypatch.setattr(app_module.database, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    assert client.get("/ready").status_code == 200          # still the cached answer
    monkeypatch.setattr(app_module, "READY_CACHE_SECONDS", 0)
    assert client.get("/ready").status_code == 503


# ----------------------------------------------------------------------------- lockout per (email, ip), escalation
@pytest.mark.real_auth
def test_lockout_is_per_email_and_client_ip(env, monkeypatch):
    monkeypatch.setenv("EKO_BEHIND_PROXY", "true")
    c = TestClient(app)
    attacker = {"X-Real-IP": "198.51.100.7"}
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": "admin@eko.test", "password": "wrong-password-123"}, headers=attacker).status_code == 401
    sc.rate_limiter.reset()
    assert c.post("/api/auth/login", json={"email": "admin@eko.test", "password": PASSWORD}, headers=attacker).status_code == 429
    r = c.post("/api/auth/login", json={"email": "admin@eko.test", "password": PASSWORD}, headers={"X-Real-IP": "203.0.113.20"})
    assert r.status_code == 200          # the real user, from elsewhere, is not locked out by the attacker


def test_lockout_delay_escalates(env):
    conn = ps._db()
    try:
        key, now = sc._throttle_key("a@b.c", "1.2.3.4"), 1_000_000
        durations = []
        for _ in range(7):
            until = sc._record_failure(conn, key, now)
            durations.append(until - now if until else 0)
            now = (until or now) + 1          # the next attempt comes after the lock ended
        assert durations[:4] == [0, 0, 0, 0]
        assert durations[4:] == [sc.LOCKOUT_SECONDS, 2 * sc.LOCKOUT_SECONDS, 4 * sc.LOCKOUT_SECONDS]
    finally:
        conn.close()


# ----------------------------------------------------------------------------- tokens re-checked, deactivation, org off
@pytest.mark.real_auth
def test_bearer_token_is_rechecked_against_the_user_row(env):
    c = TestClient(app)
    conn = ps._db()
    row = conn.execute("SELECT * FROM users WHERE id='u-op'").fetchone()
    token = ps._issue_token(row)
    conn.close()
    h = {"Authorization": f"Bearer {token}"}
    assert c.get("/api/auth/me", headers=h).status_code == 200
    _sql(env, "UPDATE users SET role='viewer' WHERE id='u-op'")
    assert c.post("/api/auth/api-keys", headers=h, json={}).status_code == 403          # current (viewer) role is used, not the token's
    _sql(env, "UPDATE users SET active=0 WHERE id='u-op'")
    assert c.get("/api/auth/me", headers=h).status_code == 401
    _sql(env, "UPDATE users SET active=1, role='operator' WHERE id='u-op'")
    assert c.get("/api/auth/me", headers=h).status_code == 200
    _sql(env, "UPDATE organizations SET active=0 WHERE id='eko'")
    assert c.get("/api/auth/me", headers=h).status_code == 401


@pytest.mark.real_auth
def test_deactivated_organisation_stops_sessions_and_api_keys(env):
    c = TestClient(app)
    csrf = _login(c)
    made = c.post("/api/auth/api-keys", headers=csrf, json={"name": "kk", "scopes": ["read"], "organization_id": "eko"})
    assert made.status_code == 201, made.text
    key = made.json()["api_key"]
    plain = TestClient(app)
    assert plain.get("/api/auth/me", headers={"X-API-Key": key}).status_code in (200, 401, 403)   # route may not accept keys; use the summary route
    assert plain.get("/api/agent/v1/summary", headers={"X-API-Key": key}).status_code == 200
    assert c.get("/api/auth/me").status_code == 200
    _sql(env, "UPDATE organizations SET active=0 WHERE id='eko'")
    assert c.get("/api/auth/me").status_code == 401
    assert plain.get("/api/agent/v1/summary", headers={"X-API-Key": key}).status_code == 401


@pytest.mark.real_auth
def test_deactivate_user_ends_sessions_with_scope_limits(env):
    admin, op = TestClient(app), TestClient(app)
    csrf = _login(admin)
    _login(op, "op@eko.test")
    assert op.get("/api/auth/me").status_code == 200
    assert admin.post("/api/auth/users/u-admin/deactivate", headers=csrf).status_code == 400          # not yourself
    assert admin.post("/api/auth/users/u-other/deactivate", headers=csrf).status_code == 403          # not another organisation
    assert admin.post("/api/auth/users/u-super/deactivate", headers=csrf).status_code == 403          # not a super admin
    assert admin.post("/api/auth/users/u-op/deactivate", headers=csrf).status_code == 200
    assert op.get("/api/auth/me").status_code == 401
    assert op.post("/api/auth/login", json={"email": "op@eko.test", "password": PASSWORD}).status_code == 401


@pytest.mark.real_auth
def test_non_ascii_csrf_header_is_a_403_not_a_500(env):
    c = TestClient(app, raise_server_exceptions=False)
    _login(c)
    r = c.post("/api/auth/api-keys/abc/revoke", headers={"X-CSRF-Token": "caf\u00e9".encode("latin-1")})
    assert r.status_code == 403


# ----------------------------------------------------------------------------- passwords
def test_password_hash_uses_600k_and_old_hashes_still_verify_and_upgrade():
    new = ps._password_hash("pw-for-test-123")
    assert new.startswith("pbkdf2_sha256$600000$") and ps._verify_password("pw-for-test-123", new) and not ps.needs_rehash(new)
    salt = b"0123456789abcdef"
    legacy = "pbkdf2_sha256$%s$%s" % (ps._b64e(salt), ps._b64e(hashlib.pbkdf2_hmac("sha256", b"old-password-12", salt, 310_000)))
    assert ps._verify_password("old-password-12", legacy) and not ps._verify_password("nope", legacy) and ps.needs_rehash(legacy)
    assert not ps._verify_password("x", "garbage")


@pytest.mark.real_auth
def test_legacy_hash_is_upgraded_at_login(env):
    salt = b"0123456789abcdef"
    legacy = "pbkdf2_sha256$%s$%s" % (ps._b64e(salt), ps._b64e(hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), salt, 310_000)))
    _sql(env, "UPDATE users SET password_hash=? WHERE id='u-op'", (legacy,))
    _login(TestClient(app), "op@eko.test")
    stored = _sql(env, "SELECT password_hash FROM users WHERE id='u-op'")[0][0]
    assert stored.startswith("pbkdf2_sha256$600000$") and ps._verify_password(PASSWORD, stored)


@pytest.mark.real_auth
def test_login_purges_old_sessions_and_throttle_rows(env):
    old = int(time.time()) - 3 * 86400
    _sql(env, "INSERT INTO auth_sessions(id_hash,user_id,csrf_token,created_at,last_seen,expires_at,revoked) VALUES('old','u-op','c',?,?,?,0)", (old, old, old + 10))
    _sql(env, "INSERT INTO auth_login_throttle(email,failed_count,locked_until,updated_at) VALUES('x|1',3,0,?)", (old,))
    sc._last_purge = float("-inf")
    _login(TestClient(app))
    assert not _sql(env, "SELECT 1 FROM auth_sessions WHERE id_hash='old'") and not _sql(env, "SELECT 1 FROM auth_login_throttle WHERE email='x|1'")


# ----------------------------------------------------------------------------- headers
def test_guard_refusals_carry_cors_and_security_headers(monkeypatch):
    monkeypatch.setattr(app_module, "READ_ONLY", True)
    r = TestClient(app).post("/api/upload/transactions", headers={"Origin": "http://127.0.0.1:5173"})
    assert r.status_code == 403
    assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173" and r.headers.get("x-content-type-options") == "nosniff"
    monkeypatch.setattr(app_module, "READ_ONLY", False)
    monkeypatch.setattr(app_module, "APP_ENV", "hosted")
    monkeypatch.setattr(app_module, "SINGLE_ORG", False)
    r = TestClient(app, base_url="https://testserver").get("/api/dashboard/summary", headers={"Origin": "http://127.0.0.1:5173"})
    assert r.status_code == 503 and r.headers.get("x-frame-options") == "DENY" and "strict-transport-security" in r.headers


def test_hsts_when_proxy_says_https(monkeypatch):
    monkeypatch.setenv("EKO_BEHIND_PROXY", "true")
    r = TestClient(app).get("/health", headers={"X-Forwarded-Proto": "https"})
    assert "strict-transport-security" in r.headers
    assert "strict-transport-security" not in TestClient(app).get("/health").headers


def test_cors_localhost_only_when_not_hosted():
    import importlib, os
    src = open(app_module.__file__, encoding="utf-8").read()
    assert '"" if APP_ENV in {"production", "hosted"}' in src
    assert app_module.local_origin_regex is not None      # tests run in local mode


def test_chunked_upload_over_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(app_module, "MAX_UPLOAD_MB", 1)
    def chunks():
        yield b'--xx' + CRLF + b'Content-Disposition: form-data; name="file"; filename="a.csv"' + CRLF + b'Content-Type: text/csv' + CRLF + CRLF
        for _ in range(40):
            yield b"x" * 65536
    r = TestClient(app).post("/api/upload/transactions", content=chunks(), headers={"content-type": "multipart/form-data; boundary=xx"})          # no Content-Length: chunked
    assert r.status_code == 413 and "1 MB limit" in r.json()["detail"]
    r = TestClient(app).post("/api/auth/login", content=chunks())                    # a public route too
    assert r.status_code == 413


def test_authentication_failure_gives_a_clean_503(monkeypatch):
    def broken(req):
        raise RuntimeError("db exploded at C:/secret")
    monkeypatch.setattr(sc, "authenticate_request", broken)
    r = TestClient(app, raise_server_exceptions=False).get("/api/dashboard/summary", headers={"Origin": "http://127.0.0.1:5173"})
    assert r.status_code == 503 and "secret" not in r.text and r.headers.get("access-control-allow-origin")


# ----------------------------------------------------------------------------- secret_store
def test_corrupt_secrets_file_is_never_regenerated(monkeypatch, tmp_path):
    from app import secret_store
    path = tmp_path / "local_secrets.json"
    monkeypatch.setattr(secret_store, "SECRETS_PATH", path)
    monkeypatch.setattr(secret_store, "HOSTED", False)
    monkeypatch.delenv("TEST_SECRET_X", raising=False)
    first = secret_store.get_secret("TEST_SECRET_X")
    assert first and secret_store.get_secret("TEST_SECRET_X") == first and not path.with_name(path.name + ".lock").exists()
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Refusing to generate new secrets"):
        secret_store.get_secret("TEST_SECRET_X")
    assert path.read_text(encoding="utf-8") == "{ not json"          # untouched


def test_hosted_secrets_come_from_the_environment_only(monkeypatch, tmp_path):
    from app import secret_store
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"TEST_SECRET_Y": "from-file"}), encoding="utf-8")
    monkeypatch.setattr(secret_store, "SECRETS_PATH", path)
    monkeypatch.setattr(secret_store, "HOSTED", True)
    monkeypatch.delenv("TEST_SECRET_Y", raising=False)
    with pytest.raises(RuntimeError, match="must be set in the environment"):
        secret_store.get_secret("TEST_SECRET_Y")
    monkeypatch.setenv("TEST_SECRET_Y", "from-env")
    assert secret_store.get_secret("TEST_SECRET_Y") == "from-env"


# ----------------------------------------------------------------------------- export formula injection, tenant ids
def test_export_neutralises_spreadsheet_formulas():
    import pandas as pd
    from app.services.platform_worker import _neutralise_formulas
    df = pd.DataFrame({"name": ["=HYPERLINK(\"http://x\")", "+1+1", "-2+3", "@SUM(A1)", "normal", None], "amount": [1, -2, 3, 4, 5, 6],
                       "=bad": list("abcdef")})
    out = _neutralise_formulas(df)
    assert list(out["name"][:5]) == ["'=HYPERLINK(\"http://x\")", "'+1+1", "'-2+3", "'@SUM(A1)", "normal"]
    assert list(out["amount"]) == [1, -2, 3, 4, 5, 6] and "'=bad" in out.columns


def test_worker_refuses_a_bad_organisation_id(monkeypatch, tmp_path):
    from app.services import platform_jobs, platform_worker
    monkeypatch.setattr(platform_jobs, "DB_PATH", tmp_path / "jobs.sqlite3")
    monkeypatch.setattr(platform_worker, "WORKSPACE_ROOT", tmp_path / "tenants")
    c = platform_jobs._conn()
    c.execute("INSERT INTO background_jobs(id,organization_id,created_by,job_type,payload_json,status,created_at,updated_at) VALUES('j1','../evil','u','file_validation','{}','queued',1,1)")
    c.commit(); c.close()
    assert platform_worker.process_one() is True
    job = platform_jobs.get_job("j1", "../evil")
    assert job["status"] == "failed" and not (tmp_path / "evil").exists()


def test_jobs_api_rejects_bad_payload_organisation(monkeypatch):
    r = TestClient(app).post("/api/platform/jobs", json={"job_type": "file_validation", "payload": {"organization_id": "../x"}})
    assert r.status_code == 422


def test_tenant_workspace_header_with_bad_id_is_400(monkeypatch):
    r = TestClient(app).get("/api/tenant-workspace/status", headers={"X-Eko-Workspace": "../../etc"})
    assert r.status_code == 400


# ----------------------------------------------------------------------------- operational search, posture
def test_transaction_search_treats_text_as_literal(monkeypatch, tmp_path):
    import pandas as pd
    from app.api import operational
    tx = tmp_path / "tx.csv"; cm = tmp_path / "cm.csv"; rm = tmp_path / "rm.csv"
    pd.DataFrame({"transaction_id": ["T(1", "T2"], "csp_id": ["A", "B"], "transaction_type": ["X", "Y"], "status": ["SUCCESS", "SUCCESS"],
                  "amount": [1, 2], "transaction_date": ["2026-09-01", "2026-09-02"]}).to_csv(tx, index=False)
    pd.DataFrame({"csp_id": ["A"], "transaction_type": ["X"]}).to_csv(cm, index=False)
    monkeypatch.setattr(operational, "TX", tx); monkeypatch.setattr(operational, "CM", cm); monkeypatch.setattr(operational, "RM", rm)
    monkeypatch.setattr(operational, "load_result", lambda: pd.DataFrame({"csp_id": ["A"], "join_type": ["X"], "expected_commission": [1], "actual_comparable_commission": [1],
                                                                         "financial_gap": [0], "financial_gap_status": ["OK"], "reconciliation_status": ["MATCH"]}))
    r = TestClient(app).get("/api/operational/transactions", params={"search": "t(1"})        # an unbalanced "(" would crash a regex
    assert r.status_code == 200, r.text
    assert [row["transaction_id"] for row in r.json()["rows"]] == ["T(1"]


def test_security_posture_onedrive_and_bitlocker_fixes(monkeypatch):
    from app.services import security_posture as sp
    assert sp.backup_is_off_disk(r"C:\Users\me\OneDrive - Corp\bk")[0] is True
    assert sp.backup_is_off_disk(r"C:\Users\me\NotOneDriveStuff\bk")[1] != "the folder is inside OneDrive"
    seen = []
    monkeypatch.setattr(sp.os, "name", "nt")
    monkeypatch.setattr(sp, "_powershell", lambda cmd, timeout=20: (seen.append(cmd), "1")[1])
    assert sp._bitlocker_from_shell("D:") == "on"
    assert "NameSpace('D:\\')" in seen[0]


# ----------------------------------------------------------------------------- backup service
@pytest.fixture
def bk(monkeypatch, tmp_path):
    from app import database, db_compat
    from app.db_schema import metadata
    monkeypatch.setattr(db_compat, "DATABASE_URL", "")
    monkeypatch.setattr(db_compat, "DB_PATH", tmp_path / "eko.sqlite3")
    monkeypatch.setenv("EKO_BACKUP_DIR", str(tmp_path / "bk"))
    monkeypatch.setenv("EKO_BACKUP_TMP", str(tmp_path / "plain"))
    database.init_schema()
    return database.get_engine()


def _seed(engine, active=1, revoked=0):
    from sqlalchemy import insert
    from app.db_schema import api_keys, auth_sessions, organizations, users
    with engine.begin() as c:
        c.execute(insert(organizations).values(id="eko", name="Eko", created_at=1, active=1))
        c.execute(insert(users).values(id="u1", email="a@b.test", password_hash="h", role="org_admin", organization_id="eko", active=active, created_at=1))
        c.execute(insert(api_keys).values(id="k1", name="k", key_hash="h" * 64, organization_id="eko", scopes_json="[]", expires_at=2 ** 40, revoked=revoked, created_at=1))
        c.execute(insert(auth_sessions).values(id_hash="s1", user_id="u1", csrf_token="c", created_at=1, last_seen=1, expires_at=2 ** 40, revoked=0))


def test_backup_names_with_dotdot_or_folders_are_refused(bk, tmp_path):
    from app.services import backup
    for bad in ("../x.ekobak", "sub/x.ekobak", "..\\x.ekobak"):
        with pytest.raises(ValueError):
            backup.verify_backup(bad)
        with pytest.raises(ValueError):
            backup.restore_backup(bad, force=True)


def test_no_plaintext_zip_is_left_behind(bk, tmp_path):
    from app.services import backup
    _seed(bk)
    info = backup.create_backup("t")
    backup.verify_backup(info["file"])
    assert list((tmp_path / "plain").glob("eko_plain_*")) == []
    with pytest.raises(Exception):
        backup.verify_backup(tmp_path / "bk" / "missing.ekobak")
    assert list((tmp_path / "plain").glob("eko_plain_*")) == []


def test_restore_checks_every_table_before_wiping(bk, tmp_path, monkeypatch):
    from sqlalchemy import func, select
    from app import crypto_store
    from app.db_schema import users
    from app.services import backup
    _seed(bk)
    info = backup.create_backup("t")
    plain = io.BytesIO(); path = tmp_path / "bk" / info["file"]
    crypto_store.decrypt_stream(open(path, "rb"), plain)
    src = zipfile.ZipFile(io.BytesIO(plain.getvalue()))
    broken = io.BytesIO()
    with zipfile.ZipFile(broken, "w") as out:
        for name in src.namelist():
            if name != "tables/api_keys.jsonl":          # one table file missing, manifest still lists it
                out.writestr(name, src.read(name))
    bad_path = tmp_path / "bk" / "eko_backup_29990101_000000.ekobak"
    with open(bad_path, "wb") as dst:
        crypto_store.encrypt_stream(io.BytesIO(broken.getvalue()), dst)
    with pytest.raises(ValueError, match="damaged"):
        backup.restore_backup(bad_path.name, force=True)
    with bk.connect() as c:
        assert c.execute(select(func.count()).select_from(users)).scalar() == 1          # nothing was wiped


def test_restore_is_atomic_takes_a_pre_restore_backup_and_revokes_sessions(bk, tmp_path):
    from sqlalchemy import select, update
    from app.db_schema import api_keys, auth_sessions, users
    from app.services import backup
    _seed(bk)
    info = backup.create_backup("original")
    with bk.begin() as c:                                  # after the backup: switch the user off and revoke the key
        c.execute(update(users).values(active=0)); c.execute(update(api_keys).values(revoked=1))
    before = {b["file"] for b in backup.list_backups()}
    result = backup.restore_backup(info["file"], force=True)
    assert result["sessions_revoked"] is True
    after = {b["file"] for b in backup.list_backups()}
    assert len(after - before) == 1 and info["file"] in after                 # a pre-restore backup exists; the source was not overwritten
    with bk.connect() as c:
        assert c.execute(select(users.c.active)).scalar() == 0                # the deactivation survived the restore
        assert c.execute(select(api_keys.c.revoked)).scalar() == 1
        assert c.execute(select(auth_sessions.c.revoked)).scalar() == 1


def test_failed_restore_rolls_back_completely(bk, tmp_path, monkeypatch):
    from sqlalchemy import func, select
    from app.db_schema import users
    from app.services import backup
    _seed(bk)
    info = backup.create_backup("t")
    monkeypatch.setattr(backup, "_dec", lambda v: (_ for _ in ()).throw(RuntimeError("bad row")))
    with pytest.raises(RuntimeError):
        backup.restore_backup(info["file"], force=True)
    with bk.connect() as c:
        assert c.execute(select(func.count()).select_from(users)).scalar() == 1
    assert list((tmp_path / "plain").glob("eko_plain_*")) == []


# ----------------------------------------------------------------------------- audit log lock
def test_audit_append_uses_a_lock_file_and_loses_no_rows(monkeypatch, tmp_path):
    import threading
    import pandas as pd
    from app.services import audit_service
    monkeypatch.setattr(audit_service, "AUDIT_LOG", tmp_path / "run_log.csv")
    done = []

    def work(i):
        with audit_service._AuditFileLock():
            df = pd.DataFrame([{"n": i}])
            if audit_service.AUDIT_LOG.exists():
                df = pd.concat([pd.read_csv(audit_service.AUDIT_LOG), df], ignore_index=True)
            df.to_csv(audit_service.AUDIT_LOG, index=False)
        done.append(i)
    threads = [threading.Thread(target=work, args=(i,)) for i in range(12)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert len(pd.read_csv(audit_service.AUDIT_LOG)) == 12
    assert not (tmp_path / "run_log.csv.lock").exists()
