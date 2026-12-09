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

from .repeat_rule import CUSTOMER_COLUMN, ACCOUNT_NAMES as _NAMES, RULE_TEXT as REPEAT_RULE  # noqa: E402

_SUCCESS = {"SUCCESS", "SUCCESSFUL", "SUCCEEDED", "COMPLETED"}
INCENTIVE_PREFIX = "ADDITIONAL INCENTIVE ON AEPS"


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


def type_family(join_type) -> str:
    """Types the bank can book one transaction under: AEPS withdrawal on-us / off-us / acquirer, debit card on-us / off-us,
    micro-ATM. A count the bank pays in excess under one of them may be our transaction booked under its sibling."""
    t = str(join_type or "").upper()
    if "AEPS" in t and "WITHDRAWAL" in t and not t.startswith(INCENTIVE_PREFIX):
        return "AEPS_WITHDRAWAL"
    if t.startswith("DEBIT CARD"):
        return "DEBIT_CARD"
    if t.startswith("MATM") and "WITHDRAWAL" in t:
        return "MATM_WITHDRAWAL"
    return ""


def type_shift(csp, join_type, count_gap) -> pd.Series:
    """For each line where the bank paid more (count_gap < 0): how many of those the same CSP is short in a sibling
    type of the same family (the bank may have booked our transaction under the other type). 0 elsewhere."""
    f = pd.DataFrame({"c": pd.Series(csp).astype("string").str.strip().str.upper().to_numpy(),
                      "f": [type_family(x) for x in join_type],
                      "g": pd.to_numeric(pd.Series(count_gap), errors="coerce").fillna(0).to_numpy()})
    f = f.reset_index(drop=True)
    out = pd.Series(0.0, index=f.index)
    fm = f[f["f"].ne("")]
    for _, grp in fm.groupby(["c", "f"]):
        more, fewer = grp["g"].clip(upper=0).abs(), grp["g"].clip(lower=0)
        if more.sum() <= 0 or fewer.sum() <= 0:
            continue
        left = float(fewer.sum())
        for i in more[more > 0].index:
            take = min(float(more[i]), left)
            out[i] = take
            left -= take
    return out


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

    # A result made with the repeat rule (repeat_rule.py) already leaves repeats out of the payable count, so its
    # count_variance is net of repeats and must not be reduced by them again. Older saved results have no such
    # column: there repeats are found here from the transaction file, as before.
    repeats_in_result = "repeat_transactions" in r.columns
    if repeats_in_result:
        repeat = _num(r, "repeat_transactions").fillna(0)
    else:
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

    if not repeats_in_result:
        explained_n[lower] = np.minimum(repeat[lower], cv[lower])
    unexplained = (cv.clip(lower=0) - explained_n).where(lower, 0)
    # Money share of the repeats: each unpaid transaction of the group carries an equal share of the group's shortfall,
    # so "repeats" + "unexplained" always add up to the gap and never exceed it.
    share = (explained_n / cv.where(cv > 0)).fillna(0).clip(upper=1)
    explained_amt = (gap.clip(lower=0).fillna(0) * share).round(2)

    for i in r.index[lower]:
        gapn, ex, un, ttype = int(cv[i]), int(explained_n[i]), int(unexplained[i]), r.at[i, "_type"]
        if un == 0:
            code[i] = "BC_LOWER_REPEATS"
            remark[i] = (f"Bank paid {gapn} fewer. All {gapn} are repeats (same customer, same day).")
        elif ex > 0:
            code[i] = "BC_LOWER_PARTLY_EXPLAINED"
            remark[i] = (f"Bank paid {gapn} fewer. {ex} are repeats (same customer, same day). "
                         f"{un} unknown - ask the bank.")
        else:
            code[i] = "BC_LOWER_UNEXPLAINED"
            if repeats_in_result and int(repeat[i]) > 0:
                remark[i] = (f"Bank paid {gapn} fewer than payable ({int(repeat[i])} repeats already left out as not payable). "
                             f"Reason not known - ask the bank for its paid list.")
            else:
                remark[i] = f"Bank paid {gapn} fewer. Reason not known - ask the bank for its paid list."
    shift = pd.Series(type_shift(r["_csp"], join_type, cv.fillna(0)).to_numpy(), index=r.index)
    for i in r.index[higher]:
        gapn, jt, sh = int(-cv[i]), str(join_type[i]), int(shift[i])
        rp = int(repeat[i]) if repeats_in_result else 0
        if rp > 0 and not jt.startswith("ACC OPEN"):
            code[i] = "BC_HIGHER_REPEATS_PAID"
            paid = min(gapn, rp)
            remark[i] = f"Bank paid {gapn} more than payable: it paid {paid} of our {rp} repeats (repeats are normally not paid)."
            if gapn > rp:
                remark[i] += f" Check our file for the other {gapn - rp}."
        elif jt.startswith("ACC OPEN"):
            code[i] = "BC_HIGHER_ACCOUNT_OPENING"
            remark[i] = f"Bank paid {gapn} more account openings than our file. Probably zero-balance accounts - ask the bank."
        else:
            code[i] = "BC_HIGHER"
            if sh >= gapn:
                remark[i] = (f"Bank paid {gapn} more than our file. Same CSP is short by as many in a similar type - "
                             f"bank probably booked them under this type.")
            elif sh > 0:
                remark[i] = (f"Bank paid {gapn} more than our file. {sh} probably booked here instead of a similar type "
                             f"(same CSP is short there); check our file for the other {gapn - sh}.")
            else:
                remark[i] = f"Bank paid {gapn} more than our file. Check our file is complete."
    incentive = count_equal & has_gap & join_type.str.startswith("ADDITIONAL INCENTIVE ON AEPS") & code.eq("")
    for i in r.index[incentive]:
        code[i] = "AEPS_INCENTIVE_FOLLOWS_COUNT"
        remark[i] = "Incentive follows the bank's paid AEPS count. Gap comes from AEPS transactions the bank did not pay."
    eq_gap = count_equal & has_gap & ~status.isin(["UNMAPPED"]) & code.eq("")
    for i in r.index[eq_gap]:
        code[i] = "RATE_OR_SLAB"
        remark[i] = "Count is same but amount differs. Check slab, rural/urban and rate."
    for i in r.index[status.eq("UNMAPPED") & code.eq("")]:
        code[i] = "UNMAPPED"
        remark[i] = "Transaction type is not mapped. Add the mapping and re-run."
    miss = (n.gt(0) & join_type.ne("") & _num(r, "actual_commission").isna() & code.eq(""))
    for i in r.index[miss]:
        code[i] = "MISSING_COMMISSION"
        remark[i] = "We have transactions but the bank gave no commission. Claim from the bank."

    out = pd.DataFrame({
        "csp_id": r["csp_id"], "transaction_type": r["transaction_type"], "join_type": r.get("join_type"),
        "successful_transactions": n, "bc_count": bc, "count_gap": cv, "repeat_txns": repeat.where(repeat.gt(0) if repeats_in_result else lower, np.nan),
        "unexplained_txns": unexplained.where(lower, np.nan), "expected_commission": expected, "actual_commission": actual,
        "gap_amount": gap, "explained_amount": explained_amt.where(lower, np.nan), "reason_code": code, "remark": remark,
    })
    out = out[out["reason_code"].ne("")].copy()
    return out.sort_values("gap_amount", key=lambda s: s.abs(), ascending=False, na_position="last").reset_index(drop=True)[cols]


CLAIM_CODES = {"BC_LOWER_REPEATS", "BC_LOWER_PARTLY_EXPLAINED", "BC_LOWER_UNEXPLAINED", "RATE_OR_SLAB",
               "AEPS_INCENTIVE_FOLLOWS_COUNT", "MISSING_COMMISSION"}


def claim_table(remarks: pd.DataFrame) -> pd.DataFrame:
    """Groups where the bank paid less than expected, split into the part that looks like repeat transactions
    ("weak": needs the bank's written policy) and the part with no known reason ("strong"). A line with no commission
    at all is claimed at its expected amount (it is outside the variance figure)."""
    cols = ["csp_id", "transaction_type", "successful_transactions", "bc_count", "count_gap", "expected_commission",
            "actual_commission", "claim_total", "claim_strong", "claim_weak", "reason_code", "remark"]
    if remarks is None or remarks.empty:
        return pd.DataFrame(columns=cols)
    r = remarks[remarks["reason_code"].isin(CLAIM_CODES)].copy()
    gap = pd.to_numeric(r["gap_amount"], errors="coerce")
    expl = pd.to_numeric(r["explained_amount"], errors="coerce").fillna(0)
    missing = r["reason_code"].eq("MISSING_COMMISSION")
    r["claim_total"] = np.where(missing, pd.to_numeric(r["expected_commission"], errors="coerce").fillna(0), gap)
    r = r[pd.Series(r["claim_total"], index=r.index).gt(0.005)].copy()
    gap = pd.to_numeric(r["gap_amount"], errors="coerce")
    expl = pd.to_numeric(r["explained_amount"], errors="coerce").fillna(0)
    r["claim_weak"] = np.where(r["reason_code"].eq("MISSING_COMMISSION"), 0.0, np.minimum(expl, r["claim_total"])).round(2)
    r["claim_strong"] = (r["claim_total"] - r["claim_weak"]).round(2)
    r["claim_total"] = r["claim_total"].round(2)
    return r.sort_values("claim_total", ascending=False).reset_index(drop=True)[cols]


def claim_summary(remarks: pd.DataFrame) -> dict:
    """Month totals: net variance, shortfall / excess, and how much of the claim is strong, weak or a missing line."""
    zero = {"net_gap": 0.0, "shortfall": 0.0, "excess": 0.0, "claim_strong": 0.0, "claim_weak": 0.0,
            "claim_missing_lines": 0.0, "claim_gross": 0.0, "repeat_share_pct": 0.0, "claim_lines": 0}
    if remarks is None or remarks.empty:
        return zero
    gap = pd.to_numeric(remarks["gap_amount"], errors="coerce")
    ct = claim_table(remarks)
    miss = float(ct.loc[ct["reason_code"].eq("MISSING_COMMISSION"), "claim_total"].sum())
    weak = float(ct["claim_weak"].sum()); strong = float(ct.loc[~ct["reason_code"].eq("MISSING_COMMISSION"), "claim_strong"].sum())
    short = float(gap[gap > 0].sum())
    return {"net_gap": round(float(gap.sum()), 2), "shortfall": round(short, 2), "excess": round(float(-gap[gap < 0].sum()), 2),
            "claim_strong": round(strong, 2), "claim_weak": round(weak, 2), "claim_missing_lines": round(miss, 2),
            "claim_gross": round(strong + weak + miss, 2), "repeat_share_pct": round(weak / short * 100, 1) if short else 0.0,
            "claim_lines": int(len(ct))}


def summarize(remarks: pd.DataFrame) -> dict:
    """Totals per reason for the page header: groups, count gap and money."""
    if remarks is None or remarks.empty:
        return {"groups": 0, "by_reason": [], "claim": claim_summary(None)}
    g = remarks.groupby("reason_code").agg(groups=("csp_id", "size"), count_gap=("count_gap", lambda s: float(s.abs().sum())),
                                           gap_amount=("gap_amount", "sum"), explained_amount=("explained_amount", "sum")).reset_index()
    g = g.sort_values("gap_amount", key=lambda s: s.abs(), ascending=False)
    return {"groups": int(len(remarks)), "claim": claim_summary(remarks), "by_reason": [
        {"reason_code": r.reason_code, "groups": int(r.groups), "count_gap": round(float(r.count_gap), 0),
         "gap_amount": round(float(r.gap_amount), 2), "explained_amount": round(float(r.explained_amount), 2)} for r in g.itertuples()]}


BUCKETS = [
    ("PROBABLE_REPEATS", "Repeats (same customer, same CSP, same day)"),
    ("UNEXPLAINED", "Bank paid fewer - reason not known yet"),
    ("AEPS_INCENTIVE", "AEPS incentive on AEPS transactions the bank did not pay"),
    ("RATE_OR_SLAB", "Count same, amount differs (slab / rate)"),
    ("BANK_PAID_MORE_ACCOUNT_OPENING", "Bank paid more account openings"),
    ("BANK_PAID_MORE_REPEATS", "Bank paid some repeats"),
    ("BANK_PAID_MORE_OTHER", "Bank paid more - other"),
]


def masked_share(tx):
    """Percent of customer-account values in the transaction file that are masked (e.g. XXXXXX12345); None if no column."""
    if tx is None or tx.empty:
        return None
    vals = []
    for side in ("from", "to"):
        col = _find(tx.columns, _NAMES[side])
        if col is not None:
            vals.append(tx[col].astype("string").dropna().str.strip())
    if not vals:
        return None
    v = pd.concat(vals)
    v = v[v.ne("")]
    return round(float(v.str.upper().str.contains("X", regex=False).mean() * 100), 1) if len(v) else None


def _col(frame, name):
    if frame is None or name not in frame.columns:
        return pd.Series(np.nan, index=getattr(frame, "index", None), dtype=float)
    return pd.to_numeric(frame[name], errors="coerce")


def variance_breakdown(remarks, result, masked_pct=None) -> dict:
    """Where the month's variance comes from, in transactions and in rupees.

    Transactions: our successful count vs the bank's paid count, the unpaid ones split into repeats and
    not-yet-explained, and the ones the bank paid in excess. Money: the net variance split into buckets that add up to
    it exactly. Also lists the data still needed to explain the rest. Read-only: changes no figure."""
    rm = remarks if remarks is not None else pd.DataFrame(columns=["reason_code", "transaction_type"])
    code = rm["reason_code"].astype("string").fillna("") if "reason_code" in rm.columns else pd.Series("", index=rm.index)
    cg = _col(rm, "count_gap").fillna(0)
    un = _col(rm, "unexplained_txns").fillna(0)
    raw_gap = _col(rm, "gap_amount")
    gap = raw_gap.fillna(0)
    expl = _col(rm, "explained_amount").fillna(0)
    lower_all = code.str.startswith("BC_LOWER")
    # Unpaid transactions count only where the group has a money gap. Where the rupee gap is not comparable (rate needs
    # evidence, passbook cap control) or is zero, the count difference is shown separately and carries no money.
    lower = lower_all & raw_gap.notna() & raw_gap.abs().gt(0.005)
    count_only = lower_all & ~lower
    higher = code.str.startswith("BC_HIGHER")

    money = {
        "PROBABLE_REPEATS": float(expl[lower].sum()),
        "UNEXPLAINED": float((gap[lower] - expl[lower]).sum()),
        "AEPS_INCENTIVE": float(gap[code.eq("AEPS_INCENTIVE_FOLLOWS_COUNT")].sum()),
        "RATE_OR_SLAB": float(gap[code.eq("RATE_OR_SLAB")].sum()),
        "BANK_PAID_MORE_ACCOUNT_OPENING": float(gap[code.eq("BC_HIGHER_ACCOUNT_OPENING")].sum()),
        "BANK_PAID_MORE_REPEATS": float(gap[code.eq("BC_HIGHER_REPEATS_PAID")].sum()),
        "BANK_PAID_MORE_OTHER": float(gap[code.eq("BC_HIGHER")].sum()),
    }
    net = float(gap.sum())
    shortfall = float(gap[gap > 0].sum())
    buckets = []
    for c, lbl in BUCKETS:
        amt = round(money[c], 2)
        buckets.append({"code": c, "label": lbl, "amount": amt,
                        "share_of_shortfall_pct": round(amt / shortfall * 100, 1) if amt > 0 and shortfall else None})
    missing_lines = float(_col(rm.loc[code.eq("MISSING_COMMISSION")], "expected_commission").fillna(0).sum()) if len(rm) else 0.0

    not_paid = float(cg[lower].sum())
    unexplained = float(un[lower].sum())
    txn = {"our_successful": None, "bank_paid": None,
           "not_paid": int(round(not_paid)), "probable_repeats": int(round(not_paid - unexplained)), "unexplained": int(round(unexplained)),
           "bank_paid_more": int(round(float((-cg[higher]).sum()))),
           "repeat_share_pct": round((not_paid - unexplained) / not_paid * 100, 1) if not_paid else 0.0,
           "not_paid_no_money_gap": int(round(float(cg[count_only].sum()))),
           "groups_bank_paid_fewer": int(lower.sum()), "groups_bank_paid_more": int(higher.sum()),
           "bank_paid_more_type_shift": 0,
           "repeats_not_payable": 0, "repeats_not_payable_amount": 0.0, "repeat_rule_applied": False}
    if result is not None and "repeat_transactions" in result.columns:
        _jt = result["join_type"].astype("string").fillna("") if "join_type" in result.columns else pd.Series("", index=result.index)
        _own = ~_jt.str.startswith(INCENTIVE_PREFIX).fillna(False).astype(bool)
        txn["repeats_not_payable"] = int(_col(result, "repeat_transactions").fillna(0)[_own].sum())
        txn["repeats_not_payable_amount"] = round(float(_col(result, "repeat_expected_commission").fillna(0)[_own].sum()), 2)
        txn["repeat_rule_applied"] = True
    if len(rm) and "csp_id" in rm.columns and "join_type" in rm.columns:
        sh = type_shift(rm["csp_id"], rm["join_type"], cg.to_numpy())
        txn["bank_paid_more_type_shift"] = int(round(float(sh.to_numpy()[higher.to_numpy()].sum())))

    by_type = []
    if result is not None and not result.empty:
        r = result.copy()
        r["_t"] = r["transaction_type"].astype("string").str.strip().str.upper()
        jt = r["join_type"].astype("string").fillna("") if "join_type" in r.columns else pd.Series("", index=r.index)
        bc = _col(r, "report_base")
        cv = _col(r, "count_variance")
        keep = bc.notna() & cv.notna()
        comp = pd.DataFrame({"_t": r["_t"], "_n": _col(r, "successful_transactions").fillna(0), "_bc": bc,
                             "_inc": jt.str.startswith(INCENTIVE_PREFIX).fillna(False).astype(bool)})[keep]
        base = comp.groupby("_t").agg(our_txns=("_n", "sum"), bank_paid=("_bc", "sum"), derived=("_inc", "any"))
        txn["our_successful"] = int(comp.loc[~comp["_inc"], "_n"].sum())
        txn["bank_paid"] = int(comp.loc[~comp["_inc"], "_bc"].sum())
        if len(rm):
            t = pd.DataFrame({"_t": rm["transaction_type"].astype("string").str.strip().str.upper(),
                              "not_paid": cg.where(lower, 0), "unexplained": un.where(lower, 0),
                              "bank_paid_more": (-cg).where(higher, 0), "gap": gap, "count_only": cg.where(count_only, 0),
                              "repeats_amount": expl.where(lower, 0), "unexplained_amount": (gap - expl).where(lower, 0)})
            base = base.join(t.groupby("_t").sum(), how="outer")
        base = base.fillna(0)
        for ttype, row in base.iterrows():
            np_ = float(row.get("not_paid", 0))
            ux = float(row.get("unexplained", 0))
            more = float(row.get("bank_paid_more", 0))
            g = float(row.get("gap", 0))
            if not (np_ or more or abs(g) > 0.005 or row.get("count_only", 0)):
                continue
            by_type.append({"transaction_type": str(ttype), "our_txns": int(row.get("our_txns", 0)), "bank_paid": int(row.get("bank_paid", 0)),
                            "not_paid": int(round(np_)), "probable_repeats": int(round(np_ - ux)), "unexplained": int(round(ux)),
                            "bank_paid_more": int(round(more)), "not_paid_no_money_gap": int(round(float(row.get("count_only", 0)))),
                            "repeat_share_pct": round((np_ - ux) / np_ * 100, 1) if np_ else None,
                            "gap": round(g, 2), "repeats_amount": round(float(row.get("repeats_amount", 0)), 2),
                            "unexplained_amount": round(float(row.get("unexplained_amount", 0)), 2),
                            "count_is_derived": bool(row.get("derived", False)) or str(ttype).startswith(INCENTIVE_PREFIX)})
        by_type.sort(key=lambda x: abs(x["gap"]), reverse=True)

    unexpl_amt = money["UNEXPLAINED"]
    required = [
        {"item": "Bank paid-transaction reference list for the month", "source": "SBI", "status": "Not received",
         "why": f"The BC report has only CSP-wise counts. With the paid list each of the {txn['not_paid']:,} unpaid transactions can be "
                f"named exactly, including the {txn['unexplained']:,} not explained yet (Rs {unexpl_amt:,.0f})."},
        {"item": "SBI written policy on repeat / duplicate transactions", "source": "SBI", "status": "Not received",
         "why": (f"Confirms the repeat rule used here: {txn['repeats_not_payable']:,} repeats (Rs {txn['repeats_not_payable_amount']:,.0f}) "
                 f"are treated as not payable." if txn["repeat_rule_applied"] else
                 f"Confirms whether the {txn['probable_repeats']:,} repeats (Rs {money['PROBABLE_REPEATS']:,.0f}) are rightly unpaid or must be claimed.")},
        {"item": "Zero-balance account opening list", "source": "SBI", "status": "Not received",
         "why": f"Explains the account openings the bank paid in excess (Rs {-money['BANK_PAID_MORE_ACCOUNT_OPENING']:,.0f})."},
        {"item": "Status of lines with no commission at all", "source": "SBI", "status": "Not received",
         "why": f"{int(code.eq('MISSING_COMMISSION').sum())} CSP-type lines, Rs {missing_lines:,.0f} expected."},
    ]
    if masked_pct is None or masked_pct > 0:
        required.append({"item": "Customer identity in our transaction file (full or hashed account number; sender ID for Money Transfer)",
                         "source": "Eko", "status": "Masked" if masked_pct else "Not available",
                         "why": "Customer accounts are masked" + (f" in {masked_pct:.0f}% of values" if masked_pct is not None else "")
                                + ", so two customers with the same last digits look like one, and Money Transfer has no sender. "
                                  "A hashed full ID makes the repeat count exact."})
    return {"net_variance": round(net, 2), "shortfall": round(shortfall, 2), "excess": round(float(-gap[gap < 0].sum()), 2),
            "buckets": buckets, "buckets_total": round(sum(money.values()), 2), "missing_commission_lines": round(missing_lines, 2),
            "transactions": txn, "by_type": by_type, "required_data": required,
            "rule_note": ("Repeat = same CSP, same customer account, same day; the first is paid, the rest are not. Repeats are "
                          "treated as not payable by SBI: they are left out of expected commission and of the payable count."
                          if txn["repeat_rule_applied"] else
                          "Repeat = same CSP, same customer account, same day; the first is paid, the rest are not. A pattern found in "
                          "the data (it held on Aug, Sep and Oct 2026), not a published SBI rule.")}
