import pandas as pd
from app.services.recon_scorecard import compute_scorecard


def _row(csp, succ, exp, act, approved=True, bank=None, mtype='TRANSACTION_COUNT', supp=False):
    return dict(csp_id=csp, successful_transactions=succ, expected_commission=exp, actual_comparable_commission=act,
                actual_commission=act if bank is None else bank, settlement_rule_approved=approved, measurement_type=mtype, is_supplemental=supp)


def test_empty_frame_is_not_available():
    assert compute_scorecard(pd.DataFrame())['available'] is False


def test_value_weighted_and_no_netting():
    df = pd.DataFrame([
        _row('A', 10, 100.0, 100.0),        # exact
        _row('B', 10, 1000.0, 900.0),       # shortfall 100
        _row('C', 10, 500.0, 550.0),        # excess 50
        _row('D', 10, 100.0, 100.4),        # rounding, inside tolerance
    ])
    s = compute_scorecard(df)
    v = s['value']
    assert v['shortfall'] == 100.0 and v['excess'] == 50.0 and v['gross_variance'] == 150.0
    assert s['accuracy_pct'] == round(100 - 150 / 1700.0 * 100, 2)      # shortfall and excess both count
    assert s['groups']['comparable'] == 4 and s['groups']['within_tolerance'] == 2
    assert 0 <= s['overall_pct'] <= 100


def test_population_classes():
    df = pd.DataFrame([
        _row('A', 5, 50.0, 50.0),
        _row('B', 5, 40.0, None, bank=None),                  # missing from bank
        _row('C', 0, None, None, bank=70.0),                  # bank only
        _row('D', 5, None, None, approved=False, bank=30.0),  # no approved rule
        _row('E', 5, 99.0, 99.0, mtype='INCENTIVE', supp=True),  # supplemental, out of scope
    ])
    s = compute_scorecard(df)
    g, v = s['groups'], s['value']
    assert (g['comparable'], g['missing_from_bank'], g['paid_without_source'], g['paid_without_approved_rule']) == (1, 1, 1, 1)
    assert v['missing_from_bank_expected'] == 40.0 and v['paid_without_source'] == 70.0 and v['paid_without_approved_rule'] == 30.0
    assert s['coverage_pct'] == round(50 / (50 + 30 + 70) * 100, 2)
    assert s['overall_pct'] == round(50 / (50 + 40 + 70 + 30) * 100, 2)


def test_never_above_100_or_below_0():
    df = pd.DataFrame([_row('A', 1, 10.0, 1000.0)])        # huge over-payment
    s = compute_scorecard(df)
    assert s['accuracy_pct'] == 0.0 and 0 <= s['overall_pct'] <= 100
