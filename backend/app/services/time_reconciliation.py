import pandas as pd
from .transaction_processor import get_successful_transactions
from .reconciliation_engine import norm, resolve_transaction_type, build_reference_type_map, canonical_key, ACCOUNT_OPEN_RULE, infer_ekyc_from_bank_lines
from .commission_engine import add_expected_commission
from .number_parser import parse_numeric_series, parse_date_series
from .repeat_rule import repeat_day_groups
from pathlib import Path
import hashlib, json

CACHE_DIR=Path(__file__).resolve().parents[1]/"data"/"period_cache"

def _map_tx(df, cm_df, rules):
    tx=df.copy()
    tx["csp_id"]=tx["csp_id"].map(norm)
    tx["transaction_type"]=tx["transaction_type"].map(norm)
    tx["amount"]=parse_numeric_series(tx["amount"])
    tx["transaction_date"]=parse_date_series(tx["transaction_date"])
    ref_map=build_reference_type_map(cm_df,rules)
    tx["join_type"]=[resolve_transaction_type(t,a,ref_map,d) for t,a,d in zip(tx["transaction_type"],tx["amount"],tx["transaction_date"])]
    tx["rule_type"]=tx["join_type"]
    tx.loc[tx["transaction_type"].eq("INITIAL DEPOSIT"),"rule_type"]=ACCOUNT_OPEN_RULE
    # Same as the monthly reconciliation: account opening is e-KYC when the bank's own report proves it.
    if "kyc_type" in tx.columns:
        from .rate_master import _normalize_kyc
        tx["kyc_type"]=tx["kyc_type"].map(_normalize_kyc)
    else:
        tx["kyc_type"]=""
    tx=infer_ekyc_from_bank_lines(tx,build_reference_type_map(cm_df))
    return tx

def _price_with_repeats(mapped, rules):
    """Expected commission with the repeat rule, the same way as the monthly reconciliation.

    The bank pays a customer's same-day transactions at one CSP (same type) as ONE transaction on the combined amount:
    the first one is priced on the day's total, the later ones (repeats) get 0 and are not payable. When the combined
    amount cannot be priced (above a slab limit, no rule) the bank pays each on its own and the day is not a repeat.
    Needs the columns repeat_not_payable, repeat_day_amount and repeat_day_group (from repeat_day_groups)."""
    lead=mapped["repeat_day_amount"].notna()
    in_group=mapped["repeat_day_group"].ge(0)
    single=None
    if in_group.any() and rules is not None and not rules.empty:
        # calculate_expected directly: a second add_expected_commission call would evict its one-entry cache.
        from .rate_master import calculate_expected
        single,_=calculate_expected(mapped[in_group].copy(),rules)
    priced=mapped.copy()
    if lead.any():
        priced.loc[lead,"amount"]=priced.loc[lead,"repeat_day_amount"]
    priced,_=add_expected_commission(priced,rules)
    if single is not None and lead.any():
        lead_idx=priced.index[lead.reindex(priced.index,fill_value=False).to_numpy()]
        status=priced.loc[lead_idx,"rate_status"].astype("string").str.startswith("Applied").fillna(False)
        failed=pd.to_numeric(priced.loc[lead_idx].get("condition_failure",0),errors="coerce").fillna(0).ne(0)
        bad=lead_idx[(~status | failed).to_numpy()]
        # Split only when each transaction can be priced alone (a limit case); if not (e.g. no CSP geography) the
        # combined amount is not the reason and the customer-day stays a repeat. Same as reconciliation_engine.
        s_ok=(single["rate_status"].astype("string").str.startswith("Applied").fillna(False)
              & pd.to_numeric(single.get("condition_failure",0),errors="coerce").fillna(0).eq(0))
        group_ok=s_ok.groupby(mapped.loc[single.index,"repeat_day_group"]).all()
        bad=bad[[bool(group_ok.get(g,False)) for g in priced.loc[bad,"repeat_day_group"]]]
        if len(bad):
            rows=priced.index[priced["repeat_day_group"].isin(set(priced.loc[bad,"repeat_day_group"]))]
            cols=[c for c in single.columns if c in priced.columns and c!="amount"]
            priced.loc[rows,cols]=single.loc[rows,cols]
            priced.loc[rows,"repeat_not_payable"]=0
    repeat=priced["repeat_not_payable"].eq(1)
    priced.loc[repeat & priced["expected_commission"].notna(),"expected_commission"]=0.0
    return priced

def _actual_by_period(cm_df, mapped_tx, grain, commission_date_granularity="date"):
    if "commission_date" not in cm_df.columns:
        return None, False
    if grain=="day" and commission_date_granularity in {"month","period"}:
        return None, False
    cm=cm_df.copy()
    cd=parse_date_series(cm["commission_date"])
    cm=cm.loc[cd.notna()].copy()
    if cm.empty:
        return None, False
    cm["commission_date"]=parse_date_series(cm["commission_date"])
    cm["csp_id"]=cm["csp_id"].map(norm)
    cm["transaction_type"]=cm["transaction_type"].map(norm)
    cm["actual_commission"]=parse_numeric_series(cm["actual_commission"])
    cm=cm[cm["actual_commission"].notna()].copy()
    if cm.empty:
        return None, True
    # Only commission categories that have a corresponding successful transaction
    # CSP + canonical type are comparable. Non-transactional BC categories remain excluded.
    ref_map=build_reference_type_map(mapped_tx[["join_type"]].rename(columns={"join_type":"transaction_type"}))
    cm["join_type"]=cm["transaction_type"].map(lambda x: ref_map.get(canonical_key(x)))
    pairs=set(zip(mapped_tx["csp_id"],mapped_tx["join_type"]))
    cm=cm[cm.apply(lambda row: (row["csp_id"],row["join_type"]) in pairs,axis=1)].copy()
    if cm.empty:
        return pd.DataFrame(columns=["period","actual_commission"]), True
    if grain=="month": cm["period"]=cm["commission_date"].dt.to_period("M").astype(str)
    else: cm["period"]=cm["commission_date"].dt.date.astype(str)
    return cm.groupby("period",as_index=False)["actual_commission"].sum(), True

def time_reconciliation(tx_df, cm_df, rules, grain="day", cache_key=None, commission_date_granularity="date", start_date=None, end_date=None, csp_id=None, transaction_type=None):
    """Return date-driven reconciliation for every day/month in the uploaded period.

    The transaction side is always derived from transaction dates. BC actuals are only
    allocated to a day/month when the commission source contains a usable commission
    date. No daily allocation is invented from an aggregated monthly BC amount.
    Optional filters are applied after normalization so the same engine works for all
    months, a custom date range, one CSP, or one transaction type.
    """
    if grain not in {"day","month"}: raise ValueError("grain must be day or month")
    tx=_map_tx(get_successful_transactions(tx_df),cm_df,rules)
    if tx.empty:
        return pd.DataFrame(columns=["period","successful_transactions","repeat_transactions","payable_transactions","eligible_transactions","unresolved_transactions","coverage_pct","transaction_amount","expected_commission","actual_commission","variance","actual_commission_status"])

    # Repeats are found on the whole upload before any filter, so a filtered view counts them the same way.
    rg=repeat_day_groups(tx)
    tx["repeat_not_payable"]=rg["repeat"].astype(int)
    tx["repeat_day_amount"]=rg["day_amount"]
    tx["repeat_day_group"]=rg["day_group"]
    date=parse_date_series(tx["transaction_date"])
    tx=tx.loc[date.notna()].copy()
    tx["transaction_date"]=parse_date_series(tx["transaction_date"])
    if start_date:
        sd=pd.to_datetime(start_date,errors='coerce')
        if pd.notna(sd): tx=tx.loc[tx["transaction_date"]>=sd]
    if end_date:
        ed=pd.to_datetime(end_date,errors='coerce')
        if pd.notna(ed): tx=tx.loc[tx["transaction_date"]<=ed + pd.Timedelta(days=1)-pd.Timedelta(microseconds=1)]
    if csp_id and str(csp_id).strip(): tx=tx.loc[tx["csp_id"].eq(norm(csp_id))]
    if transaction_type and str(transaction_type).strip():
        wanted=norm(transaction_type)
        tx=tx.loc[tx["join_type"].eq(wanted) | tx["transaction_type"].eq(wanted)]
    if tx.empty:
        return pd.DataFrame(columns=["period","successful_transactions","repeat_transactions","payable_transactions","eligible_transactions","unresolved_transactions","coverage_pct","transaction_amount","expected_commission","actual_commission","variance","actual_commission_status"])

    mapped=tx[tx["join_type"].notna()].copy()
    mapped=_price_with_repeats(mapped,rules)
    mapped["period"]=mapped["transaction_date"].dt.to_period("M").astype(str) if grain=="month" else mapped["transaction_date"].dt.date.astype(str)
    all_tx=tx.assign(period=tx["transaction_date"].dt.to_period("M").astype(str) if grain=="month" else tx["transaction_date"].dt.date.astype(str))
    total=all_tx.groupby("period",as_index=False).agg(successful_transactions=("transaction_id","size"),transaction_amount=("amount","sum"))
    if mapped.empty:
        txg=total.copy(); txg["eligible_transactions"]=0; txg["settlement_approved_transactions"]=0; txg["unresolved_transactions"]=txg["successful_transactions"]; txg["provisional_transactions"]=0; txg["coverage_pct"]=0.0; txg["settlement_coverage_pct"]=0.0; txg["expected_commission"]=pd.NA; txg["repeat_transactions"]=0
    else:
        mapped["_calculated"] = mapped.get("rate_status",pd.Series(index=mapped.index,dtype=object)).astype('string').str.startswith("Applied") & mapped["expected_commission"].notna()
        mapped["_settlement_approved"] = mapped.get("rate_status",pd.Series(index=mapped.index,dtype=object)).eq("Applied") & mapped["expected_commission"].notna()
        mg=mapped.groupby("period",as_index=False).agg(eligible_transactions=("_calculated","sum"),settlement_approved_transactions=("_settlement_approved","sum"),expected_commission=("expected_commission",lambda x:x.sum(min_count=1)),repeat_transactions=("repeat_not_payable","sum"))
        txg=total.merge(mg,on="period",how="left")
        txg["repeat_transactions"]=txg["repeat_transactions"].fillna(0).astype(int)
        txg["eligible_transactions"]=txg["eligible_transactions"].fillna(0).astype(int)
        txg["settlement_approved_transactions"]=txg["settlement_approved_transactions"].fillna(0).astype(int)
        txg["unresolved_transactions"]=txg["successful_transactions"]-txg["eligible_transactions"]
        txg["provisional_transactions"]=txg["eligible_transactions"]-txg["settlement_approved_transactions"]
        txg["coverage_pct"]=((txg["eligible_transactions"]/txg["successful_transactions"])*100).where(txg["successful_transactions"].gt(0),0).round(2)
        txg["settlement_coverage_pct"]=((txg["settlement_approved_transactions"]/txg["successful_transactions"])*100).where(txg["successful_transactions"].gt(0),0).round(2)

    # Payable = successful minus repeats (the bank pays a customer-day once).
    txg["payable_transactions"]=(txg["successful_transactions"]-txg["repeat_transactions"]).clip(lower=0)
    actual_only=pd.Series(False,index=txg.index)
    actual,available=_actual_by_period(cm_df,mapped,grain,commission_date_granularity)
    if actual is None:
        txg["actual_commission"]=pd.NA
        status="Not available by date in commission source; no daily allocation made"
    else:
        unfiltered=not (start_date or end_date or (csp_id and str(csp_id).strip()) or (transaction_type and str(transaction_type).strip()))
        txg=txg.merge(actual,on="period",how="outer" if unfiltered else "left")
        # Periods that exist only on the actual (BC) side are kept, not silently dropped.
        actual_only=txg["successful_transactions"].isna()
        for col in ("successful_transactions","eligible_transactions","settlement_approved_transactions","unresolved_transactions","provisional_transactions","coverage_pct","settlement_coverage_pct","transaction_amount","repeat_transactions","payable_transactions"):
            if col in txg.columns: txg.loc[actual_only,col]=0
        status="Available by date" if available else "No comparable dated commission activity"
    txg["variance"]=pd.NA
    comparable=txg["actual_commission"].notna() & txg["expected_commission"].notna() & txg["settlement_coverage_pct"].eq(100)
    txg.loc[comparable,"variance"]=pd.to_numeric(txg.loc[comparable,"expected_commission"],errors='coerce')-pd.to_numeric(txg.loc[comparable,"actual_commission"],errors='coerce')
    txg["actual_commission_status"]=status
    if "actual_commission" in txg.columns and "expected_commission" in txg.columns:
        actual_only=txg["successful_transactions"].eq(0) & txg["actual_commission"].notna()
    txg["reconciliation_status"]=txg.apply(lambda r: 'Unresolved Coverage' if float(r.get('coverage_pct',0) or 0)<100 else ('Matched' if pd.notna(r.get('variance')) and abs(float(r['variance']))<0.005 else ('Shortfall' if pd.notna(r.get('variance')) and float(r['variance'])>0 else ('Excess' if pd.notna(r.get('variance')) else 'Actual Not Comparable'))),axis=1)
    txg.loc[actual_only.reindex(txg.index,fill_value=False),"reconciliation_status"]="Actual only"
    return txg.sort_values("period").reset_index(drop=True)

