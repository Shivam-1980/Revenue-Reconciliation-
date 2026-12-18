"""Penalty / deduction details of one month, taken from the BC workbook.

The dashboard's "Penalty / deduction" card shows one number. This builds the lines behind it, for any month:
  * every penalty line the CSP-wise sheet deducts (who, which circle, how much, which penalty type),
  * the workbook's own "Inactive CSP Penalty" sheet (who was penalised, amount and realised amount) matched to those lines,
  * the circle-wise penalty recovery from "Circle Wise Break Up",
  * totals by penalty type.
It only reads what the bank sent; it never decides who should have been penalised.
"""
from __future__ import annotations

import io
import re

import pandas as pd

PENALTY_LABEL_RE = re.compile(r'(?<![A-Z])(?:PENAL|FINE|DEDUCTION|INACTIV)')


def _norm(name) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', str(name).lower()).strip()


def _pick(df: pd.DataFrame, *names):
    by_norm = {}
    for c in df.columns:
        by_norm.setdefault(_norm(c), c)
    for n in names:                                   # in the order asked: 'Circle Name' before 'Circle'
        if _norm(n) in by_norm:
            return by_norm[_norm(n)]
    return None


def _clean(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    text = re.sub(r'\s+', ' ', str(v)).strip()
    return text or None


def _csp(v) -> str:
    return re.sub(r'\.0$', '', str(v).strip().upper()) if v is not None and not pd.isna(v) else ''


def read_commission_csv(data: bytes | None) -> pd.DataFrame | None:
    if not data:
        return None
    try:
        return pd.read_csv(io.BytesIO(data), low_memory=False)
    except Exception:
        return None


def build(raw: pd.DataFrame | None, controls: dict | None, *, filename: str | None = None, period: str | None = None,
          fallback_amount: float | None = None, fallback_rows: int | None = None) -> dict:
    """raw: the BC "CSP Wise Transaction Type Wise" rows (any column spelling); controls: workbook_source_controls."""
    controls = controls or {}
    sheet_rows = controls.get('inactive_penalty_rows') or []
    circle_rows = controls.get('circle_penalty_rows') or []
    lines = []           # one row per CSP and penalty type
    if raw is not None and not raw.empty:
        c_type = _pick(raw, 'Transaction Type', 'transaction_type')
        c_csp = _pick(raw, 'CSP Code', 'csp_id')
        c_amt = _pick(raw, 'Commission', 'actual_commission')
        c_name = _pick(raw, 'CSP Name', 'csp_name')
        c_circle = _pick(raw, 'Circle Name', 'circle_name', 'Circle')
        c_bc = _pick(raw, 'BC Code', 'bc_code')
        c_units = _pick(raw, 'Num Txns / Avg Bal', 'num txns', 'successful_transactions')
        if c_type and c_csp and c_amt:
            tt = raw[c_type].astype('string').str.upper()
            hit = raw[tt.str.contains(PENALTY_LABEL_RE, na=False)]
            for _, r in hit.iterrows():
                amt = pd.to_numeric(r.get(c_amt), errors='coerce')
                if pd.isna(amt) or amt == 0:
                    continue
                units = pd.to_numeric(r.get(c_units), errors='coerce') if c_units else None
                lines.append({
                    'csp_id': _csp(r.get(c_csp)), 'csp_name': _clean(r.get(c_name)) if c_name else None,
                    'circle': _clean(r.get(c_circle)) if c_circle else None, 'bc_code': _clean(r.get(c_bc)) if c_bc else None,
                    'penalty_type': _clean(r.get(c_type)), 'units': None if units is None or pd.isna(units) else float(units),
                    'amount': float(abs(amt)), 'is_credit': bool(amt < 0),
                })
    # Names from the penalty sheet fill what the CSP-wise sheet does not carry.
    sheet = {}
    for r in sheet_rows:
        k = _csp(r.get('csp_id'))
        if not k:
            continue
        cur = sheet.setdefault(k, {'penalty_amount': 0.0, 'realised_penalty': 0.0, 'csp_name': r.get('csp_name'), 'bc_code': r.get('bc_code')})
        cur['penalty_amount'] += float(r.get('penalty_amount') or 0.0)
        cur['realised_penalty'] += float(r.get('realised_penalty') if r.get('realised_penalty') is not None else (r.get('penalty_amount') or 0.0))
    per_csp = {}
    for ln in lines:
        d = per_csp.setdefault(ln['csp_id'], {'csp_id': ln['csp_id'], 'csp_name': ln['csp_name'], 'circle': ln['circle'], 'bc_code': ln['bc_code'],
                                              'penalty_types': [], 'lines': 0, 'deducted_amount': 0.0})
        d['lines'] += 1
        d['deducted_amount'] += -ln['amount'] if ln['is_credit'] else ln['amount']
        if ln['penalty_type'] and ln['penalty_type'] not in d['penalty_types']:
            d['penalty_types'].append(ln['penalty_type'])
        d['csp_name'] = d['csp_name'] or ln['csp_name']
    rows = []
    sheet_available = bool(sheet)
    for k in sorted(set(per_csp) | set(sheet)):
        d = per_csp.get(k) or {'csp_id': k, 'csp_name': None, 'circle': None, 'bc_code': None, 'penalty_types': [], 'lines': 0, 'deducted_amount': None}
        s = sheet.get(k)
        d = dict(d)
        d['csp_name'] = d.get('csp_name') or (s or {}).get('csp_name')
        d['bc_code'] = d.get('bc_code') or (s or {}).get('bc_code')
        d['deducted_amount'] = None if d['deducted_amount'] is None else round(d['deducted_amount'], 2)
        d['penalty_sheet_amount'] = None if s is None else round(s['penalty_amount'], 2)
        d['penalty_sheet_realised'] = None if s is None else round(s['realised_penalty'], 2)
        if not sheet_available:
            d['status'] = 'DEDUCTED'                       # no penalty sheet to compare with
        elif s is None:
            d['status'] = 'NOT_IN_PENALTY_SHEET'
        elif d['deducted_amount'] is None:
            d['status'] = 'NOT_DEDUCTED_BY_BC'
        else:
            d['status'] = 'MATCHED' if abs(d['deducted_amount'] - s['realised_penalty']) < 0.005 else 'AMOUNT_DIFFERENCE'
        d['difference'] = None if (s is None or d['deducted_amount'] is None) else round(d['deducted_amount'] - s['realised_penalty'], 2)
        rows.append(d)
    rows.sort(key=lambda x: (x['status'] in ('MATCHED', 'DEDUCTED'), -(x['deducted_amount'] or 0.0), x['csp_id']))

    by_type = {}
    for ln in lines:
        t = by_type.setdefault(ln['penalty_type'] or 'Penalty', {'penalty_type': ln['penalty_type'] or 'Penalty', 'csp_count': set(), 'amount': 0.0})
        t['csp_count'].add(ln['csp_id']); t['amount'] += -ln['amount'] if ln['is_credit'] else ln['amount']
    by_type_rows = [{'penalty_type': v['penalty_type'], 'csp_count': len(v['csp_count']), 'amount': round(v['amount'], 2)} for v in by_type.values()]
    by_type_rows.sort(key=lambda x: -x['amount'])

    by_circle = {}
    for d in rows:
        if d['deducted_amount'] is None:
            continue
        c = by_circle.setdefault(d['circle'] or 'Not stated', {'circle': d['circle'] or 'Not stated', 'csp_count': 0, 'amount': 0.0})
        c['csp_count'] += 1; c['amount'] += d['deducted_amount']
    by_circle_rows = sorted(({**v, 'amount': round(v['amount'], 2)} for v in by_circle.values()), key=lambda x: -x['amount'])

    deducted_total = round(sum(d['deducted_amount'] for d in rows if d['deducted_amount'] is not None), 2) if lines else None
    sheet_total = round(sum(v['realised_penalty'] for v in sheet.values()), 2) if sheet_available else None
    circle_total = round(sum(float(c.get('total') or 0.0) for c in circle_rows), 2) if circle_rows else None
    attention = [d for d in rows if d['status'] not in ('MATCHED', 'DEDUCTED')]
    have_lines = bool(lines) or sheet_available
    return {
        'period': period, 'source': filename,
        'available': have_lines,
        'total_deducted': deducted_total if deducted_total is not None else (fallback_amount if not have_lines else None),
        'penalised_csps': len(rows) if have_lines else (fallback_rows or 0),
        'penalty_sheet_total': sheet_total, 'circle_statement_total': circle_total,
        'checks': {
            'lines_vs_penalty_sheet': None if (deducted_total is None or sheet_total is None) else ('MATCHED' if abs(deducted_total - sheet_total) < 0.005 else 'DIFFERENCE'),
            'lines_vs_circle_statement': None if (deducted_total is None or circle_total is None) else ('MATCHED' if abs(deducted_total - circle_total) < 0.005 else 'DIFFERENCE'),
            'csps_needing_attention': len(attention),
        },
        'rows': rows, 'by_type': by_type_rows, 'by_circle': by_circle_rows, 'circle_statement': circle_rows,
        'note': None if have_lines else (
            'The detailed penalty lines are not available for this month (its BC file was saved before penalty details were kept). '
            'Restore the month files and run reconciliation again to see the CSP-wise list.'),
    }
