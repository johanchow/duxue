"""Production deployment must start every declared long-running service."""

import shlex
from pathlib import Path

import yaml


def test_deployment_pulls_and_starts_all_runtime_services():
    server = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((server / "docker-compose.yml").read_text())
    required = set(compose["services"]) - {"migrate"}
    required.update({"math-engine", "html-sandbox"})
    workflow = yaml.safe_load(
        (server.parent / ".github/workflows/server-deploy.yml").read_text()
    )
    step = next(
        step for step in workflow["jobs"]["deploy"]["steps"]
        if step.get("name") == "Migrate and start services"
    )
    commands = [shlex.split(line.strip().removesuffix("\\").strip())
                for line in step["run"].splitlines()
                if line.strip().startswith(("docker compose pull ", "docker compose up "))]
    for action in ("pull", "up"):
        command = next(tokens for tokens in commands
                       if tokens[:3] == ["docker", "compose", action])
        assert required <= set(command), f"{action} missing services: {required - set(command)}"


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
    assert "duxue-server/docker-compose.sandbox.yml" in workflow
    assert "DUXUE_HTML_SANDBOX_IMAGE=" in workflow
    assert "docker-compose.sandbox.yml" in workflow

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
    workflow = (server.parent / ".github/workflows/server-deploy.yml").read_text()
    assert f"duxue-server/{overlay.name}" in workflow
    assert f":{overlay.name} &&" in workflow


def test_preflight_uses_new_image_without_claiming_live_api_address():
    server = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((server / "docker-compose.yml").read_text())["services"]
    overlay = yaml.safe_load((server / "docker-compose.guardian-web.yml").read_text())["services"]
    workflow = (server.parent / ".github/workflows/server-deploy.yml").read_text()
    command = next(line for line in workflow.splitlines() if "python -m app.agent_specs preflight" in line)
    tokens = shlex.split(command.split("until ", 1)[1].split(";", 1)[0])
    service = tokens[tokens.index("--no-deps") + 1]
    assert service not in overlay
    for key in ("image", "env_file", "volumes"):
        assert compose[service][key] == compose["api"][key]
