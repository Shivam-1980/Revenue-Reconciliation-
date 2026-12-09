"""One-time server move (app/api/migration_restore.py): off without the token, chunked upload, checksum, restore + history files."""
import hashlib
import io
import time
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.services import backup

TOKEN = "t" * 40
client = TestClient(app)


import pytest


@pytest.fixture(autouse=True)
def _own_backup_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("EKO_BACKUP_DIR", str(tmp_path / "backups"))     # never the real backup folder of this machine


def test_switched_off_without_token(monkeypatch):
    monkeypatch.delenv("MIGRATION_RESTORE_TOKEN", raising=False)
    assert client.get("/api/migration/status").status_code == 404
    monkeypatch.setenv("MIGRATION_RESTORE_TOKEN", TOKEN)
    assert client.get("/api/migration/status", headers={"X-Restore-Token": "wrong"}).status_code == 403


def test_chunked_bundle_is_restored_with_history_files(monkeypatch, tmp_path):
    monkeypatch.setenv("MIGRATION_RESTORE_TOKEN", TOKEN)
    info = backup.create_backup("test-migration")
    src = backup.backup_dir() / info["file"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.write(src, "backup.ekobak")
        z.writestr("files/reconciliation_history/2099-01.json", '{"test": true}')
        z.writestr("files/reconciliation_history/_index/2099-01.json", "{}")
    data = buf.getvalue()
    h = {"X-Restore-Token": TOKEN}
    size = len(data) // 3 + 1
    parts = [data[i:i + size] for i in range(0, len(data), size)]
    for i, p in enumerate(parts):
        assert client.put(f"/api/migration/chunk/{i}", content=p, headers=h).status_code == 200
    assert client.post("/api/migration/restore", json={"parts": len(parts), "sha256": "0" * 64}, headers=h).status_code == 400   # wrong checksum
    for i, p in enumerate(parts):
        client.put(f"/api/migration/chunk/{i}", content=p, headers=h)
    r = client.post("/api/migration/restore", json={"parts": len(parts), "sha256": hashlib.sha256(data).hexdigest()}, headers=h)
    assert r.status_code == 200, r.text
    for _ in range(100):
        st = client.get("/api/migration/status", headers=h).json()
        if st["status"] in {"done", "failed"}:
            break
        time.sleep(0.1)
    assert st["status"] == "done", st
    assert st["rows"] == info["rows"]
    from app.api import migration_restore
    written = migration_restore.DATA_DIR / "reconciliation_history" / "2099-01.json"
    assert written.read_text() == '{"test": true}'
    written.unlink(); (migration_restore.DATA_DIR / "reconciliation_history" / "_index" / "2099-01.json").unlink()


def test_bundle_with_unexpected_path_is_refused(monkeypatch):
    monkeypatch.setenv("MIGRATION_RESTORE_TOKEN", TOKEN)
    info = backup.create_backup("test-migration-bad")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.write(backup.backup_dir() / info["file"], "backup.ekobak")
        z.writestr("files/../../evil.py", "x")
    data = buf.getvalue(); h = {"X-Restore-Token": TOKEN}
    client.put("/api/migration/chunk/0", content=data, headers=h)
    assert client.post("/api/migration/restore", json={"parts": 1, "sha256": hashlib.sha256(data).hexdigest()}, headers=h).status_code == 200
    for _ in range(100):
        st = client.get("/api/migration/status", headers=h).json()
        if st["status"] in {"done", "failed"}:
            break
        time.sleep(0.1)
    assert st["status"] == "failed" and "unexpected files" in st["error"]
