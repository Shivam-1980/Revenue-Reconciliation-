"""The m-ATM incentive is paid on cash withdrawals only, not on every m-ATM transaction in the uploaded count file."""
import pandas as pd

from app.api import upload as upload_api


def _setup(tmp_path, monkeypatch, with_transactions=True):
    sup = tmp_path / "supplemental"; sup.mkdir()
    cm = tmp_path / "commissions"; cm.mkdir()
    tx = tmp_path / "transactions"; tx.mkdir()
    pd.DataFrame([{"period": "2026-10", "csp_id": "1A850001", "csp_name": "A", "matm_transaction_count": 10,
                   "expected_incentive": 30.0, "transaction_type": "MATM CASH TRANSACTIONS INCENTIVE", "source_file": "m.xlsx"}]
                 ).to_csv(sup / "latest_matm_incentive_counts.csv", index=False)
    pd.DataFrame([{"csp_id": "1A850001", "csp_name": "A", "transaction_type": "MATM CASH TRANSACTIONS INCENTIVE", "report_base": 6, "actual_commission": 18}]
                 ).to_csv(cm / "latest_commission.csv", index=False)
    rows = ([("ATM ONUS Withdrawal", "Success")] * 4 + [("ATM OFFUS Withdrawal", "Success")] * 2
            + [("ATM DEPOSIT", "Success")] * 3 + [("ATM FUNDSTRANSFER", "Success")] * 1 + [("ATM ONUS Withdrawal", "Failed")])
    if with_transactions:
        pd.DataFrame([{"csp_id": "1A850001", "transaction_type": t, "status": s, "transaction_date": "2026-10-05", "amount": 500} for t, s in rows]
                     ).to_csv(tx / "latest_transactions.csv", index=False)
    monkeypatch.setattr(upload_api, "MATM_COUNTS", sup / "latest_matm_incentive_counts.csv")
    monkeypatch.setattr(upload_api, "CM", cm)
    monkeypatch.setattr(upload_api, "TX", tx)
    monkeypatch.setattr(upload_api, "load_metadata", lambda: {"commission": {"filename": "BC.xlsx", "period_start": "2026-10-01", "period_end": "2026-10-31"}})


def test_expected_uses_only_successful_atm_withdrawals(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    row = upload_api.matm_incentive_reconciliation()["rows"][0]
    # file says 10; only 6 are cash withdrawals (4 ONUS + 2 OFFUS); deposits, fund transfer and the failed one are not
    assert row["matm_transaction_count"] == 6 and row["matm_file_count"] == 10
    assert row["expected_incentive"] == 18.0 and row["actual_commission"] == 18.0
    assert row["status"] == "MATCHED"


def test_without_a_transaction_file_the_uploaded_count_is_used(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, with_transactions=False)
    row = upload_api.matm_incentive_reconciliation()["rows"][0]
    assert row["matm_transaction_count"] == 10 and row["expected_incentive"] == 30.0
