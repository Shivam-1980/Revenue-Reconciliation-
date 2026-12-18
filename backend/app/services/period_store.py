"""Saved reconciliation months in the database (V62.6.211).

After a successful reconciliation the month's uploaded source files (transactions, BC commission and
every supplemental, with their upload metadata) are stored byte-for-byte as one compressed bundle.
Restoring a month writes exactly those files back into the workspace, so the month can be viewed or
re-run without uploading anything again. Re-saving a month replaces its bundle.

Not included (deliberately): the permanent SBI rule master (rate_master/, expected_commission_rule/) –
a restored month is recalculated with the current approved rules – and generated outputs (caches,
audit logs, history snapshots), which are rebuilt by running reconciliation.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from sqlalchemy import delete, insert, select

from app import crypto_store, database
from app.db_schema import period_workspaces

logger = logging.getLogger(__name__)
WORKSPACE_LOCK = threading.RLock()      # serialises save/restore of the source workspace
DATA = Path(__file__).resolve().parents[1] / "data"
SOURCE_DIRS = ("transactions", "commissions", "supplemental", "csp_geography", "rural_csp")
META_FILE = "upload_metadata.json"
PERMANENT_META_KEYS = ("rate_master", "expected_commission_rule")


GENERATED_FILES = {"processing_snapshot.json"}      # derived output, rebuilt after restore; never part of a month bundle


def _source_files():
    for sub in SOURCE_DIRS:
        folder = DATA / sub
        if folder.exists():
            for path in sorted(folder.iterdir()):
                if path.is_file() and path.suffix.lower() in {".csv", ".json"} and path.name not in GENERATED_FILES:
                    yield path


def workspace_has_core_sources() -> bool:
    files = list(_source_files())
    return any(p.parent.name == "transactions" for p in files) and any(p.parent.name == "commissions" for p in files)


def save_period(period_key: str, period_label: str | None = None, saved_by: str | None = None) -> dict:
    with WORKSPACE_LOCK:
        return _save_period_locked(period_key, period_label, saved_by)


def _csv_rows(data: bytes) -> int:
    import csv
    return max(0, sum(1 for _ in csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace")))) - 1)


def _check_rows_match(meta_bytes: bytes | None, tx_rows: int | None) -> None:
    """The transaction file must be the one its metadata describes (a newer file next to older metadata is refused)."""
    if not meta_bytes or tx_rows is None:
        return
    try:
        expected = (json.loads(meta_bytes).get("transactions") or {}).get("rows")
    except ValueError:
        return
    if isinstance(expected, int) and expected != tx_rows:
        raise ValueError(f"The workspace transaction file has {tx_rows:,} rows but its upload record says {expected:,} "
                         "(another upload is in progress); the month was not saved.")


def check_bundle_matches(period_key: str, meta_bytes: bytes | None) -> None:
    """Refuse to store a bundle under the wrong month or with files from two different uploads.

    Saving runs in the background after an upload; if the next upload lands meanwhile, the workspace can hold one month's
    transaction file next to another month's BC report (seen on 2026-10: September transactions stored as October)."""
    if not meta_bytes:
        return
    try:
        meta = json.loads(meta_bytes)
    except ValueError:
        return
    tx = meta.get("transactions") or {}
    cm = meta.get("commission") or {}
    start, end = str(tx.get("period_start") or "")[:7], str(tx.get("period_end") or "")[:7]
    single_month = len(period_key) == 7 and period_key[4] == "-"
    if single_month and start and end and (start != period_key or end != period_key):
        raise ValueError(f"The workspace transaction file is for {start if start == end else start + ' to ' + end}, "
                         f"not {period_key}; the month was not saved.")
    if tx.get("batch_id") and cm.get("batch_id") and tx["batch_id"] != cm["batch_id"]:
        raise ValueError("The transaction file and the BC commission file in the workspace are from different uploads; "
                         "the month was not saved.")


def _save_period_locked(period_key: str, period_label: str | None = None, saved_by: str | None = None) -> dict:
    files = list(_source_files())
    if not any(p.parent.name == "transactions" for p in files) or not any(p.parent.name == "commissions" for p in files):
        raise ValueError("The transaction and BC commission sources must be present to save a month.")
    meta_path = DATA / META_FILE
    meta_before = meta_path.read_bytes() if meta_path.exists() else None
    check_bundle_matches(period_key, meta_before)
    tx_rows = None
    buf = io.BytesIO()
    manifest = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:       # level 1: ~4x faster, size within a few percent
        for path in files:
            rel = path.relative_to(DATA).as_posix()
            data = path.read_bytes()
            if rel == "transactions/latest_transactions.csv":
                tx_rows = _csv_rows(data)
            already_compressed = rel.lower().endswith((".xlsx", ".zip"))                  # re-deflating an xlsx saves nothing and costs seconds
            zf.writestr(rel, data, compress_type=zipfile.ZIP_STORED if already_compressed else zipfile.ZIP_DEFLATED)
            manifest.append({"file": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        if meta_before is not None:
            zf.writestr(META_FILE, meta_before)
            manifest.append({"file": META_FILE, "bytes": len(meta_before)})
    meta_after = meta_path.read_bytes() if meta_path.exists() else None
    if meta_after != meta_before:
        # An upload changed the workspace while it was being read: the bundle could mix two uploads. Not saved;
        # the sync that follows that upload saves the month again from a consistent workspace.
        raise ValueError("The workspace changed while the month was being saved (another upload); the month was not saved.")
    _check_rows_match(meta_before, tx_rows)
    plain = buf.getvalue()
    blob = crypto_store.encrypt_bytes(plain)           # uploaded files contain customer data: stored encrypted (AES-256-GCM)
    row = {"period_key": period_key, "period_label": period_label or period_key, "saved_at": int(time.time()), "saved_by": saved_by,
           "archive": blob, "archive_sha256": hashlib.sha256(plain).hexdigest(), "size_bytes": len(blob),
           "manifest": {"files": manifest}}
    with database.get_engine().begin() as conn:
        conn.execute(delete(period_workspaces).where(period_workspaces.c.period_key == period_key))
        conn.execute(insert(period_workspaces).values(**row))
    try:                                                 # a freshly reconciled month is worth a backup too
        from app.services import backup
        backup.schedule_backup(f"month-saved:{period_key}")
    except Exception:
        pass
    return {"period_key": period_key, "files": len(manifest), "size_bytes": len(blob)}


def encrypt_legacy_archives() -> int:
    """Encrypt saved months that were stored before encryption existed. Returns how many were converted."""
    converted = 0
    with database.get_engine().connect() as conn:
        keys = conn.execute(select(period_workspaces.c.period_key)).scalars().all()
    for key in keys:
        with database.get_engine().connect() as conn:
            blob = bytes(conn.execute(select(period_workspaces.c.archive).where(period_workspaces.c.period_key == key)).scalar())
            if crypto_store.is_encrypted(blob[:7]):
                continue
            encrypted = crypto_store.encrypt_bytes(blob)
            conn.execute(period_workspaces.update().where(period_workspaces.c.period_key == key).values(archive=encrypted, size_bytes=len(encrypted)))
            conn.commit()
            converted += 1
    return converted


def saved_periods() -> dict:
    with database.get_engine().connect() as conn:
        rows = conn.execute(select(period_workspaces.c.period_key, period_workspaces.c.period_label, period_workspaces.c.saved_at,
                                   period_workspaces.c.saved_by, period_workspaces.c.size_bytes, period_workspaces.c.manifest)).mappings().all()
    out = {}
    for r in rows:
        manifest = r["manifest"] if isinstance(r["manifest"], dict) else json.loads(r["manifest"] or "{}")
        out[r["period_key"]] = {"saved_at": r["saved_at"], "saved_by": r["saved_by"], "size_bytes": r["size_bytes"],
                                "files": [f["file"] for f in manifest.get("files", [])]}
    return out


def save_period_if_changed(period_key: str, period_label: str | None = None, saved_by: str | None = None) -> dict:
    """Store the workspace's source files for this month unless the saved bundle already holds exactly these files.

    Called after uploads, so a month whose files are uploaded but not yet reconciled still survives a restart.
    """
    with WORKSPACE_LOCK:
        return _save_if_changed_locked(period_key, period_label, saved_by)


def _save_if_changed_locked(period_key, period_label, saved_by):
    files = list(_source_files())
    if not any(p.parent.name == "transactions" for p in files) or not any(p.parent.name == "commissions" for p in files):
        return {"saved": False, "reason": "transaction and BC commission sources are not both present"}
    current = {p.relative_to(DATA).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    with database.get_engine().connect() as conn:
        row = conn.execute(select(period_workspaces.c.manifest).where(period_workspaces.c.period_key == period_key)).mappings().first()
    if row:
        manifest = row["manifest"] if isinstance(row["manifest"], dict) else json.loads(row["manifest"] or "{}")
        stored = {f["file"]: f.get("sha256") for f in manifest.get("files", []) if f.get("sha256")}
        if stored == current:
            return {"saved": False, "reason": "unchanged"}
    _save_period_locked(period_key, period_label, saved_by)
    return {"saved": True, "period_key": period_key, "files": len(current)}


def _safe_member(name: str) -> bool:
    """Accept only `<source dir>/<file>.csv|json` (or the metadata file); no traversal, drive letters or backslashes."""
    if name == META_FILE:
        return True
    if not name or "\\" in name or ":" in name or name.startswith("/") or "\x00" in name:
        return False
    parts = name.split("/")
    if len(parts) != 2 or parts[0] not in SOURCE_DIRS or parts[1] in ("", ".", ".."):
        return False
    return parts[1].lower().endswith((".csv", ".json"))


def read_period_files(period_key: str, members: tuple) -> dict:
    """Read a few files of a saved month straight from its stored bundle, without touching the workspace.

    Returns {member: bytes} for the members that exist in the bundle. KeyError when the month has no stored bundle;
    ValueError when the bundle cannot be decrypted or fails its checksum.
    """
    with database.get_engine().connect() as conn:
        row = conn.execute(select(period_workspaces).where(period_workspaces.c.period_key == period_key)).mappings().first()
    if not row:
        raise KeyError(period_key)
    try:
        blob = crypto_store.decrypt_bytes(bytes(row["archive"]))
    except crypto_store.DecryptionError as exc:
        raise ValueError(f"The saved month could not be decrypted ({exc}).")
    if hashlib.sha256(blob).hexdigest() != row["archive_sha256"]:
        raise ValueError("The saved month in the database is damaged (checksum mismatch).")
    out = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = set(zf.namelist())
        for m in members:
            if m in names and _safe_member(m):
                out[m] = zf.read(m)
    return out



def restore_period(period_key: str) -> dict:
    with WORKSPACE_LOCK:
        return _restore_period_locked(period_key)


def _restore_period_locked(period_key: str) -> dict:
    with database.get_engine().connect() as conn:
        row = conn.execute(select(period_workspaces).where(period_workspaces.c.period_key == period_key)).mappings().first()
    if not row:
        raise KeyError(period_key)
    try:
        blob = crypto_store.decrypt_bytes(bytes(row["archive"]))      # months saved before encryption was added are read as they are
    except crypto_store.DecryptionError as exc:
        raise ValueError(f"The saved month could not be decrypted ({exc}). Check that EKO_ENCRYPTION_KEY / local_secrets.json is the one used when it was saved.")
    if hashlib.sha256(blob).hexdigest() != row["archive_sha256"]:
        raise ValueError("The saved month in the database is damaged (checksum mismatch); it was not restored.")
    DATA.mkdir(parents=True, exist_ok=True)
    staging = DATA / f".restore_{uuid.uuid4().hex}"
    try:
        staging.mkdir()
        staging_root = staging.resolve()
        restored_meta = None
        names = []
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            members = zf.namelist()
            bad = [n for n in members if not n.endswith("/") and not _safe_member(n)]
            if bad:
                raise ValueError(f"Unexpected paths in saved month: {bad[:3]}")
            for name in members:
                if name.endswith("/"):
                    continue
                if name == META_FILE:
                    restored_meta = json.loads(zf.read(name))
                    continue
                target = (staging / name).resolve()
                if not target.is_relative_to(staging_root):
                    raise ValueError(f"Unexpected paths in saved month: {[name]}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(name))
                names.append(name)
        # Everything validated and extracted: now swap the live workspace.
        for sub in SOURCE_DIRS:
            folder = DATA / sub
            if folder.exists():
                for path in folder.iterdir():
                    if path.is_file() and path.suffix.lower() in {".csv", ".json"}:
                        path.unlink()
            folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            target = DATA / name
            target.parent.mkdir(parents=True, exist_ok=True)
            (staging / name).replace(target)
        if restored_meta is not None:
            current_path = DATA / META_FILE
            current = json.loads(current_path.read_text(encoding="utf-8")) if current_path.exists() else {}
            for key in PERMANENT_META_KEYS:  # keep today's approved SBI rules
                restored_meta[key] = current.get(key, restored_meta.get(key))
            tmp_meta = current_path.with_name(f"{current_path.name}.{uuid.uuid4().hex}.tmp")
            tmp_meta.write_text(json.dumps(restored_meta, indent=2), encoding="utf-8")
            tmp_meta.replace(current_path)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    try:
        from app.services.reconciliation_cache import clear_audit_artifacts
    except Exception:
        clear_audit_artifacts = None
    for name in ("reconciliation_cache.csv", "reconciliation_cache_meta.json"):
        (DATA / name).unlink(missing_ok=True)
    for name in ("latest_condition_audit.csv", "latest_condition_summary.json"):
        (DATA / "audit" / name).unlink(missing_ok=True)
    # The processing snapshot lives under transactions/ (the old path here never matched).
    (DATA / "transactions" / "processing_snapshot.json").unlink(missing_ok=True)
    _rebuild_processing_snapshot()
    return {"period_key": period_key, "period_label": row["period_label"], "files_restored": len(names)}


def _rebuild_processing_snapshot() -> None:
    """Rebuild the UI processing snapshot from the restored transactions (only for the live workspace)."""
    try:
        from app.services import processing_snapshot as ps
        if DATA.resolve() != (ps.BASE_DIR / "data").resolve():
            return
        ps.rebuild_snapshot()
    except Exception:
        logger.exception("Could not rebuild processing snapshot after restore")


__all__ = ["save_period", "save_period_if_changed", "saved_periods", "restore_period", "workspace_has_core_sources", "WORKSPACE_LOCK", "shutil"]
