import pandas as pd
from app.services.exception_actions import exception_action_summary, exception_action_list


def _frame():
    return pd.DataFrame([
        {"csp_id": "A", "transaction_type": "ATM DEPOSIT", "join_type": "MATM ONUS DEPOSIT", "successful_transactions": 2, "report_base": None, "count_variance": None, "expected_commission": 11.75, "actual_commission": None},
        {"csp_id": "B", "transaction_type": "MONEY TRANSFER", "join_type": "MONEY TRANSFER", "successful_transactions": 10, "report_base": 8, "count_variance": 2, "expected_commission": 50, "actual_commission": 40},
        {"csp_id": "C", "transaction_type": "MONEY TRANSFER", "join_type": "MONEY TRANSFER", "successful_transactions": 5, "report_base": 6, "count_variance": -1, "expected_commission": 20, "actual_commission": 24},
        {"csp_id": "D", "transaction_type": "MONEY TRANSFER", "join_type": "MONEY TRANSFER", "successful_transactions": 5, "report_base": 5, "count_variance": 0, "expected_commission": 20, "actual_commission": 20},
        {"csp_id": "E", "transaction_type": "PPF SSA TXN", "join_type": None, "successful_transactions": 1, "report_base": None, "count_variance": None, "expected_commission": None, "actual_commission": None},
    ])


def test_summary_splits_claim_and_count_direction():
    s = exception_action_summary(_frame())
    assert s["missing_commission_claim_amount"] == 11.75 and s["missing_commission_claim_transactions"] == 2
    assert (s["count_bc_lower_groups"], s["count_bc_lower_transactions"]) == (1, 2)
    assert (s["count_bc_higher_groups"], s["count_bc_higher_transactions"]) == (1, 1)


def test_action_list_has_one_row_per_followup_and_skips_matched_and_unmapped():
    out = exception_action_list(_frame())
    assert sorted(out["csp_id"]) == ["A", "B", "C"]
    assert out.loc[out.csp_id == "A", "exception"].iloc[0] == "Missing commission"
    assert "unpaid" in out.loc[out.csp_id == "B", "action"].iloc[0]
    assert "cut-off" in out.loc[out.csp_id == "C", "action"].iloc[0]
