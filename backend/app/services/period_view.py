"""Read a saved month's uploaded files straight from its database archive, without touching the workspace.

Used by the Successful Transactions, BC Commission Data and Data Processing pages so a reconciled month can be
browsed like a fresh upload, with no re-upload and no restore.
"""
from __future__ import annotations

import hashlib
import io
import json
import threading
import zipfile

import pandas as pd
from sqlalchemy import select

from app import crypto_store, database
from app.db_schema import period_workspaces

_LOCK = threading.Lock()
_CACHE: dict = {}            # one month at a time: (period_key, archive_sha256) -> {"files": {...}, "frames": {...}, "snapshot": ...}


class PeriodNotFound(KeyError):
    pass


def _entry(period_key: str) -> dict:
    with database.get_engine().connect() as conn:
        row = conn.execute(select(period_workspaces.c.archive, period_workspaces.c.archive_sha256, period_workspaces.c.period_label)
                           .where(period_workspaces.c.period_key == period_key)).mappings().first()
    if not row:
        raise PeriodNotFound(period_key)
    key = (period_key, row["archive_sha256"])
    with _LOCK:
        hit = _CACHE.get("entry")
        if hit and hit["key"] == key:
            return hit
        try:
            blob = crypto_store.decrypt_bytes(bytes(row["archive"]))
        except crypto_store.DecryptionError as exc:
            raise ValueError(f"The saved month could not be decrypted ({exc}).")
        if hashlib.sha256(blob).hexdigest() != row["archive_sha256"]:
            raise ValueError("The saved month in the database is damaged (checksum mismatch).")
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            files = {n: zf.read(n) for n in zf.namelist() if not n.endswith("/") and n.lower().endswith((".csv", ".json"))}
        meta = json.loads(files["upload_metadata.json"]) if "upload_metadata.json" in files else {}
        _CACHE.clear()
        _CACHE["entry"] = {"key": key, "files": files, "meta": meta, "label": row["period_label"], "frames": {}}
        return _CACHE["entry"]


_PATHS = {
    "transactions": ("transactions/latest_transactions_raw.csv", "transactions/latest_transactions.csv"),
    "commission": ("commissions/latest_commission_raw.csv", "commissions/latest_commission.csv"),
}


def period_meta(period_key: str, kind: str) -> dict:
    return (_entry(period_key)["meta"].get(kind) or {})


def period_label(period_key: str) -> str:
    return _entry(period_key)["label"]


def source_frame(period_key: str, kind: str, clean=None, *, as_text=True, cleaned=False) -> pd.DataFrame:
    """The month's uploaded transaction / commission rows. By default the rows as uploaded (raw); `cleaned=True` gives
    the standardised file the reconciliation reads (csp_id, transaction_type, ...). `clean` post-processes the text frame."""
    e = _entry(period_key)
    fk = (kind, as_text, cleaned)
    if fk in e["frames"]:
        return e["frames"][fk]
    order = _PATHS[kind][::-1] if cleaned else _PATHS[kind]
    name = next((p for p in order if p in e["files"]), None)
    if name is None:
        raise PeriodNotFound(f"{period_key}/{kind}")
    raw = io.BytesIO(e["files"][name])
    df = pd.read_csv(raw, dtype=str, keep_default_na=False, low_memory=False) if as_text else pd.read_csv(raw, low_memory=False)
    if clean is not None:
        df = clean(df)
    e["frames"][fk] = df
    return df


def geography_frame(period_key: str):
    """The month's uploaded CSP geography master (csp_id, channel), or None when the month had none."""
    e = _entry(period_key)
    data = e["files"].get("csp_geography/latest_csp_geography.csv")
    return pd.read_csv(io.BytesIO(data)) if data else None


def processing_snapshot(period_key: str) -> dict:
    e = _entry(period_key)
    if "snapshot" not in e:
        from app.services.processing_snapshot import build_snapshot
        tx = source_frame(period_key, "transactions", as_text=False, cleaned=True)
        cm = source_frame(period_key, "commission", as_text=False, cleaned=True)
        e["snapshot"] = build_snapshot(tx, e["meta"].get("transactions"), commission_df=cm)
    return e["snapshot"]


def version(period_key: str) -> str:
    """Fingerprint of the saved month's archive (changes when the month is re-saved)."""
    return _entry(period_key)["key"][1]


def result_frame(period_key: str):
    """The month's saved reconciliation result rows (CSP x type) as a DataFrame, or None when the snapshot has none."""
    from app.api.reconciliation_history import _load_snapshot
    try:
        rows = _load_snapshot(period_key).get("reconciliation_rows")
    except Exception:
        return None
    return pd.DataFrame(rows) if rows else None
