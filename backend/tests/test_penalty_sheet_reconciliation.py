import pandas as pd
from app.api.dashboard import _penalty_sheet_reconciliation

CONTROLS = {"inactive_penalty_rows": [
    {"csp_id": "1A850001", "penalty_amount": 1000.0, "realised_penalty": 1000.0},
    {"csp_id": "1A850002", "penalty_amount": 1000.0, "realised_penalty": 1000.0},
]}


def _cm(lines):
    return pd.DataFrame([{"csp_id": c, "transaction_type": "PENALTY FOR CSP INACTIVITY", "actual_commission": a} for c, a in lines]
                        + [{"csp_id": "1A850001", "transaction_type": "CASH WITHDRAWAL", "actual_commission": 500}])


def test_every_penalised_csp_in_the_sheet_is_deducted_by_the_commission_sheet():
    r = _penalty_sheet_reconciliation(_cm([("1A850001", 1000), ("1A850002", 1000)]), CONTROLS)
    assert r["status"] == "MATCHED" and r["matched_csps"] == 2 and r["mismatched_csps"] == 0
    assert r["sheet_amount"] == r["deducted_amount"] == 2000.0 and r["difference"] == 0


def test_a_csp_penalised_in_one_sheet_but_not_the_other_is_reported():
    r = _penalty_sheet_reconciliation(_cm([("1A850001", 1000), ("1A850009", 1000)]), CONTROLS)
    assert r["status"] == "REVIEW" and r["mismatched_csps"] == 2
    by = {x["csp_id"]: x["status"] for x in r["rows"]}
    assert by == {"1A850002": "NOT_DEDUCTED_BY_BC", "1A850009": "NOT_IN_PENALTY_SHEET"}


def test_an_amount_difference_is_reported_and_no_sheet_means_no_claim():
    r = _penalty_sheet_reconciliation(_cm([("1A850001", 1000), ("1A850002", 500)]), CONTROLS)
    assert r["rows"][0]["status"] == "AMOUNT_DIFFERENCE" and r["rows"][0]["difference"] == -500.0
    assert _penalty_sheet_reconciliation(_cm([("1A850001", 1000)]), {}) is None
