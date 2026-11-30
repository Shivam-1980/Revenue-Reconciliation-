import sys
from pathlib import Path
import numpy as np
import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services import loan_lead_reconciliation as ll
from app.services import women_csp_incentive as wc
from app.services import control_kpi as ck
from app.services import reconciliation_engine as re_
from app.services import monthly_expected as me
from app.services import social_security_rules as ssr
from app.services import commission_engine as ce
from app.services import rural_commission as rc


def test_loan_status_negations_not_eligible():
    for bad in ['Not Sanctioned', 'Sanction Rejected', 'Sanction Pending', 'Unsanctioned', 'New Lead', None]:
        assert not ll.is_sanctioned_status(bad), bad
    for good in ['Sanctioned', 'Post Sanctioned Documentation', 'Disbursed']:
        assert ll.is_sanctioned_status(good), good


def test_loan_reconcile_excludes_not_sanctioned_and_dedups():
    leads = pd.DataFrame([
        {'period': '2026-08', 'lead_id': 'L1', 'csp_id': '1A850001', 'loan_product': 'PERSONAL LOAN', 'status': 'Sanctioned', 'sanction_limit': 1, 'expected_base_commission': 10.0},
        {'period': '2026-08', 'lead_id': 'L1', 'csp_id': '1A850001', 'loan_product': 'PERSONAL LOAN', 'status': 'Sanctioned', 'sanction_limit': 1, 'expected_base_commission': 10.0},
        {'period': '2026-08', 'lead_id': 'L2', 'csp_id': '1A850001', 'loan_product': 'PERSONAL LOAN', 'status': 'Not Sanctioned', 'sanction_limit': 1, 'expected_base_commission': 10.0},
    ])
    out = ll.build_reconciliation(leads, None)
    row = out['match_rows'][0]
    assert row['eligible_sanctioned_leads'] == 1
    assert row['expected_base_commission'] == 10.0
    assert out['summary']['sanction_evidence_missing_rows'] == 1


def test_infer_periods_anchored_and_iso():
    assert ll.infer_periods('BC Aug-2025 report') == ['2025-08']
    assert ll.infer_periods('2025-08-01') == ['2025-08']
    assert ll.infer_periods('01/09/2025') == ['2025-09']


def test_women_alias_blank_decimal_and_buckets():
    roster = pd.DataFrame([{'csp_id': '1A850001', 'csp_name': 'A', 'transaction_count': 5},
                           {'csp_id': '1A850002', 'csp_name': 'B', 'transaction_count': 5}])
    bc = pd.DataFrame([
        {'csp_id': 'OLD1', 'transaction_type': 'CASH DEPOSIT', 'actual_commission': 1.25, 'report_base': 1},
        {'csp_id': 'OLD1', 'transaction_type': 'WOMEN CSP INCENTIVE', 'actual_commission': 0.5, 'report_base': 1},
        {'csp_id': '1A850002', 'transaction_type': 'CASH DEPOSIT', 'actual_commission': 100, 'report_base': 1},
        {'csp_id': '', 'transaction_type': 'CASH DEPOSIT', 'actual_commission': 50, 'report_base': 1},
    ])
    out = wc.reconcile_women_csp_incentive(roster, bc, id_aliases={'OLD1': '1A850001'})
    rows = {r['csp_id']: r for r in out['rows']}
    assert set(rows) == {'1A850001', '1A850002'}
    assert rows['1A850001']['expected_incentive'] == 0.13   # 0.125 rounds half-up
    assert rows['1A850001']['category'] == 'AMOUNT VARIANCE'
    assert out['summary']['amount_variance_csp_count'] == 1
    assert out['summary']['blank_id_bank_rows_ignored'] == 1


def test_control_kpi_nan_safe():
    m, t, rate = ck.controlled_reconciliation_kpi(float('nan'), 4, None, float('nan'))
    assert (m, t, rate) == (0, 4, 0.0)
    assert ck.all_source_control_kpi(np.nan, np.nan)[2] is None


def test_geo_population_order():
    assert re_._geo_population('URBAN/METRO') == 'URBAN'
    assert re_._geo_population('Metro') == 'URBAN'
    assert re_._geo_population('SEMI-URBAN') == 'RURAL'
    assert re_._geo_population('RURAL') == 'RURAL'


def test_reverse_map_prefers_canonical_and_ss_flag():
    assert re_._bc_to_success_display_type('STDR OPEN') == 'STDR OPEN'
    assert re_._bc_to_success_display_type('PMJJBY', False) is None
    assert re_._bc_to_success_display_type('PMJJBY', True) == 'PMJJBY'


def test_period_labels_day_first():
    assert re_._period_month('05-08-2026') == '2026-08'
    assert re_._period_month('2026-08-05') == '2026-08'
    assert ssr._period_month('13-08-2026') == 8
    assert ssr._period_month('05-08-2026') == 8


def test_aggregate_by_csp_ignores_cm058_copy_rows():
    r = pd.DataFrame([
        {'csp_id': 'A', 'join_type': 'AEPS ONUS WITHDRAWAL', 'is_supplemental': False, 'successful_transactions': 3, 'transaction_amount': 300.0},
        {'csp_id': 'A', 'join_type': 'ADDITIONAL INCENTIVE ON AEPS CASH TRANSACTIONS', 'is_supplemental': True, 'successful_transactions': 3, 'transaction_amount': 300.0},
    ])
    for c in ['expected_commission', 'verified_expected_commission', 'actual_comparable_commission', 'actual_commission',
              'financial_gap', 'report_base', 'count_variance']:
        r[c] = [3.0, 3.0]
    r['exception_flag'] = False
    out = re_.aggregate_by_csp(r).iloc[0]
    assert out.successful_transactions == 3 and out.transaction_amount == 300.0
    assert out.expected_commission == 6.0


def test_reconcile_dup_labels_do_not_double_count_actual_and_bc_drop_attr():
    tx = pd.DataFrame([
        {'csp_id': '1A851111', 'transaction_type': 'IMPS FUND TRANSFER', 'amount': 500, 'transaction_date': '2026-08-01'},
        {'csp_id': '1A851111', 'transaction_type': 'IMPS TRANSFER', 'amount': 500, 'transaction_date': '2026-08-02'},
    ])
    cm = pd.DataFrame([
        {'csp_id': '1A851111', 'transaction_type': 'IMPS TRANSFER', 'actual_commission': 10, 'report_base': 2},
        {'csp_id': '1A851111', 'transaction_type': 'CASH DEPOSIT', 'actual_commission': 'junk', 'report_base': 1},
    ])
    res = re_.reconcile_transactions(tx, cm, rate_rules=None)
    imps = res[res.csp_id.eq('1A851111') & res.join_type.astype(str).str.contains('IMPS')]
    assert float(pd.to_numeric(imps.actual_commission, errors='coerce').sum()) == 10.0
    assert res.attrs['bc_rows_dropped_unparseable'] == 1


def test_monthly_expected_nan_safe_and_matm_actual_all_rows():
    cm = pd.DataFrame([
        {'csp_id': 'A', 'transaction_type': 'ADDITIONAL INCENTIVE ON AEPS CASH TRANSACTIONS', 'actual_commission': 1, 'report_base': 1},
        {'csp_id': 'A', 'transaction_type': 'MATM CASH TRANSACTIONS INCENTIVE', 'actual_commission': 30, 'report_base': 10},
        {'csp_id': 'A', 'transaction_type': 'MATM CASH TRANSACTIONS INCENTIVE', 'actual_commission': 20, 'report_base': None},
    ])
    rec = pd.DataFrame([{'transaction_type': 'ADDITIONAL INCENTIVE ON AEPS CASH TRANSACTIONS', 'csp_id': 'A'}])  # no expected column
    src = pd.DataFrame([{'csp_id': 'A', 'matm_transaction_count': 10}])
    out = me.calculate_monthly_components(cm, reconciled_rows=rec, matm_source=src)
    assert out['verified_earnings'] == 30.0 and not np.isnan(out['verified_earnings'])
    matm = next(c for c in out['components'] if c['component'] == 'm-ATM cash transaction incentive')
    assert matm['actual_amount'] == 50.0


def test_commission_fingerprint_row_order_sensitive():
    a = pd.DataFrame({'x': [1, 2, 3], 'y': [4, 5, 6]})
    b = a.iloc[::-1].reset_index(drop=True)
    rules = pd.DataFrame({'r': [1]})
    assert ce._fingerprint(a, rules) != ce._fingerprint(b, rules)
    assert ce._fingerprint(a, rules) == ce._fingerprint(a.copy(), rules)


def test_rural_period_from_login_column():
    csv = b"CSP ID,Notes Aug 2025,Total Login Day (Sep-2025)\n1A850001,x,22\n"
    df, meta = rc.parse_rural_csp_csv(csv)
    assert meta['period'] == '2025-09'
    assert df.iloc[0]['login_days'] == 22


def test_time_reconciliation_keeps_actual_only_period():
    from app.services.time_reconciliation import time_reconciliation
    tx = pd.DataFrame([{'transaction_id': 'T1', 'csp_id': '1A851111', 'transaction_type': 'CASH DEPOSIT', 'amount': 500,
                        'transaction_date': '2026-08-01', 'status': 'SUCCESS'}])
    cm = pd.DataFrame([
        {'csp_id': '1A851111', 'transaction_type': 'CASH DEPOSIT', 'actual_commission': 5, 'report_base': 1, 'commission_date': '2026-08-01'},
        {'csp_id': '1A851111', 'transaction_type': 'CASH DEPOSIT', 'actual_commission': 7, 'report_base': 1, 'commission_date': '2026-08-03'},
    ])
    out = time_reconciliation(tx, cm, pd.DataFrame(), grain='day')
    row = out[out.period.eq('2026-08-03')]
    assert len(row) == 1 and row.iloc[0]['reconciliation_status'] == 'Actual only'
