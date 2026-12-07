"""The dashboard summary is reused until a source file changes, and the workspace clear waits for the traceability reader."""
import threading
import time

from app.api import dashboard, operational


def test_summary_is_reused_until_a_file_changes(monkeypatch, tmp_path):
    (tmp_path / "commissions").mkdir()
    cm = tmp_path / "commissions" / "latest_commission.csv"
    cm.write_text("a", encoding="utf-8")
    monkeypatch.setattr(dashboard, "CM", cm)
    monkeypatch.setattr(dashboard, "_SUMMARY_CACHE", {})
    calls = []
    monkeypatch.setattr(dashboard, "_summary_uncached", lambda: calls.append(1) or {"n": len(calls)})
    assert dashboard.summary() == {"n": 1} and dashboard.summary() == {"n": 1} and len(calls) == 1
    cm.write_text("changed", encoding="utf-8")
    assert dashboard.summary() == {"n": 2}


def test_workspace_lock_is_exclusive():
    order = []
    def reader():
        with operational.WORKSPACE_LOCK:
            order.append("read-start"); time.sleep(0.2); order.append("read-end")
    t = threading.Thread(target=reader); t.start(); time.sleep(0.05)
    with operational.WORKSPACE_LOCK:
        order.append("clear")
    t.join()
    assert order == ["read-start", "read-end", "clear"]
