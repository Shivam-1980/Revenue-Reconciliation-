"""Audit-fix regression tests: cache, audit staleness, penalty sign handling, restore safety.

Everything runs against tmp_path / monkeypatch; nothing here writes to backend/app/data.
"""
import json
import os
import time
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import HTTPException

from app.services import reconciliation_cache as rc


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(rc, "CACHE", tmp_path / "reconciliation_cache.csv")
    monkeypatch.setattr(rc, "CACHE_META", tmp_path / "reconciliation_cache_meta.json")
    rc._forget_memo()
    return tmp_path


def test_cache_roundtrip_and_no_leftover_tmp_files(cache_dir):
    frame = pd.DataFrame({"csp_id": ["A"], "expected_commission": [1.5]})
    rc.write_cached(frame, {"k": 1})
    assert rc.read_cached({"k": 1}).equals(frame)
    assert rc.read_cached({"k": 2}) is None
    assert not [p for p in cache_dir.iterdir() if ".tmp" in p.name]


def test_write_cached_retries_on_permission_error(cache_dir, monkeypatch):
    real_replace = type(cache_dir).replace
    calls = {"n": 0}

    def flaky(self, target):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError("locked by antivirus")
        return real_replace(self, target)

    monkeypatch.setattr(type(cache_dir), "replace", flaky)
    monkeypatch.setattr(time, "sleep", lambda *_: None)
    rc.write_cached(pd.DataFrame({"a": [1]}), {"k": 1})
    assert calls["n"] >= 3          # one retry on the CSV, one replace for the meta file
    assert rc.read_cached({"k": 1}) is not None


def test_clear_cache_removes_condition_audit_files(cache_dir):
    audit = cache_dir / "audit"
    audit.mkdir()
    (audit / "latest_condition_audit.csv").write_text("x", encoding="utf-8")
    (audit / "latest_condition_summary.json").write_text("{}", encoding="utf-8")
    rc.write_cached(pd.DataFrame({"a": [1]}), {"k": 1})
    rc.clear_cache()
    assert not (audit / "latest_condition_audit.csv").exists()
    assert not (audit / "latest_condition_summary.json").exists()
    assert rc.read_cached({"k": 1}) is None


def test_force_recomputes_and_validate_fn_skips_stale_write(cache_dir):
    calls = []

    def compute():
        calls.append(1)
        return pd.DataFrame({"v": [len(calls)]})

    sig = {"k": 1}
    first, hit = rc.get_or_compute(sig, compute)
    assert hit is False and len(calls) == 1
    again, hit = rc.get_or_compute(sig, compute)
    assert hit is True and len(calls) == 1
    forced, hit = rc.get_or_compute(sig, compute, force=True)
    assert hit is False and len(calls) == 2 and int(forced["v"].iloc[0]) == 2
    # inputs changed during compute: result returned but never cached
    rc.clear_cache()
    result, hit = rc.get_or_compute({"k": 9}, compute, validate_fn=lambda: False)
    assert hit is False and rc.read_cached({"k": 9}) is None


def test_file_sha256_memo_ignores_recent_files_and_reuses_old_ones(tmp_path):
    rc._HASH_MEMO.clear()
    f = tmp_path / "a.csv"
    f.write_text("aaaa", encoding="utf-8")
    h1 = rc.file_sha256(f)
    f.write_text("bbbb", encoding="utf-8")          # same size, written immediately: must be re-hashed
    assert rc.file_sha256(f) != h1
    old = time.time() - 3600
    os.utime(f, (old, old))
    h2 = rc.file_sha256(f)
    assert rc._HASH_MEMO                              # old file is memoised
    assert rc.file_sha256(f) == h2


def test_penalty_sign_handling():
    from app.api import dashboard
    meta = {"commission": {"filename": "bc.xlsx"}}
    positive = pd.DataFrame({"transaction_type": ["CASH", "INACTIVITY PENALTY"], "actual_commission": [100.0, 40.0]})
    p = dashboard._penalty_assessment(positive, pd.DataFrame(), meta)
    assert p["amount"] == 40.0 and p["amount_to_deduct_from_bc_total"] == 40.0 and p["amount_already_net_in_bc_total"] == 0.0
    negative = pd.DataFrame({"transaction_type": ["CASH", "INACTIVITY PENALTY"], "actual_commission": [100.0, -40.0]})
    n = dashboard._penalty_assessment(negative, pd.DataFrame(), meta)
    assert n["amount"] == 40.0 and n["amount_to_deduct_from_bc_total"] == 0.0 and n["amount_already_net_in_bc_total"] == 40.0


def test_penalty_keywords_aligned_and_word_bounded():
    from app.api import dashboard
    assert dashboard.PENALTY_COLUMN_RE.search("penalty_amount")
    assert not dashboard.PENALTY_COLUMN_RE.search("definition")
    assert not dashboard.PENALTY_COLUMN_RE.search("refined_rate")
    s = pd.Series(["INACTIVITY PENALTY", "DEFINE", "FINE ON CSP", "DEDUCTION", "CASH WITHDRAWAL"])
    assert s.str.contains(dashboard.PENALTY_LABEL_RE).tolist() == [True, False, True, True, False]


def test_num_sum_never_returns_nan():
    from app.api import dashboard
    assert dashboard._num_sum(pd.Series([None, None])) == 0.0
    assert dashboard._num_sum(pd.Series([], dtype=float)) == 0.0
    assert dashboard._num_sum(pd.Series([1, 2, None])) == 3.0


def test_export_formula_injection_helpers():
    from app.api import reconciliation
    assert reconciliation._csv_safe("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert reconciliation._csv_safe("@x") == "'@x"
    assert reconciliation._csv_safe("+1") == "'+1"
    assert reconciliation._csv_safe("-1") == "'-1"
    assert reconciliation._csv_safe("normal") == "normal"
    frame = reconciliation._csv_safe_frame(pd.DataFrame({"a": ["=1", "ok"], "b": [1, 2]}))
    assert frame["a"].tolist() == ["'=1", "ok"] and frame["b"].tolist() == [1, 2]


def test_period_key_validates_months_and_period_regex(tmp_path):
    from app.api import reconciliation_history as h
    assert h.PERIOD_RE.fullmatch("2026-08")
    assert h.PERIOD_RE.fullmatch("2026-08_to_2026-09")
    assert not h.PERIOD_RE.fullmatch("2026-13")
    assert not h.PERIOD_RE.fullmatch("2026-00")
    with pytest.raises(HTTPException):
        h._period_key({"transactions": {"period_start": "2026-13-01", "period_end": "2026-13-28", "filename": "x.xlsx"}})
    key, _ = h._period_key({"transactions": {"period_start": "2026-08-01", "period_end": "2026-08-31"}})
    assert key == "2026-08"


def test_period_key_fallback_reads_iso_dates_from_csv(tmp_path):
    from app.api import reconciliation_history as h
    csv = tmp_path / "tx.csv"
    pd.DataFrame({"transaction_date": ["2026-09-02", "2026-09-30"]}).to_csv(csv, index=False)
    key, _ = h._period_key({"transactions": {"filename": "nothing.xlsx"}}, csv)
    assert key == "2026-09"


def test_history_listing_uses_sidecar_index(tmp_path, monkeypatch):
    from app.api import reconciliation_history as h
    monkeypatch.setattr(h, "HISTORY_DIR", tmp_path / "hist")
    monkeypatch.setattr(h, "INDEX_DIR", tmp_path / "hist" / "_index")
    (tmp_path / "hist").mkdir()
    snap = {"period_key": "2026-08", "period_label": "2026-08", "saved_at": "t", "summary": {"successful_transactions": 7}}
    (tmp_path / "hist" / "2026-08.json").write_text(json.dumps(snap), encoding="utf-8")
    monkeypatch.setattr(h, "_legacy_audit_rows", lambda: [])
    import app.services.period_store as ps
    monkeypatch.setattr(ps, "saved_periods", lambda: {})
    first = h.list_reconciliation_history()
    assert first["periods"][0]["successful_transactions"] == 7
    assert (tmp_path / "hist" / "_index" / "2026-08.json").exists()      # backfilled sidecar
    # Corrupt the full snapshot: the (newer-or-equal) index still serves the listing.
    index = tmp_path / "hist" / "_index" / "2026-08.json"
    snapfile = tmp_path / "hist" / "2026-08.json"
    snapfile.write_text("{not json", encoding="utf-8")
    os.utime(index, None)
    assert h.list_reconciliation_history()["periods"][0]["period_key"] == "2026-08"


def test_restore_requires_admin_role():
    from app.api import reconciliation_history as h
    viewer = SimpleNamespace(state=SimpleNamespace(principal={"role": "viewer", "sub": "u1"}))
    with pytest.raises(HTTPException) as err:
        h.restore_saved_month("2026-08", viewer)
    assert err.value.status_code == 403
    operator = SimpleNamespace(state=SimpleNamespace(principal={"role": "operator", "sub": "u2"}))
    with pytest.raises(HTTPException) as err:
        h.restore_saved_month("2026-08", operator)
    assert err.value.status_code == 403


def test_restore_rejects_invalid_period_key_for_admin():
    from app.api import reconciliation_history as h
    admin = SimpleNamespace(state=SimpleNamespace(principal={"role": "org_admin", "sub": "a"}))
    with pytest.raises(HTTPException) as err:
        h.restore_saved_month("2026-13", admin)
    assert err.value.status_code == 400


@pytest.mark.parametrize("name,ok", [
    ("transactions/latest_transactions.csv", True),
    ("supplemental/latest_x_metadata.json", True),
    ("upload_metadata.json", True),
    ("../evil.csv", False),
    ("transactions/../../evil.csv", False),
    ("transactions\\evil.csv", False),
    ("C:/evil.csv", False),
    ("/abs/evil.csv", False),
    ("transactions/run.exe", False),
    ("other/file.csv", False),
    ("transactions/sub/file.csv", False),
])
def test_period_store_member_validation(name, ok):
    from app.services import period_store
    assert period_store._safe_member(name) is ok


def test_processing_snapshot_atomic_write(tmp_path, monkeypatch):
    from app.services import processing_snapshot as ps
    monkeypatch.setattr(ps, "PATH", tmp_path / "transactions" / "processing_snapshot.json")
    ps.save_snapshot({"a": 1})
    assert ps.load_snapshot() == {"a": 1}
    ps.save_snapshot({"a": 2})
    assert ps.load_snapshot() == {"a": 2}
    assert [p.name for p in (tmp_path / "transactions").iterdir()] == ["processing_snapshot.json"]


def test_fraction_to_percent_rejects_ambiguous_one(caplog):
    from app.services.rate_master import _fraction_to_percent
    assert _fraction_to_percent(0.005) == pytest.approx(0.5)
    assert _fraction_to_percent(0.7) == pytest.approx(70.0)
    with caplog.at_level("WARNING"):
        assert _fraction_to_percent(1.0, "x") == 1.0          # not x100
    assert "Ambiguous" in caplog.text
    assert _fraction_to_percent(5.0) == 5.0
    assert _fraction_to_percent(None) is None


def test_overlay_returns_original_on_failure(tmp_path, monkeypatch):
    from app.services import rate_master
    rules = pd.DataFrame({"rule_id": ["CM018-1"], "rate": ["1"]})
    ref = tmp_path / "data" / "rate_master"
    ref.mkdir(parents=True)
    # reference file lacks the rule_id column -> overlay raises internally
    (ref / "approved_rule_master_reference.csv").write_text("nothing\n1\n", encoding="utf-8")
    monkeypatch.setattr(rate_master, "__file__", str(tmp_path / "app" / "services" / "rate_master.py"))
    # __file__ parents[1] == tmp_path/app ; place the reference where the function looks
    (tmp_path / "app" / "data" / "rate_master").mkdir(parents=True)
    (tmp_path / "app" / "data" / "rate_master" / "approved_rule_master_reference.csv").write_text("nothing\n1\n", encoding="utf-8")
    out = rate_master.apply_confirmed_remittance_reference_rules(rules)
    assert out is rules
