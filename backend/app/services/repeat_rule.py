"""Repeat rule: SBI pays a customer's same-day transactions at one CSP as ONE transaction.

Repeat = same CSP, same transaction type, same customer account, same calendar day. The bank counts the customer-day
once and pays ONE commission on the combined amount of all its transactions; every transaction after the first is a
repeat and is not counted or paid separately. Found on Aug, Sep and Oct 2026: more than 99% of the repeats fall
inside the bank's own count shortfall for that CSP and type, and where the counts then agree the bank's commission
equals the slab commission on the combined amount in about 70% of lines to the paisa (paying only the first
transaction matched about 8%). The reconciliation therefore prices the first transaction of such a customer-day at
the day's combined amount, gives the repeats 0 expected commission, and compares the bank's paid count with the
payable count (successful - repeats). When the combined amount is above the rate table's limit it cannot be priced
as one transaction, but the bank's counts (August 2026: 790 transactions short against 782 expected if such days are
repeats and 617 if they are paid one by one) show it still pays ONE commission: the customer-day stays a repeat, and
its first transaction is priced on its own amount. (Confirm with SBI; until then this follows the bank's counts.)

The customer is read from the account column that identifies the customer for that transaction type. Only the types
below are checked; for any other type nothing is marked as a repeat. A blank or fully masked account is never a
repeat, so a file without account columns changes nothing.
"""
from __future__ import annotations

import re

import pandas as pd

RULE_TEXT = "same CSP, same customer account and same day: paid once, on the combined amount"

# Source transaction type -> the account column that identifies the customer in that type.
# Withdrawals and fund transfers carry the customer in "From Account"; deposits and money transfer carry the
# beneficiary / depositor in "To Account".
CUSTOMER_COLUMN = {
    "MONEY TRANSFER": "to",
    "AEPS ONUS WITHDRAWAL": "from",
    "AEPS ONUS DEPOSIT": "to",
    "AEPS ONUS FUND TRANSFER": "from",
    "ATM ONUS WITHDRAWAL": "from",
    "ATM DEPOSIT": "to",
    "ATM FUNDSTRANSFER": "from",
}
ACCOUNT_NAMES = {
    "from": ("from_account", "fromaccount", "from account"),
    "to": ("to_account", "toaccount", "to account"),
}
_BLANK = {"", "XXXXXX", "NAN", "NONE", "NULL", "<NA>"}


def _norm(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def find_column(columns, wanted):
    lookup = {_norm(c): c for c in columns}
    for name in wanted:
        if _norm(name) in lookup:
            return lookup[_norm(name)]
    return None


def repeat_day_groups(tx: pd.DataFrame, csp_col: str = "csp_id", type_col: str = "transaction_type",
                      date_col: str = "transaction_date", amount_col: str = "amount") -> pd.DataFrame:
    """Per transaction: is it a repeat, and (for the first transaction of a customer-day with repeats) the day's
    combined amount.

    Columns (aligned to tx.index): ``repeat`` - True for the 2nd, 3rd... transaction of the same CSP, type, customer
    and day; ``day_amount`` - on the first transaction of such a customer-day, the total amount of all its
    transactions (the bank pays ONE commission on this combined amount), else NaN; ``day_count`` - how many
    transactions the customer-day has (1 when there is no repeat); ``day_group`` - an id shared by the transactions
    of one customer-day with repeats (-1 otherwise)."""
    out = pd.DataFrame({"repeat": False, "day_amount": float("nan"), "day_count": 1, "day_group": -1}, index=tx.index)
    next_id = 0
    if tx is None or tx.empty or csp_col not in tx.columns or type_col not in tx.columns or date_col not in tx.columns:
        return out
    when = tx[date_col]
    if not pd.api.types.is_datetime64_any_dtype(when):
        when = pd.to_datetime(when, errors="coerce", dayfirst=True)
    ttype = tx[type_col].astype("string").str.strip().str.upper()
    csp = tx[csp_col].astype("string").str.strip().str.upper()
    amount = pd.to_numeric(tx[amount_col], errors="coerce") if amount_col in tx.columns else pd.Series(float("nan"), index=tx.index)
    for source_type, side in CUSTOMER_COLUMN.items():
        col = find_column(tx.columns, ACCOUNT_NAMES[side])
        if col is None:
            continue
        rows = ttype.eq(source_type).fillna(False).to_numpy()
        if not rows.any():
            continue
        sub = pd.DataFrame({"csp": csp[rows], "when": when[rows], "amount": amount[rows],
                            "cust": tx.loc[rows, col].astype("string").str.strip().str.upper()})
        sub = sub[sub["cust"].notna() & ~sub["cust"].isin(_BLANK) & sub["when"].notna() & sub["csp"].notna()]
        if sub.empty:
            continue
        sub["day"] = sub["when"].dt.normalize()
        sub["_pos"] = range(len(sub))
        sub = sub.sort_values(["when", "_pos"], kind="mergesort")
        keys = ["csp", "cust", "day"]
        dup = sub.duplicated(keys, keep="first")
        size = sub.groupby(keys, sort=False)["amount"].transform("size")
        total = sub.groupby(keys, sort=False)["amount"].transform("sum")
        out.loc[dup[dup].index, "repeat"] = True
        out.loc[sub.index, "day_count"] = size.astype(int).to_numpy()
        lead = (~dup) & size.gt(1)
        out.loc[lead[lead].index, "day_amount"] = total[lead].to_numpy()
        gid = sub.groupby(keys, sort=False).ngroup() + next_id
        multi = size.gt(1)
        out.loc[multi[multi].index, "day_group"] = gid[multi].to_numpy()
        next_id = int(gid.max()) + 1 if len(gid) else next_id
    return out


def repeat_flags(tx: pd.DataFrame, csp_col: str = "csp_id", type_col: str = "transaction_type",
                 date_col: str = "transaction_date") -> pd.Series:
    """True for every transaction that repeats an earlier one of the same CSP, type, customer and day."""
    return repeat_day_groups(tx, csp_col, type_col, date_col)["repeat"]
