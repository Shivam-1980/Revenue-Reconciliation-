from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]


def test_clean_release_does_not_bundle_an_initialization_marker():
    script = (ROOT / "backend" / "reset_initial_data.py").read_text(encoding="utf-8")
    # A release ZIP must not carry a marker from an earlier extraction/version.
    assert not (ROOT / ".eko_reconciliation_initialized_version").exists()
    match = re.search(r"VERSION\s*=\s*['\"]([^'\"]+)", script)
    assert match is not None
    version = match.group(1)
    assert version == "62.6.217-prod-audited"


def test_startup_reset_runs_after_venv_creation_and_package_install():
    bat = (ROOT / "start.bat").read_text(encoding="utf-8")
    assert bat.index('"%PY%" reset_initial_data.py') > bat.index('pip install -r requirements.txt')
    assert "reset_initial_data.py" in bat


def test_reset_is_not_guarded_to_run_only_once_per_release():
    script = (ROOT / "backend" / "reset_initial_data.py").read_text(encoding="utf-8")
    assert "if MARKER.exists()" not in script
    assert "preserving current user uploads" not in script
    assert "on every project startup" in script


def test_startup_reset_preserves_durable_reconciliation_history():
    script = (ROOT / "backend" / "reset_initial_data.py").read_text(encoding="utf-8")
    assert "'audit': ['latest_condition_audit.csv', 'latest_condition_summary.json']" in script
    assert "run_log.csv" not in script.split("clear_patterns = {", 1)[1].split("    }", 1)[0]
    assert "reconciliation_history" not in script.split("clear_patterns = {", 1)[1].split("    }", 1)[0]


def test_run_backend_bat_clears_the_workspace_before_a_new_backend_starts():
    bat = (ROOT / "run_backend.bat").read_text(encoding="utf-8")
    assert "reset_initial_data.py" in bat
    # only after the "port already in use" checks (a running backend is never wiped) and before uvicorn starts
    assert bat.index("LISTENING") < bat.index("reset_initial_data.py") < bat.index("uvicorn app.main:app")


def test_start_bat_stops_the_previous_backend_so_every_session_starts_clean():
    bat = (ROOT / "start.bat").read_text(encoding="utf-8")
    assert "stop_backend.ps1" in bat
    # the old backend is stopped before the health check and before the workspace reset
    assert bat.index("stop_backend.ps1") < bat.index("curl.exe -k -fsS --max-time 2 %API%/health") < bat.index('"%PY%" reset_initial_data.py')
    ps = (ROOT / "tools" / "stop_backend.ps1").read_text(encoding="utf-8")
    assert "uvicorn" in ps and "serve" in ps          # only this backend (and its supervisor) is stopped
    assert "not stopping it" in ps                    # anything else on the port is left alone
