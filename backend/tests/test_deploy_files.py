"""Pure file checks on deploy/ (nothing is run; no database)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"


def read(name: str) -> str:
    return (DEPLOY / name).read_text(encoding="utf-8")


def compose() -> dict:
    return yaml.safe_load(read("docker-compose.yml"))


def test_compose_services():
    services = compose()["services"]
    assert set(services) == {"caddy", "app", "worker", "db"}
    assert all(s["restart"] == "unless-stopped" for s in services.values())
    assert [n for n, s in services.items() if "ports" in s] == ["caddy"]


def test_db_image_and_init():
    db = compose()["services"]["db"]
    assert db["image"] == "postgis/postgis:16-3.5"
    assert any("/docker-entrypoint-initdb.d/" in v and "db-init.sh" in v for v in db["volumes"])


def test_app_trusts_proxy_headers():
    dockerfile = read("Dockerfile")
    assert "--proxy-headers" in dockerfile and "--forwarded-allow-ips" in dockerfile


def test_dockerfile_non_root_cpu_torch():
    dockerfile = read("Dockerfile")
    assert "USER sawahku" in dockerfile
    assert "download.pytorch.org/whl/cpu" in dockerfile


def test_caddy_body_limit():
    caddyfile = read("Caddyfile")
    assert re.search(r"max_size\s+1100MB", caddyfile)
    assert "Strict-Transport-Security" in caddyfile


def test_scripts_strict_and_ordered():
    deploy = read("deploy.sh")
    assert "set -euo pipefail" in deploy
    assert "set -euo pipefail" in read("backup.sh")
    order = ["backup.sh", " build", "alembic upgrade head", "up -d", "/api/health"]
    positions = [deploy.index(token) for token in order]
    assert positions == sorted(positions)
    assert deploy.strip().splitlines()[-1].startswith("curl")


def test_db_init_creates_roles():
    init = read("db-init.sh")
    for token in ("sawahku_owner", "sawahku_app", "postgis", "citext", "ON_ERROR_STOP"):
        assert token in init


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize("script", ["deploy.sh", "backup.sh", "db-init.sh"])
def test_scripts_parse(script):
    result = subprocess.run(["bash", "-n", str(DEPLOY / script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_no_secrets_in_deploy():
    assignment = re.compile(r'PASSWORD=([^\s"$]\S*)')
    for path in DEPLOY.iterdir():
        if not path.is_file() or path.name == ".env":  # a local deploy/.env is gitignored
            continue
        for value in assignment.findall(path.read_text(encoding="utf-8")):
            assert path.name == ".env.example" and value == "CHANGE_ME", f"{path.name}: {value}"
    example = read(".env.example")
    for key in ("SITE_DOMAIN", "POSTGRES_PASSWORD", "SAWAHKU_OWNER_PASSWORD", "SAWAHKU_APP_PASSWORD"):
        assert f"{key}=CHANGE_ME" in example
    assert "BACKUP_DIR=/var/backups/sawahku" in example


def test_dockerignore_excludes_env():
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "**/.env" in lines
    assert "backend/checkpoints" in lines


def test_worker_has_own_healthcheck():
    assert compose()["services"]["worker"]["healthcheck"] == {"disable": True}


def test_db_init_keeps_passwords_off_argv():
    init = read("db-init.sh")
    assert r"\getenv owner_pw SAWAHKU_OWNER_PASSWORD" in init
    assert not re.search(r"-v\s+\w*pw=", init)


def test_first_deploy_backup_skips_without_db():
    assert "backup skipped" in read("backup.sh")
    assert "bash deploy/backup.sh" in read("deploy.sh")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_scripts_are_executable_in_git():
    out = subprocess.run(["git", "ls-files", "-s", "deploy"], cwd=ROOT, capture_output=True, text=True).stdout
    modes = {line.split("	")[1]: line.split()[0] for line in out.splitlines()}
    for script in ("deploy/deploy.sh", "deploy/backup.sh", "deploy/db-init.sh"):
        assert modes[script] == "100755", script
