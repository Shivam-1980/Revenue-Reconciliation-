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


def test_workbook_has_six_sheets_and_neutralises_formulas():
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
    assert wb.sheetnames == ["1. Explanation", "2. CSP wise", "3. Repeat transactions", "4. Unexplained", "5. Not in SBI sheet", "6. Product wise difference"]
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


def _res(rows):
    base = {"is_supplemental": False, "repeat_transactions": 0}
    return pd.DataFrame([{**base, **r} for r in rows])


def test_initial_deposit_slabs_are_added_up_not_compared_one_by_one():
    """The bank puts an account in the slab of the deposit it sees. An account paid in the next slab is not unpaid."""
    res = _res([
        {"csp_id": "C1", "transaction_type": "INITIAL DEPOSIT", "join_type": "ACC OPEN BELOW 100", "successful_transactions": 7, "report_base": 10},
        {"csp_id": "C1", "transaction_type": "INITIAL DEPOSIT", "join_type": "ACC OPEN 100 TO 499", "successful_transactions": 47, "report_base": 38},
        {"csp_id": "C1", "transaction_type": "INITIAL DEPOSIT", "join_type": "ACC OPEN 500 TO 999", "successful_transactions": 4, "report_base": 4},
        # bank paid one in a slab where we have none: no transaction type on that row
        {"csp_id": "C1", "transaction_type": None, "join_type": "ACC OPEN 1000 OR ABOVE", "successful_transactions": 0, "report_base": 2},
        # another CSP has that slab with our type, which tells the bank-only row which of our types it belongs to
        {"csp_id": "C9", "transaction_type": "INITIAL DEPOSIT", "join_type": "ACC OPEN 1000 OR ABOVE", "successful_transactions": 3, "report_base": 3},
    ])
    ln = ur.lines(res).set_index("csp_id")
    row = ln.loc["C1"]
    assert (row["successful"], row["bank_paid"], row["not_received"], row["status"]) == (58, 54, 4, "PAID_LESS")
    assert ln.loc["C9", "status"] == "MATCH"
    # the slab-by-slab way would have said 9 unpaid (47 - 38) with another 3 'paid more'
    assert ur.summary(ln.reset_index())["unexplained"] == 4


def test_initial_deposit_fully_paid_across_slabs_is_not_unexplained():
    res = _res([
        {"csp_id": "C1", "transaction_type": "INITIAL DEPOSIT", "join_type": "ACC OPEN BELOW 100", "successful_transactions": 1, "report_base": 0},
        {"csp_id": "C1", "transaction_type": "INITIAL DEPOSIT", "join_type": "ACC OPEN 100 TO 499", "successful_transactions": 4, "report_base": 6},
    ])
    ln = ur.lines(res)
    assert ln.iloc[0]["status"] == "PAID_MORE" and ur.summary(ln)["unexplained"] == 0


def test_types_the_reconciliation_does_not_carry_are_counted_as_not_in_sbi_sheet():
    res = _res([{"csp_id": "C1", "transaction_type": "MONEY TRANSFER", "join_type": "MONEY TRANSFER", "successful_transactions": 10, "report_base": 10}])
    tx = pd.DataFrame({"csp_id": ["C1"] * 4, "transaction_type": ["MONEY TRANSFER", "CUSTOMER ENROLL FOR SSS", "CUSTOMER ENROLL FOR SSS", "CUSTOMER ENROLL FOR SSS"],
                       "status": ["Success"] * 4, "transaction_id": list("abcd"), "amount": [100] * 4,
                       "transaction_date": ["05-08-2026 10:00:00 AM"] * 4})
    extra = ur.not_compared(res, tx)
    assert extra.to_dict("records") == [{"csp_id": "C1", "transaction_type": "CUSTOMER ENROLL FOR SSS", "successful": 3}]
    rp = ur.build(res, extra)
    assert rp["summary"]["not_in_bank_sheet"] == 3 and rp["summary"]["unexplained"] == 0
    assert rp["summary"]["not_in_bank_sheet_types"] == ["CUSTOMER ENROLL FOR SSS"]
    assert rp["summary"]["transactions"] == 13


def test_product_table_adds_up_to_the_unexplained_lines():
    ln = ur.lines(_result())
    pt = ur.product_table(ln).set_index("transaction_type")
    s = ur.summary(ln)
    cmp_ = pt[pt["compared"]]
    assert int(cmp_["not_received"].sum()) == s["unexplained"]
    assert int(cmp_["repeats"].sum()) == int(ln.loc[~ln["status"].eq("NOT_IN_BANK_SHEET"), "repeats"].sum())
    assert int(cmp_["bank_paid_more"].sum()) == s["bank_paid_more"]
    mt = pt.loc["MONEY TRANSFER"]
    assert (mt["successful"], mt["repeats"], mt["payable"], mt["bank_paid"], mt["not_received"], mt["csps_short"]) == (120, 10, 110, 100, 10, 1)
    atm = pt.loc["ATM DEPOSIT"]
    assert (atm["not_received"], atm["csps_short"], atm["bank_paid"]) == (5, 1, 0)        # no bank line counts as bank paid 0
    assert pt.loc["AEPS ONUS WITHDRAWAL", "bank_paid_more"] == 2 and pt.loc["AEPS ONUS WITHDRAWAL", "net"] == -2
    ppf = pt.loc["PPF SSA TXN"]
    assert not ppf["compared"] and ppf["not_received"] == 0 and ppf["successful"] == 7


def test_product_table_is_in_the_report_and_the_workbook():
    rep = ur.build(_result())
    assert len(rep["product"]) == len(ur.product_table(rep["lines"]))
    wb = load_workbook(io.BytesIO(ur.to_xlsx(rep, None, "October 2026")))
    assert "6. Product wise difference" in wb.sheetnames
    q = wb["6. Product wise difference"]
    first = [q.cell(5, j).value for j in range(1, 10)]
    assert first[0] == "MONEY TRANSFER" and first[5] == 10        # sorted by NOT RECEIVED, largest first
    assert q.cell(4, 6).value.startswith("NOT RECEIVED")


def test_product_table_of_an_empty_month():
    assert ur.product_table(pd.DataFrame()).empty


def test_headline_has_the_same_totals_as_the_summary():
    res = _result()
    h = ur.headline(res)
    sm = ur.summary(ur.lines(res))
    assert h["unexplained_transactions"] == sm["unexplained"] == 15
    assert (h["unexplained_paid_less"], h["unexplained_paid_nothing"]) == (10, 5)
    assert h["unexplained_repeats"] == sm["repeats"]
    assert ur.headline(pd.DataFrame())["unexplained_transactions"] == 0


def test_saved_month_without_the_headline_gets_it_from_its_rows():
    from app.api import reconciliation_history as rh
    snap = {"summary": {"successful_transactions": 1}, "reconciliation_rows": _result().to_dict("records")}
    out = rh._with_unexplained_headline(snap)
    assert out["summary"]["unexplained_transactions"] == 15
    keep = {"summary": {"unexplained_transactions": 7}, "reconciliation_rows": _result().to_dict("records")}
    assert rh._with_unexplained_headline(keep)["summary"]["unexplained_transactions"] == 7     # never overwritten
    assert rh._with_unexplained_headline({"summary": {}}) == {"summary": {}}                  # summary-only months are left alone


def test_the_last_few_months_stay_calculated_and_a_new_month_does_not_throw_the_others_away(monkeypatch):
    """Opening Oct, Sep, Oct again must not recalculate Oct (the report needs the month's whole transaction file)."""
    from app.api import reconciliation as rr
    built = []
    real_build = ur.build
    monkeypatch.setattr(ur, "build", lambda res, nc=None: built.append(1) or real_build(res, nc))
    monkeypatch.setattr(ur, "not_compared", lambda res, tx: pd.DataFrame(columns=["csp_id", "transaction_type", "successful"]))
    def sources(period_key):
        return _result(), (lambda: (None, None, None)), ("saved", period_key, "v1"), period_key
    monkeypatch.setattr(rr, "_unexplained_sources", sources)
    rr._UNX_CACHE.clear()
    for key in ["2026-10", "2026-09", "2026-10", "2026-09", "2026-08"]:
        assert rr._unexplained_entry(key)["report"]["summary"]["unexplained"] == 15
    assert len(built) == 3                                   # one calculation per month
    assert len(rr._UNX_CACHE) == 3
    rr._unexplained_entry("2026-07")                         # a fourth month pushes out the least recently used one
    assert len(rr._UNX_CACHE) == 3 and ("saved", "2026-10", "v1") not in rr._UNX_CACHE
    rr._UNX_CACHE.clear()


def test_a_re_saved_month_is_calculated_again(monkeypatch):
    from app.api import reconciliation as rr
    built = []
    real_build = ur.build
    monkeypatch.setattr(ur, "build", lambda res, nc=None: built.append(1) or real_build(res, nc))
    monkeypatch.setattr(ur, "not_compared", lambda res, tx: pd.DataFrame(columns=["csp_id", "transaction_type", "successful"]))
    version = {"v": "a"}
    monkeypatch.setattr(rr, "_unexplained_sources", lambda k: (_result(), (lambda: (None, None, None)), ("saved", k, version["v"]), k))
    rr._UNX_CACHE.clear()
    rr._unexplained_entry("2026-10"); rr._unexplained_entry("2026-10")
    version["v"] = "b"                                        # the month was saved again: new archive fingerprint
    rr._unexplained_entry("2026-10")
    assert len(built) == 2
    rr._UNX_CACHE.clear()


def test_the_warm_up_after_a_save_does_not_run_inside_tests():
    from app.api import reconciliation as rr
    rr._UNX_CACHE.clear()
    rr._warm_unexplained("2026-10")                           # PYTEST_CURRENT_TEST is set: returns without starting a thread
    assert rr._UNX_CACHE == {}
