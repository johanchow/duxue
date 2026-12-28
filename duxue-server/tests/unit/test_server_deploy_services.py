"""Production deployment must start every declared long-running service."""

import os
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]


def test_cn_build_and_deploy_use_only_acr_while_us_uses_ghcr():
    workflows = ROOT / ".github/workflows"
    release = yaml.load((workflows / "production-cn.yml").read_text(), Loader=yaml.BaseLoader)
    assert set(release["on"]) == {"workflow_dispatch"}
    assert release["concurrency"]["cancel-in-progress"] == "false"
    jobs = release["jobs"]
    assert jobs["resolve"]["environment"] == "production"
    assert jobs["deploy"]["environment"] == "production"
    assert any('test "$GITHUB_REF" = refs/heads/main' in step.get("run", "")
               for step in jobs["resolve"]["steps"])
    assert jobs["deploy"]["needs"] == "resolve"
    assert all("uses" not in job for job in jobs.values())
    assert any("resolve-cn-acr-images.sh" in step.get("run", "") for step in jobs["resolve"]["steps"])
    assert "ghcr" not in (workflows / "production-cn.yml").read_text().lower()
    for name in ("server", "admin", "guardian-web"):
        build_file = workflows / f"{name}-deploy.yml"
        source = build_file.read_text()
        build = yaml.load(source, Loader=yaml.BaseLoader)
        assert set(build["on"]) == {"push", "workflow_dispatch"}
        assert build["jobs"]["build"]["needs"] == "test"
        assert build["jobs"]["build"]["environment"] == "production"
        for val in build.get("env", {}).values():
            assert "ACR_" not in val
        assert "ACR_REGISTRY" in source and "ACR_NAMESPACE" in source
        assert "ghcr" not in source.lower() and "DEPLOY_SSH" not in source
        build_steps = build["jobs"]["build"]["steps"]
        for step in build_steps:
            if step.get("uses", "").startswith("docker/build-push-action"):
                assert step["with"]["platforms"] == "linux/amd64"
                assert step["with"]["provenance"] == "false"
                assert step["with"]["sbom"] == "false"
        if name == "guardian-web":
            smoke = next(i for i, step in enumerate(build_steps) if "image-smoke.sh" in step.get("run", ""))
            publish = next(i for i, step in enumerate(build_steps) if "docker push" in step.get("run", ""))
            assert smoke < publish
    us = (workflows / "server-deploy-us.yml").read_text()
    assert "ghcr.io" in us and "ACR_REGISTRY" not in us


@pytest.mark.parametrize("failure", ["", "prepare", "drain", "preflight", "public", "check", "invalid", "foreign_image"])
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
        "GITHUB_RUN_ATTEMPT": "1", "IMAGE_REGISTRY": "registry-vpc.cn-shenzhen.aliyuncs.com",
        "IMAGE_REGISTRY_USERNAME": "test", "IMAGE_REGISTRY_PASSWORD": "mock",
        "DEPLOY_SSH_PRIVATE_KEY": "mock", "DEPLOY_KNOWN_HOSTS": "mock",
        "DEPLOY_MODE": {"check": "check-cn", "invalid": "oops"}.get(failure, "deploy-cn"),
    }
    for key in ("DUXUE_SERVER", "DUXUE_MATH", "DUXUE_HTML_SANDBOX", "DUXUE_ADMIN",
                "DUXUE_ADMIN_EXECUTOR", "GUARDIAN_WEB"):
        registry = "ghcr.io" if failure == "foreign_image" else env["IMAGE_REGISTRY"]
        env[f"{key}_IMAGE"] = f"{registry}/test/duxue-test@sha256:" + "a" * 64
    result = subprocess.run(["bash", "scripts/deploy-cn.sh"], cwd=ROOT, env=env, check=False)
    assert (result.returncode == 0) == (failure in ("", "check"))
    if failure in {"invalid", "foreign_image"}:
        assert not log.exists()
        return
    steps = log.read_text().splitlines()
    if failure == "check":
        assert set(steps) == {"beat:check", "worker:check", "api:check"}
        return
    assert set(steps[:3]) == {"beat:prepare", "worker:prepare", "api:prepare"}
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


def test_deploy_cn_prepares_nodes_in_parallel_with_acr_vpc_registry(tmp_path):
    barrier = tmp_path / "barrier"
    barrier.mkdir()
    ssh = tmp_path / "ssh"
    ssh.write_text("""#!/usr/bin/env bash
case "${!#}" in
    *"tar -xf"*) tar -tf - >/dev/null; exit $? ;;
esac
set -- ${!#}
role=${6//\\'/}
action=${7//\\'/}
registry=${8//\\'/}
user=${9//\\'/}
cat >/dev/null
echo "$role:$action:$registry:$user" >> "$LOG"
touch "$BARRIER/$role"
for _ in $(seq 1 40); do
    if [[ $(ls "$BARRIER" | wc -l) -eq 3 ]]; then
        printf 'backend=%064d\\n' 1
        exit 0
    fi
    sleep 0.05
done
echo "prepare did not run in parallel" >&2
exit 1
""")
    ssh.chmod(0o700)
    log = tmp_path / "steps"
    vpc_registry = "crpi-1wd75qgmlpdsj7o1-vpc.cn-shenzhen.personal.cr.aliyuncs.com"
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "LOG": str(log), "BARRIER": str(barrier),
        "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "1",
        "GITHUB_RUN_ATTEMPT": "1", "GITHUB_ACTOR": "test",
        "IMAGE_REGISTRY": vpc_registry, "IMAGE_REGISTRY_USERNAME": "ops@aliyun.com",
        "IMAGE_REGISTRY_PASSWORD": "mock-acr-password",
        "DEPLOY_SSH_PRIVATE_KEY": "mock", "DEPLOY_KNOWN_HOSTS": "mock",
        "DEPLOY_MODE": "check-cn",
    }
    for key, repo in (
        ("DUXUE_SERVER_IMAGE", "duxue-server"),
        ("DUXUE_MATH_IMAGE", "duxue-math"),
        ("DUXUE_HTML_SANDBOX_IMAGE", "duxue-html-sandbox"),
        ("DUXUE_ADMIN_IMAGE", "duxue-admin"),
        ("DUXUE_ADMIN_EXECUTOR_IMAGE", "duxue-agent-executor"),
        ("GUARDIAN_WEB_IMAGE", "duxue-guardian-web"),
    ):
        env[key] = f"{vpc_registry}/duxue-server/{repo}@sha256:" + "b" * 64
    result = subprocess.run(["bash", "scripts/deploy-cn.sh"], cwd=ROOT, env=env, check=False)
    assert result.returncode == 0
    assert set(log.read_text().splitlines()) == {
        f"{role}:check:{vpc_registry}:ops@aliyun.com" for role in ("beat", "worker", "api")
    }


@pytest.mark.parametrize("mode", ["latest", "historical", "manual_build", "missing", "mismatched_registry"])
def test_resolve_cn_acr_emits_only_complete_immutable_release(tmp_path, mode):
    repo = tmp_path / "repo"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.invalid")
    for path in ("duxue-server/a", "duxue-admin/a", "duxue-web/a"):
        dest = repo / path
        dest.parent.mkdir(exist_ok=True)
        dest.write_text("initial")
    git("add", ".")
    git("commit", "-qm", "first")
    first = git("rev-parse", "HEAD")
    (repo / "duxue-web/a").write_text("web changed")
    git("commit", "-qam", "change web")
    web = git("rev-parse", "HEAD")
    (repo / "notes").write_text("docs only")
    git("add", "notes")
    git("commit", "-qm", "change docs")
    head = git("rev-parse", "HEAD")

    docker = tmp_path / "docker"
    docker.write_text("""#!/usr/bin/env bash
set -eu
[[ $1 == buildx && $2 == imagetools && $3 == inspect ]]
echo "$4" >> "$LOG"
if [[ $4 == */duxue-html-sandbox:* && $MODE == missing ]]; then exit 1; fi
if [[ $4 =~ /(duxue-server|duxue-math|duxue-html-sandbox): && $MODE == manual_build ]]; then
    if [[ $4 != *":$HEAD_SHA" ]]; then exit 1; fi
elif [[ $4 == */duxue-guardian-web:* && $MODE != historical ]]; then
    [[ $4 == *":$WEB" ]]
else
    [[ $4 == *":$FIRST" ]]
fi
printf 'Digest: sha256:%064d\n' 9
""")
    docker.chmod(0o700)
    log = tmp_path / "registry-reads"
    output = tmp_path / "github-output"
    public = "registry.cn-shenzhen.personal.cr.aliyuncs.com"
    vpc = "registry-vpc.cn-shenzhen.personal.cr.aliyuncs.com"
    env = {
        **os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "LOG": str(log), "MODE": mode, "FIRST": first, "WEB": web,
        "GITHUB_SHA": head, "HEAD_SHA": head, "GITHUB_OUTPUT": str(output),
        "ACR_REGISTRY": public, "ACR_NAMESPACE": "duxue-server",
        "ACR_VPC_REGISTRY": "other-vpc.cn-shenzhen.personal.cr.aliyuncs.com" if mode == "mismatched_registry" else vpc,
        "TARGET_VERSION": first[:12] if mode == "historical" else "",
    }
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/resolve-cn-acr-images.sh")], cwd=repo, env=env,
        check=False, capture_output=True, text=True,
    )
    if mode in {"missing", "mismatched_registry"}:
        assert result.returncode != 0
        assert not output.exists()
        assert ("duxue-html-sandbox" if mode == "missing" else "ACR_VPC_REGISTRY") in result.stderr
        if mode == "mismatched_registry":
            assert not log.exists()
        return

    assert result.returncode == 0, result.stderr
    repos = {
        "server": "duxue-server", "math": "duxue-math", "sandbox": "duxue-html-sandbox",
        "admin": "duxue-admin", "executor": "duxue-agent-executor", "web": "duxue-guardian-web",
    }
    expected = {key: f"{vpc}/duxue-server/{name}@sha256:{9:064d}" for key, name in repos.items()}
    assert dict(line.split("=", 1) for line in output.read_text().splitlines()) == {
        "target_sha": first if mode == "historical" else head, **expected,
    }
    refs = log.read_text().splitlines()
    assert all(ref.startswith(f"{public}/duxue-server/") for ref in refs)
    if mode == "manual_build":
        assert {ref.split("/")[-1] for ref in refs if ref.endswith(f":{head}")} == {
            f"{repos[key]}:{head}" for key in ("server", "math", "sandbox")
        }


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
