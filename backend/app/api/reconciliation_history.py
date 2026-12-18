"""Persistent month/period history for completed reconciliations.

History is an immutable-by-period snapshot of calculated outputs, not a source
for current-period calculations. A successful rerun of the same period replaces
that period's snapshot; clearing current uploads never deletes history.
"""
from __future__ import annotations
import json, logging, re, uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from fastapi import APIRouter, HTTPException, Request
from app.services.upload_metadata import load_metadata

router = APIRouter()
logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parents[1]
HISTORY_DIR = BASE_DIR / "data" / "reconciliation_history"
_MM = r"(?:0[1-9]|1[0-2])"
PERIOD_RE = re.compile(rf"^\d{{4}}-{_MM}(?:_to_\d{{4}}-{_MM})?$")
_YM_RE = re.compile(rf"^\d{{4}}-{_MM}$")
_ISO_DATE_RE = re.compile(rf"^\d{{4}}-{_MM}-(?:0[1-9]|[12]\d|3[01])$")
INDEX_DIR = HISTORY_DIR / "_index"


def _index_dir() -> Path:
    """Always next to the CURRENT HISTORY_DIR (tests point HISTORY_DIR at a temp folder; the index must follow it)."""
    return HISTORY_DIR / "_index"


def _period_key(meta: dict, transaction_csv: Path | None = None) -> tuple[str, str]:
    tx = meta.get("transactions") or {}
    raw_start = str(tx.get("period_start") or "")[:10]
    raw_end = str(tx.get("period_end") or "")[:10]
    # Some source layouts do not expose dates to the upload metadata parser. In
    # that case, derive the period from the normalized current transaction CSV.
    if not (_ISO_DATE_RE.fullmatch(raw_start) and _ISO_DATE_RE.fullmatch(raw_end)) and transaction_csv and transaction_csv.is_file():
        try:
            import pandas as pd
            frame = pd.read_csv(transaction_csv, low_memory=False)
            date_col = next((c for c in frame.columns if str(c).strip().lower() in {"transaction_date", "transaction date", "txn_date", "date"}), None)
            if date_col:
                # ISO first (unambiguous); otherwise the project's own date parser, which
                # applies the same day/month convention as the reconciliation itself.
                dates = pd.to_datetime(frame[date_col], errors="coerce", format="ISO8601").dropna()
                if dates.empty:
                    from app.services.number_parser import parse_date_series
                    dates = parse_date_series(frame[date_col]).dropna()
                if not dates.empty:
                    raw_start, raw_end = dates.min().date().isoformat(), dates.max().date().isoformat()
        except Exception:
            logger.exception("Could not derive history period from transaction CSV")
    start, end = raw_start[:7], raw_end[:7]
    if not _YM_RE.fullmatch(start) or not _YM_RE.fullmatch(end):
        # Infer only when the uploaded filename explicitly contains a month/year.
        filename = str(tx.get("filename") or "")
        match = re.search(r"(?i)(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[ _-]*(\d{2}|20\d{2})", filename)
        if match:
            months = {"JAN":"01","FEB":"02","MAR":"03","APR":"04","MAY":"05","JUN":"06","JUL":"07","AUG":"08","SEP":"09","SEPT":"09","OCT":"10","NOV":"11","DEC":"12"}
            year = int(match.group(2)); year = year if year >= 100 else 2000 + year
            start = end = f"{year:04d}-{months[match.group(1).upper()]}"
        else:
            raise HTTPException(status_code=400, detail="Cannot determine transaction month from uploaded transaction dates or filename; history was not saved to avoid mislabeling the period.")
    key = start if start == end else f"{start}_to_{end}"
    return key, start if start == end else f"{start} to {end}"


_PLAIN_TYPES = (str, int, bool, type(None))
_PLAIN = frozenset(_PLAIN_TYPES)


def _safe(value: Any):
    # Most snapshot values are plain str/int/bool/None, which are returned unchanged below;
    # short-circuit them before the type checks (snapshot archiving visits ~0.5M values).
    if type(value) in _PLAIN_TYPES: return value
    if type(value) is float: return value if value - value == 0 else None      # finite -> itself; nan/inf -> None
    # Containers of plain values dominate a snapshot: test the leaves inline instead of calling back for each one.
    if type(value) is dict: return {(k if type(k) is str else str(k)): (v if type(v) in _PLAIN else _safe(v)) for k, v in value.items()}
    if type(value) is list: return [(v if type(v) in _PLAIN else _safe(v)) for v in value]
    import math
    try:
        import pandas as pd
        import numpy as np
        if value is pd.NA or value is pd.NaT: return None
        if isinstance(value, (np.bool_,)): return bool(value)
        if isinstance(value, np.integer): return int(value)
        if isinstance(value, (np.floating, float)):
            x = float(value); return x if math.isfinite(x) else None
        if isinstance(value, (pd.Timestamp, datetime)): return value.isoformat()
    except ImportError: pass
    if isinstance(value, dict): return {str(k): _safe(v) for k,v in value.items()}
    if isinstance(value, (list, tuple)): return [_safe(v) for v in value]
    if isinstance(value, float): return value if math.isfinite(value) else None
    if hasattr(value, "item"):
        try: return _safe(value.item())
        except Exception: pass
    return value


def _snapshot_detail_level(snapshot: dict) -> str:
    """Describe what was actually persisted; never infer missing detail."""
    if snapshot.get("legacy_audit_summary_only") or (snapshot.get("summary") or {}).get("historical_detail_level") == "summary_only":
        return "summary_only"
    required = ("csp", "transaction_types", "exceptions", "reconciliation_rows", "csp_type", "successful_transaction_types", "supplemental")
    return "full" if all(k in snapshot for k in required) else "partial"


def _load_snapshot(key: str):
    if not PERIOD_RE.fullmatch(key):
        raise HTTPException(status_code=400, detail="Invalid period key.")
    path = HISTORY_DIR / f"{key}.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No saved reconciliation exists for this period.")
    try: return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc: raise HTTPException(status_code=500, detail=f"Saved reconciliation history is unreadable: {type(exc).__name__}")


def _legacy_audit_rows() -> list[dict]:
    """Period-keyed aggregate history from audit runs created before snapshots existed."""
    try:
        from app.services.audit_service import list_runs
        runs = list_runs(200)
    except Exception:
        return []
    by_period: dict[str, dict] = {}
    month_codes = {"JAN":"01","FEB":"02","MAR":"03","APR":"04","MAY":"05","JUN":"06","JUL":"07","AUG":"08","SEP":"09","SEPT":"09","OCT":"10","NOV":"11","DEC":"12"}
    for run in runs:  # list_runs returns newest first
        start = str(run.get("transaction_period_start") or "")[:10]
        end = str(run.get("transaction_period_end") or start)[:10]
        if _ISO_DATE_RE.fullmatch(start) and _ISO_DATE_RE.fullmatch(end):
            sm, em = start[:7], end[:7]
            key = sm if sm == em else f"{sm}_to_{em}"
            label = sm if sm == em else f"{sm} to {em}"
        else:
            # Only infer a month from a clearly encoded source filename (e.g. SEP-26).
            filename = str(run.get("transaction_file") or "")
            match = re.search(r"(?i)(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[ _-]*(\d{2}|20\d{2})", filename)
            if not match:
                continue
            year = int(match.group(2)); year = year if year >= 100 else 2000 + year
            key = label = f"{year:04d}-{month_codes[match.group(1).upper()]}"
        if not PERIOD_RE.fullmatch(key) or key in by_period:
            continue
        by_period[key] = {
            "period_key": key, "period_label": label, "saved_at": run.get("run_at_utc"),
            "source_filenames": {"transactions": run.get("transaction_file"), "commission": run.get("commission_file"), "rate_master": run.get("rate_master_file")},
            "successful_transactions": run.get("successful_transactions"),
            "expected_commission": run.get("comparable_expected_commission", run.get("expected_commission_calculated", run.get("expected_commission"))),
            "actual_commission": run.get("actual_comparable_commission", run.get("actual_commission")),
            "variance": run.get("comparable_variance", run.get("variance")),
            "legacy_audit_summary_only": True, "_run": run,
        }
    return list(by_period.values())


def _legacy_snapshot(period_key: str):
    for item in _legacy_audit_rows():
        if item["period_key"] != period_key:
            continue
        run = item["_run"]
        summary = {
            "historical_detail_level": "summary_only",
            "historical_note": "This reconciliation predates monthly snapshots. The audit log stores aggregate totals only; CSP-wise, transaction-type and exception details were not saved for this run.",
            "successful_transactions": _safe(run.get("successful_transactions")),
            "count_control_groups": _safe(run.get("reconciliation_groups")),
            "count_matched_groups": _safe(run.get("matched_groups")),
            "expected_commission_comparable": _safe(run.get("comparable_expected_commission")),
            "verified_expected_commission": _safe(run.get("comparable_expected_commission")),
            "calculated_expected_commission": _safe(run.get("expected_commission_calculated", run.get("expected_commission"))),
            "actual_comparable_commission": _safe(run.get("actual_comparable_commission", run.get("actual_commission"))),
            "comparable_variance": _safe(run.get("comparable_variance", run.get("variance"))),
            "exception_groups": _safe(run.get("exception_groups")),
            "historical_run_id": run.get("run_id"), "historical_run_status": run.get("status"),
            "historical_period_start": run.get("transaction_period_start"), "historical_period_end": run.get("transaction_period_end"),
        }
        return {"period_key": period_key, "period_label": item["period_label"], "saved_at": item["saved_at"],
                "source_filenames": item["source_filenames"], "summary": summary, "csp": [], "transaction_types": [], "csp_type": [],
                "exceptions": [], "reconciliation_rows": [], "detail_counts": {},
                "successful_transaction_types": {}, "supplemental": {}, "legacy_audit_summary_only": True}
    return None

@router.post("/archive-current")
def archive_current_reconciliation(request: Request = None):
    """Snapshot the current completed calculation into its transaction period."""
    meta = load_metadata()
    tx = meta.get("transactions") or {}
    try:
        from app.api import dashboard, reconciliation
        # This also enforces source validation and completed reconciliation availability.
        summary = dashboard.summary()
        csp = reconciliation.csp()
        transaction_types = reconciliation.txn_type()
        csp_type = reconciliation.csp_type()
        exceptions = reconciliation.exceptions()
        successful_types = dashboard.successful_transaction_types()
        # Persist the complete normalized reconciliation result as well as UI aggregates.
        # This preserves row-level controls for historical review without ever feeding
        # historical rows back into the active-period calculation pipeline.
        from app.api.reconciliation import load_result, TX, CM, RM
        result_frame = load_result()
        reconciliation_rows = result_frame.to_dict(orient="records") if result_frame is not None else []
        supplemental = {}
        for name, fn in [
            ("social_security", reconciliation.social_security),
            ("passbook_printing", reconciliation.passbook_printing),
            ("rural_commission", reconciliation.rural_commission),
        ]:
            try: supplemental[name] = fn()
            except Exception as exc: supplemental[name] = {"available": False, "status": "NOT_AVAILABLE", "message": type(exc).__name__}
        from app.api import upload
        for name, fn in [("dfs_commission", upload.dfs_incentive_reconciliation),
                         ("women_csp_incentive", upload.women_csp_incentive_reconciliation),
                         ("tab_commission", upload.tab_incentive_reconciliation),
                         ("matm_commission", upload.matm_incentive_reconciliation),
                         ("loan_lead_commission", upload.loan_lead_generation_reconciliation),
                         ("apy_commission", upload.apy_quarterly_reconciliation)]:
            try: supplemental[name] = fn()
            except Exception as exc: supplemental[name] = {"available": False, "status": "NOT_AVAILABLE", "message": type(exc).__name__}
        from app.api.reconciliation import TX
        key, label = _period_key(meta, TX)
        snapshot = _safe({
            "period_key": key, "period_label": label,
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "source_filenames": {k: (meta.get(k) or {}).get("filename") for k in ("transactions", "commission", "rate_master")},
            "source_metadata": {k: _safe(meta.get(k)) for k in ("transactions", "commission", "rate_master", "csp_geography", "rural_csp", "social_security_counts", "passbook_printing_counts", "dfs_incentive", "women_csp_roster", "tab_incentive", "matm_incentive", "loan_lead_generation", "apy_quarterly")},
            "summary": {**summary, "historical_detail_level": "full"},
            "csp": csp, "transaction_types": transaction_types, "csp_type": csp_type,
            "exceptions": exceptions, "successful_transaction_types": successful_types,
            "reconciliation_rows": reconciliation_rows,
            "detail_counts": {"csp": len(csp), "transaction_types": len(transaction_types), "csp_type": len(csp_type), "exceptions": len(exceptions), "reconciliation_rows": len(reconciliation_rows)},
            "supplemental": supplemental,
        })
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        target = HISTORY_DIR / f"{key}.json"
        temp = target.with_name(f"{key}.{uuid.uuid4().hex}.tmp")
        try:
            temp.write_text(json.dumps(snapshot, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
        _write_index(key, snapshot)
        # Keep the month's uploaded source files in the database so it never has to be uploaded again.
        from app.services import period_store
        actor = getattr(getattr(request, "state", None), "principal", None) or {}
        try:
            stored = period_store.save_period(key, label, actor.get("email") or actor.get("sub"))
            sources_saved, sources_error = True, None
        except Exception as exc:
            logger.exception("Could not store month sources in database")
            stored, sources_saved, sources_error = None, False, "Month sources could not be saved to the database; see server log."
        return {"saved": True, "period_key": key, "period_label": label, "saved_at": snapshot["saved_at"],
                "sources_saved_to_database": sources_saved, "sources": stored, "sources_error": sources_error}
    except HTTPException: raise
    except Exception as exc:
        logger.exception("Could not save completed reconciliation history")
        raise HTTPException(status_code=500, detail="Could not save completed reconciliation history; see server log.")


def _index_row(snap: dict, stem: str) -> dict:
    summary = snap.get("summary") or {}
    key = snap.get("period_key", stem)
    return {"period_key": key, "period_label": snap.get("period_label", stem),
            "saved_at": snap.get("saved_at"), "source_filenames": snap.get("source_filenames", {}),
            "successful_transactions": summary.get("total_successful_transactions", summary.get("successful_transactions")),
            "expected_commission": summary.get("expected_commission_comparable", summary.get("verified_expected_commission", summary.get("expected_commission"))),
            "actual_commission": summary.get("actual_comparable_commission", summary.get("actual_commission")),
            "variance": summary.get("comparable_variance", summary.get("variance")),
            "detail_level": _snapshot_detail_level(snap),
            "detail_counts": snap.get("detail_counts", {}),
            "legacy_audit_summary_only": _snapshot_detail_level(snap) == "summary_only"}


def _write_index(key: str, snap: dict) -> None:
    """Small sidecar so the history list never has to parse full snapshots."""
    try:
        _index_dir().mkdir(parents=True, exist_ok=True)
        target = _index_dir() / f"{key}.json"
        temp = _index_dir() / f"{key}.{uuid.uuid4().hex}.tmp"
        try:
            temp.write_text(json.dumps(_safe(_index_row(snap, key)), ensure_ascii=False, allow_nan=False), encoding="utf-8")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    except Exception:
        logger.exception("Could not write history index for %s", key)


def _read_index_row(path: Path):
    idx = _index_dir() / f"{path.stem}.json"
    try:
        if idx.is_file() and idx.stat().st_mtime_ns >= path.stat().st_mtime_ns:
            return json.loads(idx.read_text(encoding="utf-8"))
    except Exception:
        pass
    snap = json.loads(path.read_text(encoding="utf-8"))
    _write_index(path.stem, snap)       # backfill for snapshots saved before the index existed
    return _index_row(snap, path.stem)


@router.get("")
def list_reconciliation_history():
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    rows = {}
    for path in HISTORY_DIR.glob("*.json"):
        try:
            row = _read_index_row(path)
            rows[row.get("period_key", path.stem)] = row
        except Exception:
            continue
    # Show earlier runs in the selector even when they were saved before snapshot support.
    # Existing detailed snapshots always win; audit-only periods are explicitly labelled.
    for item in _legacy_audit_rows():
        rows.setdefault(item["period_key"], {k: v for k, v in item.items() if k != "_run"})
    try:
        from app.services import period_store
        saved = period_store.saved_periods()
    except Exception:
        saved = {}
    for key, info in saved.items():
        rows.setdefault(key, {"period_key": key, "period_label": key, "saved_at": None, "detail_level": "sources_only"})
    for key, item in rows.items():
        item["restorable"] = key in saved
        item["sources_saved_at"] = (saved.get(key) or {}).get("saved_at")
    ordered = sorted(rows.values(), key=lambda x: str(x.get("period_key", "")), reverse=True)
    return {"periods": ordered, "count": len(ordered)}


@router.post("/{period_key}/restore")
def restore_saved_month(period_key: str, request: Request = None):
    """Put a saved month's uploaded source files back into the workspace (no re-upload needed).

    Overwrites the whole current workspace, so it is limited to administrators.
    """
    if request is not None:
        from app.platform_security import current_user
        actor = current_user(request)
        if actor.get("via") != "api_key" and actor.get("role") not in {"super_admin", "org_admin"}:
            raise HTTPException(status_code=403, detail="Only administrators can restore a saved month.")
    if not PERIOD_RE.fullmatch(period_key):
        raise HTTPException(status_code=400, detail="Invalid period key.")
    from app.services import period_store
    with period_store.WORKSPACE_LOCK:
        # Never destroy un-saved current work: persist the current workspace first.
        current_key = current_label = None
        try:
            from app.api.reconciliation import TX
            current_key, current_label = _period_key(load_metadata(), TX)
        except HTTPException:
            current_key = None
        except Exception:
            logger.exception("Could not determine current period before restore")
            current_key = None
        if current_key is not None:
            try:
                period_store.save_period_if_changed(current_key, current_label)
            except Exception:
                logger.exception("Could not save current workspace before restore")
                raise HTTPException(status_code=409, detail="The current workspace could not be saved before restore; restore cancelled.")
        elif period_store.workspace_has_core_sources():
            raise HTTPException(status_code=409, detail="The current workspace period cannot be determined, so it cannot be saved first; restore cancelled to avoid losing it.")
        try:
            result = period_store.restore_period(period_key)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"No saved source files for {period_key}. Only months reconciled with V62.6.211 or later can be restored.")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
    return {"restored": True, **result,
            "message": f"{result['period_label']} sources restored. Run reconciliation to recalculate with the current approved SBI rules."}


def _with_unexplained_headline(snap):
    """Months saved before the Repeat and Unexplained totals joined the summary get them from their stored rows."""
    try:
        summary = snap.get("summary") if isinstance(snap, dict) else None
        rows = snap.get("reconciliation_rows") if isinstance(snap, dict) else None
        if isinstance(summary, dict) and rows and "unexplained_transactions" not in summary:
            import pandas as pd
            from app.services.unexplained_report import headline
            summary.update(headline(pd.DataFrame(rows)))
    except Exception:
        logger.exception("Could not add the Repeat and Unexplained totals to a saved month")
    return snap


def get_reconciliation_history(period_key: str):
    try:
        return _with_unexplained_headline(_load_snapshot(period_key))
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        legacy = _legacy_snapshot(period_key)
        if legacy is not None:
            return legacy
        raise


# A saved month is a 20 MB file. Opening it re-read, re-parsed and re-serialised all of it each time (about a second of
# server time before the download even starts). The finished response body is kept per file version instead: three
# months at most (about 60 MB), and a changed or re-saved file is a new key, so it can never serve stale data.
_BODY_CACHE: dict = {}
_BODY_CACHE_MAX = 3


@router.get("/{period_key}")
def history_detail(period_key: str):
    from fastapi.responses import Response
    key = None
    if PERIOD_RE.fullmatch(period_key):
        path = HISTORY_DIR / f"{period_key}.json"
        try:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_size)
        except OSError:
            key = None
    if key is not None and key in _BODY_CACHE:
        body = _BODY_CACHE.pop(key)
        _BODY_CACHE[key] = body                       # most recently used last
        return Response(content=body, media_type="application/json")
    data = get_reconciliation_history(period_key)
    if key is None:
        return data
    try:
        body = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError):
        return data                                  # something JSON cannot carry plainly: let FastAPI encode it as before
    _BODY_CACHE[key] = body
    while len(_BODY_CACHE) > _BODY_CACHE_MAX:
        _BODY_CACHE.pop(next(iter(_BODY_CACHE)))
    return Response(content=body, media_type="application/json")


def _controls_of(meta: dict) -> dict:
    cm = (meta or {}).get("commission") or {}
    return cm.get("workbook_source_controls") or (cm.get("validation") or {}).get("workbook_source_controls") or {}


def penalty_details_for(period_key: str | None) -> dict:
    """Penalty / deduction lines of the current workspace (period_key None) or of a saved month, from its BC workbook."""
    from app.services import penalty_details as pd_
    if period_key is None:
        from app.api.reconciliation import CM
        meta = load_metadata()
        raw = None
        for name in ("latest_commission_raw.csv", "latest_commission.csv"):
            f = CM.parent / name
            if f.is_file():
                raw = pd_.read_commission_csv(f.read_bytes())
                break
        cm = meta.get("commission") or {}
        pa = None
        try:
            from app.api import dashboard
            pa = (dashboard.summary() or {}).get("penalty_assessment")
        except Exception:
            pa = None
        pa = pa or {}
        return pd_.build(raw, _controls_of(meta), filename=cm.get("filename"), period="current",
                         fallback_amount=pa.get("amount"), fallback_rows=pa.get("rows"))
    if not PERIOD_RE.fullmatch(period_key):
        raise HTTPException(status_code=400, detail="Invalid period key.")
    snap = _load_snapshot(period_key)
    summ = snap.get("summary") or {}
    pa = summ.get("penalty_assessment") or {}
    meta = (snap.get("source_metadata") and {"commission": (snap.get("source_metadata") or {}).get("commission")}) or {}
    raw = None
    try:
        from app.services import period_store
        files = period_store.read_period_files(period_key, ("commissions/latest_commission_raw.csv", "commissions/latest_commission.csv", "upload_metadata.json"))
        raw = pd_.read_commission_csv(files.get("commissions/latest_commission_raw.csv") or files.get("commissions/latest_commission.csv"))
        if files.get("upload_metadata.json"):
            stored_meta = json.loads(files["upload_metadata.json"])
            if _controls_of(stored_meta):
                meta = stored_meta
    except (KeyError, ValueError):
        pass
    except Exception:
        logger.exception("Could not read the stored month %s for penalty details", period_key)
    cm = meta.get("commission") or {}
    out = pd_.build(raw, _controls_of(meta), filename=cm.get("filename") or (snap.get("source_filenames") or {}).get("commission"), period=period_key,
                    fallback_amount=summ.get("penalty_amount", pa.get("amount")), fallback_rows=pa.get("rows"))
    return out


@router.get("/{period_key}/penalty-details")
def saved_month_penalty_details(period_key: str):
    return penalty_details_for(period_key)


_FORMULA_PREFIXES = ("=", "+", "-", "@")


@router.get("/{period_key}/report")
def report_pdf(period_key: str):
    """Revenue Reconciliation Report (PDF) for a saved month, or for the current workspace's month ("current").

    Built only from the stored month: its snapshot, the variance breakdown and the Repeat and Unexplained report.
    """
    from fastapi.responses import Response
    from app.services import pdf_report
    if period_key == "current":
        from app.api.reconciliation import TX
        try:
            key, _label = _period_key(load_metadata(), TX)
        except HTTPException:
            raise HTTPException(status_code=409, detail="Run the reconciliation first: the report is built from the completed month.")
        if not (HISTORY_DIR / f"{key}.json").is_file():
            raise HTTPException(status_code=409, detail="Run the reconciliation first: the report is built from the completed month.")
        period_key = key
    snap = get_reconciliation_history(period_key)
    breakdown = unexplained = None
    try:
        from app.api import reconciliation as rec
        breakdown = rec._remarks_entry(period_key)["breakdown"]
    except Exception:
        logger.exception("Report: variance breakdown unavailable for %s", period_key)
    try:
        from app.api import reconciliation as rec
        unexplained = rec._unexplained_entry(period_key)["report"]
    except Exception:
        logger.exception("Report: unexplained report unavailable for %s", period_key)
    try:
        pdf = pdf_report.build_pdf(snap, breakdown, unexplained)
    except Exception:
        logger.exception("Could not build the PDF report for %s", period_key)
        raise HTTPException(status_code=500, detail="Could not build the PDF report; see server log.")
    name = f"Revenue_Reconciliation_Report_{snap.get('period_key') or period_key}.pdf"
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/{period_key}/export")
def export_saved_month(period_key: str):
    """Excel report of a saved month, built from its stored snapshot.

    The dashboard shows saved months from history, so Export must work for them
    even when the current workspace holds no files.
    """
    import pandas as pd
    from io import BytesIO
    from fastapi.responses import Response
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    snap = get_reconciliation_history(period_key)
    summary = snap.get("summary") or {}
    note = summary.get("historical_note")
    control = [["Period", snap.get("period_label") or period_key], ["Saved at", snap.get("saved_at")],
               ["Transaction file", (snap.get("source_filenames") or {}).get("transactions")],
               ["Commission file", (snap.get("source_filenames") or {}).get("commission")],
               ["Rate/Slab master", (snap.get("source_filenames") or {}).get("rate_master")]]
    if note: control.append(["Note", note])
    for k, v in summary.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            control.append([k, v])
    sheets = [("Control_Summary", pd.DataFrame(control, columns=["Control", "Value"])),
              ("CSP_Type_Reconciliation", pd.DataFrame(snap.get("reconciliation_rows") or [])),
              ("CSP_Wise", pd.DataFrame(snap.get("csp") or [])),
              ("Transaction_Type", pd.DataFrame(snap.get("transaction_types") or [])),
              ("CSP_Type", pd.DataFrame(snap.get("csp_type") or [])),
              ("Exceptions", pd.DataFrame(snap.get("exceptions") or []))]
    def _clean(x):
        # Nested values (lists/dicts) are written as text; text a spreadsheet could read as a formula gets a leading
        # apostrophe. Done on the frame before writing: walking every written cell afterwards took most of the time.
        if isinstance(x, (list, dict)):
            x = json.dumps(x, ensure_ascii=False)
        if isinstance(x, str) and x.startswith(_FORMULA_PREFIXES):
            return "'" + x
        return x
    out = BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as w:
        for name, df in sheets:
            if name != "Control_Summary" and df.empty:
                continue
            df = df.copy()
            for col in df.columns:
                if df[col].dtype == object or str(df[col].dtype).startswith("string"):
                    df[col] = df[col].map(_clean)
            df.to_excel(w, index=False, sheet_name=name)
            ws = w.book[name]
            ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="0F766E")
                cell.alignment = Alignment(horizontal="center", vertical="center")
            head = df.head(300)
            for j, col in enumerate(df.columns, 1):
                vals = [v for v in head[col].tolist() if v is not None and not (isinstance(v, float) and pd.isna(v))]
                width = max([len(str(col))] + [len(str(v)) for v in vals])
                ws.column_dimensions[get_column_letter(j)].width = min(max(width + 2, 10), 45)
    data = out.getvalue()
    # A plain response with Content-Length (not a chunked stream): proxies and browsers then see the full size up front.
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="revenue_reconciliation_{period_key}.xlsx"',
                             "Cache-Control": "no-store"})
