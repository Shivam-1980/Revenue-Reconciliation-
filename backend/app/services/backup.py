"""Encrypted database backups (V62.6.214), identical for SQLite and PostgreSQL.

A backup is one file ``eko_backup_YYYYmmdd_HHMMSS.ekobak`` = a zip (manifest + one JSON-lines file per table)
encrypted with AES-256-GCM (see crypto_store). It contains everything in the database: users, uploaded rows,
reconciliation runs and results, saved months (their uploaded source files), history and the audit log.

* create      -> written next to the data (or EKO_BACKUP_DIR, e.g. a OneDrive/external-drive folder); newest EKO_BACKUP_KEEP kept
* verify      -> decrypts and checks every table's row count against the manifest, without touching the database
* restore     -> loads a backup into an EMPTY database (refuses otherwise unless force=True)
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, insert, select, text

from app import crypto_store, database
from app.db_schema import metadata

log = logging.getLogger("eko.backup")
BACKEND = Path(__file__).resolve().parents[2]
FORMAT = 1
CHUNK = 5000
_lock = threading.Lock()
_last = {"status": "never", "file": None, "at": None, "error": None}


def backup_dir() -> Path:
    # an empty EKO_BACKUP_DIR= line (as in .env.example) must mean "use the default", not the current folder
    path = Path(os.getenv("EKO_BACKUP_DIR", "").strip() or str(BACKEND / "data" / "backups"))
    path.mkdir(parents=True, exist_ok=True)
    return path


_tmp_ready: set = set()


def _tmp_dir() -> Path:
    """Folder for the short-lived plaintext zip. It is inside the (access-restricted) data folder, never the shared system temp
    folder and never the backup folder (which may be a synced OneDrive folder)."""
    base = Path(os.getenv("EKO_BACKUP_TMP", "").strip() or str(BACKEND / "data" / ".backup_tmp"))
    base.mkdir(parents=True, exist_ok=True)
    key = str(base)
    if key not in _tmp_ready:
        _tmp_ready.add(key)
        try:
            from app.secret_store import restrict_to_current_user
            restrict_to_current_user(base)
        except Exception:
            pass
        cutoff = time.time() - 3600       # plaintext leftovers of a crashed run
        for old in base.glob("eko_plain_*"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
    return base


def _new_plain_file() -> str:
    fd, name = tempfile.mkstemp(prefix="eko_plain_", suffix=".zip", dir=str(_tmp_dir()))
    os.close(fd)
    return name


def _resolve_backup_path(path) -> Path:
    """An absolute path is used as given (operator/CLI). A relative one must be a plain file name inside the backup folder."""
    p = Path(path)
    if p.is_absolute():
        return p
    # A backslash is a folder separator on Windows but an ordinary character on Linux: refuse it everywhere so one rule holds on both.
    if ".." in p.parts or len(p.parts) != 1 or p.name in ("", ".") or "\\" in str(path) or "/" in str(path):
        raise ValueError("Backup name must be a plain file name inside the backup folder (no folders or '..').")
    folder = backup_dir().resolve()
    resolved = (folder / p.name).resolve()
    if resolved.parent != folder:
        raise ValueError("Backup name must be inside the backup folder.")
    return resolved


def keep_count() -> int:
    return max(1, int(os.getenv("EKO_BACKUP_KEEP", "14")))


def _enc(value):
    if isinstance(value, Decimal):
        return {"__eko_type": "dec", "v": str(value)}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"__eko_type": "b64", "v": base64.b64encode(bytes(value)).decode("ascii")}
    return value


def _dec(value):
    if isinstance(value, dict) and value.get("__eko_type") == "dec":
        return Decimal(value["v"])
    if isinstance(value, dict) and value.get("__eko_type") == "b64":
        return base64.b64decode(value["v"])
    return value


def create_backup(label: str = "manual") -> dict:
    """Write one encrypted backup; returns its description. Never leaves a half-written file behind."""
    with _lock:
        engine = database.get_engine()
        started = time.time()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        final = backup_dir() / f"eko_backup_{stamp}.ekobak"
        n_try = 1
        while final.exists():                 # never overwrite a backup made in the same second (e.g. the one being restored)
            n_try += 1
            final = backup_dir() / f"eko_backup_{stamp}_{n_try:02d}.ekobak"
        counts = {}
        tmp_zip = _new_plain_file()
        try:
            with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as zf:
                for table in metadata.sorted_tables:
                    n = 0
                    with zf.open(f"tables/{table.name}.jsonl", "w", force_zip64=True) as out, engine.connect() as conn:
                        result = conn.execution_options(stream_results=True).execute(select(table))
                        while True:
                            rows = result.mappings().fetchmany(CHUNK)
                            if not rows:
                                break
                            out.write(("\n".join(json.dumps({k: _enc(v) for k, v in r.items()}, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n").encode("utf-8"))
                            n += len(rows)
                    counts[table.name] = n
                manifest = {"format": FORMAT, "created_utc": datetime.now(timezone.utc).isoformat(), "engine": engine.dialect.name,
                            "label": label, "tables": counts, "columns": {t.name: [c.name for c in t.columns] for t in metadata.sorted_tables}}
                zf.writestr("manifest.json", json.dumps(manifest, indent=1))
            tmp_final = final.with_suffix(".part")
            with open(tmp_zip, "rb") as src, open(tmp_final, "wb") as dst:
                crypto_store.encrypt_stream(src, dst)
            os.replace(tmp_final, final)
        finally:
            for leftover in (tmp_zip, str(final.with_suffix(".part"))):
                try: os.unlink(leftover)
                except OSError: pass
        _prune()
        info = {"file": final.name, "path": str(final), "size_bytes": final.stat().st_size, "rows": sum(counts.values()),
                "tables": counts, "seconds": round(time.time() - started, 1), "label": label}
        _last.update(status="ok", file=final.name, at=int(time.time()), error=None)
        log.warning("Backup created: %s (%d rows, %.1f MB, %.0fs)", final.name, info["rows"], info["size_bytes"] / 1e6, info["seconds"])
        return info


def _prune():
    files = sorted(backup_dir().glob("eko_backup_*.ekobak"), key=lambda p: p.name, reverse=True)
    for old in files[keep_count():]:
        old.unlink(missing_ok=True)


def list_backups() -> list[dict]:
    out = []
    for p in sorted(backup_dir().glob("eko_backup_*.ekobak"), key=lambda p: p.name, reverse=True):
        st = p.stat()
        out.append({"file": p.name, "size_bytes": st.st_size, "modified": int(st.st_mtime)})
    return out


def _open_plain(path: Path) -> zipfile.ZipFile:
    tmp = _new_plain_file()
    try:
        with open(path, "rb") as src, open(tmp, "wb") as dst:
            crypto_store.decrypt_stream(src, dst)
        zf = zipfile.ZipFile(tmp)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise
    zf._eko_tmp = tmp  # type: ignore[attr-defined]
    return zf


def _close_plain(zf: zipfile.ZipFile):
    tmp = getattr(zf, "_eko_tmp", None)
    zf.close()
    if tmp:
        try: os.unlink(tmp)
        except OSError: pass


def _verify_zip(zf: zipfile.ZipFile) -> dict:
    manifest = json.loads(zf.read("manifest.json"))
    problems = []
    members = set(zf.namelist())
    for table in metadata.sorted_tables:       # every table the program knows must be present BEFORE anything is wiped
        if table.name not in manifest["tables"] or f"tables/{table.name}.jsonl" not in members:
            problems.append(f"{table.name}: missing from the backup")
    for name, expected in manifest["tables"].items():
        if f"tables/{name}.jsonl" not in members:
            problems.append(f"{name}: data file missing")
            continue
        with zf.open(f"tables/{name}.jsonl") as f:
            actual = sum(1 for line in f if line.strip())
        if actual != expected:
            problems.append(f"{name}: manifest {expected}, file {actual}")
    return {"ok": not problems, "problems": problems, "created_utc": manifest["created_utc"], "engine": manifest["engine"],
            "rows": sum(manifest["tables"].values()), "tables": manifest["tables"]}


def verify_backup(path: str | Path) -> dict:
    path = _resolve_backup_path(path)
    zf = _open_plain(path)
    try:
        return _verify_zip(zf)
    finally:
        _close_plain(zf)


def restore_backup(path: str | Path, force: bool = False) -> dict:
    """Load a backup into the current database. Refuses a database that already has accounts unless ``force``.

    Safety: the backup is fully checked (every table present, row counts match) before anything is deleted; an automatic
    "pre-restore" backup of the current database is taken first; the delete + load runs in ONE transaction (all or nothing);
    afterwards every session is revoked and the current deactivations (users, API keys) are re-applied so a restore can
    never bring back an account or key that had been switched off.
    """
    path = _resolve_backup_path(path)
    database.init_schema()
    engine = database.get_engine()
    users = metadata.tables["users"]
    with engine.connect() as conn:
        existing = conn.execute(select(func.count()).select_from(users)).scalar()
    if existing and not force:
        raise ValueError("The database already contains accounts. Restoring would overwrite it; run again with force=True (--force) if that is intended.")
    zf = _open_plain(path)
    loaded = {}
    try:
        check = _verify_zip(zf)
        if not check["ok"]:
            raise ValueError(f"The backup is damaged and was not restored: {check['problems'][:3]}")
        manifest = json.loads(zf.read("manifest.json"))
        revoked_keys, inactive_users = [], []
        if existing:
            create_backup("pre-restore")      # failure here aborts the restore: the current data must stay recoverable
            with engine.connect() as conn:
                revoked_keys = [r[0] for r in conn.execute(select(metadata.tables["api_keys"].c.id).where(metadata.tables["api_keys"].c.revoked == 1))] \
                    if "revoked" in metadata.tables["api_keys"].c else []
                inactive_users = [r[0] for r in conn.execute(select(users.c.id).where(users.c.active == 0))] if "active" in users.c else []
        with engine.begin() as conn:                                   # one transaction, one commit
            for table in reversed(metadata.sorted_tables):           # children first
                conn.execute(table.delete())
            for table in metadata.sorted_tables:                      # parents first
                wanted = {c.name for c in table.columns}
                total = 0
                with zf.open(f"tables/{table.name}.jsonl") as f:
                    batch = []
                    for line in f:
                        if not line.strip():
                            continue
                        record = json.loads(line)
                        batch.append({k: _dec(v) for k, v in record.items() if k in wanted})
                        if len(batch) >= CHUNK:
                            conn.execute(insert(table), batch); total += len(batch); batch = []
                    if batch:
                        conn.execute(insert(table), batch); total += len(batch)
                loaded[table.name] = total
            bad = {t: (loaded[t], manifest["tables"].get(t)) for t in loaded if loaded[t] != manifest["tables"].get(t)}
            if bad:
                raise ValueError(f"Restore check failed (loaded, expected): {bad}")      # rolls everything back
            if engine.dialect.name == "postgresql":
                for table in metadata.sorted_tables:
                    pk = list(table.primary_key.columns)
                    if len(pk) == 1 and pk[0].type.python_type is int:
                        conn.execute(text(f"select setval(pg_get_serial_sequence('{table.name}', '{pk[0].name}'), greatest((select coalesce(max({pk[0].name}), 0) from {table.name}), 1))"))
            sessions = metadata.tables["auth_sessions"]
            conn.execute(sessions.update().values(revoked=1))
            for ids, tbl, col in ((revoked_keys, metadata.tables["api_keys"], "revoked"), (inactive_users, users, "active")):
                for i in range(0, len(ids), 500):
                    chunk = ids[i:i + 500]
                    conn.execute(tbl.update().where(tbl.c.id.in_(chunk)).values({col: 1 if col == "revoked" else 0}))
    finally:
        _close_plain(zf)
    return {"restored_from": path.name, "rows": sum(loaded.values()), "tables": loaded, "sessions_revoked": True}


def auto_backup_if_due(max_age_hours: float = 24.0, label: str = "automatic") -> dict | None:
    """Create a backup unless a recent one exists. Safe to call often; failures are logged, never raised."""
    try:
        newest = max((p.stat().st_mtime for p in backup_dir().glob("eko_backup_*.ekobak")), default=0)
        if time.time() - newest < max_age_hours * 3600:
            return None
        return create_backup(label)
    except Exception as exc:
        _last.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:300], at=int(time.time()))
        log.exception("Automatic backup failed")
        return None


def schedule_backup(label: str, max_age_hours: float = 0.5):
    threading.Thread(target=auto_backup_if_due, args=(max_age_hours, label), name="eko-backup", daemon=True).start()


def status() -> dict:
    files = list_backups()
    return {"directory": str(backup_dir()), "count": len(files), "newest": files[0] if files else None, "keep": keep_count(), "last_run": dict(_last)}
