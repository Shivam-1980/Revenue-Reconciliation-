"""Action lists for the two exceptions that end in a bank query.

* Missing commission: the transaction file has successful transactions for a CSP + type with an
  approved mapping, but the BC report has no commission line at all. The expected amount is what the
  bank should have paid, so the list is a short-payment claim.
* Count mismatch: our successful count differs from the BC count. Split by direction so the follow-up
  is clear: BC lower = bank did not count transactions we completed (claim); BC higher = bank counted
  more than our file (verify status / date cut-off on our side).
"""
import pandas as pd


def _num(r, col):
    return pd.to_numeric(r[col], errors="coerce") if col in r.columns else pd.Series(float("nan"), index=r.index)


def _missing_mask(r):
    if "join_type" not in r.columns or "actual_commission" not in r.columns:
        return pd.Series(False, index=r.index)
    return (_num(r, "successful_transactions") > 0) & r["join_type"].notna() & _num(r, "actual_commission").isna()


def _mismatch_mask(r):
    return _num(r, "count_variance").fillna(0) != 0


def exception_action_summary(r):
    miss = r[_missing_mask(r)]
    mm = r[_mismatch_mask(r)]
    cv = _num(mm, "count_variance")
    lower, higher = mm[cv > 0], mm[cv < 0]
    return {
        "missing_commission_claim_amount": round(float(_num(miss, "expected_commission").sum()), 2),
        "missing_commission_claim_transactions": int(_num(miss, "successful_transactions").sum()),
        "count_bc_lower_groups": int(len(lower)),
        "count_bc_lower_transactions": int(_num(lower, "count_variance").sum()),
        "count_bc_higher_groups": int(len(higher)),
        "count_bc_higher_transactions": int(-_num(higher, "count_variance").sum()),
    }


def exception_action_list(r):
    """One row per CSP + type that needs a bank follow-up, with the action to take."""
    cols = ["csp_id", "transaction_type", "successful_transactions", "report_base", "count_variance", "expected_commission", "actual_commission"]
    cols = [c for c in cols if c in r.columns]
    parts = []
    miss = r[_missing_mask(r)][cols].copy()
    miss.insert(0, "exception", "Missing commission")
    miss["action"] = "Raise short-payment claim: bank paid no commission for these transactions"
    parts.append(miss)
    mm = r[_mismatch_mask(r)][cols].copy()
    cv = _num(mm, "count_variance")
    mm.insert(0, "exception", "Count mismatch")
    mm["action"] = ["Ask bank for the unpaid transactions (BC count is lower than ours)" if v > 0 else "Check our status / date cut-off (BC count is higher than ours)" for v in cv]
    parts.append(mm)
    out = pd.concat(parts, ignore_index=True)
    return out.rename(columns={"report_base": "bc_count", "count_variance": "count_diff_ours_minus_bc"})
