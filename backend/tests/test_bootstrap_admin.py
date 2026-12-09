"""First administrator from INITIAL_ADMIN_EMAIL / INITIAL_ADMIN_PASSWORD: only when no user exists, never resets a password."""
from app import bootstrap_admin
from app.platform_security import _db


def _users():
    c = _db()
    try:
        return [dict(r) for r in c.execute("SELECT email, role, password_hash FROM users").fetchall()]
    finally:
        c.close()


def _clear():
    c = _db()
    try:
        c.execute("DELETE FROM users"); c.commit()
    finally:
        c.close()


def test_creates_admin_only_when_no_user_exists(monkeypatch):
    _clear()
    monkeypatch.setenv("INITIAL_ADMIN_EMAIL", "First.Admin@Example.com")
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "a-long-password-123")
    assert bootstrap_admin.create_initial_admin_from_env() is True
    users = _users()
    assert [(u["email"], u["role"]) for u in users] == [("first.admin@example.com", "super_admin")]
    before = users[0]["password_hash"]
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "another-long-password-456")
    assert bootstrap_admin.create_initial_admin_from_env() is False      # a user exists: nothing changes
    assert _users()[0]["password_hash"] == before


def test_ignores_short_password_and_missing_values(monkeypatch):
    _clear()
    monkeypatch.delenv("INITIAL_ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("INITIAL_ADMIN_PASSWORD", raising=False)
    assert bootstrap_admin.create_initial_admin_from_env() is False
    monkeypatch.setenv("INITIAL_ADMIN_EMAIL", "a@example.com")
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "short")
    assert bootstrap_admin.create_initial_admin_from_env() is False
    assert _users() == []
