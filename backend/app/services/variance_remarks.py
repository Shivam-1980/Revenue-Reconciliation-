"""Remarks that say *why* a CSP x transaction-type group differs from the bank's commission report.

The BC report carries only a count and an amount per CSP and type (no transaction reference), so a reason can only be
derived from patterns in the transaction file. What is established on the October 2026 data (every CSP, no exception):

* The bank never pays for MORE transactions than we have in a group where it pays for fewer, and the number of
  "same customer, same CSP, same day" repeats never exceeds the gap. The repeats explain a large share of the gap
  (about half of Money Transfer, ~80% of ATM onus withdrawals, ~60% of AEPS onus withdrawals).
* These are patterns in the data. They are NOT a published SBI rule, so every remark says "probable" and names what is
  still unexplained; the exact paid-transaction list from the bank is needed to settle the rest.

Nothing here changes a commission figure or a reconciliation status.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

# Source transaction type -> the account column that identifies the customer in that type.
# Withdrawals and fund transfers carry the customer in "From Account"; deposits and money transfer carry the
# beneficiary / depositor in "To Account". Only types where the pattern held for every CSP are listed.
CUSTOMER_COLUMN = {
    "MONEY TRANSFER": "to",
    "AEPS ONUS WITHDRAWAL": "from",
    "AEPS ONUS DEPOSIT": "to",
    "AEPS ONUS FUND TRANSFER": "from",
    "ATM ONUS WITHDRAWAL": "from",
    "ATM DEPOSIT": "to",
    "ATM FUNDSTRANSFER": "from",
}
_NAMES = {
    "from": ("from_account", "fromaccount", "from account"),
    "to": ("to_account", "toaccount", "to account"),
}
_SUCCESS = {"SUCCESS", "SUCCESSFUL", "SUCCEEDED", "COMPLETED"}
REPEAT_RULE = "same CSP, same customer account and same day (the first one is paid, repeats are not)"


def _norm(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _find(columns, wanted):
    lookup = {_norm(c): c for c in columns}
    for name in wanted:
        if _norm(name) in lookup:
            return lookup[_norm(name)]
    return None


def repeat_counts(tx: pd.DataFrame) -> pd.DataFrame:
    """Per (csp_id, transaction_type): how many successful transactions repeat an earlier one of the same customer,
    CSP and day. Empty (no rows) when the file has no customer account / date columns."""
    empty = pd.DataFrame(columns=["csp_id", "transaction_type", "repeat_same_day"])
    if tx is None or tx.empty:
        return empty
    csp_col = _find(tx.columns, ("csp_id", "csp_code_new", "csp_code"))
    type_col = _find(tx.columns, ("transaction_type", "type_of_transaction"))
    date_col = _find(tx.columns, ("transaction_date", "new_date", "date"))
    status_col = _find(tx.columns, ("status",))
    if not (csp_col and type_col and date_col):
        return empty
    df = pd.DataFrame({
        "csp_id": tx[csp_col].astype("string").str.strip().str.upper(),
        "transaction_type": tx[type_col].astype("string").str.strip().str.upper(),
        "day": pd.to_datetime(tx[date_col], errors="coerce", dayfirst=True).dt.date,
    })
    if status_col is not None:
        df = df[tx[status_col].astype("string").str.strip().str.upper().isin(_SUCCESS).to_numpy()]
    parts = []
    for ttype, side in CUSTOMER_COLUMN.items():
        col = _find(tx.columns, _NAMES[side])
        if col is None:
            continue
        sub = df[df["transaction_type"].eq(ttype)].copy()
        if sub.empty:
            continue
        sub["customer"] = tx.loc[sub.index, col].astype("string").str.strip().str.upper()
        sub = sub[sub["customer"].notna() & ~sub["customer"].isin(["", "XXXXXX", "NAN", "NONE"]) & sub["day"].notna()]
        sub["repeat"] = sub.duplicated(["csp_id", "customer", "day"], keep="first")
        grouped = sub.groupby(["csp_id", "transaction_type"], as_index=False)["repeat"].sum()
        parts.append(grouped.rename(columns={"repeat": "repeat_same_day"}))
    if not parts:
        return empty
    return pd.concat(parts, ignore_index=True)


def _num(frame, name):
    return pd.to_numeric(frame[name], errors="coerce") if name in frame.columns else pd.Series(np.nan, index=frame.index)


def build_remarks(result: pd.DataFrame, tx: pd.DataFrame | None) -> pd.DataFrame:
    """One row per CSP x type that has a commission or count difference, with a plain-words remark."""
    cols = ["csp_id", "transaction_type", "join_type", "successful_transactions", "bc_count", "count_gap", "repeat_txns",
            "unexplained_txns", "expected_commission", "actual_commission", "gap_amount", "explained_amount",
            "reason_code", "remark"]
    if result is None or result.empty:
        return pd.DataFrame(columns=cols)
    r = result.copy()
    r["_csp"] = r["csp_id"].astype("string").str.strip().str.upper()
    r["_type"] = r["transaction_type"].astype("string").str.strip().str.upper()
    n = _num(r, "successful_transactions").fillna(0)
    bc = _num(r, "report_base")
    cv = _num(r, "count_variance")
    expected = _num(r, "expected_commission")
    actual = _num(r, "actual_comparable_commission")
    if actual.isna().all():
        actual = _num(r, "actual_commission")
    gap = _num(r, "financial_gap")
    status = r.get("reconciliation_status", pd.Series("", index=r.index)).astype("string").fillna("")
    join_type = r.get("join_type", pd.Series("", index=r.index)).astype("string").fillna("")

    reps = repeat_counts(tx)
    repeat = r[["_csp", "_type"]].merge(reps.rename(columns={"csp_id": "_csp", "transaction_type": "_type"}),
                                        on=["_csp", "_type"], how="left")["repeat_same_day"].pipe(pd.to_numeric, errors="coerce").fillna(0).to_numpy()
    repeat = pd.Series(repeat, index=r.index)

    lower = cv.gt(0)
    higher = cv.lt(0)
    count_equal = cv.fillna(0).eq(0)
    has_gap = gap.notna() & gap.abs().gt(0.005)

    code = pd.Series("", index=r.index, dtype=object)
    remark = pd.Series("", index=r.index, dtype=object)
    explained_n = pd.Series(0.0, index=r.index)

    explained_n[lower] = np.minimum(repeat[lower], cv[lower])
    unexplained = (cv.clip(lower=0) - explained_n).where(lower, 0)
    avg = (expected / n.replace(0, np.nan)).fillna(0)
    explained_amt = (explained_n * avg).round(2)
    explained_amt = explained_amt.where(~(gap.gt(0)), np.minimum(explained_amt, gap.clip(lower=0)))   # never claim more than the gap itself

    for i in r.index[lower]:
        gapn, ex, un, ttype = int(cv[i]), int(explained_n[i]), int(unexplained[i]), r.at[i, "_type"]
        if un == 0:
            code[i] = "BC_LOWER_REPEATS"
            remark[i] = (f"BC paid {gapn} fewer {ttype} transactions. All {gapn} are probable repeats: {REPEAT_RULE}. "
                         f"Probable reason from the data, not a published SBI rule - confirm with the bank's paid-transaction list.")
        elif ex > 0:
            code[i] = "BC_LOWER_PARTLY_EXPLAINED"
            remark[i] = (f"BC paid {gapn} fewer {ttype} transactions. {ex} are probable repeats ({REPEAT_RULE}); "
                         f"{un} remain unexplained - ask the bank for its paid-transaction reference list.")
        else:
            code[i] = "BC_LOWER_UNEXPLAINED"
            known = ttype in CUSTOMER_COLUMN
            remark[i] = (f"BC paid {gapn} fewer {ttype} transactions. "
                         + ("No same-customer same-day repeats were found" if known else "This type has no verified repeat pattern")
                         + "; the reason is unexplained - ask the bank for its paid-transaction reference list.")
    for i in r.index[higher]:
        gapn, jt = int(-cv[i]), str(join_type[i])
        if jt.startswith("ACC OPEN"):
            code[i] = "BC_HIGHER_ACCOUNT_OPENING"
            remark[i] = (f"BC paid {gapn} more account openings than the transaction file shows. Probable cause: accounts opened with no "
                         f"initial deposit have no INITIAL DEPOSIT row - confirm with the bank's zero-balance opening list.")
        else:
            code[i] = "BC_HIGHER"
            remark[i] = f"BC paid {gapn} more transactions than the transaction file shows - verify the source file is complete for this CSP."
    incentive = count_equal & has_gap & join_type.str.startswith("ADDITIONAL INCENTIVE ON AEPS") & code.eq("")
    for i in r.index[incentive]:
        code[i] = "AEPS_INCENTIVE_FOLLOWS_COUNT"
        remark[i] = ("The AEPS cash incentive is paid on the bank's own paid AEPS count (onus withdrawal + acquirer withdrawal + onus deposit; "
                     "this matched for every CSP in October). The gap is the AEPS transactions the bank did not pay - see this CSP's AEPS lines.")
    eq_gap = count_equal & has_gap & ~status.isin(["UNMAPPED"]) & code.eq("")
    for i in r.index[eq_gap]:
        code[i] = "RATE_OR_SLAB"
        remark[i] = "Counts agree but commission differs - check the amount slab, rural/urban class and rate applied for this CSP."
    for i in r.index[status.eq("UNMAPPED") & code.eq("")]:
        code[i] = "UNMAPPED"
        remark[i] = "Transaction type has no approved mapping to a bank product - add the mapping, then re-run."
    miss = (n.gt(0) & join_type.ne("") & _num(r, "actual_commission").isna() & code.eq(""))
    for i in r.index[miss]:
        code[i] = "MISSING_COMMISSION"
        remark[i] = "Successful transactions exist but the BC report has no commission line for this CSP and type - claim from the bank."

    out = pd.DataFrame({
        "csp_id": r["csp_id"], "transaction_type": r["transaction_type"], "join_type": r.get("join_type"),
        "successful_transactions": n, "bc_count": bc, "count_gap": cv, "repeat_txns": repeat.where(lower, np.nan),
        "unexplained_txns": unexplained.where(lower, np.nan), "expected_commission": expected, "actual_commission": actual,
        "gap_amount": gap, "explained_amount": explained_amt.where(lower, np.nan), "reason_code": code, "remark": remark,
    })
    out = out[out["reason_code"].ne("")].copy()
    return out.sort_values("gap_amount", key=lambda s: s.abs(), ascending=False, na_position="last").reset_index(drop=True)[cols]


def summarize(remarks: pd.DataFrame) -> dict:
    """Totals per reason for the page header: groups, count gap and money."""
    if remarks is None or remarks.empty:
        return {"groups": 0, "by_reason": []}
    g = remarks.groupby("reason_code").agg(groups=("csp_id", "size"), count_gap=("count_gap", lambda s: float(s.abs().sum())),
                                           gap_amount=("gap_amount", "sum"), explained_amount=("explained_amount", "sum")).reset_index()
    g = g.sort_values("gap_amount", key=lambda s: s.abs(), ascending=False)
    return {"groups": int(len(remarks)), "by_reason": [
        {"reason_code": r.reason_code, "groups": int(r.groups), "count_gap": round(float(r.count_gap), 0),
         "gap_amount": round(float(r.gap_amount), 2), "explained_amount": round(float(r.explained_amount), 2)} for r in g.itertuples()]}
