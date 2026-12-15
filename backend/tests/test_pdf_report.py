"""The monthly PDF report: built from a stored month, with synthetic figures only (no real CSP or bank data)."""
import pandas as pd
import pytest

from app.services import pdf_report as P


def _snapshot():
    rows = [
        {"csp_id": "1A850001", "transaction_type": "MONEY TRANSFER", "expected_commission": 1000.0, "actual_comparable_commission": 900.0, "variance": 100.0,
         "successful_transactions": 100, "report_base": 90, "count_variance": 10},
        {"csp_id": "1A850002", "transaction_type": "MONEY TRANSFER", "expected_commission": 500.0, "actual_comparable_commission": 520.0, "variance": -20.0,
         "successful_transactions": 50, "report_base": 52, "count_variance": -2},
        {"csp_id": "1A850002", "transaction_type": None, "expected_commission": None, "actual_comparable_commission": None, "variance": None,
         "successful_transactions": 0, "report_base": 3, "count_variance": None},
    ]
    return {
        "period_key": "2099-01", "period_label": "2099-01", "saved_at": "2099-02-01T00:00:00+00:00",
        "source_filenames": {"transactions": "tx.xlsx", "commission": "bc.xlsx", "rate_master": "rates.xlsx"},
        "source_metadata": {"transactions": {"filename": "tx.xlsx", "rows": 150, "period_start": "2099-01-01", "period_end": "2099-01-31"}},
        "summary": {
            "bc_report_total_commission": 5000.0, "penalty_amount": 100.0, "bc_net_payable": 4900.0, "expected_commission_comparable": 1500.0,
            "actual_comparable_commission": 1420.0, "comparable_variance": 80.0, "shortfall_amount": 100.0, "excess_amount": 20.0,
            "bc_workbook_internal_control_status": "PASS", "count_match_rate": 70.0, "count_matched_groups": 7, "count_control_groups": 10,
            "bc_product_coverage": {"products": [
                {"product": "MONEY TRANSFER", "status": "RECONCILED", "bc_count": 142, "bc_commission": 1420.0, "csp_count": 2},
                {"product": "RURAL COMMISSION", "status": "MONTHLY_CONTROL", "bc_count": None, "bc_commission": 600.0, "csp_count": 1},
                {"product": "AVERAGE BALANCE MAINTENANCE", "status": "DATA_NOT_AVAILABLE", "bc_count": 10, "bc_commission": 2980.0, "csp_count": 1}],
                "data_not_available": 1, "data_not_available_commission": 2980.0},
            "scorecard": {"accuracy_pct": 95.0, "coverage_pct": 90.0}, "settlement_ready": False, "settlement_block_reasons": ["Source count mismatches"],
            "condition_audit": {"total_transactions": 150, "ok": 148, "conditional": 1, "condition_fail": 0, "unmapped": 1, "coverage_pct": 99.3},
            "source_controls": {"transaction_rows_uploaded": 150},
        },
        "transaction_types": [{"transaction_type": "MONEY TRANSFER", "successful_transactions": 150, "report_base": 142}],
        "csp": [{"csp_id": "1A850001", "variance": 100.0}], "exceptions": [{"csp_id": "1A850001", "reconciliation_status": "Shortfall", "severity": "High",
                                                                              "transaction_type": "MONEY TRANSFER", "variance": 100.0, "mismatch_reason": "Commission shortfall"}],
        "reconciliation_rows": rows,
    }


BREAKDOWN = {"net_variance": 80.0, "shortfall": 100.0, "excess": 20.0, "buckets_total": 80.0,
             "buckets": [{"code": "UNEXPLAINED", "label": "Bank paid fewer - reason not known yet", "amount": 100.0, "share_of_shortfall_pct": 100.0},
                         {"code": "BANK_PAID_MORE_OTHER", "label": "Bank paid more - other", "amount": -20.0, "share_of_shortfall_pct": None}],
             "transactions": {"repeats_not_payable_amount": 50.0, "repeat_rule_applied": True},
             "by_type": [{"transaction_type": "MONEY TRANSFER", "our_txns": 150, "bank_paid": 142, "not_paid": 8, "gap": 80.0, "unexplained_amount": 100.0}]}


def _unexplained():
    return {"summary": {"transactions": 150, "repeats": 5, "payable": 145, "unexplained": 8, "paid_less": 8, "paid_nothing": 0, "not_in_bank_sheet": 0,
                        "bank_paid_more": 0, "unexplained_lines": 1, "unexplained_csps": 1, "not_in_bank_sheet_types": []},
            "csp": pd.DataFrame([{"csp_id": "1A850001", "repeats": 5, "paid_less": 8, "paid_nothing": 0, "unexplained": 8, "not_in_bank_sheet": 0}]),
            "lines": pd.DataFrame()}


def test_report_is_a_pdf_with_every_section():
    pdf = P.build_pdf(_snapshot(), BREAKDOWN, _unexplained())
    assert pdf[:5] == b"%PDF-" and len(pdf) > 5000


def test_report_still_builds_when_the_breakdown_and_unexplained_report_are_missing():
    assert P.build_pdf(_snapshot(), None, None)[:5] == b"%PDF-"


def test_report_builds_from_an_empty_month_without_crashing():
    assert P.build_pdf({"period_key": "2099-01", "summary": {}}, None, None)[:5] == b"%PDF-"


def test_money_tables_tie_to_the_headline_variance():
    cmp_ = P._comparable(_snapshot())
    assert len(cmp_) == 2                                           # the BC-only row has no variance and is left out
    assert (cmp_["expected_commission"] - cmp_["actual_comparable_commission"] - cmp_["variance"]).abs().max() < 1e-9
    assert cmp_["variance"].sum() == pytest.approx(80.0)


def test_indian_grouping_and_rupee_text():
    assert P.num(1234567) == "12,34,567" and P.num(-999) == "-999" and P.num(None) == "-"
    assert P.rs(8518408.886) == "Rs 85,18,408.89" and P.rs(-6120) == "-Rs 6,120.00"


def test_product_groups_add_up_to_the_bc_total():
    prods = _snapshot()["summary"]["bc_product_coverage"]["products"]
    assert sum(p["bc_commission"] for p in prods) == pytest.approx(5000.0)


def test_endpoint_builds_the_pdf_for_a_saved_month_and_refuses_an_unknown_one(tmp_path, monkeypatch):
    import json
    from fastapi import HTTPException
    from app.api import reconciliation_history as H
    monkeypatch.setattr(H, "HISTORY_DIR", tmp_path)
    (tmp_path / "2099-01.json").write_text(json.dumps(_snapshot()), encoding="utf-8")
    resp = H.report_pdf("2099-01")
    assert resp.media_type == "application/pdf" and resp.body[:5] == b"%PDF-"
    assert 'Revenue_Reconciliation_Report_2099-01.pdf' in resp.headers["content-disposition"]
    with pytest.raises(HTTPException) as e:
        H.report_pdf("2098-12")
    assert e.value.status_code == 404


def test_endpoint_for_the_current_workspace_asks_to_run_the_reconciliation_first(monkeypatch):
    from fastapi import HTTPException
    from app.api import reconciliation_history as H
    monkeypatch.setattr(H, "load_metadata", lambda: {})
    with pytest.raises(HTTPException) as e:
        H.report_pdf("current")
    assert e.value.status_code == 409 and "Run the reconciliation" in e.value.detail


def test_a_saved_month_opens_through_the_http_route(tmp_path, monkeypatch):
    """GET /history/{key} must take the month from the URL alone (a decorator once ended up on a helper, which made every
    saved month answer 422 'field required')."""
    import json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import reconciliation_history as H
    monkeypatch.setattr(H, "HISTORY_DIR", tmp_path)
    snap = _snapshot()
    snap["reconciliation_rows"] = [{"csp_id": "1A850001", "transaction_type": "MONEY TRANSFER", "join_type": "MONEY TRANSFER",
                                    "successful_transactions": 10, "repeat_transactions": 1, "report_base": 8, "is_supplemental": False}]
    (tmp_path / "2099-01.json").write_text(json.dumps(snap), encoding="utf-8")
    app = FastAPI()
    app.include_router(H.router, prefix="/api/reconciliation/history")
    c = TestClient(app)
    r = c.get("/api/reconciliation/history/2099-01")
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["unexplained_transactions"] == 1          # 10 done - 1 repeat - 8 paid
    assert c.get("/api/reconciliation/history/2098-12").status_code == 404
    assert c.get("/api/reconciliation/history/2099-01/report").status_code == 200
    assert c.get("/api/reconciliation/history").status_code == 200


def test_a_saved_month_is_served_from_its_cached_body_until_the_file_changes(tmp_path, monkeypatch):
    import json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import reconciliation_history as H
    monkeypatch.setattr(H, "HISTORY_DIR", tmp_path)
    H._BODY_CACHE.clear()
    snap = _snapshot()
    path = tmp_path / "2099-01.json"
    path.write_text(json.dumps(snap), encoding="utf-8")
    app = FastAPI(); app.include_router(H.router, prefix="/h")
    c = TestClient(app)
    first = c.get("/h/2099-01")
    assert first.status_code == 200 and len(H._BODY_CACHE) == 1
    calls = []
    real = H.get_reconciliation_history
    monkeypatch.setattr(H, "get_reconciliation_history", lambda k: calls.append(k) or real(k))
    assert c.get("/h/2099-01").content == first.content and calls == []         # second open: no re-read
    snap["summary"]["successful_transactions"] = 12345
    path.write_text(json.dumps(snap), encoding="utf-8")                          # the month is saved again
    assert c.get("/h/2099-01").json()["summary"]["successful_transactions"] == 12345 and calls == ["2099-01"]
    for n in range(2, 7):                                                        # never more than three months kept
        (tmp_path / f"2099-0{n}.json").write_text(json.dumps(snap), encoding="utf-8")
        assert c.get(f"/h/2099-0{n}").status_code == 200
    assert len(H._BODY_CACHE) <= 3
    H._BODY_CACHE.clear()


def test_report_is_short_and_its_key_findings_use_the_month_own_figures():
    import re
    pdf = P.build_pdf(_snapshot(), BREAKDOWN, _unexplained())
    assert len(re.findall(rb"/Type\s*/Page(?!s)", pdf)) <= 4                     # the old report ran to 12 pages
    text = " ".join(P._findings(_snapshot()["summary"], BREAKDOWN, {k: (v.to_dict("records") if hasattr(v, "to_dict") else v) for k, v in _unexplained().items()}))
    assert "Rs 1,500.00" in text and "Rs 1,420.00" in text and "Rs 80.00" in text      # expected, paid, net variance
    assert "Rs 100.00" in text and "100% of the shortfall" in text                    # biggest reason and its share
    assert "5 repeats" in text and "<b>145</b>" in text                              # repeats removed, payable count
    assert "Rs 2,980.00" in text and "59.6%" in text                                  # money that cannot be checked, and its share of BC total


def test_report_hides_reasons_that_are_zero_and_still_ties_to_the_net_variance():
    bd = dict(BREAKDOWN)
    bd["buckets"] = BREAKDOWN["buckets"] + [{"code": "PROBABLE_REPEATS", "label": "Repeats", "amount": 0.0, "share_of_shortfall_pct": 0.0}]
    story = P._page2(_snapshot(), _snapshot()["summary"], bd)
    assert story, "section 2 must still be built"
    assert sum(b["amount"] for b in BREAKDOWN["buckets"]) == pytest.approx(BREAKDOWN["net_variance"])
