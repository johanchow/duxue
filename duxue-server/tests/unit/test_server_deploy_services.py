"""Production deployment must start every declared long-running service."""

import os
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]


def test_only_manual_coordinator_can_deploy_cn():
    workflows = ROOT / ".github/workflows"
    release = yaml.load((workflows / "production-cn.yml").read_text(), Loader=yaml.BaseLoader)
    assert set(release["on"]) == {"workflow_dispatch"}
    assert release["concurrency"]["cancel-in-progress"] == "false"
    for name in ("server", "admin", "web"):
        job = release["jobs"][name]
        assert job["needs"] == "gate"
        build = (ROOT / job["uses"]).read_text()
        assert "workflow_call:" in build and "push:" in build
        assert "DEPLOY_SSH" not in build and "environment: production" not in build


@pytest.mark.parametrize("failure", ["", "prepare", "drain", "preflight", "public", "check", "invalid"])
def test_release_order_and_failure_fences(tmp_path, failure):
    # Substitute only the network boundary; run the real dispatcher and tar staging.
    ssh = tmp_path / "ssh"
    ssh.write_text("""#!/usr/bin/env bash
case "${!#}" in
    *"tar -xf"*) tar -tf - >/dev/null; exit $? ;;
esac
set -- ${!#}
role=${6//\\'/}
action=${7//\\'/}
echo "$role:$action" >> "$LOG"
if [[ $action == prepare || $action == check ]]; then
    cat >/dev/null
    if [[ $FAIL == prepare && $role == api ]]; then exit 1; fi
    printf 'backend=%064d\\n' 1
elif [[ $action == preflight ]]; then
    if [[ $FAIL == preflight && $role == api ]]; then echo 'Admin配置已验证：different'
    else echo 'Admin配置已验证：same'; fi
elif [[ $action == drain && $FAIL == drain ]]; then exit 1; fi
""")
    curl = tmp_path / "curl"
    curl.write_text('#!/bin/sh\n[ "$FAIL" != public ]\n')
    for tool in (ssh, curl):
        tool.chmod(0o700)
    log = tmp_path / "steps"
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "LOG": str(log), "FAIL": failure,
        "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "1",
        "GITHUB_RUN_ATTEMPT": "1", "GITHUB_ACTOR": "test", "GHCR_TOKEN": "mock",
        "DEPLOY_SSH_PRIVATE_KEY": "mock", "DEPLOY_KNOWN_HOSTS": "mock",
        "DEPLOY_MODE": {"check": "check-cn", "invalid": "oops"}.get(failure, "deploy-cn"),
    }
    for key in ("DUXUE_SERVER", "DUXUE_MATH", "DUXUE_HTML_SANDBOX", "DUXUE_ADMIN",
                "DUXUE_ADMIN_EXECUTOR", "GUARDIAN_WEB"):
        env[f"{key}_IMAGE"] = "ghcr.io/test/duxue-test@sha256:" + "a" * 64
    result = subprocess.run(["bash", "scripts/deploy-cn.sh"], cwd=ROOT, env=env, check=False)
    assert (result.returncode == 0) == (failure in ("", "check"))
    if failure == "invalid":
        assert not log.exists()
        return
    steps = log.read_text().splitlines()
    if failure == "check":
        assert steps == ["beat:check", "worker:check", "api:check"]
        return
    assert steps[:3] == ["beat:prepare", "worker:prepare", "api:prepare"]
    if failure == "prepare":
        assert len(steps) == 3
        return
    assert steps[3:8] == ["api:fence", "beat:fence", "beat:stop-beat", "api:stop-online", "worker:drain"]
    if failure == "drain":
        assert len(steps) == 8
        return
    assert steps[8:12] == ["beat:migrate", "beat:preflight", "worker:preflight", "api:preflight"]
    if failure == "preflight":
        assert len(steps) == 12
        return
    assert steps[12:17] == ["worker:start", "api:start", "beat:start", "beat:open", "api:open"]
    if failure == "public":
        assert steps[17:] == ["api:fence", "beat:fence", "beat:stop-beat"]


def test_node_profiles_keep_browsers_off_api_and_beat():
    root = Path(__file__).resolve().parents[2]
    services = yaml.safe_load((root / "docker-compose.yml").read_text())["services"]
    assert {key: value["profiles"] for key, value in services.items()} == {
        "api": ["api"], "worker": ["worker"], "solving-worker": ["worker"],
        "beat": ["beat"], "migrate": ["tools"],
    }
    sandbox = yaml.safe_load((root / "docker-compose.sandbox.yml").read_text())["services"]
    assert set(sandbox) == {"html-sandbox", "worker"}
    assert sandbox["html-sandbox"]["profiles"] == ["worker"]
    math = yaml.safe_load((root / "docker-compose.math.yml").read_text())["services"]
    assert set(math["math-engine"]["profiles"]) == {"api", "worker"}
    for name in ("api", "worker", "solving-worker"):
        assert math[name]["depends_on"]["math-engine"]["condition"] == "service_healthy"


def test_missing_production_socket_never_launches_local_chromium(monkeypatch):
    from app.infrastructure.media.html_sandbox import prerun_html_sandbox

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("HTML_SANDBOX_SOCKET", raising=False)
    result = prerun_html_sandbox(
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"></head>'
        '<body><canvas id="c"></canvas><script>document.title="Test"</script></body></html>'
    )
    assert not result.passed and result.stage == "sandbox_transport"


def test_two_single_slot_workers_consume_separate_queues():
    server = Path(__file__).resolve().parents[2]
    services = yaml.safe_load((server / "docker-compose.yml").read_text())["services"]
    workers = {
        name: shlex.split(service["command"])
        for name, service in services.items()
        if "worker" in shlex.split(service.get("command", ""))
    }
    assert set(workers) == {"worker", "solving-worker"}
    for name, queue in (("worker", "celery"), ("solving-worker", "solving")):
        args = workers[name]
        assert args[args.index("-Q") + 1] == queue
        assert args[args.index("-c") + 1] == "1"
        assert services[name]["stop_grace_period"] == "390s"


def test_celery_services_and_local_script_use_python_module_entrypoint():
    server = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((server / "docker-compose.yml").read_text())["services"]
    for name in ("worker", "solving-worker", "beat"):
        cmd = compose[name]["command"]
        assert cmd.startswith("python -m celery "), f"{name} must start via 'python -m celery': {cmd}"

    dev_script = (server / "scripts/dev_local.sh").read_text()
    assert '-m celery -A app.workers.celery_tasks worker' in dev_script
    assert '"${VENV_CELERY}" -A' not in dev_script


def test_production_deployment_includes_isolated_html_sandbox():
    server = Path(__file__).resolve().parents[2]
    workflow = (server.parent / ".github/workflows/server-deploy.yml").read_text()
    assert "duxue-server/html_sandbox_executor/Dockerfile" in workflow
    assert "DUXUE_HTML_SANDBOX_IMAGE:" in (ROOT / ".github/workflows/production-cn.yml").read_text()
    assert "docker-compose.sandbox.yml" in (ROOT / "scripts/deploy-cn-node.sh").read_text()

    sandbox_dockerfile = (server / "html_sandbox_executor/Dockerfile").read_text()
    system_packages, _ = sandbox_dockerfile.split("&& playwright install", 1)
    assert "libatomic1" in system_packages.split()
    assert "fonts-noto-cjk" in sandbox_dockerfile


def test_production_api_trusts_only_the_guardian_web_container():
    server = Path(__file__).resolve().parents[2]
    overlay = server / "docker-compose.guardian-web.yml"
    api_compose = yaml.safe_load(overlay.read_text())
    web_compose = yaml.safe_load(
        (server.parent / "duxue-web/deploy/docker-compose.yml").read_text()
    )
    assert set(api_compose["services"]) == {"api"}
    api = api_compose["services"]["api"]
    web = web_compose["services"]["web"]
    assert api["environment"]["FORWARDED_ALLOW_IPS"] == web["networks"]["upstream"]["ipv4_address"]
    assert "default" in api["networks"]
    assert api_compose["networks"]["guardian-web"] == web_compose["networks"]["upstream"]
    api_network = api["networks"]["guardian-web"]
    assert api_network["ipv4_address"] != api["environment"]["FORWARDED_ALLOW_IPS"]
    alias, = api_network["aliases"]
    assert web["environment"]["DUXUE_API_URL"] == f"http://{alias}:8000"
    assert web["ports"] == ["127.0.0.1:3031:3031"]
    assert f"duxue-server/{overlay.name}" in (ROOT / "scripts/deploy-cn-node.sh").read_text()


def test_preflight_uses_stopped_services_on_each_host():
    server = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((server / "docker-compose.yml").read_text())["services"]
    script = (ROOT / "scripts/deploy-cn-node.sh").read_text()
    assert 'AGENT_PREFLIGHT_REQUIRE_LIVE=1 "$role" python -m app.agent_specs preflight' in script
    for service in ("worker", "beat"):
        for key in ("image", "env_file", "volumes"):
            assert compose[service][key] == compose["api"][key]
