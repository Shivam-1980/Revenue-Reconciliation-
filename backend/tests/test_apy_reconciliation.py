"""APY (Atal Pension Yojana) quarterly control. Synthetic CSP IDs and amounts only (no real data)."""
import asyncio
from io import BytesIO

import pandas as pd
import pytest
from fastapi import HTTPException, UploadFile

from app.services import apy_reconciliation as apy
from app.services.product_coverage import build_bc_product_coverage, DATA_NOT_AVAILABLE, MONTHLY_CONTROL

HEAD = ["CSP Code", "CSP Name", "APY Target Aug'26", "APY Achieved Aug'26", "APY Target Sep'26", "APY Achieved Sep'26",
        "APY Target Oct'26", "APY Achieved Oct'26", "Total APY Achieved (Aug-Oct)"]


def sheet(rows):
    return pd.DataFrame(rows, columns=HEAD)


GOOD = [
    ["1A850001", "Alpha", 5, 1, 5, 1, 5, 1, 3],      # 3 enrolments  -> Rs 180
    ["1A850002", "Beta", 5, 2, 5, 2, 5, 2, 6],       # 6             -> Rs 360
    ["1A850003", "Gamma", 5, 1, 5, 1, 5, 0, 2],      # 2             -> Rs 120
    ["1A850004", "Delta", None, None, None, 1, None, 0, 1],   # blank Aug = 0, no target
    ["1A850005", "Epsilon", 5, 0, 5, 0, 5, 0, 0],    # nothing
]


def bc(rows):
    return pd.DataFrame(rows, columns=["csp_id", "csp_name", "transaction_type", "report_base", "actual_commission"])


NOV_META = {"filename": "BC Report - Full - 1A85 - NOV-26.xlsx"}


def test_parse_reads_three_months_and_payment_month():
    out, info = apy.parse_apy_sheet(sheet(GOOD), "x.xlsx")
    assert info["periods"] == ["2026-08", "2026-09", "2026-10"] and info["payment_period"] == "2026-11"
    assert info["achieved_total"] == 12 and len(out) == 5 * 3
    assert any("blank" in w for w in info["warnings"])           # the blank Aug cell is read as 0, and said so
    assert out.loc[(out.csp_id == "1A850004") & (out.period == "2026-08"), "apy_achieved"].iloc[0] == 0


def test_parse_refuses_duplicate_ids_bad_ids_and_wrong_totals():
    with pytest.raises(ValueError, match="duplicate CSP IDs"):
        apy.parse_apy_sheet(sheet(GOOD + [["1A850001", "Alpha again", 5, 1, 5, 1, 5, 1, 3]]))
    with pytest.raises(ValueError, match="official 1A85"):
        apy.parse_apy_sheet(sheet([["BAD", "x", 1, 1, 1, 1, 1, 1, 3]]))
    with pytest.raises(ValueError, match="does not equal the sum"):
        apy.parse_apy_sheet(sheet([["1A850001", "Alpha", 5, 1, 5, 1, 5, 1, 9]]))
    with pytest.raises(ValueError, match="whole number"):
        apy.parse_apy_sheet(sheet([["1A850001", "Alpha", 5, 1.5, 5, 1, 5, 1, 3.5]]))
    with pytest.raises(ValueError, match="needs"):
        apy.parse_apy_sheet(pd.DataFrame({"A": [1]}))


def test_reconciliation_statuses_and_totals():
    src, _ = apy.parse_apy_sheet(sheet(GOOD))
    commission = bc([
        ["1A850001", "Alpha", "APY", 3, 180.0],          # matches
        ["1A850002", "Beta", "APY", 4, 240.0],           # short: expected 360
        ["1A850003", "Gamma", "APY", 5, 300.0],          # excess: expected 120
        ["1A850009", "Stranger", "APY", 1, 60.0],        # paid but not in the sheet
        ["1A850004", "Delta", "APY RECOVERY", 1, -60.0],  # clawback on a CSP with 1 enrolment, none paid
        ["1A850001", "Alpha", "PMSBY", 9, 9.0],          # other product: ignored
    ])
    r = apy.build_reconciliation(src, commission, NOV_META)
    assert r["status"] == "READY" and r["payment_period"] == "2026-11" and r["rule"]["rate_per_enrolment"] == 60.0
    by = {x["csp_id"]: x for x in r["rows"]}
    assert by["1A850001"]["status"] == "Matched"
    assert by["1A850002"]["status"] == "Short Paid" and by["1A850002"]["difference_bank_minus_expected"] == -120.0
    assert by["1A850003"]["status"] == "Excess Paid" and by["1A850003"]["difference_bank_minus_expected"] == 180.0
    assert by["1A850009"]["status"] == "BC ONLY"
    assert by["1A850004"]["status"] == "Not Paid" and by["1A850004"]["recovery_commission"] == -60.0
    assert "1A850005" not in by                                     # no enrolments and no payment: not a control row
    s = r["summary"]
    assert s["expected_commission_total"] == (3 + 6 + 2 + 1) * 60.0
    assert s["bc_commission_total"] == 180 + 240 + 300 + 60 and s["recovery_total"] == -60.0
    assert s["net_paid_total"] == s["bc_commission_total"] + s["recovery_total"]
    assert s["difference_bank_minus_expected"] == s["bc_commission_total"] - s["expected_commission_total"]
    assert s["matched"] == 1 and s["short_paid"] == 1 and s["excess_paid"] == 1 and s["bc_only"] == 1 and s["not_paid"] == 1


def test_recovery_is_never_netted_against_the_quarters_enrolments():
    src, _ = apy.parse_apy_sheet(sheet(GOOD[:1]))
    r = apy.build_reconciliation(src, bc([["1A850001", "Alpha", "APY", 3, 180.0], ["1A850001", "Alpha", "APY RECOVERY", 2, -120.0]]), NOV_META)
    row = r["rows"][0]
    assert row["status"] == "Matched" and row["net_paid"] == 60.0 and row["recovery_commission"] == -120.0


def test_only_the_bc_report_that_pays_the_quarter_is_compared():
    src, _ = apy.parse_apy_sheet(sheet(GOOD))
    commission = bc([["1A850001", "Alpha", "APY", 3, 180.0]])
    for name in ("BC Report - Full - 1A85 - OCT-26.xlsx", "BC Report - Full - 1A85 - SEP-26.xlsx"):
        r = apy.build_reconciliation(src, commission, {"filename": name})
        assert r["available"] is False and r["status"] == "PERIOD_MISMATCH" and "November 2026".replace("November", "Nov") in r["message"]
    # a month in which the bank paid no APY at all is simply "not due", not an error
    other = bc([["1A850001", "Alpha", "Aeps", 3, 180.0]])
    r = apy.build_reconciliation(src, other, {"filename": "BC Report - Full - 1A85 - DEC-26.xlsx"})
    assert r["status"] == "NOT_DUE" and r["available"] is False and "nothing is due" in r["message"]
    assert apy.build_reconciliation(src, commission, {})["status"] == "PERIOD_UNVERIFIED"
    assert apy.build_reconciliation(src, pd.DataFrame(), NOV_META)["status"] == "BC_REPORT_MISSING"
    assert apy.build_reconciliation(None, commission, NOV_META)["status"] == "SOURCE_MISSING"


def test_year_end_quarter_is_paid_in_january_of_next_year():
    assert apy.next_month("2026-12") == "2027-01" and apy.next_month("2026-10") == "2026-11"


def test_apy_counts_as_reconciled_only_when_its_control_is_ready():
    commission = pd.DataFrame({"csp_id": ["1A850001", "1A850001"], "transaction_type": ["APY", "PMSBY"],
                               "report_base": [3, 9], "actual_commission": [180.0, 9.0]})
    result = pd.DataFrame({"join_type": ["PMSBY"], "successful_transactions": [9]})
    plain = {p["product"]: p for p in build_bc_product_coverage(commission, result)["products"]}
    assert plain["APY"]["status"] == DATA_NOT_AVAILABLE
    ready = {p["product"]: p for p in build_bc_product_coverage(commission, result, (), ("APY", "APY RECOVERY"))["products"]}
    assert ready["APY"]["status"] == MONTHLY_CONTROL and ready["APY"]["basis"] == "SBI_MONTHLY_SHEET"


def _upload(upload_module, monkeypatch, tmp_path, frame, name="CSP_APY.xlsx"):
    monkeypatch.setattr(upload_module, "APY_PATH", tmp_path / "latest_apy_quarterly.csv")
    monkeypatch.setattr(upload_module, "APY_META", tmp_path / "latest_apy_quarterly_metadata.json")
    monkeypatch.setattr(upload_module, "set_metadata_key", lambda *a, **k: None)
    monkeypatch.setattr(upload_module, "clear_cache", lambda *a, **k: None)
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        frame.to_excel(w, index=False, sheet_name="APY Aug-Oct 2026")
    buf.seek(0)
    return asyncio.run(upload_module.apy_quarterly(file=UploadFile(filename=name, file=buf), sheet_name=None))


def test_upload_route_saves_the_quarter_and_refuses_a_bad_sheet(monkeypatch, tmp_path):
    from app.api import upload
    ok = _upload(upload, monkeypatch, tmp_path, sheet(GOOD))
    v = ok["validation"]
    assert ok["saved"] and v["valid"] and v["rows"] == 5 and v["enrolments_in_sheet"] == 12 and v["paid_in"] == "Nov 2026"
    stored = pd.read_csv(tmp_path / "latest_apy_quarterly.csv", dtype={"csp_id": str})
    assert len(stored) == 15 and set(stored.period) == {"2026-08", "2026-09", "2026-10"}
    with pytest.raises(HTTPException) as e:
        _upload(upload, monkeypatch, tmp_path, sheet(GOOD + [["1A850001", "Again", 5, 1, 5, 1, 5, 1, 3]]))
    assert e.value.status_code == 400 and "duplicate CSP IDs" in str(e.value.detail)


def test_sheet_with_plain_month_headers_and_no_target_columns_is_accepted():
    raw = pd.DataFrame({"CSP Code": ["1A850001", "1A850002"], "CSP Name": ["Alpha", "Beta"],
                        "APY Aug'26": [1, 0], "APY Sep'26": [2, 1], "APY Oct'26": [0, 3], "Total APY (Aug-Oct)": [3, 4]})
    rows, info = apy.parse_apy_sheet(raw)
    assert info["achieved_total"] == 7 and info["periods"] == ["2026-08", "2026-09", "2026-10"] and info["payment_period"] == "2026-11"
    assert rows["apy_target"].isna().all()


def test_claim_excess_and_rate_band():
    src, _ = apy.parse_apy_sheet(sheet(GOOD))
    r = apy.build_reconciliation(src, bc([["1A850001", "Alpha", "APY", 1, 60.0], ["1A850002", "Beta", "APY", 2, 150.0], ["1A850003", "Gamma", "APY", 1, 120.0]]), NOV_META)
    s = r["summary"]
    assert s["claim_amount"] >= 0 and s["excess_amount"] >= 0 and s["expected_commission_max_total"] == round(s["achieved_total"] * 75, 2)
    assert s["paid_rate_outside_band_count"] == 1   # Gamma: 120 per enrolment is outside Rs 60-75
    assert r["rule"]["rate_max_per_enrolment"] == 75.0


def test_apy_control_feeds_the_headline_rate_only_when_the_bank_paid_apy():
    from app.services import control_kpi as ck
    m, g, rate = ck.all_source_control_kpi(80, 100, apy_matched=16, apy_groups=100)
    assert (m, g, rate) == (96, 200, 48.0)
    status, issues = ck.all_source_kpi_status(100, True, True, True, True, True, True, True, apy_ready=False, apy_due=False)
    assert not any("APY" in i for i in issues)
    status, issues = ck.all_source_kpi_status(100, True, True, True, True, True, True, True, apy_ready=False, apy_due=True)
    assert any("APY" in i for i in issues)
