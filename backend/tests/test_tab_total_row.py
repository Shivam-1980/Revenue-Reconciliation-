from io import BytesIO

import pandas as pd
from fastapi.testclient import TestClient


def _xlsx(total_value):
    import openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Incentive"
    ws.append(["CSP", "Name", "Circle", "Tab transactions", "Incentive"])
    ws.append(["1A850001", "Asha Devi", "Patna", 154, 770])
    ws.append(["1A850002", "Ram Kumar", "Chandigarh", 16, 80])
    ws.append(["Total", None, None, total_value, None])            # a formula with no cached value reads back as empty
    buf = BytesIO(); wb.save(buf); return buf.getvalue()


def _post(monkeypatch, tmp_path, content):
    from app.api import upload
    from app.main import app
    monkeypatch.setattr(upload, "TAB_COUNTS", tmp_path / "tab.csv")
    monkeypatch.setattr(upload, "TAB_META", tmp_path / "tab_meta.json")
    monkeypatch.setattr(upload, "clear_cache", lambda: None)
    monkeypatch.setattr(upload, "save_source", lambda *a, **k: None, raising=False)
    return TestClient(app).post("/api/upload/tab-incentive", files={"file": ("Tab Transaction Nov 26.xlsx", BytesIO(content), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})


def test_total_row_with_an_uncalculated_formula_is_a_footer_not_an_error(monkeypatch, tmp_path):
    r = _post(monkeypatch, tmp_path, _xlsx("=SUM(D2:D3)"))
    assert r.status_code == 200, r.text
    saved = pd.read_csv(tmp_path / "tab.csv", dtype={"csp_id": str})
    assert sorted(saved["csp_id"]) == ["1A850001", "1A850002"] and int(saved["tab_financial_transactions"].sum()) == 170


def test_total_row_with_a_wrong_count_is_still_refused(monkeypatch, tmp_path):
    r = _post(monkeypatch, tmp_path, _xlsx(999))
    assert r.status_code == 400 and "TOTAL" in r.text.upper()
