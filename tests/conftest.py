"""Shared setup for the repository-level tests (mirrors backend/tests/conftest.py).

Every /api route requires authentication; business-logic tests run as a signed-in super_admin by replacing the
request authenticator. Tests never touch the project database or the real secrets file.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
_STATE = Path(tempfile.mkdtemp(prefix="eko_root_test_"))
os.environ.setdefault("EKO_SECRETS_PATH", str(_STATE / "local_secrets.json"))
os.environ["PLATFORM_DB_PATH"] = str(_STATE / "platform.sqlite3")
os.environ.pop("DATABASE_URL", None)
os.environ["EKO_XLSX_WORKERS"] = "0"
os.environ["EKO_DATABASE"] = "sqlite"

import pytest  # noqa: E402

from app import security_core  # noqa: E402
from app.services import db_sync  # noqa: E402

TEST_PRINCIPAL = {"sub": "test-admin", "email": "test-admin@example.invalid", "role": "super_admin", "org": None, "via": "test"}


@pytest.fixture(autouse=True)
def _signed_in_principal(monkeypatch):
    security_core.rate_limiter.reset()
    monkeypatch.setattr(db_sync, "sync_in_background", lambda *a, **k: None)
    monkeypatch.setattr(security_core, "authenticate_request", lambda req: dict(TEST_PRINCIPAL))


@pytest.fixture(autouse=True)
def _no_release_marker_left_behind():
    marker = ROOT / ".eko_reconciliation_initialized_version"
    yield
    marker.unlink(missing_ok=True)
