"""Repeat and Unexplained report: for every CSP x transaction type, how many of our successful transactions the bank
did not pay for, after leaving out the repeats (repeat_rule.py) that are not payable anyway.

Built from a stored reconciliation result (current workspace or a saved month), so it uses exactly the same type
mapping, repeat rule and bank counts as the rest of the app. The BC report has only counts per CSP and type (no
transaction reference), so the report says HOW MANY were not paid, never WHICH ones.

Line status (one line = CSP x our transaction type; the bank types it matches are added up, see lines()):
  PAID_LESS          the bank paid for fewer transactions than were payable   -> unexplained
  PAID_NOTHING       the bank report has no line for a mapped CSP + type       -> unexplained
  NOT_IN_BANK_SHEET  our type has no bank transaction type at all (e.g. PPF SSA TXN): kept OUT of unexplained
  PAID_MORE          the bank paid for more than were payable
  MATCH              counts agree (or every transaction of the line is a repeat)
Nothing here changes a commission figure or a reconciliation status.
"""
from __future__ import annotations

from io import BytesIO

import numpy as np
import pandas as pd

from .repeat_rule import CUSTOMER_COLUMN, repeat_day_groups

INCENTIVE_PREFIX = "ADDITIONAL INCENTIVE"
STATUS_LABEL = {
    "PAID_LESS": "Bank paid less",
    "PAID_NOTHING": "Bank paid nothing",
    "NOT_IN_BANK_SHEET": "Not in SBI sheet",
    "PAID_MORE": "Bank paid more",
    "MATCH": "Matched",
}
NOTE = ("The bank's commission report gives only a count per CSP and transaction type, with no transaction reference, "
        "so this shows HOW MANY transactions were not paid, not WHICH ones. Ask SBI for its paid-transaction list to "
        "name them.")


def _num(frame: pd.DataFrame, name: str) -> pd.Series:
    if name not in frame.columns:
        return pd.Series(np.nan, index=frame.index, dtype=float)
    return pd.to_numeric(frame[name], errors="coerce")


def _text(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip().str.upper().replace("", pd.NA)


def lines(result: pd.DataFrame | None, not_compared: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per CSP x our transaction type that has successful transactions.

    One of our types can match several bank types: INITIAL DEPOSIT is paid in four deposit-amount slabs (ACC OPEN WITH
    EKYC AND INIT DEP BELOW 100 / 100-499 / 500-999 / 1000 OR ABOVE). The bank puts an account in the slab of the
    deposit it sees, which is not always ours, so the slabs are added up: a CSP is short only when the bank paid fewer
    account openings in total. Comparing slab by slab would report as unpaid an account the bank paid in the next slab.
    Bank lines of a slab in which the CSP has none of our transactions (no type on that result row) still count.

    ``not_compared`` (csp_id, transaction_type, successful): successful transactions of types that the reconciliation
    does not compare with the bank at all (e.g. CUSTOMER ENROLL FOR SSS). They are listed as not in the SBI sheet."""
    cols = ["csp_id", "transaction_type", "bank_type", "successful", "repeats", "payable", "bank_paid",
            "not_received", "bank_paid_more", "status"]
    extra = None
    if not_compared is not None and not not_compared.empty:
        extra = pd.DataFrame({"csp_id": _text(not_compared["csp_id"]), "transaction_type": _text(not_compared["transaction_type"]),
                              "successful": pd.to_numeric(not_compared["successful"], errors="coerce").fillna(0)})
        extra = extra[extra["successful"].gt(0)].groupby(["csp_id", "transaction_type"], as_index=False)["successful"].sum()
        extra = extra.assign(bank_type=None, repeats=0, bank_paid=np.nan)
    if result is None or result.empty or "csp_id" not in result.columns:
        if extra is None:
            return pd.DataFrame(columns=cols)
        g = extra
    else:
        r = result.copy()
        sup = r["is_supplemental"].astype("boolean").fillna(False).astype(bool) if "is_supplemental" in r.columns \
            else pd.Series(False, index=r.index)
        jt = _text(r["join_type"]) if "join_type" in r.columns else pd.Series(pd.NA, index=r.index, dtype="string")
        tt = _text(r["transaction_type"]) if "transaction_type" in r.columns else pd.Series(pd.NA, index=r.index, dtype="string")
        incentive = jt.fillna("").str.startswith(INCENTIVE_PREFIX)
        n = _num(r, "successful_transactions").fillna(0)
        keep = ~sup & ~incentive
        # A bank-only row (no transaction of ours) has no type: take the type that bank type belongs to elsewhere.
        pairs = pd.DataFrame({"jt": jt[keep], "tt": tt[keep]}).dropna().drop_duplicates()
        owners = pairs.groupby("jt")["tt"].agg(lambda s: s.iloc[0] if len(s) == 1 else pd.NA)
        tt = tt.fillna(jt.map(owners))
        keep &= tt.notna()
        if not keep.any() and extra is None:
            return pd.DataFrame(columns=cols)
        base = pd.DataFrame({
            "csp_id": _text(r.loc[keep, "csp_id"]), "transaction_type": tt[keep], "bank_type": jt[keep],
            "successful": n[keep], "repeats": _num(r, "repeat_transactions").fillna(0)[keep],
            "bank_paid": _num(r, "report_base")[keep],
        })
        # Several result rows (e.g. one per commission rule) share one bank line: take its count once.
        per_bank = base.groupby(["csp_id", "transaction_type", "bank_type"], dropna=False, sort=False).agg(
            successful=("successful", "sum"), repeats=("repeats", "sum"), bank_paid=("bank_paid", "max")).reset_index()
        g = per_bank.groupby(["csp_id", "transaction_type"], sort=False).agg(
            successful=("successful", "sum"), repeats=("repeats", "sum"),
            bank_paid=("bank_paid", lambda s: s.sum(min_count=1)),
            bank_type=("bank_type", lambda s: " + ".join(sorted(s.dropna().astype(str).unique())) or None)).reset_index()
        if extra is not None:
            seen = set(zip(g["csp_id"], g["transaction_type"]))
            extra = extra[[k not in seen for k in zip(extra["csp_id"], extra["transaction_type"])]]
            if len(extra):
                g = pd.concat([g.astype(object), extra[g.columns].astype(object)], ignore_index=True).infer_objects()
    g = g[g["successful"].gt(0)].copy()
    if g.empty:
        return pd.DataFrame(columns=cols)
    g["payable"] = (g["successful"] - g["repeats"]).clip(lower=0)
    mapped = g["bank_type"].notna() & g["bank_type"].astype("string").ne("").fillna(False)
    has_bank = g["bank_paid"].notna()
    diff = g["payable"] - g["bank_paid"].fillna(0)
    status = np.select(
        [~mapped, mapped & ~has_bank & g["payable"].gt(0), mapped & has_bank & diff.gt(0), mapped & has_bank & diff.lt(0)],
        ["NOT_IN_BANK_SHEET", "PAID_NOTHING", "PAID_LESS", "PAID_MORE"], default="MATCH")
    g["status"] = status
    g["not_received"] = np.where(g["status"].eq("PAID_LESS"), diff,
                                 np.where(g["status"].eq("PAID_NOTHING"), g["payable"], 0)).astype(float)
    g["bank_paid_more"] = np.where(g["status"].eq("PAID_MORE"), -diff, 0).astype(float)
    for c in ("successful", "repeats", "payable", "not_received", "bank_paid_more"):
        g[c] = g[c].round().astype(int)
    g["bank_type"] = g["bank_type"].astype(object).where(mapped, None)
    return g.sort_values(["csp_id", "transaction_type", "bank_type"], na_position="last").reset_index(drop=True)[cols]


def csp_table(ln: pd.DataFrame) -> pd.DataFrame:
    """Per CSP: repeats, transactions the bank paid less / nothing for, and the not-in-SBI-sheet count."""
    cols = ["csp_id", "repeats", "paid_less", "paid_nothing", "unexplained", "not_in_bank_sheet"]
    if ln is None or ln.empty:
        return pd.DataFrame(columns=cols)
    t = ln.assign(
        paid_less=np.where(ln["status"].eq("PAID_LESS"), ln["not_received"], 0),
        paid_nothing=np.where(ln["status"].eq("PAID_NOTHING"), ln["not_received"], 0),
        not_in_bank_sheet=np.where(ln["status"].eq("NOT_IN_BANK_SHEET"), ln["successful"], 0),
    ).groupby("csp_id", as_index=False)[["repeats", "paid_less", "paid_nothing", "not_in_bank_sheet"]].sum()
    t["unexplained"] = t["paid_less"] + t["paid_nothing"]
    t = t[(t[["repeats", "unexplained", "not_in_bank_sheet"]] > 0).any(axis=1)]
    return t.sort_values(["unexplained", "repeats", "csp_id"], ascending=[False, False, True]).reset_index(drop=True)[cols]


def product_table(ln: pd.DataFrame) -> pd.DataFrame:
    """Per product: transactions done, repeats, commission due, what the bank paid, how many were NOT RECEIVED (bank paid
    less or nothing, per CSP) and how many the bank paid MORE for. Products the SBI sheet does not list are kept below,
    with no bank figures. The same numbers as the Unexplained lines, so the product totals always add up to them."""
    cols = ["transaction_type", "compared", "successful", "repeats", "payable", "bank_paid", "not_received",
            "bank_paid_more", "net", "csps_short"]
    if ln is None or ln.empty:
        return pd.DataFrame(columns=cols)
    comp = ~ln["status"].eq("NOT_IN_BANK_SHEET")
    short = ln["status"].isin(["PAID_LESS", "PAID_NOTHING"])
    t = ln.assign(compared=comp, _short=short.astype(int),
                  bank_paid=pd.to_numeric(ln["bank_paid"], errors="coerce").fillna(0)).groupby("transaction_type", as_index=False).agg(
        compared=("compared", "first"), successful=("successful", "sum"), repeats=("repeats", "sum"), payable=("payable", "sum"),
        bank_paid=("bank_paid", "sum"), not_received=("not_received", "sum"), bank_paid_more=("bank_paid_more", "sum"),
        csps_short=("_short", "sum"))
    t.loc[~t["compared"], ["bank_paid", "not_received", "bank_paid_more", "csps_short"]] = 0
    t["net"] = (t["payable"] - t["bank_paid"]).where(t["compared"], 0)
    for c in ("successful", "repeats", "payable", "bank_paid", "not_received", "bank_paid_more", "net", "csps_short"):
        t[c] = t[c].round().astype(int)
    t = t.sort_values(["compared", "not_received", "successful"], ascending=[False, False, False])
    return t.reset_index(drop=True)[cols]


def summary(ln: pd.DataFrame) -> dict:
    if ln is None or ln.empty:
        return {"transactions": 0, "repeats": 0, "payable": 0, "unexplained": 0, "paid_less": 0, "paid_nothing": 0,
                "not_in_bank_sheet": 0, "bank_paid_more": 0, "unexplained_lines": 0, "unexplained_csps": 0,
                "not_in_bank_sheet_types": []}
    unx = ln["status"].isin(["PAID_LESS", "PAID_NOTHING"])
    nib = ln["status"].eq("NOT_IN_BANK_SHEET")
    less = int(ln.loc[ln["status"].eq("PAID_LESS"), "not_received"].sum())
    nothing = int(ln.loc[ln["status"].eq("PAID_NOTHING"), "not_received"].sum())
    return {
        "transactions": int(ln["successful"].sum()), "repeats": int(ln["repeats"].sum()),
        "payable": int(ln["payable"].sum()), "unexplained": less + nothing, "paid_less": less, "paid_nothing": nothing,
        "not_in_bank_sheet": int(ln.loc[nib, "successful"].sum()), "bank_paid_more": int(ln["bank_paid_more"].sum()),
        "unexplained_lines": int(unx.sum()), "unexplained_csps": int(ln.loc[unx, "csp_id"].nunique()),
        "not_in_bank_sheet_types": sorted(ln.loc[nib, "transaction_type"].dropna().astype(str).unique().tolist()),
    }


def headline(result: pd.DataFrame | None) -> dict:
    """The Repeat and Unexplained totals for a reconciliation result, under the names the summary carries them by, so
    the Reconciliation page can show the same numbers as the Repeat and Unexplained page and the workbook."""
    s = summary(lines(result)) if result is not None and not result.empty else summary(None)
    return {"unexplained_transactions": s["unexplained"], "unexplained_paid_less": s["paid_less"],
            "unexplained_paid_nothing": s["paid_nothing"], "unexplained_repeats": s["repeats"],
            "unexplained_bank_paid_more": s["bank_paid_more"], "unexplained_lines": s["unexplained_lines"]}


def not_compared(result: pd.DataFrame | None, tx: pd.DataFrame | None) -> pd.DataFrame:
    """Successful transactions per CSP of the types that the reconciliation result does not carry at all (for example
    CUSTOMER ENROLL FOR SSS, which only feeds the PMJJBY/PMSBY rules). Without them the report's 'transactions done'
    would be lower than the transaction file."""
    cols = ["csp_id", "transaction_type", "successful"]
    if tx is None or tx.empty or "transaction_type" not in tx.columns or "csp_id" not in tx.columns:
        return pd.DataFrame(columns=cols)
    from .reconciliation_engine import norm
    from .transaction_processor import get_successful_transactions
    s = get_successful_transactions(tx)
    s = pd.DataFrame({"csp_id": s["csp_id"].map(norm), "transaction_type": s["transaction_type"].map(norm)})
    have = set()
    if result is not None and not result.empty and "transaction_type" in result.columns:
        sup = result["is_supplemental"].astype("boolean").fillna(False).astype(bool) if "is_supplemental" in result.columns \
            else pd.Series(False, index=result.index)
        n = _num(result, "successful_transactions").fillna(0)
        have = set(_text(result.loc[~sup & n.gt(0), "transaction_type"]).dropna())
    s = s[s["transaction_type"].notna() & ~s["transaction_type"].isin(have)]
    if s.empty:
        return pd.DataFrame(columns=cols)
    return s.groupby(["csp_id", "transaction_type"]).size().rename("successful").reset_index()[cols]


def build(result: pd.DataFrame | None, not_compared_rows: pd.DataFrame | None = None) -> dict:
    ln = lines(result, not_compared_rows)
    return {"summary": summary(ln), "lines": ln, "csp": csp_table(ln), "product": product_table(ln), "note": NOTE}


def repeat_list(tx: pd.DataFrame | None, cm: pd.DataFrame | None, rules: pd.DataFrame | None, with_geography=None) -> pd.DataFrame:
    """Every transaction of a customer-day that has repeats, exactly as the reconciliation treats it: the first one
    (commission paid) and its repeats (no commission). A day above the rate table's limit is a repeat day too."""
    cols = ["group_no", "csp_id", "transaction_type", "role", "repeat", "customer_account", "transaction_date",
            "transaction_id", "amount", "day_amount", "day_count"]
    if tx is None or tx.empty:
        return pd.DataFrame(columns=cols)
    from .reconciliation_engine import norm
    from .transaction_processor import get_successful_transactions
    from .time_reconciliation import _map_tx, _price_with_repeats
    from .number_parser import parse_date_series, parse_numeric_series
    t = get_successful_transactions(tx).copy()
    t["csp_id"] = t["csp_id"].map(norm)
    t["transaction_type"] = t["transaction_type"].map(norm)
    t["amount"] = parse_numeric_series(t["amount"])
    t["transaction_date"] = parse_date_series(t["transaction_date"])
    rg = repeat_day_groups(t)
    in_group = rg["day_group"].ge(0)
    if not in_group.any():
        return pd.DataFrame(columns=cols)
    sub = t[in_group].copy()
    # Carried as columns, not by index: attaching geography is a merge, which renumbers the rows.
    sub["repeat_not_payable"] = rg.loc[in_group, "repeat"].astype(int).to_numpy()
    sub["repeat_day_amount"] = rg.loc[in_group, "day_amount"].to_numpy()
    sub["repeat_day_group"] = rg.loc[in_group, "day_group"].to_numpy()
    # Pricing replaces the first transaction's amount with the day's total, so the real amount is kept apart.
    sub["_own_amount"] = sub["amount"].to_numpy()
    if with_geography is not None:
        sub = with_geography(sub)
    sub = _map_tx(sub, cm if cm is not None else pd.DataFrame(columns=["csp_id", "transaction_type"]), rules)
    mapped = sub[sub["join_type"].notna()].copy()
    if mapped.empty:
        return pd.DataFrame(columns=cols)
    priced = _price_with_repeats(mapped, rules)
    keep_groups = set(priced.loc[priced["repeat_not_payable"].eq(1), "repeat_day_group"])
    out = priced[priced["repeat_day_group"].isin(keep_groups)].copy()
    if out.empty:
        return pd.DataFrame(columns=cols)
    side = out["transaction_type"].map(CUSTOMER_COLUMN)
    acct = pd.Series(pd.NA, index=out.index, dtype="string")
    for s, col in (("from", "from_account"), ("to", "to_account")):
        if col in out.columns:
            acct = acct.mask(side.eq(s), out[col].astype("string"))
    out["customer_account"] = acct
    out = out.sort_values(["csp_id", "transaction_type", "repeat_day_group", "transaction_date"], kind="mergesort")
    order = {g: i + 1 for i, g in enumerate(out["repeat_day_group"].drop_duplicates())}
    out["group_no"] = out["repeat_day_group"].map(order).astype(int)
    out["repeat"] = out["repeat_not_payable"].eq(1)
    out["role"] = np.where(out["repeat"], "REPEAT (no commission)", "First (commission paid)")
    out["amount"] = pd.to_numeric(out["_own_amount"], errors="coerce")
    out["day_amount"] = out.groupby("repeat_day_group")["amount"].transform("sum")
    out["day_count"] = out.groupby("repeat_day_group")["amount"].transform("size").astype(int)
    if "transaction_id" not in out.columns:
        out["transaction_id"] = None
    return out.reset_index(drop=True)[cols]


def _style_head(ws, row, headers, widths):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    for j, (h, w) in enumerate(zip(headers, widths), 1):
        c = ws.cell(row, j, h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.row_dimensions[row].height = 36


def _safe(v):
    """Text that a spreadsheet could read as a formula gets a leading apostrophe."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@"):
        return "'" + v
    return v


def to_xlsx(report: dict, repeats: pd.DataFrame | None, period_label: str) -> bytes:
    """The sheets of the hand-made monthly workbook: explanation, CSP wise, repeat transactions, unexplained lines,
    the types not in the SBI sheet and the product wise difference."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    s, ln, csp = report["summary"], report["lines"], report["csp"]
    bold = Font(bold=True)
    orange, red, dred = (PatternFill("solid", fgColor=c) for c in ("FFC000", "F4B0B0", "E06666"))
    wb = Workbook()
    a = wb.active
    a.title = "1. Explanation"
    a["A1"] = f"{period_label} - Repeat and Unexplained"
    a["A1"].font = Font(bold=True, size=15, color="1F4E78")
    rows = [
        (3, "Transactions done (Success)", s["transactions"], ""),
        (5, "1) REPEAT", s["repeats"], "The same customer did several transactions at the same CSP, for the same product, on "
            "the same day. The 2nd, 3rd... transactions get NO separate commission. This is correct - not a problem."),
        (7, "2) UNEXPLAINED", s["unexplained"], "Commission was due on these, but the bank did not pay it. This is what we need to investigate."),
        (8, "     of which: bank paid less", s["paid_less"], "For this CSP + product the bank paid some commission, but for fewer transactions"),
        (9, "     of which: bank paid nothing", s["paid_nothing"], "The bank report has no entry at all for this CSP + product"),
    ]
    for r, label, value, text in rows:
        a.cell(r, 1, label).font = bold
        c = a.cell(r, 2, value)
        c.font = Font(bold=True, size=13)
        c.number_format = "#,##0"
        a.cell(r, 3, text)
    for r, fill in ((5, orange), (7, red)):
        a.cell(r, 1).fill = fill
        a.cell(r, 2).fill = fill
    a["A11"] = "Quick calculation:"
    a["A11"].font = bold
    a["A12"] = (f"{s['transactions']:,} done  -  {s['repeats']:,} repeat  =  {s['payable']:,} on which commission is due.  "
                f"{s['unexplained']:,} not received (bank paid extra on {s['bank_paid_more']:,} elsewhere).")
    types = ", ".join(s["not_in_bank_sheet_types"]) or "none"
    a["A14"] = "Sheets that follow:"
    a["A14"].font = bold
    a["A15"] = "2. CSP wise  -  repeat and unexplained count for each CSP (easiest view)"
    a["A16"] = "3. Repeat transactions  -  every repeat transaction one by one (orange = repeat)"
    a["A17"] = "4. Unexplained  -  how many were not received for each CSP + product"
    a["A18"] = (f"5. Not in SBI sheet  -  {types} ({s['not_in_bank_sheet']:,} transactions; the SBI sheet has no line for "
                "these, so they are kept OUT of Unexplained)")
    a["A19"] = "6. Product wise difference  -  per product: done, repeat, due, bank paid, NOT RECEIVED, bank paid more"
    a["A20"] = "Note: " + NOTE
    a["A20"].font = Font(italic=True, color="C00000")
    a.column_dimensions["A"].width = 40
    a.column_dimensions["B"].width = 12
    a.column_dimensions["C"].width = 110

    c = wb.create_sheet("2. CSP wise")
    c["A1"] = "Repeat and Unexplained count for each CSP"
    c["A1"].font = Font(bold=True, size=13, color="1F4E78")
    _style_head(c, 3, ["CSP ID", "Repeat transactions", "Unexplained (bank paid less)", "Bank paid nothing",
                       "Total NOT RECEIVED (unexplained)", "Not in SBI sheet"], [14, 16, 20, 16, 18, 16])
    r = 3
    for r, x in enumerate(csp.itertuples(index=False), 4):
        vals = [x.csp_id, int(x.repeats), int(x.paid_less), int(x.paid_nothing), int(x.unexplained), int(x.not_in_bank_sheet)]
        for j, v in enumerate(vals, 1):
            cell = c.cell(r, j, _safe(v))
            if j == 2 and v:
                cell.fill = orange
            if j == 5 and v:
                cell.fill = red
                cell.font = bold
    t = r + 1
    c.cell(t, 1, "TOTAL").font = bold
    for j in range(2, 7):
        col = chr(64 + j)
        c.cell(t, j, f"=SUM({col}4:{col}{t - 1})" if t > 4 else 0).font = bold
    c.freeze_panes = "B4"
    if t > 4:
        c.auto_filter.ref = f"A3:F{t - 1}"

    w = wb.create_sheet("3. Repeat transactions")
    w["A1"] = "REPEAT transactions - one by one"
    w["A1"].font = Font(bold=True, size=13, color="1F4E78")
    w["A2"] = (f"Orange = REPEAT ({s['repeats']:,}). In each group the first transaction (commission paid) is on top, "
               "its repeats (no commission) below it.")
    w["A2"].font = Font(italic=True, color="595959")
    _style_head(w, 4, ["CSP ID", "Product", "Group no.", "Which one is this", "Customer account", "Date", "Time",
                       "Reference Number", "Amount (Rs)", "Total amount that day", "Times done that day"],
                [12, 26, 10, 24, 18, 12, 12, 24, 12, 16, 14])
    rp = repeats if repeats is not None else pd.DataFrame()
    if rp.empty:
        w["A5"] = "Repeat transactions are not available for this month (its transaction file is not stored)."
    for r, x in enumerate(rp.itertuples(index=False), 5):
        when = pd.Timestamp(x.transaction_date) if pd.notna(x.transaction_date) else None
        vals = [x.csp_id, x.transaction_type, int(x.group_no), x.role,
                None if pd.isna(x.customer_account) else str(x.customer_account),
                when.strftime("%d-%m-%Y") if when is not None else None, when.strftime("%I:%M:%S %p") if when is not None else None,
                None if x.transaction_id is None or pd.isna(x.transaction_id) else str(x.transaction_id),
                None if pd.isna(x.amount) else float(x.amount), None if pd.isna(x.day_amount) else float(x.day_amount),
                int(x.day_count)]
        for j, v in enumerate(vals, 1):
            cell = w.cell(r, j, _safe(v))
            if x.repeat:
                cell.fill = orange
    w.freeze_panes = "A5"
    if len(rp):
        w.auto_filter.ref = f"A4:K{4 + len(rp)}"

    u = wb.create_sheet("4. Unexplained")
    u["A1"] = "UNEXPLAINED - how many transactions got no commission, per CSP + product"
    u["A1"].font = Font(bold=True, size=13, color="1F4E78")
    u["A2"] = f"Total not received: {s['unexplained']:,}.  Red = bank paid less.  Dark red = bank paid nothing."
    u["A2"].font = Font(italic=True, color="595959")
    _style_head(u, 4, ["CSP ID", "Product", "Bank transaction type", "Transactions done", "Repeat (not payable)",
                       "Commission was due on", "Bank paid on", "NOT RECEIVED", "What happened"],
                [12, 28, 30, 12, 14, 16, 12, 14, 22])
    un = ln[ln["status"].isin(["PAID_LESS", "PAID_NOTHING"])]
    for r, x in enumerate(un.itertuples(index=False), 5):
        nothing = x.status == "PAID_NOTHING"
        vals = [x.csp_id, x.transaction_type, x.bank_type, int(x.successful), int(x.repeats), int(x.payable),
                0 if pd.isna(x.bank_paid) else int(x.bank_paid), int(x.not_received), STATUS_LABEL[x.status]]
        for j, v in enumerate(vals, 1):
            cell = u.cell(r, j, _safe(v))
            if j in (8, 9):
                cell.fill = dred if nothing else red
                cell.font = bold
    u.freeze_panes = "C5"
    if len(un):
        u.auto_filter.ref = f"A4:I{4 + len(un)}"

    n = wb.create_sheet("5. Not in SBI sheet")
    n["A1"] = "Products that SBI's commission sheet does not list at all (kept out of Unexplained)"
    n["A1"].font = Font(bold=True, size=13, color="1F4E78")
    n["A2"] = (f"Total transactions: {s['not_in_bank_sheet']:,}.  The bank report has no line for these products, so we "
               "cannot say whether commission was paid.")
    n["A2"].font = Font(italic=True, color="595959")
    _style_head(n, 4, ["CSP ID", "Product", "Transactions done", "Repeat (not payable)", "Commission was due on"], [12, 30, 14, 14, 16])
    nib = ln[ln["status"].eq("NOT_IN_BANK_SHEET")].sort_values(["transaction_type", "csp_id"])
    r = 4
    for r, x in enumerate(nib.itertuples(index=False), 5):
        for j, v in enumerate([x.csp_id, x.transaction_type, int(x.successful), int(x.repeats), int(x.payable)], 1):
            n.cell(r, j, _safe(v))
    t = r + 1
    n.cell(t, 1, "TOTAL").font = bold
    for j in (3, 4, 5):
        col = chr(64 + j)
        n.cell(t, j, f"=SUM({col}5:{col}{t - 1})" if t > 5 else 0).font = bold
    n.freeze_panes = "A5"

    pr = report.get("product")
    if pr is not None and len(pr):
        q = wb.create_sheet("6. Product wise difference")
        q["A1"] = f"PRODUCT WISE DIFFERENCE - {period_label}"
        q["A1"].font = Font(bold=True, size=13, color="1F4E78")
        q["A2"] = ("NOT RECEIVED = for each CSP, commission due minus what the bank paid, where the bank paid less (or nothing). "
                   "Bank paid MORE is counted separately and does not reduce NOT RECEIVED.")
        q["A2"].font = Font(italic=True, color="595959")
        _style_head(q, 4, ["Product", "Transactions done", "Repeat (not payable)", "Commission due on", "Bank paid on",
                           "NOT RECEIVED (bank paid less)", "Bank paid MORE", "Net (due - bank paid)", "CSPs short"],
                    [30, 14, 14, 14, 14, 18, 14, 16, 12])
        cmpd = pr[pr["compared"]]
        r = 4
        for r, x in enumerate(cmpd.itertuples(index=False), 5):
            vals = [x.transaction_type, int(x.successful), int(x.repeats), int(x.payable), int(x.bank_paid),
                    int(x.not_received), int(x.bank_paid_more), f"=D{r}-E{r}", int(x.csps_short)]
            for j, v in enumerate(vals, 1):
                cell = q.cell(r, j, _safe(v))
                if j == 6 and x.not_received:
                    cell.fill = red
                    cell.font = bold
        t = r + 1
        q.cell(t, 1, "TOTAL").font = bold
        for j in range(2, 10):
            col = chr(64 + j)
            q.cell(t, j, f"=SUM({col}5:{col}{t - 1})" if t > 5 else 0).font = bold
        nc = pr[~pr["compared"]]
        if len(nc):
            q.cell(t + 3, 1, "Not compared with the bank (product is not in SBI's commission sheet)").font = bold
            _style_head(q, t + 4, ["Product", "Transactions done", "Repeat (not payable)", "Commission due on"], [30, 14, 14, 14])
            for r2, x in enumerate(nc.itertuples(index=False), t + 5):
                for j, v in enumerate([x.transaction_type, int(x.successful), int(x.repeats), int(x.payable)], 1):
                    q.cell(r2, j, _safe(v))
        q.freeze_panes = "B5"

    out = BytesIO()
    wb.save(out)
    return out.getvalue()
