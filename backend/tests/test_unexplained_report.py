"""Repeat and Unexplained report (synthetic data only)."""
import io

import pandas as pd
from openpyxl import load_workbook

from app.services import unexplained_report as ur


def _result():
    row = lambda csp, t, jt, n, rep, bank, **kw: {"csp_id": csp, "transaction_type": t, "join_type": jt, "successful_transactions": n,
                                                  "repeat_transactions": rep, "report_base": bank, "is_supplemental": False, **kw}
    return pd.DataFrame([
        row("C1", "MONEY TRANSFER", "MONEY TRANSFER", 100, 10, 80),            # payable 90, bank 80 -> 10 paid less
        row("C1", "ATM DEPOSIT", "MATM ONUS DEPOSIT", 5, 0, None),             # no bank line -> 5 paid nothing
        row("C1", "PPF SSA TXN", None, 7, 0, None),                            # no bank type at all -> not in SBI sheet
        row("C2", "AEPS ONUS WITHDRAWAL", "AEPS ONUS WITHDRAWAL", 50, 5, 47),  # payable 45, bank 47 -> bank paid 2 more
        row("C2", "MONEY TRANSFER", "MONEY TRANSFER", 20, 0, 20),              # matched
        row("C2", "ATM DEPOSIT", "MATM ONUS DEPOSIT", 3, 3, None),             # every transaction a repeat: nothing payable
        row("C3", "PMSBY", "PMSBY", 9, 0, 1, is_supplemental=True),            # supplemental: not part of the report
        row("C3", "X", "ADDITIONAL INCENTIVE ON AEPS CASH TRANSACTIONS", 40, 0, 30),  # incentive line: left out
    ])


def test_lines_statuses_and_counts():
    ln = ur.lines(_result()).set_index(["csp_id", "transaction_type"])
    assert ln.loc[("C1", "MONEY TRANSFER"), "status"] == "PAID_LESS"
    assert ln.loc[("C1", "MONEY TRANSFER"), "not_received"] == 10
    assert ln.loc[("C1", "ATM DEPOSIT"), "status"] == "PAID_NOTHING"
    assert ln.loc[("C1", "ATM DEPOSIT"), "not_received"] == 5
    assert ln.loc[("C1", "PPF SSA TXN"), "status"] == "NOT_IN_BANK_SHEET"
    assert ln.loc[("C1", "PPF SSA TXN"), "not_received"] == 0
    assert ln.loc[("C2", "AEPS ONUS WITHDRAWAL"), "status"] == "PAID_MORE"
    assert ln.loc[("C2", "AEPS ONUS WITHDRAWAL"), "bank_paid_more"] == 2
    assert ln.loc[("C2", "MONEY TRANSFER"), "status"] == "MATCH"
    assert ln.loc[("C2", "ATM DEPOSIT"), "status"] == "MATCH"
    assert "C3" not in ln.index.get_level_values(0)


def test_summary_and_csp_table_add_up():
    rp = ur.build(_result())
    s = rp["summary"]
    assert (s["transactions"], s["repeats"], s["payable"]) == (185, 18, 167)
    assert (s["paid_less"], s["paid_nothing"], s["unexplained"]) == (10, 5, 15)
    assert s["not_in_bank_sheet"] == 7 and s["not_in_bank_sheet_types"] == ["PPF SSA TXN"]
    assert s["bank_paid_more"] == 2 and s["unexplained_csps"] == 1
    c = rp["csp"].set_index("csp_id")
    assert c.loc["C1", "unexplained"] == 15 and c.loc["C1", "not_in_bank_sheet"] == 7
    assert int(c["unexplained"].sum()) == s["unexplained"] and int(c["repeats"].sum()) == s["repeats"]


def test_empty_result_gives_an_empty_report():
    rp = ur.build(pd.DataFrame())
    assert rp["summary"]["unexplained"] == 0 and rp["lines"].empty and rp["csp"].empty


def test_workbook_has_five_sheets_and_neutralises_formulas():
    res = _result()
    res.loc[0, "csp_id"] = "=HYPERLINK(1)"
    rp = ur.build(res)
    reps = pd.DataFrame([{"group_no": 1, "csp_id": "C1", "transaction_type": "MONEY TRANSFER", "role": "First (commission paid)",
                          "repeat": False, "customer_account": "XXXXXX12", "transaction_date": pd.Timestamp("2026-08-05 10:00"),
                          "transaction_id": "R1", "amount": 100.0, "day_amount": 300.0, "day_count": 2},
                         {"group_no": 1, "csp_id": "C1", "transaction_type": "MONEY TRANSFER", "role": "REPEAT (no commission)",
                          "repeat": True, "customer_account": "XXXXXX12", "transaction_date": pd.Timestamp("2026-08-05 11:00"),
                          "transaction_id": "R2", "amount": 200.0, "day_amount": 300.0, "day_count": 2}])
    wb = load_workbook(io.BytesIO(ur.to_xlsx(rp, reps, "August 2026")))
    assert wb.sheetnames == ["1. Explanation", "2. CSP wise", "3. Repeat transactions", "4. Unexplained", "5. Not in SBI sheet"]
    assert wb["1. Explanation"]["B7"].value == 15
    values = [c.value for row in wb["4. Unexplained"].iter_rows(min_row=5) for c in row]
    assert "'=HYPERLINK(1)" in values and "=HYPERLINK(1)" not in values
    rep = wb["3. Repeat transactions"]
    assert rep["D6"].value == "REPEAT (no commission)" and rep["F5"].value == "05-08-2026"
    assert wb["5. Not in SBI sheet"]["B5"].value == "PPF SSA TXN"


def test_repeat_list_matches_the_repeat_rule_and_skips_over_limit_days():
    tx = pd.DataFrame([
        # Two same-day money transfers to one account: the second is a repeat.
        {"csp_id": "C1", "transaction_type": "MONEY TRANSFER", "to_account": "XXXXXX99", "from_account": "", "amount": 1000,
         "transaction_date": "05-08-2026 10:00:00 AM", "status": "Success", "transaction_id": "A1"},
        {"csp_id": "C1", "transaction_type": "MONEY TRANSFER", "to_account": "XXXXXX99", "from_account": "", "amount": 500,
         "transaction_date": "05-08-2026 11:00:00 AM", "status": "Success", "transaction_id": "A2"},
        # A different day: not a repeat.
        {"csp_id": "C1", "transaction_type": "MONEY TRANSFER", "to_account": "XXXXXX99", "from_account": "", "amount": 700,
         "transaction_date": "06-08-2026 11:00:00 AM", "status": "Success", "transaction_id": "A3"},
    ])
    out = ur.repeat_list(tx, None, None)
    assert list(out["transaction_id"]) == ["A1", "A2"]
    assert list(out["repeat"]) == [False, True]
    assert out["day_amount"].tolist() == [1500, 1500] and out["day_count"].tolist() == [2, 2]
    assert ur.repeat_list(pd.DataFrame(), None, None).empty
