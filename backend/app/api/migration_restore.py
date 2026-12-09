"""One-time move of a laptop installation onto a server where nobody can run commands inside the container (eko-deploy).

Switched OFF unless the secret MIGRATION_RESTORE_TOKEN (at least 32 characters) is set; every call must send it in the header
X-Restore-Token. Remove the secret right after the move: the endpoints then answer 404.

The bundle is a zip (stored, not compressed) with
    backup.ekobak                         an encrypted database backup (backup_database.py create) made with the SAME EKO_ENCRYPTION_KEY
    files/reconciliation_history/...      monthly history snapshots (*.json) that live next to the database, not in it
    files/audit/run_log.csv               the run log
It is sent in chunks (the platform limits one request body), joined and checked against its SHA-256, then restored in the
background: backup.restore_backup(force=True) replaces every table in one transaction (a pre-restore backup of the server's
data is taken first), and the files are written only to the allowed paths above.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()
log = logging.getLogger("eko.migration")

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
MAX_CHUNK = 25 * 1024 * 1024
MAX_PARTS = 40
_ALLOWED_FILE = re.compile(r"^files/(reconciliation_history/(_index/)?\d{4}-\d{2}\.json|audit/run_log\.csv)$")
_state: dict = {"status": "idle"}
_lock = threading.Lock()


def _work_dir() -> Path:
    from app.services import backup
    d = backup.backup_dir() / "_migration"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _check(request: Request):
    token = os.getenv("MIGRATION_RESTORE_TOKEN", "")
    if len(token) < 32:
        raise HTTPException(status_code=404, detail="Not Found")
    if not hmac.compare_digest(request.headers.get("x-restore-token", "").encode(), token.encode()):
        raise HTTPException(status_code=403, detail="Wrong restore token")


@router.put("/chunk/{index}")
async def put_chunk(index: int, request: Request):
    _check(request)
    if not 0 <= index < MAX_PARTS:
        raise HTTPException(status_code=400, detail="chunk index out of range")
    body = await request.body()
    if not body or len(body) > MAX_CHUNK:
        raise HTTPException(status_code=400, detail="chunk must be 1 byte to 25 MB")
    (_work_dir() / f"part_{index:03d}").write_bytes(body)
    return {"index": index, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}


def _run(bundle: Path):
    from app.services import backup
    try:
        with zipfile.ZipFile(bundle) as zf:
            names = zf.namelist()
            if "backup.ekobak" not in names:
                raise ValueError("backup.ekobak missing from the bundle")
            bad = [n for n in names if n != "backup.ekobak" and not n.endswith("/") and not _ALLOWED_FILE.match(n)]
            if bad:
                raise ValueError(f"unexpected files in the bundle: {bad[:3]}")
            target = backup.backup_dir() / f"eko_backup_migrated_{time.strftime('%Y%m%d_%H%M%S')}.ekobak"
            with zf.open("backup.ekobak") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            _state.update(status="checking", step="verifying the database backup")
            check = backup.verify_backup(target)
            if not check.get("ok"):
                raise ValueError(f"backup check failed: {check.get('problems', [])[:3]}")
            _state.update(status="restoring", step=f"loading {check.get('rows', 0):,} rows")
            result = backup.restore_backup(target, force=True)
            written = []
            for n in names:
                if _ALLOWED_FILE.match(n):
                    dest = DATA_DIR / n[len("files/"):]
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(n) as src, open(dest, "wb") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
                    written.append(n[len("files/"):])
        _state.update(status="done", step="finished", rows=result["rows"], tables=len(result["tables"]), files=written, finished_at=int(time.time()))
        log.warning("Migration restore finished: %s rows, %s files", result["rows"], len(written))
    except Exception as exc:
        _state.update(status="failed", step="stopped", error=str(exc)[:500])
        log.exception("Migration restore failed")
    finally:
        try:
            bundle.unlink()
        except OSError:
            pass


@router.post("/restore")
async def restore(request: Request):
    _check(request)
    payload = json.loads(await request.body() or b"{}")
    parts, sha = int(payload.get("parts", 0)), str(payload.get("sha256", "")).lower()
    if not 1 <= parts <= MAX_PARTS or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise HTTPException(status_code=400, detail="send {parts, sha256}")
    with _lock:
        if _state.get("status") in {"checking", "restoring"}:
            raise HTTPException(status_code=409, detail="a restore is already running")
        work = _work_dir()
        bundle = work / "bundle.zip"
        digest = hashlib.sha256()
        with open(bundle, "wb") as out:
            for i in range(parts):
                p = work / f"part_{i:03d}"
                if not p.exists():
                    raise HTTPException(status_code=400, detail=f"chunk {i} missing")
                data = p.read_bytes(); digest.update(data); out.write(data); p.unlink()
        if digest.hexdigest() != sha:
            bundle.unlink()
            raise HTTPException(status_code=400, detail="checksum mismatch: send the chunks again")
        _state.clear(); _state.update(status="checking", step="opening the bundle", started_at=int(time.time()))
        threading.Thread(target=_run, args=(bundle,), name="eko-migration-restore", daemon=True).start()
    return {"started": True}


@router.get("/status")
def status(request: Request):
    _check(request)
    return dict(_state)
