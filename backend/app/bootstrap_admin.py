"""First administrator from the environment, for hosts where nobody can run create_platform_admin.py inside the container
(the eko-deploy platform has no "exec"). Runs once at API start:

  * only when INITIAL_ADMIN_EMAIL and INITIAL_ADMIN_PASSWORD are both set (eko-deploy: "eko-deploy secret set <project> NAME"),
  * only when the users table is EMPTY - with any user present it does nothing, so the values can never reset a password,
  * the password is checked (min. 14 characters) and never logged.

Remove both secrets after the first sign-in (eko-deploy secret unset <project> NAME, then deploy).
"""
import logging
import os
import secrets
import time

log = logging.getLogger("eko.bootstrap")


def _valid_email(value: str) -> bool:
    return "@" in value and "." in value.split("@")[-1] and " " not in value


def create_initial_admin_from_env(org_id: str = "eko", org_name: str = "Eko Bharat Ventures") -> bool:
    email = (os.getenv("INITIAL_ADMIN_EMAIL") or "").strip().lower()
    password = os.getenv("INITIAL_ADMIN_PASSWORD") or ""
    if not email and not password:
        return False
    if not _valid_email(email) or len(password) < 14:
        log.warning("INITIAL_ADMIN_EMAIL / INITIAL_ADMIN_PASSWORD ignored: need a valid e-mail and a password of at least 14 characters")
        return False
    from app.platform_security import _db, _password_hash
    from app.security_core import initialize_security_schema
    initialize_security_schema()
    conn = _db()
    try:
        if conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]:
            return False
        now = int(time.time())
        if not conn.execute("SELECT id FROM organizations WHERE id=?", (org_id,)).fetchone():
            conn.execute("INSERT INTO organizations(id,name,created_at,active) VALUES(?,?,?,1)", (org_id, org_name, now))
        conn.execute("INSERT INTO users(id,email,password_hash,role,organization_id,active,created_at) VALUES(?,?,?,?,?,1,?)",
                     (secrets.token_hex(16), email, _password_hash(password), "super_admin", org_id, now))
        conn.commit()
        log.warning("First administrator %s created from INITIAL_ADMIN_EMAIL. Remove INITIAL_ADMIN_* now.", email)
        return True
    except Exception as exc:  # never stop the app for this
        conn.rollback()
        log.error("Could not create the first administrator: %s", exc)
        return False
    finally:
        conn.close()
