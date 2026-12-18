"""Optional two-step sign-in with an authenticator app (TOTP, RFC 6238).

Why this and not an e-mailed code: the project has no e-mail or SMS service, so a code that has to be sent would not work. An
authenticator app (Google Authenticator, Microsoft Authenticator, Authy ...) needs nothing from the server except the shared secret.

How it behaves
  * Every user may switch it on for their own account (profile menu -> Password -> Two-step sign-in). Nobody is forced yet.
  * Once on, signing in with the password also needs the 6-digit code (or one of 8 single-use recovery codes).
  * The secret is stored encrypted; recovery codes are stored only as hashes; a code cannot be used twice.
  * A wrong code counts as a failed sign-in (same lock-out as a wrong password).
  * If someone loses their phone and recovery codes, an administrator resets two-step for them (audited).
  * Google sign-in is unchanged: Google does its own second step.
"""
from __future__ import annotations
import base64, hashlib, hmac, os, secrets, struct, time
from urllib.parse import quote

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import platform_security as ps
from app.secret_store import get_secret

ISSUER = "EKO Revenue Reconciliation"
STEP, DIGITS, WINDOW = 30, 6, 1
RECOVERY_COUNT = 8
CODE_REQUIRED = "TWO_STEP_CODE_REQUIRED"

router = APIRouter()


# ----------------------------------------------------------------------------- TOTP primitives (stdlib only)
def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret_b32: str, counter: int) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = mac[-1] & 0x0F
    return str((struct.unpack(">I", mac[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def code_at(secret_b32: str, at: float | None = None) -> str:
    return _hotp(secret_b32, int((time.time() if at is None else at) // STEP))


def matching_counter(secret_b32: str, code: str, now: float | None = None) -> int | None:
    """Counter value of the time step that the code belongs to (this step, one before or one after), else None."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS:
        return None
    base = int((time.time() if now is None else now) // STEP)
    for c in range(base - WINDOW, base + WINDOW + 1):
        if hmac.compare_digest(_hotp(secret_b32, c), code):
            return c
    return None


def otpauth_uri(email: str, secret_b32: str) -> str:
    return f"otpauth://totp/{quote(ISSUER)}:{quote(email)}?secret={secret_b32}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"


# ----------------------------------------------------------------------------- storage
def _key() -> bytes:
    return hashlib.sha256(("totp-secret:" + get_secret("EKO_ENCRYPTION_KEY")).encode()).digest()


def _seal(secret_b32: str) -> str:
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(_key()).encrypt(nonce, secret_b32.encode(), b"totp")).decode()


def _open(blob: str) -> str:
    raw = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], b"totp").decode()


def _hash_recovery(code: str) -> str:
    return hmac.new(get_secret("PLATFORM_TOKEN_SECRET").encode(), ("recovery:" + code.strip().lower().replace("-", "")).encode(), hashlib.sha256).hexdigest()


def ensure_schema(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS auth_totp (user_id TEXT PRIMARY KEY, secret_enc TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0, "
                 "last_counter INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS auth_recovery_codes (code_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL)")


def is_enabled(conn, user_id: str) -> bool:
    ensure_schema(conn)
    row = conn.execute("SELECT enabled FROM auth_totp WHERE user_id=?", (user_id,)).fetchone()
    return bool(row and int(row["enabled"]))


def verify_login_code(conn, user_id: str, supplied: str) -> bool:
    """True if `supplied` is a fresh authenticator code or an unused recovery code for this user (and marks it used)."""
    ensure_schema(conn)
    row = conn.execute("SELECT secret_enc,enabled,last_counter FROM auth_totp WHERE user_id=?", (user_id,)).fetchone()
    if not row or not int(row["enabled"]):
        return True
    supplied = (supplied or "").strip()
    c = matching_counter(_open(row["secret_enc"]), supplied)
    if c is not None:
        if c <= int(row["last_counter"]):          # the same code (or an older one) is never accepted twice
            return False
        conn.execute("UPDATE auth_totp SET last_counter=? WHERE user_id=?", (c, user_id))
        return True
    h = _hash_recovery(supplied)
    rec = conn.execute("SELECT used FROM auth_recovery_codes WHERE code_hash=? AND user_id=?", (h, user_id)).fetchone()
    if rec and not int(rec["used"]):
        conn.execute("UPDATE auth_recovery_codes SET used=1 WHERE code_hash=?", (h,))
        return True
    return False


def clear(conn, user_id: str) -> None:
    ensure_schema(conn)
    conn.execute("DELETE FROM auth_totp WHERE user_id=?", (user_id,))
    conn.execute("DELETE FROM auth_recovery_codes WHERE user_id=?", (user_id,))


# ----------------------------------------------------------------------------- API (mounted under /api/auth)
def _me(request: Request) -> dict:
    from app.security_core import authenticate_request
    p = getattr(request.state, "principal", None) or authenticate_request(request)
    if not p or p.get("via") == "api_key" or not p.get("sub"):
        raise HTTPException(401, "Sign in to manage two-step sign-in.")
    return p


class CodeBody(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class DisableBody(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=20)


@router.get("/2fa/status")
def two_factor_status(request: Request):
    p = _me(request); conn = ps._db()
    try:
        left = conn.execute("SELECT COUNT(*) AS n FROM auth_recovery_codes WHERE user_id=? AND used=0", (p["sub"],)).fetchone()["n"] if is_enabled(conn, p["sub"]) else 0
        return {"enabled": is_enabled(conn, p["sub"]), "recovery_codes_left": int(left), "method": "authenticator_app"}
    finally:
        conn.close()


@router.post("/2fa/setup")
def two_factor_setup(request: Request):
    """Start enrolment: make a secret (not active yet). The person adds it to their authenticator app, then confirms with a code."""
    p = _me(request); conn = ps._db()
    try:
        if is_enabled(conn, p["sub"]):
            raise HTTPException(409, "Two-step sign-in is already on. Turn it off first if you want to set it up again.")
        secret = new_secret()
        conn.execute("DELETE FROM auth_totp WHERE user_id=?", (p["sub"],))
        conn.execute("INSERT INTO auth_totp(user_id,secret_enc,enabled,last_counter,created_at) VALUES(?,?,0,0,?)", (p["sub"], _seal(secret), int(time.time())))
        conn.commit()
        return {"secret": secret, "otpauth_uri": otpauth_uri(p.get("email") or p["sub"], secret), "issuer": ISSUER,
                "how_to": "In the authenticator app choose 'Enter a setup key', type the key (account: your e-mail, time based), then enter the 6-digit code here."}
    finally:
        conn.close()


@router.post("/2fa/enable")
def two_factor_enable(body: CodeBody, request: Request):
    p = _me(request); conn = ps._db()
    try:
        ensure_schema(conn)
        row = conn.execute("SELECT secret_enc,enabled FROM auth_totp WHERE user_id=?", (p["sub"],)).fetchone()
        if not row or int(row["enabled"]):
            raise HTTPException(409, "Start the set-up first.")
        c = matching_counter(_open(row["secret_enc"]), body.code)
        if c is None:
            raise HTTPException(400, "That code is not correct. Check the phone's time and try the newest code.")
        codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(RECOVERY_COUNT)]
        conn.execute("DELETE FROM auth_recovery_codes WHERE user_id=?", (p["sub"],))
        for code in codes:
            conn.execute("INSERT INTO auth_recovery_codes(code_hash,user_id,used,created_at) VALUES(?,?,0,?)", (_hash_recovery(code), p["sub"], int(time.time())))
        conn.execute("UPDATE auth_totp SET enabled=1, last_counter=? WHERE user_id=?", (c, p["sub"]))
        conn.commit()
        ps.record_audit(p, "auth.two_factor_enabled", {"user_id": p["sub"]})
        return {"enabled": True, "recovery_codes": codes, "note": "Save these 8 codes somewhere safe. Each works once if the phone is lost. They are not shown again."}
    finally:
        conn.close()


@router.post("/2fa/disable")
def two_factor_disable(body: DisableBody, request: Request):
    p = _me(request); conn = ps._db()
    try:
        user = conn.execute("SELECT password_hash FROM users WHERE id=?", (p["sub"],)).fetchone()
        if not user or not ps._verify_password(body.password, user["password_hash"]):
            raise HTTPException(400, "The password is not correct.")
        if not verify_login_code(conn, p["sub"], body.code):
            raise HTTPException(400, "That code is not correct.")
        clear(conn, p["sub"]); conn.commit()
        ps.record_audit(p, "auth.two_factor_disabled", {"user_id": p["sub"]})
        return {"enabled": False}
    finally:
        conn.close()


@router.post("/users/{user_id}/reset-2fa")
def reset_user_two_factor(user_id: str, actor=Depends(ps.require_roles("super_admin", "org_admin"))):
    """For someone who lost the phone and the recovery codes. Same scope rules as the password reset; their sessions end."""
    conn = ps._db()
    try:
        row = conn.execute("SELECT id,email,role,organization_id FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, "User not found.")
        if actor.get("role") != "super_admin" and (row["organization_id"] != actor.get("org") or row["role"] == "super_admin"):
            raise HTTPException(403, "Organisation administrators can only manage users of their own organisation.")
        clear(conn, user_id)
        conn.execute("UPDATE auth_sessions SET revoked=1 WHERE user_id=?", (user_id,))
        conn.commit()
        ps.record_audit(actor, "user.two_factor_reset", {"user_id": user_id})
        return {"id": user_id, "email": row["email"], "two_factor": "off", "sessions_revoked": True}
    finally:
        conn.close()
