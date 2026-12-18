"""Atal Pension Yojana (APY) commission: quarterly enrolment sheet against what the bank paid.

How the bank pays APY (confirmed by the business, December 2026): the commission arrives ONCE A QUARTER, in the month after the
quarter ends, for the enrolments of the three months before it (August-October enrolments are paid in the November BC report).
The Aug/Sep/Oct BC reports therefore carry no APY row at all, and the November report carries the whole quarter. APY has
no transaction-file line, so the only count we can compare with is the CSP-wise enrolment sheet.

Rule used here (SBI_Expected_Commission_Rule.xlsx, "Social Security / APY, age 18 to 40, quarterly"):
* expected commission = enrolments achieved in the quarter x Rs 60.
  The rule workbook says "Rs 60 to Rs 75" without saying which amount applies; every APY row of the first paid quarter was
  exactly Rs 60 per enrolment, so Rs 60 is used and the rate is shown on screen. It is one constant (APY_RATE) to change once SBI
  states the rule.
* "APY RECOVERY" rows are clawbacks of earlier payments. They are shown separately and are NOT netted against this quarter's
  enrolments (they belong to earlier enrolments), but the net paid total includes them.

Nothing here decides whether an enrolment is valid for SBI (age 18-40, first premium debited, not rejected). The sheet's
"achieved" figure is the business's own count, so a difference is "to be explained by SBI", not proof of a short payment.
"""
from __future__ import annotations

import re

import pandas as pd

from app.services.loan_lead_reconciliation import infer_periods

APY_RATE = 60.0          # lowest rate of the SBI band; expected commission is calculated at this rate
APY_RATE_MAX = 75.0      # highest rate of the SBI band "Rs. 60/- to Rs. 75/-" (age 18 to 40, quarterly)
APY_TYPE = "APY"
APY_RECOVERY_TYPE = "APY RECOVERY"
RULE_ID = "SBI-APY-QUARTERLY-001"
PARSER_VERSION = "apy-quarterly-v1"
CSP_RE = re.compile(r"^1A85\d{4}$")
TOLERANCE = 0.011

_MONTHS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8, "SEP": 9, "SEPT": 9,
           "OCT": 10, "NOV": 11, "DEC": 12}
_MONTH_NAMES = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
STORED_COLUMNS = ["period", "csp_id", "csp_name", "apy_target", "apy_achieved", "source_file"]


def _norm(value) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def _period_from_header(header: str):
    """'APY Achieved Aug'26' / 'apy achieved aug 2026' -> '2026-08', else None."""
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sept|sep|oct|nov|dec)[a-z]*\s*(20\d{2}|\d{2})\b", _norm(header))
    if not m:
        return None
    year = int(m.group(2))
    year += 2000 if year < 100 else 0
    return f"{year:04d}-{_MONTHS[m.group(1).upper()]:02d}"


def month_label(period: str) -> str:
    y, m = str(period).split("-")
    return f"{_MONTH_NAMES[int(m)]} {y}"


def next_month(period: str) -> str:
    y, m = (int(x) for x in str(period).split("-"))
    return f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"


def parse_apy_sheet(raw: pd.DataFrame, filename: str = "") -> tuple[pd.DataFrame, dict]:
    """Wide sheet (one row per CSP, APY Target/Achieved per month) -> long rows (period, csp_id, target, achieved).

    Raises ValueError with a message the uploader can act on. Returns (rows, info).
    """
    if raw is None or raw.empty:
        raise ValueError("The APY sheet is empty.")
    cols = {c: _norm(c) for c in raw.columns}
    csp_col = next((c for c, n in cols.items() if n in {"csp code", "csp id", "csp code new", "csp"}), None)
    if csp_col is None:
        raise ValueError("The APY sheet needs a CSP Code (or CSP ID) column.")
    name_col = next((c for c, n in cols.items() if n in {"csp name", "name"}), None)
    achieved = {}
    target = {}
    for c, n in cols.items():
        period = _period_from_header(c)
        if not period:
            continue
        if "target" in n:
            target[period] = c
        elif not n.startswith("total"):
            # "APY Achieved Aug'26", "APY Aug'26" ... every other month column is the achieved (actual) count
            achieved[period] = c
    if not achieved:
        raise ValueError("The APY sheet needs one achieved column per month (for example 'APY Aug'26' or 'APY Achieved Aug'26').")
    total_col = next((c for c, n in cols.items() if n.startswith("total")), None)

    df = raw.copy()
    df["_csp"] = df[csp_col].astype("string").str.strip().str.upper()
    label = df["_csp"].fillna("")
    footer = label.isin({"TOTAL", "GRAND TOTAL", "SUBTOTAL", "OVERALL TOTAL"}) | (label.eq("") & df[list(achieved.values())].isna().all(axis=1))
    df = df.loc[~footer].copy()
    bad_id = ~df["_csp"].fillna("").str.match(CSP_RE)
    if bad_id.any():
        raise ValueError(f"Invalid CSP ID(s) (official 1A85xxxx IDs required): {df.loc[bad_id, '_csp'].astype(str).head(8).tolist()}")
    dup = df["_csp"].duplicated(keep=False)
    if dup.any():
        raise ValueError(f"The APY sheet contains duplicate CSP IDs; resolve duplicate rows before upload: {sorted(df.loc[dup, '_csp'].unique().tolist())[:10]}")

    blanks = 0
    rows = []
    periods = sorted(achieved)
    for period in periods:
        a_raw = df[achieved[period]]
        a = pd.to_numeric(a_raw, errors="coerce")
        unreadable = a_raw.notna() & a.isna()
        if unreadable.any():
            raise ValueError(f"APY Achieved {month_label(period)} has non-numeric values for: {df.loc[unreadable, '_csp'].head(8).tolist()}")
        known = a.dropna()
        if ((known < 0) | (known % 1 != 0)).any():
            raise ValueError(f"APY Achieved {month_label(period)} must be a non-negative whole number of enrolments.")
        blanks += int(a.isna().sum())
        t = pd.to_numeric(df[target[period]], errors="coerce") if period in target else pd.Series(pd.NA, index=df.index, dtype="Float64")
        rows.append(pd.DataFrame({
            "period": period, "csp_id": df["_csp"].values,
            "csp_name": (df[name_col].astype("string").str.strip().fillna("").values if name_col else ""),
            "apy_target": t.values, "apy_achieved": a.fillna(0).astype(int).values}))
    out = pd.concat(rows, ignore_index=True)
    out["source_file"] = filename

    warnings = []
    if total_col is not None:
        stated = pd.to_numeric(df[total_col], errors="coerce").fillna(0).astype(int).values
        computed = out.groupby("csp_id", sort=False)["apy_achieved"].sum().reindex(df["_csp"].values).values
        wrong = stated != computed
        if wrong.any():
            raise ValueError("'Total APY Achieved' does not equal the sum of the months for: "
                             f"{df.loc[wrong, '_csp'].head(8).tolist()}. Correct the sheet before upload.")
    if blanks:
        warnings.append(f"{blanks} blank 'APY Achieved' cell(s) were read as 0 enrolments.")
    if len(periods) != 3:
        warnings.append(f"APY is paid per quarter (3 months) but this sheet has {len(periods)} month(s): {', '.join(month_label(p) for p in periods)}.")
    expected = [periods[0]]
    while len(expected) < len(periods):
        expected.append(next_month(expected[-1]))
    if expected != periods:
        warnings.append("The months in this sheet are not consecutive.")
    info = {"periods": periods, "csp_count": int(df["_csp"].nunique()), "achieved_total": int(out["apy_achieved"].sum()),
            "achieved_by_period": {p: int(out.loc[out.period == p, "apy_achieved"].sum()) for p in periods},
            "payment_period": next_month(periods[-1]), "warnings": warnings,
            "rows_without_target": int(df[[target[p] for p in periods if p in target]].isna().all(axis=1).sum()) if target else int(len(df))}
    return out[STORED_COLUMNS], info


def _bc_periods(commission_meta) -> list[str]:
    found: list[str] = []
    meta = commission_meta or {}
    for key in ("period_start", "period_end"):
        if meta.get(key):
            found.extend(infer_periods(meta[key]))
    found.extend(infer_periods(meta.get("filename", "")))
    return sorted(set(found))


def _status(row) -> str:
    expected, paid, recovery = row["expected_commission"], row["bc_commission"], row["recovery_commission"]
    if expected == 0 and paid == 0:
        return "Recovery Only" if recovery != 0 else "No Activity"
    if expected == 0:
        return "BC ONLY"
    if paid == 0:
        return "Not Paid"
    if abs(paid - expected) < TOLERANCE:
        return "Matched"
    return "Short Paid" if paid < expected else "Excess Paid"


def build_reconciliation(source: pd.DataFrame, commission: pd.DataFrame, commission_meta=None) -> dict:
    """Quarter enrolments x Rs 60 against the APY and APY RECOVERY rows of the BC report that pays that quarter."""
    base = {"rule_id": RULE_ID, "rule": {"rate_per_enrolment": APY_RATE, "rate_max_per_enrolment": APY_RATE_MAX, "age": "18 to 40 years", "cycle": "Quarterly", "paid_in": "the month after the quarter ends"}}
    if source is None or source.empty:
        return {**base, "available": False, "status": "SOURCE_MISSING", "message": "Upload the quarterly APY enrolment sheet.", "rows": [], "match_rows": []}
    src = source.copy()
    src["csp_id"] = src["csp_id"].astype(str).str.strip().str.upper()
    src["apy_achieved"] = pd.to_numeric(src["apy_achieved"], errors="coerce").fillna(0)
    periods = sorted(src["period"].dropna().astype(str).unique().tolist())
    payment_period = next_month(periods[-1])
    quarter = f"{month_label(periods[0])} - {month_label(periods[-1])}" if len(periods) > 1 else month_label(periods[0])
    base.update({"periods": periods, "quarter_label": quarter, "payment_period": payment_period, "payment_label": month_label(payment_period)})

    if commission is None or commission.empty or not {"csp_id", "transaction_type", "actual_commission"}.issubset(commission.columns):
        return {**base, "available": False, "status": "BC_REPORT_MISSING", "rows": [], "match_rows": [],
                "message": f"Upload the BC commission report of {month_label(payment_period)}: it is the report that pays APY for {quarter}."}
    bc_periods = _bc_periods(commission_meta)
    if not bc_periods:
        return {**base, "available": False, "status": "PERIOD_UNVERIFIED", "rows": [], "match_rows": [],
                "message": "The month of the BC report could not be read from its file name or dates, so the quarter cannot be matched."}
    if payment_period not in bc_periods:
        types = commission["transaction_type"].astype(str).str.strip().str.upper()
        amounts = pd.to_numeric(commission["actual_commission"], errors="coerce").fillna(0)
        loaded = ", ".join(month_label(p) for p in bc_periods)
        if not (types.isin([APY_TYPE, APY_RECOVERY_TYPE]) & amounts.ne(0)).any():
            # APY is paid once a quarter: in the other two months the bank has no APY line, so nothing is due and nothing is wrong.
            return {**base, "available": False, "status": "NOT_DUE", "rows": [], "match_rows": [],
                    "message": (f"APY is paid once a quarter and the {loaded} BC report has no APY line, so nothing is due this month. "
                                f"The sheet loaded ({quarter}) is compared with the {month_label(payment_period)} BC report.")}
        return {**base, "available": False, "status": "PERIOD_MISMATCH", "rows": [], "match_rows": [],
                "message": (f"The {loaded} BC report has APY lines, but the sheet loaded covers {quarter}, which is paid in the "
                            f"{month_label(payment_period)} BC report. Upload the enrolment sheet of the quarter paid in {loaded}. "
                            "Nothing was compared.")}

    bc = commission.copy()
    bc["csp_id"] = bc["csp_id"].astype(str).str.strip().str.upper()
    bc["_type"] = bc["transaction_type"].astype(str).str.strip().str.upper()
    bc["_paid"] = pd.to_numeric(bc["actual_commission"], errors="coerce")
    bc["_units"] = pd.to_numeric(bc["report_base"], errors="coerce") if "report_base" in bc.columns else pd.NA
    paid = bc[bc["_type"].eq(APY_TYPE)].groupby("csp_id").agg(bc_count=("_units", lambda v: pd.to_numeric(v, errors="coerce").sum()),
                                                              bc_commission=("_paid", "sum"))
    rec = bc[bc["_type"].eq(APY_RECOVERY_TYPE)].groupby("csp_id").agg(recovery_count=("_units", lambda v: pd.to_numeric(v, errors="coerce").sum()),
                                                                       recovery_commission=("_paid", "sum"))
    mine = src.groupby("csp_id").agg(csp_name=("csp_name", "first"), apy_achieved=("apy_achieved", "sum"),
                                     apy_target=("apy_target", lambda v: pd.to_numeric(v, errors="coerce").sum(min_count=1)))
    for p in periods:
        mine[f"achieved_{p}"] = src[src.period == p].set_index("csp_id")["apy_achieved"]
    out = mine.join(paid, how="outer").join(rec, how="outer")
    for c in ("apy_achieved", "bc_count", "bc_commission", "recovery_count", "recovery_commission"):
        out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)
    for p in periods:
        out[f"achieved_{p}"] = pd.to_numeric(out[f"achieved_{p}"], errors="coerce").fillna(0).astype(int)
    out["csp_name"] = out["csp_name"].fillna("")
    out["csp_in_sheet"] = out.index.isin(src["csp_id"])
    if "csp_name" in bc.columns:
        names = bc.drop_duplicates("csp_id").set_index("csp_id")["csp_name"] if "csp_name" in bc.columns else None
        out["csp_name"] = out["csp_name"].where(out["csp_name"].astype(str).str.len() > 0, out.index.to_series().map(names).fillna(""))
    out["expected_commission"] = (out["apy_achieved"] * APY_RATE).round(2)
    out["count_difference_bc_minus_sheet"] = out["bc_count"] - out["apy_achieved"]
    out["difference_bank_minus_expected"] = (out["bc_commission"] - out["expected_commission"]).round(2)
    out["expected_commission_max"] = (out["apy_achieved"] * APY_RATE_MAX).round(2)
    out["paid_rate"] = (out["bc_commission"] / out["bc_count"].where(out["bc_count"] != 0)).round(2)
    out["rate_in_band"] = out["paid_rate"].isna() | ((out["paid_rate"] >= APY_RATE - 0.01) & (out["paid_rate"] <= APY_RATE_MAX + 0.01))
    out["net_paid"] = (out["bc_commission"] + out["recovery_commission"]).round(2)
    out["status"] = out.apply(_status, axis=1)
    out = out[out["status"] != "No Activity"].reset_index().rename(columns={"index": "csp_id"})
    out["variance"] = out["difference_bank_minus_expected"]
    out = out.reindex(out["difference_bank_minus_expected"].abs().sort_values(ascending=False, kind="stable").index)
    count = lambda s: int((out["status"] == s).sum())
    short = out[out["status"].isin(["Short Paid", "Not Paid"])]
    over = out[out["status"].eq("Excess Paid")]
    rec_rows = out[out["recovery_count"] != 0]
    rec_rate = (rec_rows["recovery_commission"] / rec_rows["recovery_count"]).round(2)
    expected_total, paid_total, recovery_total = float(out["expected_commission"].sum()), float(out["bc_commission"].sum()), float(out["recovery_commission"].sum())
    summary = {
        "control_groups": int(len(out)), "matched": count("Matched"), "short_paid": count("Short Paid"), "excess_paid": count("Excess Paid"),
        "not_paid": count("Not Paid"), "bc_only": count("BC ONLY"), "recovery_only": count("Recovery Only"),
        "sheet_csp_count": int(src["csp_id"].nunique()),
        "achieved_total": int(out["apy_achieved"].sum()), "bc_count_total": int(out["bc_count"].sum()), "recovery_count_total": int(out["recovery_count"].sum()),
        "count_difference_bc_minus_sheet": int(out["bc_count"].sum() - out["apy_achieved"].sum()),
        "expected_commission_total": round(expected_total, 2), "bc_commission_total": round(paid_total, 2),
        "recovery_total": round(recovery_total, 2), "net_paid_total": round(paid_total + recovery_total, 2),
        "difference_bank_minus_expected": round(paid_total - expected_total, 2),
        "achieved_by_period": {p: int(out[f"achieved_{p}"].sum()) for p in periods},
        # what SBI still owes for this quarter (CSPs paid less than the sheet) and what it paid above the sheet
        "claim_csp_count": int(len(short)), "claim_enrolments": int((short["apy_achieved"] - short["bc_count"]).clip(lower=0).sum()),
        "claim_amount": round(float(-short["difference_bank_minus_expected"].sum()), 2),
        "excess_csp_count": int(len(over)), "excess_enrolments": int((over["bc_count"] - over["apy_achieved"]).clip(lower=0).sum()),
        "excess_amount": round(float(over["difference_bank_minus_expected"].sum()), 2),
        # recovery: earlier payments taken back. Its rate per enrolment is checked against the Rs 60 paid; the earlier quarter's
        # sheet is needed to say whether the recovery itself is right.
        "recovery_csp_count": int(len(rec_rows)),
        "recovery_rate_off_count": int(((rec_rate.abs() < APY_RATE - 0.01) | (rec_rate.abs() > APY_RATE_MAX + 0.01)).sum()),
        "paid_rate_outside_band_count": int((~out["rate_in_band"]).sum()),
        "expected_commission_max_total": round(float(out["expected_commission_max"].sum()), 2),
        "recovery_rate_avg": (round(float(recovery_total / rec_rows["recovery_count"].sum()), 2) if len(rec_rows) and rec_rows["recovery_count"].sum() else None),
        "recovery_vs_paid_pct": (round(abs(recovery_total) / paid_total * 100, 2) if paid_total else None),
    }
    out["recovery_rate"] = (out["recovery_commission"] / out["recovery_count"].where(out["recovery_count"] != 0)).round(2)
    out["claim_enrolments"] = (out["apy_achieved"] - out["bc_count"]).clip(lower=0).where(out["status"].isin(["Short Paid", "Not Paid"]), 0)
    out["claim_amount"] = (-out["difference_bank_minus_expected"]).clip(lower=0).where(out["status"].isin(["Short Paid", "Not Paid"]), 0)
    rows = out.where(out.notna(), None).to_dict("records")
    return {**base, "available": True, "status": "READY", "summary": summary, "rows": rows, "match_rows": rows,
            "note": ("Expected = enrolments in the sheet x Rs 60 (SBI pays Rs 60 to Rs 75 per APY; the lowest rate is used, so a claim is never overstated; "
                     "the rate actually paid is checked against that band). The sheet is the business's own count: SBI pays only enrolments it accepts "
                     "(age 18-40, first premium debited), so a difference is a question for SBI, not proof of a short payment. "
                     "APY RECOVERY rows are earlier payments taken back and are shown separately.")}
