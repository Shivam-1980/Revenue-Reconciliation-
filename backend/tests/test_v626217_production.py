"""V62.6.217: production deployment support (read-only switch, readiness probe, single-organisation mode, Docker/nginx files)."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import main as app_module
from frontend_source import frontend_source

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _no_ready_cache(monkeypatch):
    """/ready caches its answer for a few seconds (audit fix); these tests need a fresh probe each time."""
    monkeypatch.setattr(app_module, "READY_CACHE_SECONDS", 0)


# ---------------------------------------------------------------- read-only mode
def test_read_only_blocks_every_change_but_not_reading(monkeypatch):
    monkeypatch.setattr(app_module, "READ_ONLY", True)
    client = TestClient(app_module.app)
    for method, path in [("POST", "/api/upload/transactions"), ("POST", "/api/reconciliation/run"), ("DELETE", "/api/reconciliation/history/2026-09"),
                         ("POST", "/api/reconciliation/history/2026-09/restore"), ("POST", "/api/workspace/clear-current-data"),
                         ("PUT", "/api/upload/commission")]:
        r = client.request(method, path)
        assert r.status_code == 403, (method, path, r.status_code)
        assert "read-only" in r.json()["detail"].lower()
    assert client.get("/health").status_code == 200
    assert client.get("/api/version").json()["read_only"] is True


def test_read_only_still_allows_sign_in_and_sign_out(monkeypatch):
    monkeypatch.setattr(app_module, "READ_ONLY", True)
    client = TestClient(app_module.app)
    r = client.post("/api/auth/login", json={"email": "nobody@example.invalid", "password": "wrong-password"})
    assert "read-only" not in str(r.json()).lower()          # refused for the password, not because of the switch
    assert r.status_code in (400, 401, 403, 422, 429)


def test_read_only_is_off_by_default():
    assert app_module.READ_ONLY is False
    client = TestClient(app_module.app)
    assert client.get("/api/version").json()["read_only"] is False


# ---------------------------------------------------------------- readiness probe
def test_ready_probe_reports_database_and_data_folder():
    client = TestClient(app_module.app)
    r = client.get("/ready")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready"


def test_ready_probe_fails_when_database_is_down(monkeypatch):
    def broken():
        raise RuntimeError("database down")
    monkeypatch.setattr(app_module.database, "get_engine", broken)
    r = TestClient(app_module.app).get("/ready")
    assert r.status_code == 503
    assert r.json()["status"] == "not ready"
    assert "database" in r.json()["problems"][0]


def test_ready_and_health_are_open_in_hosted_mode_without_https(monkeypatch):
    monkeypatch.setattr(app_module, "APP_ENV", "hosted")
    client = TestClient(app_module.app, base_url="http://testserver")   # load balancers probe over plain http
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200


# ---------------------------------------------------------------- single-organisation mode
def test_hosted_guard_stays_closed_unless_single_org_is_on(monkeypatch):
    monkeypatch.setattr(app_module, "APP_ENV", "hosted")
    client = TestClient(app_module.app, base_url="https://testserver")
    assert client.get("/api/dashboard/summary").status_code == 503


def test_single_org_mode_opens_the_business_routes(monkeypatch):
    monkeypatch.setattr(app_module, "APP_ENV", "hosted")
    monkeypatch.setattr(app_module, "SINGLE_ORG", True)
    client = TestClient(app_module.app, base_url="https://testserver")
    r = client.get("/api/dashboard/summary")
    assert r.status_code != 503, r.text


def _engine_with_users(orgs):
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id TEXT, organization_id TEXT)"))
        for i, org in enumerate(orgs):
            conn.execute(text("INSERT INTO users VALUES (:i, :o)"), {"i": str(i), "o": org})
    return engine


def test_single_org_start_up_refuses_several_organisations(monkeypatch):
    monkeypatch.setattr(app_module, "SINGLE_ORG", True)
    engine = _engine_with_users(["org-a", "org-b"])
    monkeypatch.setattr(app_module.database, "get_engine", lambda: engine)
    with pytest.raises(RuntimeError, match="several organisations"):
        app_module._single_org_check()


def test_single_org_start_up_accepts_one_organisation_or_none(monkeypatch):
    monkeypatch.setattr(app_module, "SINGLE_ORG", True)
    for orgs in (["org-a", "org-a", None], []):
        engine = _engine_with_users(orgs)
        monkeypatch.setattr(app_module.database, "get_engine", lambda e=engine: e)
        app_module._single_org_check()


def test_single_org_check_does_nothing_when_off(monkeypatch):
    monkeypatch.setattr(app_module, "SINGLE_ORG", False)
    monkeypatch.setattr(app_module.database, "get_engine", lambda: (_ for _ in ()).throw(AssertionError("must not touch the database")))
    app_module._single_org_check()


# ---------------------------------------------------------------- deployment files
def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_deployment_files_exist():
    for rel in ["backend/Dockerfile", "frontend/Dockerfile", "docker-compose.yml", ".env.production.example", ".dockerignore", ".gitattributes",
                "deploy/entrypoint.sh", "deploy/logging.json", "deploy/backup/backup_loop.sh", "deploy/RUNBOOK.md",
                "deploy/nginx/host-nginx-site.conf", "deploy/nginx/web/default.conf", "deploy/nginx/web/00-limits.conf",
                "deploy/nginx/web/security-headers.inc", "deploy/nginx/web/proxy-headers.inc", ".github/workflows/ci.yml", "tools/loadtest.js"]:
        assert (ROOT / rel).is_file(), rel


def test_shell_scripts_use_unix_line_endings():
    for rel in ["deploy/entrypoint.sh", "deploy/backup/backup_loop.sh"]:
        assert b"\r" not in (ROOT / rel).read_bytes(), rel


def test_nginx_files_have_balanced_braces_and_end_every_directive():
    for rel in ["deploy/nginx/host-nginx-site.conf", "deploy/nginx/web/default.conf", "deploy/nginx/web/00-limits.conf"]:
        body = re.sub(r"#.*", "", _read(rel))
        assert body.count("{") == body.count("}"), rel
        for line in body.splitlines():
            s = line.strip()
            if s and not s.endswith((";", "{", "}")):
                pytest.fail(f"{rel}: directive without ';' -> {s}")


def test_nginx_include_files_referenced_by_the_site_are_shipped_in_the_image():
    site = _read("deploy/nginx/web/default.conf")
    dockerfile = _read("frontend/Dockerfile")
    for name in set(re.findall(r"include /etc/nginx/conf\.d/([\w.-]+);", site)):
        assert (ROOT / "deploy/nginx/web" / name).is_file(), name
        assert f"/etc/nginx/conf.d/{name}" in dockerfile, name


def test_nginx_keeps_security_headers_in_every_location_that_sets_cache_control():
    site = _read("deploy/nginx/web/default.conf")
    for block in re.findall(r"location [^{]+\{[^}]*add_header Cache-Control[^}]*\}", site):
        assert "security-headers.inc" in block, block


def test_compose_publishes_only_the_web_container_on_loopback():
    compose = _read("docker-compose.yml")
    assert compose.count("ports:") == 1
    assert '"127.0.0.1:${WEB_PORT:-8080}:80"' in compose
    for needed in ("EKO_SINGLE_ORG", "APP_ENV: hosted", "EKO_READ_ONLY", "service_healthy", "restart: unless-stopped", "pgdata", "eko_backups"):
        assert needed in compose, needed


def test_compose_never_contains_real_secrets():
    for rel in ("docker-compose.yml", ".env.production.example"):
        for line in _read(rel).splitlines():
            m = re.match(r"\s*(\w*(SECRET|PASSWORD|KEY)\w*)\s*[:=]\s*(\S+)", line)
            if m and not line.lstrip().startswith("#"):
                value = m.group(3)
                name = m.group(1)
                if "PATH" in name or "KEEP" in name or name.endswith("_FILE"):     # a file location / a count, not a secret
                    continue
                assert value.startswith(("REPLACE", "${", '"${')), (rel, line)


def test_dockerfile_runs_as_non_root_and_has_a_healthcheck():
    d = _read("backend/Dockerfile")
    assert "USER eko" in d and "HEALTHCHECK" in d and "/ready" in d
    assert "COPY docs/approved_master" in d      # rate_master.py reads ../docs/approved_master


def test_entrypoint_never_overwrites_uploaded_data():
    e = _read("deploy/entrypoint.sh")
    assert "cp -an" in e                         # no-clobber for everything except the permanent masters
    for d in ("rate_master", "expected_commission_rule"):
        assert d in e
    assert "transactions" not in e and "commissions" not in e


def test_dockerignore_keeps_month_data_out_of_images():
    ignore = _read(".dockerignore")
    for item in ("backend/app/data/transactions", "backend/app/data/commissions", "backend/app/data/reconciliation_history", "backend/data", ".env"):
        assert item in ignore, item


def test_frontend_same_origin_build_is_selected_by_a_named_value_not_an_empty_one():
    main_jsx = frontend_source()
    assert 'RAW_API_BASE === "same-origin" ? ""' in main_jsx
    assert "VITE_API_BASE=same-origin" in _read("frontend/Dockerfile")
    assert "${window.location.hostname}:8000" in main_jsx      # the local default (port 8000) is kept
