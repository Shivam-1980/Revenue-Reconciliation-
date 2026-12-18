from app.api.reconciliation import _commission_label_problem as problem


def test_bc_report_of_another_month_is_refused():
    msg = problem("2026-11-01", "2026-11-30", None, None, "BC Report - Full - 1A85 - OCT-26.xlsx")
    assert msg and "2026-10" in msg and "2026-11" in msg


def test_matching_or_unlabelled_or_dated_bc_reports_pass():
    assert problem("2026-11-01", "2026-11-30", None, None, "BC Report - Full - 1A85 - NOV-26.xlsx") is None
    assert problem("2026-11-01", "2026-11-30", None, None, "commission.xlsx") is None            # no month in the name: nothing to compare
    assert problem("2026-11-01", "2026-11-30", "2026-10-01", "2026-10-31", "OCT-26.xlsx") is None    # real dates are judged by the period check
    assert problem(None, None, None, None, "OCT-26.xlsx") is None


def test_transactions_over_several_months_accept_a_label_inside_the_range():
    assert problem("2026-10-01", "2026-11-30", None, None, "BC NOV-26.xlsx") is None
    assert problem("2026-10-01", "2026-11-30", None, None, "BC DEC-26.xlsx")


def test_run_endpoint_refuses_a_bc_report_of_another_month(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.api import reconciliation as rec
    monkeypatch.setattr(rec, "load_metadata", lambda: {
        "transactions": {"period_start": "2026-11-01", "period_end": "2026-11-30"},
        "commission": {"filename": "BC Report - Full - 1A85 - OCT-26.xlsx"}})
    with pytest.raises(HTTPException) as e:
        rec.run()
    assert e.value.status_code == 400 and "2026-10" in e.value.detail
