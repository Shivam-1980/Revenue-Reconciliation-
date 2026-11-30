"""Regression tests for the upload-path audit fixes. Everything runs on tmp_path / monkeypatch; backend/app/data is never touched."""
import asyncio
import json
import threading
import zipfile
from decimal import Decimal
from io import BytesIO

import pandas as pd
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from starlette.datastructures import UploadFile

from app import database, db_compat, xlsx_scan
from app.api import source_data as source_data_api
from app.api import upload as upload_api
from app.db_schema import recon_history_snapshots, src_transaction_rows, src_uploads
from app.services import db_sync, file_processor
from app.services import number_parser as npar
from app.services import upload_metadata as um
from app.services import validator


# ------------------------------------------------------------------ helpers
def _workspace(monkeypatch, tmp_path):
    data = tmp_path / 'data'
    folders = {n: data / n for n in ('transactions', 'commissions', 'rate_master', 'csp_geography', 'rural_csp', 'supplemental')}
    for f in folders.values():
        f.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(um, 'META', data / 'upload_metadata.json')
    supp = folders['supplemental']
    for attr, value in {
        'TX': folders['transactions'], 'CM': folders['commissions'], 'RM': folders['rate_master'], 'GEO': folders['csp_geography'],
        'RURAL': folders['rural_csp'], 'SUPPLEMENTAL': supp,
        'SOCIAL_COUNTS': supp / 'latest_social_security_counts.csv',
        'PASSBOOK_COUNTS': supp / 'latest_passbook_printing_counts.csv',
        'PASSBOOK_EXCEPTIONS': supp / 'latest_passbook_printing_count_exceptions.csv',
        'TAB_COUNTS': supp / 'latest_tab_incentive_counts.csv',
        'LOAN_LEADS_PATH': supp / 'latest_loan_lead_generation.csv',
        'LOAN_LEADS_META': supp / 'latest_loan_lead_generation_metadata.json',
    }.items():
        monkeypatch.setattr(upload_api, attr, value)
    monkeypatch.setattr(upload_api, 'clear_cache', lambda: None)
    return data


def _upload(endpoint, name, payload):
    return asyncio.run(endpoint(UploadFile(filename=name, file=BytesIO(payload))))


def _minimal_xlsx(sheet_xml, extra_members=None):
    buf = BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   '<sheet name="Success" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', sheet_xml)
        for name, data in (extra_members or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


def _sheet(rows):
    out = ['<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for r, cells in enumerate(rows, start=1):
        out.append(f'<row r="{r}">' + ''.join(f'<c r="{ref}{r}" t="inlineStr"><is><t>{v}</t></is></c>' for ref, v in cells) + '</row>')
    out.append('</sheetData></worksheet>')
    return ''.join(out)


# ------------------------------------------------------------------ HIGH 1: zip bomb
def test_zip_total_size_cap_rejected(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    content = _minimal_xlsx(_sheet([[('A', 'x')]]))
    monkeypatch.setattr(xlsx_scan, 'MAX_XLSX_UNCOMPRESSED', 100)
    with pytest.raises(xlsx_scan.XlsxRejected):
        xlsx_scan.check_xlsx_bytes(content)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_api._read(UploadFile(filename='bomb.xlsx', file=BytesIO(content)), None, 'transactions'))
    assert exc.value.status_code == 400 and 'unpacked' in exc.value.detail


def test_zip_member_ratio_rejected():
    content = _minimal_xlsx(_sheet([[('A', 'x')]]), {'xl/media/zeros.bin': b'\0' * (6 * 1024 * 1024)})
    with zipfile.ZipFile(BytesIO(content)) as z:
        with pytest.raises(xlsx_scan.XlsxRejected):
            xlsx_scan.check_zip_safety(z, max_ratio=100)
    import os
    ordinary = _minimal_xlsx(_sheet([[('A', 'x')]]), {'xl/media/photo.bin': os.urandom(2 * 1024 * 1024)})
    with zipfile.ZipFile(BytesIO(ordinary)) as z:
        xlsx_scan.check_zip_safety(z)          # default limits accept a file whose big member does not compress abnormally


def test_normal_workbook_passes_zip_check():
    xlsx_scan.check_xlsx_bytes(_minimal_xlsx(_sheet([[('A', 'x')]])))
    xlsx_scan.check_xlsx_bytes(b'not a zip at all')       # left for the normal readers to report


# ------------------------------------------------------------------ HIGH 2: column limit
def test_column_index_above_xfd_rejected():
    assert xlsx_scan.col_index('XFD') == 16383
    with pytest.raises(xlsx_scan.FastParseUnsupported):
        xlsx_scan.col_index('XFE')
    with pytest.raises(xlsx_scan.FastParseUnsupported):
        xlsx_scan.scan('<sheetData><row r="1"><c r="ZZZZ1" t="inlineStr"><is><t>x</t></is></c></row></sheetData>', None)
    with pytest.raises(xlsx_scan.XlsxRejected):
        file_processor._col_index('XFE1')


def test_wide_cell_workbook_is_rejected_not_parsed():
    content = _minimal_xlsx(_sheet([[('A', 'amount'), ('XFE', 'boom')], [('A', '1')]]))
    with pytest.raises(xlsx_scan.XlsxRejected):
        file_processor.read_uploaded_file('wide.xlsx', content, None, 'transactions')


# ------------------------------------------------------------------ HIGH 3: db_sync numbers
def test_db_sync_num_uses_parser_semantics():
    assert db_sync._num('Rs. 1,234.50') == Decimal('1234.50')
    assert db_sync._num('INR 1,00,000') == Decimal('100000')
    assert db_sync._num('(500)') == Decimal('-500')
    assert db_sync._num('500 DR') == Decimal('-500')
    assert db_sync._num('1.5E+3') == Decimal('1.5E+3')
    assert db_sync._num('abc') is None and db_sync._num('12abc34') is None
    assert db_sync._num('1e999') is None and db_sync._num('99999999999999999999') is None     # overflow -> NULL, not an error
    assert db_sync._num(None) is None and db_sync._num('') is None
    assert db_sync._int('7') == 7 and db_sync._int('9' * 30) is None


def test_db_sync_source_rows_keep_raw_text_and_never_fail():
    df = pd.DataFrame({'transaction_id': ['T1', 'T2', 'T3', 'T4'], 'csp_id': ['1A850001'] * 4, 'transaction_type': ['X'] * 4,
                       'amount': ['Rs. 1,000.50', '(20)', 'garbage', '1e30'], 'transaction_date': ['2026-09-01'] * 4, 'status': ['SUCCESS'] * 4})
    _table, cols, rows = db_sync._source_rows('transactions', 'u1', df)
    amount_idx = cols.index('amount'); extra_idx = cols.index('extra')
    assert [r[amount_idx] for r in rows] == [Decimal('1000.50'), Decimal('-20'), None, None]
    assert rows[0][extra_idx]['amount_raw'] == 'Rs. 1,000.50'
    assert rows[2][extra_idx]['amount_raw'] == 'garbage' and rows[3][extra_idx]['amount_raw'] == '1e30'


def test_db_sync_text_keeps_real_none_null_values():
    assert db_sync._text('None') == 'None' and db_sync._text('null') == 'null'
    assert db_sync._text('nan') is None and db_sync._text('<NA>') is None and db_sync._text(float('nan')) is None


# ------------------------------------------------------------------ db_sync completeness / sync_history / signature
@pytest.fixture
def sqlite_db(monkeypatch, tmp_path):
    monkeypatch.setattr(db_compat, 'DATABASE_URL', '')
    monkeypatch.setattr(db_compat, 'DB_PATH', tmp_path / 'eko.sqlite3')
    database.init_schema()
    return database.get_engine()


def test_partial_upload_is_not_reused(monkeypatch, tmp_path, sqlite_db):
    data = tmp_path / 'ws'
    (data / 'transactions').mkdir(parents=True)
    (data / 'transactions' / 'latest_transactions.csv').write_text(
        'transaction_id,csp_id,transaction_type,amount,transaction_date,status\n'
        'T1,1A850001,X,10,2026-09-01,SUCCESS\nT2,1A850001,X,20,2026-09-02,SUCCESS\n', encoding='utf-8')
    monkeypatch.setattr(db_sync, 'DATA', data)
    first = db_sync.sync_sources(sqlite_db, 'a', {})
    assert first['added'] == [{'kind': 'transactions', 'rows': 2}]
    with sqlite_db.begin() as conn:                                  # simulate a sync that stopped half-way
        conn.execute(src_transaction_rows.delete().where(src_transaction_rows.c.row_no == 2))
    second = db_sync.sync_sources(sqlite_db, 'a', {})
    assert second['added'] == [{'kind': 'transactions', 'rows': 2}] and second['unchanged'] == []
    with sqlite_db.connect() as conn:
        assert conn.execute(select(func.count()).select_from(src_transaction_rows)).scalar() == 2
        assert conn.execute(select(func.count()).select_from(src_uploads)).scalar() == 1
    assert db_sync.sync_sources(sqlite_db, 'a', {})['unchanged'] == ['transactions']


def test_sync_history_one_bad_file_does_not_stop_the_rest(monkeypatch, tmp_path, sqlite_db):
    hist = tmp_path / 'hist'
    hist.mkdir()
    (hist / '2026-08.json').write_text('{ this is not json', encoding='utf-8')
    (hist / '2026-09.json').write_text('{"saved_at": "x", "n": 1}', encoding='utf-8')
    monkeypatch.setattr(db_sync, 'HISTORY_DIR', hist)
    with sqlite_db.begin() as conn:
        result = db_sync.sync_history(conn, 'a')
    assert result['snapshots_written'] == 1 and len(result['errors']) == 1 and '2026-08.json' in result['errors'][0]
    with sqlite_db.connect() as conn:
        assert [r.period_key for r in conn.execute(select(recon_history_snapshots.c.period_key))] == ['2026-09']


def test_attach_results_ignores_missing_signature(monkeypatch, tmp_path, sqlite_db):
    data = tmp_path / 'ws2'
    data.mkdir()
    (data / 'cache.csv').write_text('csp_id\n1\n', encoding='utf-8')
    (data / 'meta.json').write_text(json.dumps({'signature': {'engine_version': 'x'}}), encoding='utf-8')
    monkeypatch.setattr(db_sync, 'CACHE', data / 'cache.csv')
    monkeypatch.setattr(db_sync, 'CACHE_META', data / 'meta.json')
    with sqlite_db.begin() as conn:
        assert db_sync._attach_results(conn) == 0


# ------------------------------------------------------------------ number_parser
def test_number_parser_prefixes_sci_crdr_and_invalid():
    s = pd.Series(['Rs. 500', 'Rs500', 'INR 1,00,000', '1.5E+3', '(500)', '500 DR', '500 CR', '12abc34', 'abc', 'N/A', '', '1e999', '2,000.75', '-5', '500/-'], dtype=object)
    out = npar.parse_numeric_series(s)
    expected = [500, 500, 100000, 1500, -500, -500, 500, None, None, None, None, None, 2000.75, -5, 500]
    for got, want in zip(out.tolist(), expected):
        if want is None:
            assert pd.isna(got)
        else:
            assert float(got) == pytest.approx(want)


def test_numeric_memo_key_is_order_sensitive():
    n = npar._MEMO_MIN_ROWS + 10
    a = pd.Series([str(i) for i in range(n)])
    b = pd.Series(list(reversed(a.tolist())))               # same values, different order: must not share a memo entry
    ra, rb = npar.parse_numeric_series(a), npar.parse_numeric_series(b)
    assert ra.tolist() == list(range(n)) and rb.tolist() == list(range(n - 1, -1, -1))


# ------------------------------------------------------------------ upload_metadata
def test_metadata_write_is_atomic_and_corrupt_file_is_kept(monkeypatch, tmp_path):
    meta = tmp_path / 'upload_metadata.json'
    monkeypatch.setattr(um, 'META', meta)
    um.save_source('transactions', 'a.csv', None, 3, sha256='h')
    assert json.loads(meta.read_text())['transactions']['filename'] == 'a.csv'
    assert not list(tmp_path.glob('*.tmp'))
    meta.write_text('{ broken', encoding='utf-8')
    assert um.load_metadata()['transactions'] is None            # readers still get defaults
    with pytest.raises(um.MetadataCorrupt):
        um.save_source('commission', 'b.csv', None, 1)
    assert meta.read_text() == '{ broken'                          # never overwritten
    assert list(tmp_path.glob('upload_metadata.json.corrupt-*'))


def test_metadata_concurrent_updates_do_not_lose_each_other(monkeypatch, tmp_path):
    monkeypatch.setattr(um, 'META', tmp_path / 'upload_metadata.json')
    kinds = [f'kind{i}' for i in range(12)]
    threads = [threading.Thread(target=um.save_source, args=(k, f'{k}.csv', None, 1)) for k in kinds]
    [t.start() for t in threads]; [t.join() for t in threads]
    data = um.load_metadata()
    assert all(data.get(k) for k in kinds)


# ------------------------------------------------------------------ validator
def test_validator_no_processable_rows_is_invalid():
    df = pd.DataFrame({'transaction_id': ['', ''], 'csp_id': ['1A850001'] * 2, 'transaction_type': ['X'] * 2,
                       'amount': ['abc', 'def'], 'transaction_date': ['bad', 'bad']})
    _, v = validator.validate_transaction_data(df)
    assert v['valid'] is False and v['processable_rows'] == 0 and v['errors']
    cm = pd.DataFrame({'csp_id': ['1A850001'], 'transaction_type': ['X'], 'actual_commission': ['abc']})
    _, v2 = validator.validate_commission_data(cm)
    assert v2['valid'] is False and v2['errors']
    ok = pd.DataFrame({'transaction_id': ['T1'], 'csp_id': ['1A850001'], 'transaction_type': ['X'], 'amount': ['Rs 10'], 'transaction_date': ['2026-09-01']})
    assert validator.validate_transaction_data(ok)[1]['valid'] is True


# ------------------------------------------------------------------ upload.py
TX_CSV = (b'transaction_id,csp_id,transaction_type,amount,transaction_date,status\n'
          b'T1,1A850001,Money Transfer,100,2026-09-01,SUCCESS\nT2,1A850001,Money Transfer,200,2026-09-02,SUCCESS\n')


def test_transaction_upload_saves_and_snapshot_failure_does_not_fail_upload(monkeypatch, tmp_path):
    data = _workspace(monkeypatch, tmp_path)
    cleared = []
    monkeypatch.setattr(upload_api, 'clear_cache', lambda: cleared.append(1))

    def boom(*a, **k):
        raise RuntimeError('snapshot exploded')
    monkeypatch.setattr(upload_api, 'save_snapshot', boom)
    result = _upload(upload_api.transactions, 'tx.csv', TX_CSV)
    assert result['saved'] is True
    assert (data / 'transactions' / 'latest_transactions.csv').exists() and cleared
    assert not list((data / 'transactions').glob('*.tmp'))
    assert um.load_metadata()['transactions']['rows'] == 2


def test_upload_size_enforced_while_streaming(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    monkeypatch.setattr(upload_api, 'MAX', 2 * 1024 * 1024)
    reads = []

    class Spy(UploadFile):
        async def read(self, size=-1):
            reads.append(size)
            return await super().read(size)
    f = Spy(filename='big.csv', file=BytesIO(b'a,b\n' + b'1,2\n' * (1024 * 1024)))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_api._read(f, None, 'transactions'))
    assert exc.value.status_code == 413
    assert all(r == 1024 * 1024 for r in reads) and len(reads) <= 4        # stopped after a few 1 MB chunks, not a full read


def test_generic_error_message_hides_internals(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)

    def boom(*a, **k):
        raise KeyError(r'C:\secret\path\file.py')
    monkeypatch.setattr(upload_api, 'read_uploaded_file', boom)
    with pytest.raises(HTTPException) as exc:
        _upload(upload_api.transactions, 'tx.csv', TX_CSV)
    assert exc.value.status_code == 400 and 'secret' not in exc.value.detail


def test_social_security_identical_rows_in_one_sheet_are_kept_and_summed(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    csv = (b'CSP Code,Scheme,Count,Period\n1A850001,PMJJBY,5,2026-09\n1A850001,PMJJBY,5,2026-09\n1A850002,PMSBY,3,2026-09\n')
    result = _upload(upload_api.social_security_counts, 'ss_Sep_2026.csv', csv)
    saved = pd.read_csv(upload_api.SOCIAL_COUNTS)
    assert saved.loc[saved.csp_id == '1A850001', 'count'].iloc[0] == 10          # 5 + 5, not 5
    assert result['validation']['identical_rows_within_a_sheet_kept_and_summed'] == 1


def test_social_combine_drops_only_cross_sheet_duplicates():
    f = pd.DataFrame({'csp_id': ['1A850001', '1A850001'], 'transaction_type': ['PMJJBY'] * 2, 'count': [5, 5], 'premium': [None, None], 'period': ['2026-09'] * 2})
    out, cross, within = upload_api._combine_social_frames([f, f.copy()], ['PMJJBY', 'Summary'])
    assert len(out) == 2 and cross == 2 and within == 1


def test_passbook_fractional_count_becomes_exception(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    csv = b'CSP Code,Count,Period\n1A850001,4,2026-09\n1A850002,2.5,2026-09\n'
    result = _upload(upload_api.passbook_printing_counts, 'pb_Sep_2026.csv', csv)
    assert result['validation']['rows'] == 1 and result['validation']['exception_count'] == 1
    exc = pd.read_csv(upload_api.PASSBOOK_EXCEPTIONS)
    assert exc['reason'].iloc[0] == 'COUNT_NOT_A_WHOLE_NUMBER'


def test_csp_geography_xlsx_without_sheet_name_reads_first_sheet(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as w:
        pd.DataFrame({'CSP Code': ['1A850001'], 'Geography': ['Rural']}).to_excel(w, sheet_name='Geo', index=False)
        pd.DataFrame({'x': [1]}).to_excel(w, sheet_name='Other', index=False)
    result = asyncio.run(upload_api.csp_geography(UploadFile(filename='geo.xlsx', file=BytesIO(buf.getvalue())), None))
    assert result['saved'] is True and result['validation']['rows'] == 1


def test_loan_lead_sanction_evidence_uses_allow_list_with_negation(monkeypatch, tmp_path):
    data = _workspace(monkeypatch, tmp_path)
    csv = (b'Lead ID,Loan Type,Lead Date,Status,CSP Code,Sanction Limit\n'
           b'L1,Housing Loan Lead,2026-09-01,Sanctioned,1A850001,100000\n'
           b'L2,Housing Loan Lead,2026-09-01,Not Sanctioned,1A850001,100000\n'
           b'L3,Housing Loan Lead,2026-09-01,Sanction Pending,1A850001,100000\n'
           b'L4,Housing Loan Lead,2026-09-01,Unsanctioned,1A850001,100000\n')
    _upload(upload_api.loan_lead_generation, 'loans_Sep_2026.csv', csv)
    out = pd.read_csv(upload_api.LOAN_LEADS_PATH).set_index('lead_id')
    assert out.loc['L1', 'expected_base_commission'] == 500.0
    assert out.loc[['L2', 'L3', 'L4'], 'expected_base_commission'].isna().all()
    uploaded_at = um.load_metadata()['loan_lead_generation']['uploaded_at']
    assert uploaded_at.endswith('+00:00')                                             # UTC timestamp


def test_tab_reconciliation_keeps_bc_only_rows(monkeypatch, tmp_path):
    data = _workspace(monkeypatch, tmp_path)
    pd.DataFrame({'period': ['2026-09'], 'csp_id': ['1A850001'], 'csp_name': ['A'], 'tab_financial_transactions': [100],
                  'expected_incentive': [500.0], 'monthly_cap': [1000.0], 'transaction_type': ['TAB TRANSACTIONS INCENTIVE'],
                  'source_file': ['f']}).to_csv(upload_api.TAB_COUNTS, index=False)
    pd.DataFrame({'csp_id': ['1A850001', '1A850009'], 'transaction_type': ['TAB Transactions Incentive'] * 2,
                  'actual_commission': [500.0, 40.0]}).to_csv(upload_api.CM / 'latest_commission.csv', index=False)
    result = upload_api.tab_incentive_reconciliation()
    status = {r['csp_id']: r['status'] for r in result['rows']}
    assert status == {'1A850001': 'Matched', '1A850009': 'BC ONLY'}
    assert result['summary']['bc_only'] == 1 and result['summary']['actual_total'] == 540.0


def test_summary_footer_regex_is_not_double_escaped():
    import re
    src = open(upload_api.__file__, encoding='utf-8').read()
    assert not re.search(r"1A85\\\\d", src)


# ------------------------------------------------------------------ header search read once
@pytest.mark.parametrize('rows', [
    [['Title'], [None], ['CSP Code', 'Name', None, 'Name'], ['1A850001', 'A', None, 'x'], ['1A850002', 'B', None, 'y']],
    [['CSP Code', 'TAB Txn', 'Month'], ['1A850001', 5, '2026-09'], ['1A850002', 6.5, '2026-09']],
])
def test_frame_from_grid_matches_pandas_header(rows, tmp_path):
    path = tmp_path / 'g.xlsx'
    width = max(len(r) for r in rows)
    pd.DataFrame([r + [None] * (width - len(r)) for r in rows]).to_excel(path, header=False, index=False)
    content = path.read_bytes()
    grid = upload_api.excel_io.read_excel(content, header=None, engine='openpyxl')
    hdr = next(i for i, r in enumerate(rows) if r and r[0] == 'CSP Code')
    got = upload_api._frame_from_grid(grid, hdr)
    want = upload_api.excel_io.read_excel(content, header=hdr, engine='openpyxl')
    assert [str(c) for c in got.columns] == [str(c) for c in want.columns]
    pd.testing.assert_frame_equal(got.reset_index(drop=True), want.reset_index(drop=True), check_dtype=False)


# ------------------------------------------------------------------ source_data
def test_source_data_reads_text_exactly_and_row_numbers(monkeypatch, tmp_path):
    raw = tmp_path / 'raw.csv'
    raw.write_text('amount,csp_id\namount,csp_id\n007,NA\n1e999,null\n', encoding='utf-8')    # header duplicated as the first data row
    monkeypatch.setitem(source_data_api.FILES, 'transactions', raw)
    monkeypatch.setattr(source_data_api, 'load_metadata', lambda: {})
    out = source_data_api.source_data('transactions', offset=0, limit=10, search=None, sheet_name=None)
    assert out['total_rows'] == 2
    assert [r['amount'] for r in out['rows']] == ['007', '1e999'] and [r['csp_id'] for r in out['rows']] == ['NA', 'null']
    assert [r['__row_number'] for r in out['rows']] == [3, 4]         # lines of the stored file (header line 1, dropped duplicate line 2)
    assert source_data_api._safe(float('inf')) is None
