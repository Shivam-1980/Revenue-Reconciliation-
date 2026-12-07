"""Variance remarks: probable, data-derived reasons for a commission difference. Read-only; never changes a figure."""
import pandas as pd

from app.services import variance_remarks as vr


def _tx(rows):
    return pd.DataFrame(rows, columns=["csp_id", "transaction_type", "transaction_date", "from_account", "to_account", "status"])


def _group(csp, ttype, n, bc, exp, act, **extra):
    row = {"csp_id": csp, "transaction_type": ttype, "join_type": ttype, "successful_transactions": n, "report_base": bc,
           "count_variance": n - bc, "expected_commission": exp, "actual_commission": act,
           "actual_comparable_commission": act, "financial_gap": None if act is None else exp - act, "reconciliation_status": "Shortfall"}
    row.update(extra)
    return row


def test_repeats_same_customer_same_day_are_counted_once_per_extra():
    tx = _tx([("C1", "ATM ONUS WITHDRAWAL", "01-10-2026", "XXXXXX111", "P", "Success"),
              ("C1", "ATM ONUS WITHDRAWAL", "01-10-2026", "XXXXXX111", "P", "Success"),     # repeat
              ("C1", "ATM ONUS WITHDRAWAL", "01-10-2026", "XXXXXX222", "P", "Success"),
              ("C1", "ATM ONUS WITHDRAWAL", "02-10-2026", "XXXXXX111", "P", "Success"),     # next day: not a repeat
              ("C1", "ATM ONUS WITHDRAWAL", "01-10-2026", "XXXXXX333", "P", "Failure")])    # failed: ignored
    reps = vr.repeat_counts(tx)
    assert reps.loc[0, "repeat_same_day"] == 1


def test_remark_codes_and_never_more_than_the_gap():
    tx = _tx([("C1", "MONEY TRANSFER", "01-10-2026", "S", "B1", "Success")] * 3 +          # 2 repeats
             [("C2", "MONEY TRANSFER", "01-10-2026", "S", f"B{i}", "Success") for i in range(4)])   # no repeats
    result = pd.DataFrame([
        _group("C1", "MONEY TRANSFER", 3, 1, 30.0, 10.0),                                   # fully explained by 2 repeats
        _group("C1", "MONEY TRANSFER", 3, 0, 30.0, 0.0),                                    # gap 3 > 2 repeats -> partly
        _group("C2", "MONEY TRANSFER", 4, 2, 40.0, 20.0),                                   # nothing found -> unexplained
        _group("C3", "ACC OPEN WITH EKYC AND INIT DEP BELOW 100", 1, 3, 20.0, 60.0, financial_gap=-40.0),
        _group("C4", "ADDITIONAL INCENTIVE ON AEPS CASH TRANSACTIONS", 10, 10, 10.0, 8.0),
        _group("C5", "MYSTERY TYPE", 0, 0, 0.0, 0.0, reconciliation_status="UNMAPPED", financial_gap=None, join_type=""),
        _group("C6", "CASH WITHDRAWAL", 5, 5, 25.0, None, actual_commission=None, actual_comparable_commission=None, financial_gap=None),
    ])
    out = vr.build_remarks(result, tx).set_index(["csp_id", "reason_code"])
    assert ("C1", "BC_LOWER_REPEATS") in out.index
    assert ("C1", "BC_LOWER_PARTLY_EXPLAINED") in out.index
    assert ("C2", "BC_LOWER_UNEXPLAINED") in out.index
    assert ("C3", "BC_HIGHER_ACCOUNT_OPENING") in out.index
    assert ("C4", "AEPS_INCENTIVE_FOLLOWS_COUNT") in out.index
    assert ("C5", "UNMAPPED") in out.index and ("C6", "MISSING_COMMISSION") in out.index
    full = out.loc[("C1", "BC_LOWER_REPEATS")]
    assert full["repeat_txns"] == 2 and full["unexplained_txns"] == 0 and full["explained_amount"] <= full["gap_amount"]
    assert "not a published SBI rule" in full["remark"] and "probable" in full["remark"].lower()
    summ = vr.summarize(out.reset_index())
    assert summ["groups"] == 7 and any(r["reason_code"] == "BC_LOWER_REPEATS" for r in summ["by_reason"])


def test_without_account_columns_nothing_is_claimed_as_a_repeat():
    tx = pd.DataFrame({"csp_id": ["C1", "C1"], "transaction_type": ["MONEY TRANSFER"] * 2,
                       "transaction_date": ["01-10-2026"] * 2, "status": ["Success"] * 2})
    result = pd.DataFrame([_group("C1", "MONEY TRANSFER", 2, 1, 20.0, 10.0)])
    out = vr.build_remarks(result, tx)
    assert out.loc[0, "reason_code"] == "BC_LOWER_UNEXPLAINED" and out.loc[0, "repeat_txns"] == 0


def test_endpoint_filters_and_pages(monkeypatch, tmp_path):
    from app.api import reconciliation
    tx = _tx([("C1", "MONEY TRANSFER", "01-10-2026", "S", "B1", "Success")] * 3)
    path = tmp_path / "tx.csv"; tx.to_csv(path, index=False)
    result = pd.DataFrame([_group("C1", "MONEY TRANSFER", 3, 1, 30.0, 10.0), _group("C2", "MONEY TRANSFER", 4, 2, 40.0, 20.0)])
    monkeypatch.setattr(reconciliation, "TX", path)
    monkeypatch.setattr(reconciliation, "_require_sources", lambda: None)
    monkeypatch.setattr(reconciliation, "load_result", lambda force=False: result)
    monkeypatch.setattr(reconciliation, "_REMARKS_CACHE", {})
    allrows = reconciliation.variance_remarks(reason=None, search=None, offset=0, limit=100, period_key=None)
    assert allrows["total"] == 2 and allrows["summary"]["groups"] == 2 and "not published SBI rules" in allrows["note"]
    only = reconciliation.variance_remarks(reason="BC_LOWER_REPEATS", search="c1", offset=0, limit=100, period_key=None)
    assert only["total"] == 1 and only["rows"][0]["csp_id"] == "C1"
