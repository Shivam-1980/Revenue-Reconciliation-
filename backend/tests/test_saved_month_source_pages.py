"""A saved month's source rows are readable straight from the database, with the workspace empty."""
import pytest
from fastapi import HTTPException

from app import database
from app.api import source_data
from app.services import period_store, period_view
from test_v626207_database import db  # noqa: F401
from test_v626211_saved_months import ws  # noqa: F401


def test_source_pages_read_a_saved_month_without_restoring(db, ws):  # noqa: F811
    data, _ = ws
    database.init_schema()
    period_store.save_period("2026-08", "August 2026", "tester")
    for sub in period_store.SOURCE_DIRS:                       # restart: workspace is empty
        for p in (data / sub).glob("*"):
            p.unlink()
    period_view._CACHE.clear()

    tx = source_data.source_data("transactions", offset=0, limit=100, search=None, sheet_name=None, period_key="2026-08")
    assert tx["total_rows"] == 1 and tx["filename"] == "Success Aug.xlsx"
    assert tx["columns"] == ["Reference Number", "CSP Code", "Amount"] and tx["rows"][0]["CSP Code"] == "1A850001"
    cm = source_data.source_data("commission", offset=0, limit=100, search=None, sheet_name=None, period_key="2026-08")
    assert cm["total_rows"] == 1 and cm["rows"][0]["actual_commission"] == "5"
    assert not (data / "transactions/latest_transactions_raw.csv").exists()          # nothing was restored

    with pytest.raises(HTTPException) as e:
        source_data.source_data("transactions", offset=0, limit=100, search=None, sheet_name=None, period_key="2025-01")
    assert e.value.status_code == 404


def test_period_analysis_and_traceability_use_the_saved_month(db, ws):  # noqa: F811
    from app.api import operational, reconciliation
    data, _ = ws
    (data / "transactions/latest_transactions.csv").write_text(
        "transaction_id,csp_id,transaction_type,transaction_date,amount,status\n"
        "T1,1A850001,WITHDRAWAL,2026-08-03,1000.50,SUCCESS\nT2,1A850001,DEPOSIT,2026-08-04,500,SUCCESS\n", encoding="utf-8")
    (data / "commissions/latest_commission.csv").write_text(
        "csp_id,transaction_type,transaction_count,actual_commission\n1A850001,CASH WITHDRAWAL,1,5\n", encoding="utf-8")
    database.init_schema()
    period_store.save_period("2026-08", "August 2026", "tester")
    for sub in period_store.SOURCE_DIRS:
        for p in (data / sub).glob("*"):
            p.unlink()
    period_view._CACHE.clear()

    tr = operational.transaction_trace(search="", csp="", transaction_type="", status="", offset=0, limit=100, period_key="2026-08")
    assert tr["total"] == 2 and {r["transaction_id"] for r in tr["rows"]} == {"T1", "T2"}   # from the archive, workspace empty
    days = reconciliation.time_view(grain="day", start_date=None, end_date=None, csp_id=None, transaction_type=None, period_key="2026-08")
    assert [d["period"] for d in days] == ["2026-08-03", "2026-08-04"]
    for call in (lambda: operational.transaction_trace(search="", csp="", transaction_type="", status="", offset=0, limit=100, period_key="2025-01"),
                 lambda: reconciliation.time_view(grain="day", start_date=None, end_date=None, csp_id=None, transaction_type=None, period_key="2025-01")):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 404
