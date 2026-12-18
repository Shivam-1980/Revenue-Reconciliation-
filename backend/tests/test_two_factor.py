"""Optional two-step sign-in (authenticator app). Uses throw-away users and a temporary database."""
import time
import pytest
from fastapi.testclient import TestClient

from app import platform_security as ps
from app import security_core as sc
from app import two_factor as tf
from app.main import app

pytestmark = pytest.mark.real_auth
PASSWORD = "Correct-Horse-Battery-9"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "DB_PATH", tmp_path / "platform.sqlite3")
    monkeypatch.setattr(ps, "USE_POSTGRES", False)
    sc.initialize_security_schema()
    conn = ps._db(); now = int(time.time())
    conn.execute("INSERT INTO organizations(id,name,created_at,active) VALUES('eko','Eko',?,1)", (now,))
    for uid, email, role in [("u-admin", "admin@eko.test", "org_admin"), ("u-op", "op@eko.test", "operator")]:
        conn.execute("INSERT INTO users(id,email,password_hash,role,organization_id,active,created_at) VALUES(?,?,?,?, 'eko',1,?)", (uid, email, ps._password_hash(PASSWORD), role, now))
    conn.commit(); conn.close()
    return tmp_path


def login(client, email="op@eko.test", **extra):
    return client.post("/api/auth/login", json={"email": email, "password": PASSWORD, **extra})


def enrol(client):
    """Sign in, set up and enable two-step for the signed-in client. Returns (secret, recovery_codes, csrf)."""
    r = login(client); assert r.status_code == 200, r.text
    csrf = r.json()["csrf_token"]; h = {"x-csrf-token": csrf}
    s = client.post("/api/auth/2fa/setup", headers=h); assert s.status_code == 200, s.text
    secret = s.json()["secret"]
    e = client.post("/api/auth/2fa/enable", json={"code": tf.code_at(secret)}, headers=h); assert e.status_code == 200, e.text
    return secret, e.json()["recovery_codes"], csrf


def test_totp_matches_the_rfc_6238_test_vector():
    # RFC 6238 appendix B, SHA-1, secret "12345678901234567890", T=59 -> 94287082 (8 digits); the last 6 digits are what a 6-digit app shows
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    assert tf.code_at(secret, 59) == "287082"
    assert tf.matching_counter(secret, "287082", now=59) == 1
    assert tf.matching_counter(secret, "000000", now=59) is None


def test_login_unchanged_until_a_user_switches_it_on(env):
    c = TestClient(app)
    assert login(c).status_code == 200


def test_after_enrolment_password_alone_is_not_enough(env):
    c = TestClient(app); secret, codes, _ = enrol(c)
    c2 = TestClient(app)
    r = login(c2); assert r.status_code == 401 and r.json()["detail"] == tf.CODE_REQUIRED
    assert c2.get("/api/reconciliation/status").status_code == 401           # no session was opened
    bad = login(c2, otp="000000"); assert bad.status_code == 401 and "not correct" in bad.json()["detail"]
    ok = login(c2, otp=tf.code_at(secret, time.time() + 30)); assert ok.status_code == 200, ok.text   # the enrolment code is already used, so take the next one


def test_a_code_cannot_be_used_twice(env):
    c = TestClient(app); secret, codes, _ = enrol(c)       # enrolment already used this time step's code
    assert login(TestClient(app), otp=tf.code_at(secret)).status_code == 401
    nxt = tf.code_at(secret, time.time() + 30)
    assert login(TestClient(app), otp=nxt).status_code == 200
    assert login(TestClient(app), otp=nxt).status_code == 401


def test_recovery_code_works_once(env):
    c = TestClient(app); secret, codes, _ = enrol(c)
    assert len(codes) == 8
    assert login(TestClient(app), otp=codes[0]).status_code == 200
    assert login(TestClient(app), otp=codes[0]).status_code == 401


def test_secret_is_stored_encrypted_and_recovery_codes_hashed(env):
    c = TestClient(app); secret, codes, _ = enrol(c)
    conn = ps._db()
    blob = conn.execute("SELECT secret_enc FROM auth_totp").fetchone()["secret_enc"]
    hashes = [r["code_hash"] for r in conn.execute("SELECT code_hash FROM auth_recovery_codes").fetchall()]; conn.close()
    assert secret not in blob and not set(codes) & set(hashes)


def test_wrong_codes_lock_the_account_like_wrong_passwords(env):
    c = TestClient(app); enrol(c)
    last = None
    for _ in range(6):
        last = login(TestClient(app), otp="111111")
    assert last.status_code in (423, 429, 401) and last.status_code != 200


def test_admin_can_reset_a_lost_phone_and_only_in_own_scope(env):
    user = TestClient(app); enrol(user)
    admin = TestClient(app); r = login(admin, "admin@eko.test"); assert r.status_code == 200
    h = {"x-csrf-token": r.json()["csrf_token"]}
    reset = admin.post("/api/auth/users/u-op/reset-2fa", headers=h); assert reset.status_code == 200, reset.text
    assert login(TestClient(app)).status_code == 200                      # password alone works again
    # an ordinary user cannot reset anyone
    op = TestClient(app); r2 = login(op); h2 = {"x-csrf-token": r2.json()["csrf_token"]}
    assert op.post("/api/auth/users/u-admin/reset-2fa", headers=h2).status_code == 403


def test_disable_needs_password_and_a_code(env):
    c = TestClient(app); secret, codes, csrf = enrol(c); h = {"x-csrf-token": csrf}
    assert c.post("/api/auth/2fa/disable", json={"password": "wrong", "code": codes[0]}, headers=h).status_code == 400
    assert c.post("/api/auth/2fa/disable", json={"password": PASSWORD, "code": codes[0]}, headers=h).status_code == 200
    assert login(TestClient(app)).status_code == 200
