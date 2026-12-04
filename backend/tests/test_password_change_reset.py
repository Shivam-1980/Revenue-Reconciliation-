"""Change-own-password and administrator password reset (the 'forgot password' path)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.test_v626206_auth_security import PASSWORD, env, sign_in  # noqa: F401  (fixture reuse)

pytestmark = pytest.mark.real_auth
NEW = "Another-Strong-Pass-77"


def _hdr(r):
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def _login(email, password):
    c = TestClient(app)
    return c, c.post("/api/auth/login", json={"email": email, "password": password})


def test_user_changes_own_password_and_old_one_stops_working(env):
    c = env["client"]
    r = sign_in(env, "op@eko.test")
    ok = c.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": NEW}, headers=_hdr(r))
    assert ok.status_code == 200 and ok.json()["changed"] is True
    assert c.get("/api/auth/session").json() == {"signed_in": False}          # every session ended
    assert _login("op@eko.test", PASSWORD)[1].status_code == 401
    assert _login("op@eko.test", NEW)[1].status_code == 200


def test_change_needs_the_right_current_password_and_a_different_strong_new_one(env):
    c = env["client"]
    r = sign_in(env, "op@eko.test")
    h = _hdr(r)
    assert c.post("/api/auth/password", json={"current_password": "wrong-wrong-wrong", "new_password": NEW}, headers=h).status_code == 400
    assert c.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": PASSWORD}, headers=h).status_code == 400
    assert c.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "short"}, headers=h).status_code == 422
    assert _login("op@eko.test", PASSWORD)[1].status_code == 200               # nothing changed


def test_admin_resets_a_forgotten_password_with_a_generated_one_shown_once(env):
    c = env["client"]
    r = sign_in(env, "admin@eko.test")
    res = c.post("/api/auth/users/u-op/reset-password", json={}, headers=_hdr(r))
    assert res.status_code == 200
    temp = res.json()["temporary_password"]
    assert len(temp) >= 14
    assert _login("op@eko.test", PASSWORD)[1].status_code == 401
    assert _login("op@eko.test", temp)[1].status_code == 200


def test_admin_can_choose_the_new_password_and_it_lifts_a_lockout(env):
    c = env["client"]
    for _ in range(6):                                                         # lock the account with wrong guesses
        TestClient(app).post("/api/auth/login", json={"email": "op@eko.test", "password": "bad-bad-bad-bad"})
    r = sign_in(env, "admin@eko.test")
    assert c.post("/api/auth/users/u-op/reset-password", json={"new_password": NEW}, headers=_hdr(r)).status_code == 200
    assert _login("op@eko.test", NEW)[1].status_code == 200


def test_reset_ends_the_users_existing_sessions(env):
    victim = TestClient(app)
    assert victim.post("/api/auth/login", json={"email": "op@eko.test", "password": PASSWORD}).status_code == 200
    assert victim.get("/api/auth/session").json()["signed_in"] is True
    r = sign_in(env, "admin@eko.test")
    env["client"].post("/api/auth/users/u-op/reset-password", json={"new_password": NEW}, headers=_hdr(r))
    assert victim.get("/api/auth/session").json() == {"signed_in": False}


def test_only_administrators_can_reset_and_not_their_own_account(env):
    c = env["client"]
    r = sign_in(env, "op@eko.test")
    assert c.post("/api/auth/users/u-view/reset-password", json={}, headers=_hdr(r)).status_code == 403
    c2 = TestClient(app)
    r2 = c2.post("/api/auth/login", json={"email": "admin@eko.test", "password": PASSWORD})
    assert c2.post("/api/auth/users/u-admin/reset-password", json={}, headers=_hdr(r2)).status_code == 400
    assert TestClient(app).post("/api/auth/users/u-op/reset-password", json={}).status_code == 401


def test_password_changes_are_audited_without_the_password(env):
    c = env["client"]
    r = sign_in(env, "admin@eko.test")
    c.post("/api/auth/users/u-op/reset-password", json={"new_password": NEW}, headers=_hdr(r))
    import sqlite3
    rows = sqlite3.connect(env["db"]).execute("SELECT event_type, detail_json FROM audit_events WHERE event_type='user.password_reset'").fetchall()
    assert rows and NEW not in rows[0][1]
