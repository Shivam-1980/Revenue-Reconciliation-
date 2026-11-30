from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def test_refresh_clear_endpoint_is_registered_and_versioned():
    source = (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert '@app.post("/api/workspace/clear-current-data")' in source
    assert ('62.6.179-safety-baseline' in source or '62.6.181-startup-launch-fix' in source or '62.6.184-platform-foundation-plus' in source)
    assert 'namespace["main"]()' in source

def test_frontend_clears_workspace_only_on_explicit_admin_action():
    # V62.6.217 audit fix: a page load / re-login must never wipe un-reconciled uploads.
    # The wipe is an explicit "Clear workspace" menu item for administrators only.
    source = (ROOT / "frontend" / "src" / "main.jsx").read_text(encoding="utf-8")
    assert source.count('/api/workspace/clear-current-data') == 1
    assert 'method:"POST"' in source
    assert 'Clear workspace' in source and 'canClearWorkspace' in source
    mount = source[source.index('loadHistoryList'):]
    assert mount.index('loadSourceStatus(false)') < mount.index('/api/workspace/clear-current-data')

def test_reset_preserves_permanent_rulebook_and_clears_period_data():
    source = (ROOT / "backend" / "reset_initial_data.py").read_text(encoding="utf-8")
    assert "expected_commission_rule' / 'latest.xlsx'" in source
    assert "latest_transactions.csv" in source
    assert "latest_commission.csv" in source
    assert "latest_matm_incentive_metadata.json" in source
