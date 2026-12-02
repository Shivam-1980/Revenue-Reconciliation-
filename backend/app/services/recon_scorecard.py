"""Revenue reconciliation scorecard: value-weighted, month-independent KPIs.

Industry practice for commission / revenue reconciliation (payment, billing and BC settlement controls):
  * measure in MONEY first and in item counts second (a Rs 5 break and a Rs 1 lakh break are not equal);
  * never net shortfall against excess: leakage (under-payment) and over-payment are reported separately and BOTH count as error;
  * state the population: what could be compared (coverage) and what could not (missing on either side, no approved rule);
  * use a small, fixed tolerance for rounding so paisa differences are not breaks;
  * give every KPI a red/amber/green status from fixed thresholds, so results are comparable month to month.

Pure function of the reconciliation result frame; it holds no month, file or CSP specific rule.
"""
import numpy as np
import pandas as pd

ROUNDING_TOLERANCE = 1.00          # Rs per CSP+type group; below this a difference is rounding, not a break
RAG = {                            # (green at or above, amber at or above)
    'accuracy_pct': (99.0, 95.0),
    'coverage_pct': (95.0, 85.0),
    'overall_pct': (95.0, 85.0),
}
DEFINITIONS = {
    'accuracy_pct': '100% - (shortfall + excess) / expected commission, on groups that have an approved rule and a bank amount.',
    'coverage_pct': 'Bank money that could be checked against an approved rule / all bank transaction money (checked + no-rule + paid with no source).',
    'overall_pct': 'Correctly paid value / all value in scope (checked, missing from bank, paid without source, no approved rule).',
    'leakage': 'Shortfall: bank paid less than the approved rule says.',
    'overpayment': 'Excess: bank paid more than the approved rule says.',
}


def _num(df, col):
    return pd.to_numeric(df[col], errors='coerce') if col in df.columns else pd.Series(np.nan, index=df.index)


def _rag(key, value):
    if value is None:
        return 'NA'
    green, amber = RAG[key]
    return 'GREEN' if value >= green else ('AMBER' if value >= amber else 'RED')


def _pct(part, whole):
    return round(float(part) / float(whole) * 100.0, 2) if whole and float(whole) > 0 else None


def compute_scorecard(r, tolerance=ROUNDING_TOLERANCE):
    if r is None or len(r) == 0:
        return {'available': False, 'definitions': DEFINITIONS}
    supp = r['is_supplemental'].astype('boolean').fillna(False).astype(bool) if 'is_supplemental' in r.columns else pd.Series(False, index=r.index)
    mtype = r['measurement_type'].astype('string').fillna('') if 'measurement_type' in r.columns else pd.Series('TRANSACTION_COUNT', index=r.index)
    # Only transaction groups belong here; incentives, penalties and balances have their own controls.
    scope = ~supp & (mtype.eq('TRANSACTION_COUNT') | (_num(r, 'successful_transactions').fillna(0) > 0))
    succ = _num(r, 'successful_transactions').fillna(0)
    expected = _num(r, 'expected_commission')
    comp_actual = _num(r, 'actual_comparable_commission')
    bank = _num(r, 'actual_commission')
    approved = r['settlement_rule_approved'].astype('boolean').fillna(False).astype(bool) if 'settlement_rule_approved' in r.columns else pd.Series(True, index=r.index)

    has_src = scope & succ.gt(0)
    comparable = has_src & approved & expected.notna() & comp_actual.notna()
    missing_bank = has_src & bank.isna() & expected.notna()               # work done, bank paid nothing
    bank_only = scope & succ.eq(0) & bank.notna()                          # bank paid, no source transaction
    no_rule = has_src & ~comparable & ~missing_bank & bank.notna()         # bank paid, rule not approved/known

    e, a = expected[comparable], comp_actual[comparable]
    diff = (e - a)                                                          # + = short-paid, - = over-paid
    short = float(diff[diff.gt(tolerance)].sum())
    excess = float((-diff[diff.lt(-tolerance)]).sum())
    gross = short + excess
    expected_total = float(e.sum())
    correct = float(np.minimum(e, a).sum())
    worth = float(np.maximum(e, a).sum())
    missing_value = float(expected[missing_bank].sum())
    bank_only_value = float(bank[bank_only].sum())
    no_rule_value = float(bank[no_rule].sum())

    n = int(comparable.sum())
    exact = int((diff.abs() <= 0.005).sum())
    within = int((diff.abs() <= tolerance).sum())
    accuracy = max(0.0, min(100.0, 100.0 - gross / expected_total * 100.0)) if expected_total > 0 else None
    accuracy = round(accuracy, 2) if accuracy is not None else None
    coverage = _pct(float(a.sum()), float(a.sum()) + no_rule_value + bank_only_value)
    overall = _pct(correct, worth + missing_value + bank_only_value + no_rule_value)

    return {
        'available': True,
        'tolerance': tolerance,
        'accuracy_pct': accuracy, 'coverage_pct': coverage, 'overall_pct': overall,
        'rag': {'accuracy_pct': _rag('accuracy_pct', accuracy), 'coverage_pct': _rag('coverage_pct', coverage), 'overall_pct': _rag('overall_pct', overall)},
        'value': {
            'expected_comparable': round(expected_total, 2), 'actual_comparable': round(float(a.sum()), 2),
            'shortfall': round(short, 2), 'excess': round(excess, 2), 'gross_variance': round(gross, 2),
            'net_variance': round(float(diff.sum()), 2), 'correctly_paid': round(correct, 2),
            'missing_from_bank_expected': round(missing_value, 2), 'paid_without_source': round(bank_only_value, 2),
            'paid_without_approved_rule': round(no_rule_value, 2),
        },
        'groups': {
            'in_scope': int(scope.sum()), 'comparable': n, 'exact': exact, 'within_tolerance': within,
            'shortfall': int(diff.gt(tolerance).sum()), 'excess': int(diff.lt(-tolerance).sum()),
            'missing_from_bank': int(missing_bank.sum()), 'paid_without_source': int(bank_only.sum()),
            'paid_without_approved_rule': int(no_rule.sum()),
            'match_rate_pct': _pct(within, n), 'strict_match_rate_pct': _pct(exact, n),
        },
        'definitions': DEFINITIONS, 'thresholds': {k: {'green': v[0], 'amber': v[1]} for k, v in RAG.items()},
    }
