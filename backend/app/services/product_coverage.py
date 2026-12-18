"""Every product the bank paid on this month, and whether we hold transaction data to reconcile it.

The BC (bank) report lists the products the bank paid on (48 in Oct 2026, 47 in Sep, 49 in Aug). Not all of them have a
matching line in the Success Transaction file: some are monthly incentives that SBI itself supplies as a monthly sheet
under its own rule (rural, DFS, women CSP, TAB, m-ATM, passbook printer, loan lead, penalty), some have transaction data,
and the rest (for example Average Balance Maintenance, Aadhaar Seed, Cheque Book Request) have no source data at all.
The first two groups are both RECONCILED; the "basis" field says which file the reconciliation rests on. Those last ones
are listed as "Data not available" with what the bank paid, instead of being left out of the dashboard.

The status MONTHLY_CONTROL is kept as the stored value (saved months and the dashboard already hold it) and always counts
as reconciled; it is only a marker for "reconciled from SBI's monthly sheet".
"""
from __future__ import annotations

import pandas as pd

RECONCILED = "RECONCILED"
MONTHLY_CONTROL = "MONTHLY_CONTROL"
DATA_NOT_AVAILABLE = "DATA_NOT_AVAILABLE"

# Products reconciled from the monthly sheet SBI supplies for them (their own control row and uploaded source file).
MONTHLY_CONTROL_TYPES = {
    "RURAL COMMISSION",
    "DFS PRIORITIES INCENTIVE",
    "WOMEN CSP INCENTIVE",
    "TAB TRANSACTIONS INCENTIVE",
    "MATM CASH TRANSACTIONS INCENTIVE",
    "PASSBOOK PRINTER COST REIMBURSEMENT",
    "PENALTY FOR CSP INACTIVITY",
    "PERSONAL LOAN LEAD GENERATION",
    "P SEGMENT GOLD LOAN LEAD GENERATION",
    "VEHICLE LOAN LEAD GENERATION",
    "HOME LOAN LEAD GENERATION",
}

# The bank spells a few products differently from the transaction file.
SOURCE_ALIASES = {
    "IMPS FUNDTRANFER": {"IMPS FUND TRANSFER", "IMPS FUNDTRANSFER", "IMPS TRANSFER"},
    "STDR OPEN": {"FIXED DEPOSIT OPEN", "OPENING STDR/FD"},
    "RD OPEN": {"RD ACCOUNT", "RD ACCOUNT OPENING"},
}

REMARK_NOT_AVAILABLE = "Transaction data not available"


def _clean(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().str.upper()


def _source_names(result: pd.DataFrame) -> set[str]:
    """Product names that appear on result rows backed by successful source transactions."""
    if result is None or result.empty or "successful_transactions" not in result.columns:
        return set()
    sold = pd.to_numeric(result["successful_transactions"], errors="coerce").fillna(0).gt(0)
    names: set[str] = set()
    for col in ("join_type", "transaction_type"):
        if col in result.columns:
            names |= set(_clean(result.loc[sold, col]).dropna().unique())
    return names


def build_bc_product_coverage(commission: pd.DataFrame, result: pd.DataFrame, controls_not_shown=(), extra_control_types=()) -> dict:
    """One row per product in the BC report with its status, plus the counts shown on the dashboard.

    controls_not_shown: monthly-control products whose row is not drawn this month (for example the penalty row when the BC
    report has no penalised CSP). They are listed as "Data not available" instead of disappearing.
    extra_control_types: products reconciled this month from a sheet that is only present sometimes (APY: the quarterly
    enrolment sheet, when it matches the BC report that pays that quarter).
    """
    if commission is None or commission.empty or "transaction_type" not in commission.columns:
        return {"products": [], "total": 0, "reconciled": 0, "reconciled_commission": 0.0, "with_data": 0, "monthly_control": 0, "data_not_available": 0}
    cm = commission.copy()
    cm["_type"] = _clean(cm["transaction_type"])
    cm = cm[cm["_type"].notna() & cm["_type"].ne("")]
    cm["_base"] = pd.to_numeric(cm.get("report_base"), errors="coerce")
    cm["_paid"] = pd.to_numeric(cm.get("actual_commission"), errors="coerce")
    if "csp_id" not in cm.columns:
        cm["csp_id"] = pd.NA
    grouped = cm.groupby("_type", dropna=False).agg(
        bc_count=("_base", lambda v: v.sum(min_count=1)),
        bc_commission=("_paid", lambda v: v.sum(min_count=1)),
        csp_count=("csp_id", "nunique"),
    ).reset_index()

    source = _source_names(result)
    extra = {str(t).strip().upper() for t in extra_control_types}
    products = []
    for _, row in grouped.iterrows():
        name = str(row["_type"])
        has_source = name in source or bool(SOURCE_ALIASES.get(name, set()) & source)
        if has_source:
            status = RECONCILED
        elif (name in MONTHLY_CONTROL_TYPES or name in extra) and name not in set(controls_not_shown):
            status = MONTHLY_CONTROL
        else:
            status = DATA_NOT_AVAILABLE
        products.append({
            "product": name,
            "status": status,
            "basis": {RECONCILED: "TRANSACTION_FILE", MONTHLY_CONTROL: "SBI_MONTHLY_SHEET"}.get(status),
            "remark": REMARK_NOT_AVAILABLE if status == DATA_NOT_AVAILABLE else "",
            "bc_count": None if pd.isna(row["bc_count"]) else round(float(row["bc_count"]), 2),
            "bc_commission": None if pd.isna(row["bc_commission"]) else round(float(row["bc_commission"]), 2),
            "csp_count": int(row["csp_count"]),
        })
    order = {DATA_NOT_AVAILABLE: 2, MONTHLY_CONTROL: 1, RECONCILED: 0}
    products.sort(key=lambda p: (order[p["status"]], -(p["bc_commission"] or 0.0)))
    count = lambda s: sum(1 for p in products if p["status"] == s)
    reconciled = [p for p in products if p["status"] != DATA_NOT_AVAILABLE]
    return {
        "products": products,
        "total": len(products),
        "reconciled": len(reconciled),
        "reconciled_commission": round(sum((p["bc_commission"] or 0.0) for p in reconciled), 2),
        "with_data": count(RECONCILED),
        "monthly_control": count(MONTHLY_CONTROL),
        "data_not_available": count(DATA_NOT_AVAILABLE),
        "data_not_available_commission": round(sum((p["bc_commission"] or 0.0) for p in products if p["status"] == DATA_NOT_AVAILABLE), 2),
    }
