import pandas as pd

from app.services import penalty_details as pdx


def _raw():
    return pd.DataFrame({
        "Circle": [2, 5, 5, 5], "Circle Name": ["Mumbai", "Lucknow", "Lucknow", "Lucknow"], "BC Code": ["1A85"] * 4,
        "CSP Code": ["1A850001", "1A850002", "1A850003", "1A850003"], "CSP Name": ["ASHA  DEVI", "RAM KUMAR", "SITA", "SITA"],
        "Transaction Type": ["PENALTY FOR CSP INACTIVITY", "PENALTY FOR CSP INACTIVITY", "CASH WITHDRAWAL", "APY RECOVERY"],
        "Num Txns / Avg Bal": [None, None, 40, 3], "Commission": [1000.0, 1000.0, 520.0, -180.0],
    })


def _controls():
    return {
        "inactive_penalty_rows": [
            {"csp_id": "1A850001", "csp_name": "ASHA DEVI", "bc_code": "1A85MUMB", "penalty_amount": 1000.0, "realised_penalty": 1000.0},
            {"csp_id": "1A850002", "csp_name": "RAM KUMAR", "bc_code": "1A85LUCK", "penalty_amount": 1000.0, "realised_penalty": 1000.0},
            {"csp_id": "1A850009", "csp_name": "NOT DEDUCTED", "bc_code": "1A85LUCK", "penalty_amount": 1000.0, "realised_penalty": 1000.0},
        ],
        "circle_penalty_rows": [{"circle": "Mumbai", "total": 1000.0}, {"circle": "Lucknow", "total": 1000.0}],
    }


def test_penalty_lines_are_listed_per_csp_and_other_products_are_not_penalty():
    out = pdx.build(_raw(), None, filename="BC.xlsx", period="2026-11")
    assert out["available"] and out["total_deducted"] == 2000.0 and out["penalised_csps"] == 2
    assert {r["csp_id"] for r in out["rows"]} == {"1A850001", "1A850002"}      # cash withdrawal and APY recovery are not penalties
    assert all(r["status"] == "DEDUCTED" for r in out["rows"])                 # no penalty sheet to compare with
    assert out["by_type"] == [{"penalty_type": "PENALTY FOR CSP INACTIVITY", "csp_count": 2, "amount": 2000.0}]
    assert {c["circle"]: c["amount"] for c in out["by_circle"]} == {"Mumbai": 1000.0, "Lucknow": 1000.0}


def test_penalty_sheet_is_matched_and_a_missing_deduction_is_flagged():
    out = pdx.build(_raw(), _controls())
    by = {r["csp_id"]: r for r in out["rows"]}
    assert by["1A850001"]["status"] == "MATCHED" and by["1A850001"]["csp_name"] == "ASHA DEVI"
    assert by["1A850009"]["status"] == "NOT_DEDUCTED_BY_BC" and by["1A850009"]["deducted_amount"] is None
    assert out["checks"]["lines_vs_penalty_sheet"] == "DIFFERENCE"             # 2000 deducted vs 3000 realised in the sheet
    assert out["checks"]["lines_vs_circle_statement"] == "MATCHED"
    assert out["checks"]["csps_needing_attention"] == 1
    assert out["rows"][0]["csp_id"] == "1A850009"                              # lines that need attention come first


def test_a_month_without_details_says_so_and_keeps_the_saved_total():
    out = pdx.build(None, None, period="2026-08", fallback_amount=31000.0, fallback_rows=31)
    assert out["available"] is False and out["total_deducted"] == 31000.0 and out["penalised_csps"] == 31
    assert "not available" in out["note"]


def test_normalised_commission_columns_work_too():
    std = pd.DataFrame({"csp_id": ["1A850001"], "transaction_type": ["PENALTY FOR CSP INACTIVITY"], "actual_commission": [1000.0]})
    assert pdx.build(std, None)["total_deducted"] == 1000.0
