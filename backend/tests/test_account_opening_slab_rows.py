import pandas as pd
from app.services.reconciliation_engine import reconcile_transactions, aggregate_by_transaction_type

SLABS = {
    "BELOW": "ACC OPEN WITH EKYC AND INIT DEP BELOW 100",
    "100_499": "ACC OPEN WITH EKYC AND INIT DEP BTWN 100 AND 499",
    "500_999": "ACC OPEN WITH EKYC AND INIT DEP BTWN 500 AND 999",
    "1000_PLUS": "ACC OPEN WITH EKYC AND INIT DEP 1000 OR ABOVE",
}


def test_account_opening_is_shown_as_the_four_bank_slabs_not_one_row():
    tx = pd.DataFrame([
        {"csp_id": "1A851111", "transaction_type": "INITIAL DEPOSIT", "amount": a, "transaction_date": "2026-10-02", "channel": "RURAL"}
        for a in (50, 200, 300, 700, 1500, 2500)
    ])
    cm = pd.DataFrame([
        {"csp_id": "1A851111", "transaction_type": SLABS["BELOW"], "actual_commission": 20, "report_base": 1},
        {"csp_id": "1A851111", "transaction_type": SLABS["100_499"], "actual_commission": 60, "report_base": 2},
        {"csp_id": "1A851111", "transaction_type": SLABS["500_999"], "actual_commission": 40, "report_base": 1},
        {"csp_id": "1A851111", "transaction_type": SLABS["1000_PLUS"], "actual_commission": 100, "report_base": 2},
    ])
    table = aggregate_by_transaction_type(reconcile_transactions(tx, cm, rate_rules=None))
    names = set(table.transaction_type)
    assert set(SLABS.values()) <= names
    assert "INITIAL DEPOSIT" not in names
    by = table.set_index("transaction_type")
    assert [int(by.loc[SLABS[k], "successful_transactions"]) for k in ("BELOW", "100_499", "500_999", "1000_PLUS")] == [1, 2, 1, 2]
    assert float(by.loc[list(SLABS.values()), "bc_report_commission_total"].sum()) == 220.0
