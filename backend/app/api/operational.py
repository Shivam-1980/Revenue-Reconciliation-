from pathlib import Path
from typing import Optional
import threading
import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from app.api.reconciliation import load_result, TX, CM, RM, rec
from app.services.upload_metadata import load_metadata
from app.services.reconciliation_engine import resolve_transaction_type, build_reference_type_map, norm, ACCOUNT_OPEN_RULE
from app.services.number_parser import parse_numeric_series, parse_date_series
from app.services.commission_engine import add_expected_commission

router = APIRouter()

_TRACE_CACHE = {}
WORKSPACE_LOCK = threading.RLock()   # held while the workspace files are read for the table, and while the workspace is cleared
_SUCCESS = {'SUCCESS', 'SUCCESSFUL', 'SUCCEEDED', 'COMPLETED'}
_AMOUNT_BUCKETED = ('INITIAL DEPOSIT', 'CUSTOMER ENROLL FOR SSS')
_EMPTY_GROUPS = ['csp_id', 'join_type']


def _stat_key(path):
    try:
        st = Path(path).stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _build_trace(tx, cm, r, statuses=_SUCCESS):
    """Every transaction in `statuses` with its row-level expected commission and the group-level controls joined
    for context. This is the expensive part (hundreds of thousands of rows), so callers cache it per source version."""
    tx = tx.copy()
    if 'transaction_date' in tx.columns:
        tx['transaction_date'] = parse_date_series(tx['transaction_date'])
    tx['csp_id'] = tx['csp_id'].astype('string').fillna('').str.strip().str.upper()
    tx['transaction_type'] = tx['transaction_type'].astype('string').fillna('').str.strip().str.upper()
    st = tx.get('status', pd.Series('', index=tx.index)).astype(str).str.strip().str.upper()
    tx = tx[st.isin(statuses)].reset_index(drop=True)
    rules = pd.read_csv(RM, low_memory=False) if RM.exists() else None
    ref_map = build_reference_type_map(cm, rules)
    tx['amount'] = parse_numeric_series(tx.get('amount'))
    # The resolved type depends only on the label (and the amount for the few amount-bucketed labels), so resolve
    # each distinct pair once instead of once per row.
    amt = tx['amount'].where(tx['transaction_type'].isin(_AMOUNT_BUCKETED), -1.0)
    lookup = {}
    for t, a in set(zip(tx['transaction_type'], amt)):
        lookup[(t, a)] = resolve_transaction_type(t, a if t in _AMOUNT_BUCKETED else None, ref_map)
    tx['_join_type'] = [lookup[k] for k in zip(tx['transaction_type'], amt)]
    tx['rule_type'] = tx['_join_type']
    tx.loc[tx['transaction_type'].eq('INITIAL DEPOSIT'), 'rule_type'] = ACCOUNT_OPEN_RULE
    mapped = tx[tx['_join_type'].notna()].copy()
    if rules is not None and not mapped.empty:
        mapped, _ = add_expected_commission(mapped, rules)
        tx.loc[mapped.index, ['expected_commission', 'commission_rule_id', 'rate_status']] = mapped[['expected_commission', 'commission_rule_id', 'rate_status']]
    else:
        tx['expected_commission'] = pd.NA; tx['commission_rule_id'] = pd.NA; tx['rate_status'] = 'Rate Master Missing'

    # Group-level controls are joined only for status/context. They are never exposed
    # under transaction-level actual/gap field names.
    rr = r.reindex(columns=['csp_id', 'join_type', 'expected_commission', 'actual_comparable_commission', 'financial_gap', 'financial_gap_status', 'reconciliation_status']).copy()
    rr['join_type'] = rr['join_type'].astype('string').fillna('')
    rr = rr.rename(columns={
        'expected_commission': 'group_expected_commission',
        'actual_comparable_commission': 'group_actual_comparable_commission',
        'financial_gap': 'group_financial_gap',
        'financial_gap_status': 'group_financial_status',
        'reconciliation_status': 'group_reconciliation_status'
    })
    tx = tx.merge(rr, left_on=['csp_id', '_join_type'], right_on=['csp_id', 'join_type'], how='left')
    return tx.drop(columns=['_join_type', 'join_type'], errors='ignore')


def _cached_trace(key, make):
    hit = _TRACE_CACHE.get('v')
    if hit and hit[0] == key:
        return hit[1]
    table = make()
    _TRACE_CACHE.clear()
    _TRACE_CACHE['v'] = (key, table)
    return table


@router.get('/transactions')
def transaction_trace(
    search: str = '',
    csp: str = '',
    transaction_type: str = '',
    status: str = '',
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    period_key: Optional[str] = Query(None),
):
    """Transaction-level traceability with explicit separation of row-level expected
    commission and group-level actual/gap controls. No aggregate actual is copied into
    a transaction row as if it were a transaction-level receipt.
    """
    from app.services.reconciliation_engine import _mapping_master_mtime
    statuses = {status.strip().upper()} if status else _SUCCESS
    saved = isinstance(period_key, str) and bool(period_key) and period_key != 'current'
    if saved:
        # A saved month: its own stored upload and saved result, never the current workspace.
        from app.services import period_view
        try:
            raw_tx = period_view.source_frame(period_key, 'transactions', as_text=False, cleaned=True)
            cm = period_view.source_frame(period_key, 'commission', as_text=False, cleaned=True)
            key = ('saved', period_key, period_view.version(period_key), _stat_key(RM), _mapping_master_mtime(), tuple(sorted(statuses)))
        except period_view.PeriodNotFound:
            raise HTTPException(404, 'No saved upload exists for this month.')
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        groups = period_view.result_frame(period_key)
        if groups is None:
            groups = pd.DataFrame(columns=_EMPTY_GROUPS)
        make = lambda: _build_trace(raw_tx, cm, groups, statuses)
    else:
        groups = load_result()
        key = ('current', _stat_key(TX), _stat_key(CM), _stat_key(RM), _mapping_master_mtime(), len(groups),
               _stat_key(TX.parent.parent / 'reconciliation_cache.csv'), tuple(sorted(statuses)))
        def make():
            with WORKSPACE_LOCK:
                return _build_trace(pd.read_csv(TX, low_memory=False), pd.read_csv(CM, low_memory=False), groups, statuses)
    tx = _cached_trace(key, make)
    if csp:
        tx = tx[tx['csp_id'].eq(csp.strip().upper())]
    if transaction_type:
        tx = tx[tx['transaction_type'].eq(transaction_type.strip().upper())]
    if search:
        q = search.strip().upper()
        try:
            mask = (
                tx.get('transaction_id', pd.Series('', index=tx.index)).astype(str).str.upper().str.contains(q, regex=False, na=False)
                | tx['csp_id'].str.contains(q, regex=False, na=False)
                | tx['transaction_type'].str.contains(q, regex=False, na=False)
            )
        except Exception:
            raise HTTPException(400, 'The search text could not be used.')
        tx = tx[mask]
    total = len(tx)
    cols = [c for c in [
        'transaction_id', 'csp_id', 'transaction_type', 'transaction_date', 'amount', 'status',
        'expected_commission', 'commission_rule_id', 'rate_status',
        'group_expected_commission', 'group_actual_comparable_commission', 'group_financial_gap',
        'group_financial_status', 'group_reconciliation_status'
    ] if c in tx.columns]
    page = tx.iloc[offset:offset + limit][cols].copy()
    page['actual_commission_basis'] = 'CSP + transaction type aggregate; BC source has no transaction reference'
    return {'total': total, 'offset': offset, 'limit': limit, 'rows': rec(page),
            'control_note': 'Expected commission is transaction-level where the approved rule applies. Actual commission and financial gap are group-level controls and are never presented as transaction-level received amounts.'}

@router.get('/drilldown')
def drilldown(csp: str = '', transaction_type: str = ''):
    r = load_result()
    if not csp and not transaction_type:
        raise HTTPException(400, 'Provide csp or transaction_type for drill-down.')
    x = r.copy()
    if csp: x = x[x['csp_id'].astype(str).str.upper().eq(csp.strip().upper())]
    if transaction_type: x = x[(x['transaction_type'].astype(str).str.upper().eq(transaction_type.strip().upper())) | (x['join_type'].astype(str).str.upper().eq(transaction_type.strip().upper()))]
    return rec(x.sort_values(['csp_id','transaction_type']).reset_index(drop=True))

@router.get('/run-readiness')
def run_readiness():
    meta = load_metadata()
    checks = {
        'transactions_present': bool(TX.exists() and meta.get('transactions')),
        'commission_present': bool(CM.exists() and meta.get('commission')),
        'rate_master_present': bool(RM.exists() and meta.get('rate_master')),
        'transaction_commission_same_batch': bool(meta.get('transactions') and meta.get('commission') and meta['transactions'].get('batch_id') == meta['commission'].get('batch_id')),
    }
    tx = meta.get('transactions') or {}; cm = meta.get('commission') or {}
    overlap = True
    if all([tx.get('period_start'), tx.get('period_end'), cm.get('period_start'), cm.get('period_end')]):
        overlap = not (tx['period_end'] < cm['period_start'] or cm['period_end'] < tx['period_start'])
    checks['period_overlap'] = overlap
    checks['ready'] = all(checks.values())
    return {'ready': checks['ready'], 'checks': checks, 'message': 'All required current-period sources are validated and aligned.' if checks['ready'] else 'One or more source controls are not satisfied.'}
