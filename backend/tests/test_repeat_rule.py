"""Repeat rule: the bank pays a customer's same-day transactions at one CSP (same type) as ONE transaction on the
combined amount; repeats are not counted or paid separately (found on Aug, Sep and Oct 2026 data)."""
import sys
from pathlib import Path

import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from app.services.reconciliation_engine import reconcile_transactions  # noqa: E402
from app.services.repeat_rule import repeat_day_groups  # noqa: E402

RULES = pd.read_csv(BACKEND / "app" / "data" / "rate_master" / "latest_rate_master.csv", low_memory=False)
T = "AEPS ONUS WITHDRAWAL"


def _tx(rows):
    return pd.DataFrame([{"csp_id": c, "transaction_type": T, "amount": a, "transaction_date": d, "from_account": acc,
                          "to_account": "XXXXXX71556", "channel": "RURAL"} for c, a, d, acc in rows])


def _price(amount):
    """What the engine expects for ONE transaction of this amount (no repeat involved)."""
    cm = pd.DataFrame([{"csp_id": "1A851111", "transaction_type": T, "actual_commission": 0, "report_base": 1}])
    row = _line(reconcile_transactions(_tx([("1A851111", amount, "2026-10-05 10:00:00", "XXXXXX10001")]), cm, rate_rules=RULES))
    return row


def _line(result):
    return result[result.transaction_type.eq(T)].iloc[0]


def test_same_customer_same_day_is_one_payment_on_the_combined_amount():
    tx = _tx([("1A851111", 1000, "2026-10-05 10:00:00", "XXXXXX10001"),
              ("1A851111", 2000, "2026-10-05 15:00:00", "XXXXXX10001"),     # repeat: same customer, CSP and day
              ("1A851111", 1000, "2026-10-06 10:00:00", "XXXXXX10001"),     # next day: paid on its own
              ("1A851111", 500, "2026-10-05 11:00:00", "XXXXXX20002")])     # other customer
    one_payment = float(_price(3000).expected_commission)
    expected = one_payment + float(_price(1000).expected_commission) + float(_price(500).expected_commission)
    cm = pd.DataFrame([{"csp_id": "1A851111", "transaction_type": T, "actual_commission": expected, "report_base": 3}])
    row = _line(reconcile_transactions(tx, cm, rate_rules=RULES))
    assert row.successful_transactions == 4 and row.repeat_transactions == 1 and row.payable_transactions == 3
    assert row.count_variance == 0 and abs(row.expected_commission - expected) < 0.005
    assert row.financial_gap == 0 and row.reconciliation_status == "MATCH"
    singles = float(_price(1000).expected_commission) + float(_price(2000).expected_commission)
    assert abs(row.repeat_expected_commission - round(singles - one_payment, 2)) < 0.005


def test_combined_amount_outside_every_rule_is_still_one_commission_on_the_first_amount():
    """Above the rate table's limit the day cannot be priced as one transaction, but the bank's counts (Aug 2026) show it
    still pays ONE commission: the later transaction is a repeat and the first is priced on its own amount."""
    big = 30000                       # 60,000 combined is above the AEPS slab table, 30,000 alone is inside
    combined = _price(2 * big)
    if combined.condition_fail_transactions == 0 and combined.rate_rule_applied == 1:
        raise AssertionError("expected the combined amount to be outside every AEPS rule")
    tx = _tx([("1A851111", big, "2026-10-05 10:00:00", "XXXXXX10001"),
              ("1A851111", big, "2026-10-05 12:00:00", "XXXXXX10001")])
    cm = pd.DataFrame([{"csp_id": "1A851111", "transaction_type": T, "actual_commission": 0, "report_base": 1}])
    row = _line(reconcile_transactions(tx, cm, rate_rules=RULES))
    assert row.successful_transactions == 2 and row.repeat_transactions == 1 and row.payable_transactions == 1
    assert row.count_variance == 0
    assert abs(row.expected_commission - float(_price(big).expected_commission)) < 0.005


def test_no_account_column_or_masked_account_means_no_repeat():
    tx = _tx([("1A851111", 1000, "2026-10-05 10:00:00", "XXXXXX"), ("1A851111", 1000, "2026-10-05 11:00:00", "XXXXXX")])
    assert not repeat_day_groups(tx)["repeat"].any()
    assert not repeat_day_groups(tx.drop(columns=["from_account"]))["repeat"].any()


def test_repeats_are_per_csp_and_type_and_the_earliest_leads():
    tx = _tx([("1A851111", 2000, "2026-10-05 15:00:00", "XXXXXX10001"),
              ("1A852222", 1000, "2026-10-05 09:00:00", "XXXXXX10001"),     # other CSP: not a repeat
              ("1A851111", 1000, "2026-10-05 10:00:00", "XXXXXX10001")])    # earlier: leads the customer-day
    g = repeat_day_groups(tx)
    assert g["repeat"].tolist() == [True, False, False]
    assert g["day_amount"].iloc[2] == 3000 and pd.isna(g["day_amount"].iloc[1])


# ---- Daily / Period analysis uses the same rule ---------------------------------------------------------------------
from app.services.time_reconciliation import time_reconciliation  # noqa: E402


def _daily_tx(rows):
    tx = _tx(rows)
    tx["status"] = "Success"
    tx["transaction_id"] = [f"T{i}" for i in range(len(tx))]
    return tx


def test_daily_view_counts_repeats_and_matches_the_monthly_expected():
    rows = [("1A851111", 1000, "2026-10-05 10:00:00", "XXXXXX10001"),
            ("1A851111", 2000, "2026-10-05 15:00:00", "XXXXXX10001"),
            ("1A851111", 1000, "2026-10-06 10:00:00", "XXXXXX10001"),
            ("1A851111", 500, "2026-10-05 11:00:00", "XXXXXX20002")]
    cm = pd.DataFrame([{"csp_id": "1A851111", "transaction_type": T, "actual_commission": 0, "report_base": 3}])
    monthly = _line(reconcile_transactions(_tx(rows), cm, rate_rules=RULES))
    day = time_reconciliation(_daily_tx(rows), cm, RULES, grain="day").set_index("period")
    assert day.loc["2026-10-05", "successful_transactions"] == 3 and day.loc["2026-10-05", "repeat_transactions"] == 1
    assert day.loc["2026-10-05", "payable_transactions"] == 2 and day.loc["2026-10-06", "repeat_transactions"] == 0
    month = time_reconciliation(_daily_tx(rows), cm, RULES, grain="month").iloc[0]
    assert month.repeat_transactions == 1 and month.payable_transactions == 3
    assert abs(float(month.expected_commission) - float(monthly.expected_commission)) < 0.005
    assert abs(float(day.expected_commission.sum()) - float(monthly.expected_commission)) < 0.005


def test_daily_view_keeps_the_repeat_when_the_combined_amount_has_no_rule():
    rows = [("1A851111", 30000, "2026-10-05 10:00:00", "XXXXXX10001"),
            ("1A851111", 30000, "2026-10-05 12:00:00", "XXXXXX10001")]
    cm = pd.DataFrame([{"csp_id": "1A851111", "transaction_type": T, "actual_commission": 0, "report_base": 1}])
    month = time_reconciliation(_daily_tx(rows), cm, RULES, grain="month").iloc[0]
    assert month.repeat_transactions == 1 and month.payable_transactions == 1
    assert abs(float(month.expected_commission) - float(_price(30000).expected_commission)) < 0.005


def test_daily_view_takes_csp_geography_like_the_monthly_run():
    from app.api.reconciliation import _with_geography
    tx = _daily_tx([("1A851111", 1000, "2026-10-05 10:00:00", "XXXXXX10001")]).drop(columns="channel")
    cm = pd.DataFrame([{"csp_id": "1A851111", "transaction_type": T, "actual_commission": 0, "report_base": 1}])
    without = time_reconciliation(tx, cm, RULES, grain="month").iloc[0]
    assert without.settlement_coverage_pct < 100                        # no Rural/Urban: the rate cannot be chosen
    geo = pd.DataFrame([{"csp_id": "1a851111 ", "channel": "Semi Urban"}])
    priced = time_reconciliation(_with_geography(tx, cm, geo), cm, RULES, grain="month").iloc[0]
    assert priced.settlement_coverage_pct == 100
    assert abs(float(priced.expected_commission) - float(_price(1000).expected_commission)) < 0.005
