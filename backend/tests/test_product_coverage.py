"""Every product in the bank report is listed; products without transaction data say so."""
import pandas as pd

from app.services.product_coverage import DATA_NOT_AVAILABLE, MONTHLY_CONTROL, RECONCILED, build_bc_product_coverage


def _bank():
    rows = [
        ("1A850001", "PMSBY", 10, 10.0), ("1A850002", "PMSBY", 5, 5.0),
        ("1A850001", "AVERAGE BALANCE MAINTENANCE", 1000.5, 3000.0), ("1A850002", "AVERAGE BALANCE MAINTENANCE", 500.0, 1500.0),
        ("1A850001", "NEFT", 5, 10.0),
        ("1A850001", "RURAL COMMISSION", None, 700.0),
        ("1A850001", "IMPS FUNDTRANFER", 76, 1310.52),
        ("1A850003", " aadhaar seed ", 3, 30.0),
    ]
    return pd.DataFrame(rows, columns=["csp_id", "transaction_type", "report_base", "actual_commission"])


def _result():
    return pd.DataFrame([
        {"transaction_type": "PMSBY", "join_type": "PMSBY", "successful_transactions": 15},
        {"transaction_type": "IMPS FUND TRANSFER", "join_type": "IMPS TRANSFER", "successful_transactions": 76},
        {"transaction_type": "NEFT", "join_type": "NEFT", "successful_transactions": 0},   # BC-only row: no source transactions
    ])


def _by_name(cov):
    return {p["product"]: p for p in cov["products"]}


def test_each_bank_product_gets_one_status():
    cov = build_bc_product_coverage(_bank(), _result())
    p = _by_name(cov)
    assert p["PMSBY"]["status"] == RECONCILED
    assert p["IMPS FUNDTRANFER"]["status"] == RECONCILED            # the bank spells it differently from the source file
    assert p["RURAL COMMISSION"]["status"] == MONTHLY_CONTROL
    assert p["AVERAGE BALANCE MAINTENANCE"]["status"] == DATA_NOT_AVAILABLE
    assert p["NEFT"]["status"] == DATA_NOT_AVAILABLE                # a BC row with no source transactions is not "data"
    assert p["AADHAAR SEED"]["status"] == DATA_NOT_AVAILABLE        # names are trimmed and upper-cased
    assert cov["total"] == 6 and cov["with_data"] == 2 and cov["monthly_control"] == 1 and cov["data_not_available"] == 3


def test_data_not_available_rows_carry_what_the_bank_paid_and_the_remark():
    cov = build_bc_product_coverage(_bank(), _result())
    avg = _by_name(cov)["AVERAGE BALANCE MAINTENANCE"]
    assert avg["remark"] == "Transaction data not available"
    assert avg["bc_commission"] == 4500.0 and avg["csp_count"] == 2 and avg["bc_count"] == 1500.5
    assert _by_name(cov)["PMSBY"]["remark"] == ""
    assert cov["data_not_available_commission"] == 4540.0           # 4500 + 10 + 30


def test_products_without_data_are_listed_last_and_largest_first():
    cov = build_bc_product_coverage(_bank(), _result())
    statuses = [p["status"] for p in cov["products"]]
    assert statuses == sorted(statuses, key=lambda s: {RECONCILED: 0, MONTHLY_CONTROL: 1, DATA_NOT_AVAILABLE: 2}[s])
    missing = [p["product"] for p in cov["products"] if p["status"] == DATA_NOT_AVAILABLE]
    assert missing[0] == "AVERAGE BALANCE MAINTENANCE"


def test_empty_inputs_do_not_break_the_dashboard():
    assert build_bc_product_coverage(pd.DataFrame(), pd.DataFrame())["total"] == 0
    assert build_bc_product_coverage(None, None)["products"] == []
