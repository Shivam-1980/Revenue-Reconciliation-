"""Server install scripts (deploy/install.sh, update.sh, rollback.sh) and the host nginx site.

They run on Linux and are exercised end to end by the CI job "docker-smoke" (nginx on the host, install, https sign-in,
update, roll-back). These checks catch the mistakes that would only show up on the server."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
SCRIPTS = ["lib.sh", "install.sh", "update.sh", "rollback.sh"]


def test_scripts_have_linux_line_endings_and_stop_on_errors():
    for name in SCRIPTS:
        raw = (DEPLOY / name).read_bytes()
        assert b"\r\n" not in raw, f"{name} has Windows line endings (sh fails on the server)"
        if name != "lib.sh":
            text = raw.decode("utf-8")
            assert text.startswith("#!/bin/sh") and "set -eu" in text and '. "$(dirname -- "$0")/lib.sh"' in text


def test_host_site_does_not_take_over_the_servers_default_site():
    site = (DEPLOY / "nginx" / "host-nginx-site.conf").read_text(encoding="utf-8")
    directives = "\n".join(line.split("#", 1)[0] for line in site.splitlines())
    assert "default_server" not in directives                        # a server with other sites keeps its own default
    assert "proxy_pass http://127.0.0.1:8080;" in site          # install.sh replaces the port
    assert site.count("eko.example.com") >= 4                   # install.sh replaces the domain
    assert "X-Forwarded-For $remote_addr" in site and "/.well-known/acme-challenge/" in site
    catch_all = (DEPLOY / "nginx" / "host-nginx-catch-all.conf").read_text(encoding="utf-8")
    assert "default_server" in catch_all and "return 444" in catch_all


def test_install_never_overwrites_existing_secrets_and_keeps_env_private():
    text = (DEPLOY / "install.sh").read_text(encoding="utf-8")
    keep = text.index("if [ -f .env ]; then")
    create = text.index("cp .env.production.example .env")
    assert keep < create                                         # an existing .env is kept, never regenerated
    assert "chmod 600 .env" in text and "umask 077" in text
    for secret in ("POSTGRES_PASSWORD", "PLATFORM_SESSION_SECRET", "PLATFORM_TOKEN_SECRET", "EKO_ENCRYPTION_KEY"):
        assert f'set_env {secret} "$(openssl rand' in text
    assert "nginx -t" in text and "restore_and_die" in text     # a rejected nginx config is rolled back


def test_update_makes_a_backup_first_and_rollback_does_not_rebuild():
    update = (DEPLOY / "update.sh").read_text(encoding="utf-8")
    assert update.index("backup_database.py create") < update.index("$DC build")
    assert ".eko_previous_tag" in update
    rollback = (DEPLOY / "rollback.sh").read_text(encoding="utf-8")
    assert "up -d --no-build" in rollback and "docker image inspect" in rollback


def test_compose_images_carry_the_version_tag_used_for_roll_back():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert compose.count("${EKO_IMAGE_TAG:-latest}") == 2
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".eko_previous_tag" in ignore


def test_eko_deploy_manifest_fits_the_platform_rules():
    """eko-deploy.toml (rack server, https://indev.eko.in/revenue-recon/): the platform rejects EKO_* env names, root users and
    more than 4096 MB per user, and every declared secret must exist on the server."""
    import re
    import tomllib
    doc = tomllib.loads((ROOT / "eko-deploy.toml").read_text(encoding="utf-8"))
    services = [doc["web"]] + doc["service"]
    total = 0
    for s in services:
        assert not any(k.upper().startswith(("EKO_", "DOCKER_")) for k in s.get("env", {}))
        assert 1000 <= int(s["user"]) <= 65534
        m = re.fullmatch(r"(\d+)([mg])", s["resources"]["memory"])
        total += int(m.group(1)) * (1024 if m.group(2) == "g" else 1)
    assert total <= 4096
    assert {s["name"] for s in doc["service"]} == {"db", "api", "worker", "backup"}
    secrets = set().union(*(s.get("secrets", []) for s in services))
    assert secrets == {"POSTGRES_PASSWORD", "DATABASE_URL", "PLATFORM_SESSION_SECRET", "PLATFORM_TOKEN_SECRET", "EKO_ENCRYPTION_KEY"}
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM app AS eko-platform" in dockerfile and dockerfile.rstrip().endswith("FROM app")   # compose still builds the default image
