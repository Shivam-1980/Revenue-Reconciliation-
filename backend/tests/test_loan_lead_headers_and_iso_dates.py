from io import BytesIO

import pandas as pd
from fastapi.testclient import TestClient


def _xlsx():
    import openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Nov Loan Lead List"
    ws.append(["CSP Code", "CSP Name", "District", "Circle", "KO ID", "Lead ID", "Lead Type", "Date Created", "Status"])
    ws.append(["1A850001", "Asha Devi", "Sirsa", "Chandigarh", "1A850001", 53457275, "OTHER_P_SEG_LOAN_LEAD", "2026-11-03 10:57:29", "New Lead"])
    ws.append(["1A850002", "Ram Kumar", "Bareilly", "Lucknow", "1A850002", 53689804, "OTHER_P_SEG_LOAN_LEAD", "2026-11-17 09:58:43", "New Lead"])
    ws.append(["1A850003", "Sita", "Jamui", "Patna", "1A850003", 53677021, "AGRI_LOAN_LEAD", "2026-11-16 14:05:16", "New Lead"])
    buf = BytesIO(); wb.save(buf); return buf.getvalue()


def test_lead_type_and_date_created_headers_are_accepted_and_iso_dates_keep_their_month(monkeypatch, tmp_path):
    from app.api import upload
    from app.main import app
    monkeypatch.setattr(upload, "LOAN_LEADS_PATH", tmp_path / "loan.csv")
    monkeypatch.setattr(upload, "LOAN_LEADS_META", tmp_path / "loan_meta.json")
    monkeypatch.setattr(upload, "clear_cache", lambda: None)
    monkeypatch.setattr(upload, "save_source", lambda *a, **k: None, raising=False)
    r = TestClient(app).post("/api/upload/loan-lead-generation", files={"file": ("Loan Lead Nov 26.xlsx", BytesIO(_xlsx()), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    saved = pd.read_csv(tmp_path / "loan.csv", dtype=str)
    assert set(saved["period"]) == {"2026-11"}           # 2026-11-03 must not become 2026-03-11
    assert len(saved) == 3
