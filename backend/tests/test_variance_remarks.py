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
    assert "are repeats" in full["remark"] and "probable" not in full["remark"].lower()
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


def test_claim_split_strong_weak_and_missing_lines():
    tx = _tx([("C1", "MONEY TRANSFER", "01-10-2026", "S", "B1", "Success")] * 3 +
             [("C2", "MONEY TRANSFER", "01-10-2026", "S", f"B{i}", "Success") for i in range(4)])
    result = pd.DataFrame([
        _group("C1", "MONEY TRANSFER", 3, 1, 30.0, 10.0),                       # gap 20, 2 repeats -> all weak
        _group("C2", "MONEY TRANSFER", 4, 2, 40.0, 20.0),                       # gap 20, no repeats -> all strong
        _group("C3", "ACC OPEN WITH EKYC AND INIT DEP BELOW 100", 1, 3, 20.0, 60.0, financial_gap=-40.0),   # excess
        _group("C6", "CASH WITHDRAWAL", 5, 5, 25.0, None, actual_commission=None, actual_comparable_commission=None, financial_gap=None),
    ])
    out = vr.build_remarks(result, tx)
    table = vr.claim_table(out).set_index("csp_id")
    assert table.loc["C1", "claim_weak"] == 20.0 and table.loc["C1", "claim_strong"] == 0.0
    assert table.loc["C2", "claim_strong"] == 20.0 and table.loc["C2", "claim_weak"] == 0.0
    assert table.loc["C6", "claim_total"] == 25.0 and table.loc["C6", "claim_strong"] == 25.0
    assert "C3" not in table.index                                   # the bank paid more: nothing to claim
    s = vr.claim_summary(out)
    assert s["shortfall"] == 40.0 and s["excess"] == 40.0 and s["net_gap"] == 0.0
    assert s["claim_weak"] == 20.0 and s["claim_strong"] == 20.0 and s["claim_missing_lines"] == 25.0 and s["claim_gross"] == 65.0
    for row in table.itertuples():                                   # never claims more than the line itself
        assert row.claim_weak + row.claim_strong <= row.claim_total + 0.01
    assert vr.summarize(out)["claim"]["claim_gross"] == 65.0
    assert vr.claim_summary(None)["claim_gross"] == 0.0


def test_trend_lists_each_saved_month_once(monkeypatch):
    from app.api import reconciliation, reconciliation_history as rh
    from app.services import period_view
    monkeypatch.setattr(rh, "list_reconciliation_history", lambda: {"periods": [
        {"period_key": "2026-10", "period_label": "Oct 2026", "restorable": True},
        {"period_key": "2026-09", "period_label": "Sep 2026", "restorable": True},
        {"period_key": "2026-07", "period_label": "Jul 2026", "legacy_audit_summary_only": True}]})
    monkeypatch.setattr(period_view, "version", lambda pk: "v1")
    calls = []
    def fake(pk):
        calls.append(pk); return None, {"groups": 3, "claim": {"net_gap": 5.0, "claim_gross": 9.0}}
    monkeypatch.setattr(reconciliation, "_remarks_for", fake)
    monkeypatch.setattr(reconciliation, "_TREND_CACHE", {})
    first = reconciliation.variance_trend()
    assert [m["period_key"] for m in first["months"]] == ["2026-09", "2026-10"] and first["months"][0]["claim_gross"] == 9.0
    reconciliation.variance_trend()
    assert calls == ["2026-10", "2026-09"]                          # second call is served from the cache


def test_breakdown_buckets_add_up_and_count_only_groups_are_kept_apart():
    tx = _tx([("C1", "MONEY TRANSFER", "01-10-2026", "S", "XXXXXX11111", "Success")] * 3 +          # 2 repeats
             [("C2", "MONEY TRANSFER", "01-10-2026", "S", f"XXXXXX0000{i}", "Success") for i in range(4)])
    result = pd.DataFrame([
        _group("C1", "MONEY TRANSFER", 3, 1, 30.0, 10.0),                                            # 2 unpaid, both repeats
        _group("C2", "MONEY TRANSFER", 4, 2, 40.0, 20.0),                                            # 2 unpaid, unexplained
        _group("C3", "PASSBOOK PRINTING", 10, 7, 50.0, 50.0, financial_gap=0.0),                     # count differs, no money gap
        _group("C4", "ACC OPEN WITH EKYC AND INIT DEP BELOW 100", 1, 3, 20.0, 60.0, financial_gap=-40.0),
        _group("C5", "ADDITIONAL INCENTIVE ON AEPS CASH TRANSACTIONS", 10, 10, 10.0, 8.0, count_variance=None,
               join_type="ADDITIONAL INCENTIVE ON AEPS CASH TRANSACTIONS"),
    ])
    rem = vr.build_remarks(result, tx)
    b = vr.variance_breakdown(rem, result, vr.masked_share(tx))
    amounts = {x["code"]: x["amount"] for x in b["buckets"]}
    assert amounts["PROBABLE_REPEATS"] == 20.0 and amounts["UNEXPLAINED"] == 20.0
    assert amounts["AEPS_INCENTIVE"] == 2.0 and amounts["BANK_PAID_MORE_ACCOUNT_OPENING"] == -40.0
    assert b["buckets_total"] == b["net_variance"] == 2.0                    # 20 + 20 + 2 - 40
    t = b["transactions"]
    assert (t["not_paid"], t["probable_repeats"], t["unexplained"], t["bank_paid_more"]) == (4, 2, 2, 2)
    assert t["not_paid_no_money_gap"] == 3                                    # the passbook count difference
    mt = next(x for x in b["by_type"] if x["transaction_type"] == "MONEY TRANSFER")
    assert mt["probable_repeats"] == 2 and mt["unexplained"] == 2 and mt["repeats_amount"] + mt["unexplained_amount"] == mt["gap"]
    inc = next(x for x in b["by_type"] if x["transaction_type"].startswith("ADDITIONAL INCENTIVE"))
    assert inc["count_is_derived"]
    items = " ".join(x["item"] for x in b["required_data"])
    assert "paid-transaction reference list" in items and "Customer identity" in items
    assert vr.masked_share(tx) == 50.0                                         # "to" masked, "from" (S) not


def test_repeat_money_share_is_proportional_and_never_above_the_gap():
    tx = _tx([("C1", "ATM ONUS WITHDRAWAL", "01-10-2026", "XXXXXX11111", "P", "Success")] * 4 +      # 3 repeats
             [("C1", "ATM ONUS WITHDRAWAL", "01-10-2026", f"XXXXXX2222{i}", "P", "Success") for i in range(6)])
    result = pd.DataFrame([_group("C1", "ATM ONUS WITHDRAWAL", 10, 6, 100.0, 60.0)])             # 4 unpaid, gap 40
    out = vr.build_remarks(result, tx)
    assert out.loc[0, "repeat_txns"] == 3 and out.loc[0, "unexplained_txns"] == 1
    assert out.loc[0, "explained_amount"] == 30.0                              # 3 of 4 unpaid -> 3/4 of the gap


def test_breakdown_endpoint_uses_the_cached_entry(monkeypatch):
    from app.api import reconciliation
    monkeypatch.setattr(reconciliation, "_remarks_entry", lambda pk: {"out": None, "summ": None, "breakdown": {"net_variance": 7.0, "pk": pk}})
    assert reconciliation.variance_breakdown(period_key="2026-10") == {"net_variance": 7.0, "pk": "2026-10"}


def test_bank_paid_more_offset_by_sibling_type_of_same_csp_is_named():
    result = pd.DataFrame([
        _group("C1", "AEPS ONUS WITHDRAWAL", 100, 95, 100.0, 95.0),          # bank paid 5 fewer on-us
        _group("C1", "AEPS ACQUIRER WITHDRAWAL", 10, 13, 10.0, 13.0),        # ... and 3 more acquirer
        _group("C2", "DEBIT CARD OFFUS", 4, 6, 4.0, 6.0),                    # 2 more, no sibling shortage
        _group("C3", "ACC OPEN WITH EKYC AND INIT DEP BELOW 100", 1, 3, 20.0, 60.0),
    ])
    out = vr.build_remarks(result, None).set_index("csp_id")
    assert "booked them under this type" in out.loc["C1"].set_index("transaction_type").loc["AEPS ACQUIRER WITHDRAWAL", "remark"]
    assert out.loc["C2", "remark"].endswith("Check our file is complete.")
    assert out.loc["C3", "reason_code"] == "BC_HIGHER_ACCOUNT_OPENING"
    b = vr.variance_breakdown(out.reset_index(), result)
    assert b["transactions"]["bank_paid_more"] == 7 and b["transactions"]["bank_paid_more_type_shift"] == 3
    assert vr.type_family("ADDITIONAL INCENTIVE ON AEPS WITHDRAWAL") == ""


def test_result_with_repeat_rule_is_not_reduced_by_repeats_again():
    rows = [_group("C1", "MONEY TRANSFER", 10, 5, 100.0, 70.0, repeat_transactions=3, repeat_expected_commission=12.0),
            _group("C2", "AEPS ONUS WITHDRAWAL", 10, 9, 90.0, 95.0, repeat_transactions=4, repeat_expected_commission=8.0)]
    result = pd.DataFrame(rows)
    result["count_variance"] = result["successful_transactions"] - result["repeat_transactions"] - result["report_base"]
    out = vr.build_remarks(result, None).set_index("csp_id")
    assert out.loc["C1", "reason_code"] == "BC_LOWER_UNEXPLAINED" and out.loc["C1", "unexplained_txns"] == 2
    assert "3 repeats already left out" in out.loc["C1", "remark"]
    assert out.loc["C2", "reason_code"] == "BC_HIGHER_REPEATS_PAID" and "paid 3 of our 4 repeats" in out.loc["C2", "remark"]
    b = vr.variance_breakdown(out.reset_index(), result)
    assert b["transactions"]["repeats_not_payable"] == 7 and b["transactions"]["repeats_not_payable_amount"] == 20.0
    assert b["transactions"]["probable_repeats"] == 0 and abs(b["buckets_total"] - b["net_variance"]) < 0.01
