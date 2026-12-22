"""Tests for local development hot-reload across Admin config, API, and Celery."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.agent_specs import release_runtime
from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.configuration import snapshot_bundle
from app.agent_specs.release_runtime import ReleaseRuntime, WorkingDraftRuntime


class _FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


def test_working_draft_poll_interval_defaults_and_env_override(monkeypatch, tmp_path):
    prod_rt = ReleaseRuntime("http://127.0.0.1:3021/api/internal", "x" * 32, tmp_path / "r.json")
    assert prod_rt.poll_interval_seconds == 30.0

    monkeypatch.delenv("AGENT_CONFIG_DRAFT_POLL_SECONDS", raising=False)
    draft_rt = WorkingDraftRuntime("http://127.0.0.1:3021/api/internal", "x" * 32, tmp_path / "d.json")
    assert draft_rt.poll_interval_seconds == 2.0

    monkeypatch.setenv("AGENT_CONFIG_DRAFT_POLL_SECONDS", "0.1")
    fast_rt = WorkingDraftRuntime("http://127.0.0.1:3021/api/internal", "x" * 32, tmp_path / "d2.json")
    assert fast_rt.poll_interval_seconds == 0.5


def test_working_draft_reload_now_and_header(monkeypatch, tmp_path):
    bundle = snapshot_bundle()
    compiled = compile_bundle(bundle)
    state = {"revision": 4}

    def fake_get(url, headers=None, timeout=None):
        assert url.endswith("/working-draft")
        return _FakeResponse({
            "environment": "test",
            "draft": {"id": "draft-1", "revision": state["revision"], "bundle": bundle},
        })

    monkeypatch.setattr(httpx, "get", fake_get)
    rt = WorkingDraftRuntime("http://127.0.0.1:3021/api/internal", "x" * 32, tmp_path / "d.json")

    first = rt.reload_now()
    assert first["loaded"] is True
    assert first["kind"] == "draft"
    assert first["revision"] == 4
    assert first["digest"] == compiled.digest
    assert rt.config_header_value() == f"draft:rev4:{compiled.digest[:8]}"

    state["revision"] = 5
    second = rt.reload_now()
    assert second["loaded"] is True
    assert second["revision"] == 5
    assert rt.config_header_value() == f"draft:rev5:{compiled.digest[:8]}"


def test_internal_reload_endpoint_and_response_header(monkeypatch, tmp_path):
    token = "dev-hot-reload-secret-at-least-32-chars"
    bundle = snapshot_bundle()
    compiled = compile_bundle(bundle)

    monkeypatch.setenv("AGENT_ADMIN_INTERNAL_TOKEN", token)
    monkeypatch.setenv("APP_ENV", "test")

    def fake_get(url, headers=None, timeout=None):
        return _FakeResponse({
            "environment": "test",
            "draft": {"id": "draft-9", "revision": 9, "bundle": bundle},
        })

    monkeypatch.setattr(httpx, "get", fake_get)
    rt = WorkingDraftRuntime("http://127.0.0.1:3021/api/internal", token, tmp_path / "d.json")
    monkeypatch.setattr(release_runtime, "runtime", rt)

    from app.bootstrap.app import create_app

    app = create_app()
    # Prevent startup hook from replacing our stubbed runtime.
    app.router.on_startup.clear()
    app.router.on_shutdown.clear()

    with TestClient(app) as client:
        res = client.post(
            "/internal/agent-admin/reload",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["reloaded"] is True
        assert body["revision"] == 9
        assert body["digest"] == compiled.digest
        assert res.headers.get("X-Agent-Config") == f"draft:rev9:{compiled.digest[:8]}"

        # Production blocks manual reload and hides X-Agent-Config header.
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("AGENT_ADMIN_CONTROL_PROCESS", "1")
        prod_res = client.post(
            "/internal/agent-admin/reload",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert prod_res.status_code == 403
        assert "X-Agent-Config" not in prod_res.headers


def test_worker_lifecycle_handles_solo_worker_ready_idempotently(monkeypatch):
    from celery.signals import worker_process_init, worker_ready

    started: list[bool] = []

    def fake_start_runtime(*, block=True):
        started.append(block)
        release_runtime.runtime = object()

    monkeypatch.setattr(release_runtime, "runtime", None)
    monkeypatch.setattr(release_runtime, "start_runtime", fake_start_runtime)
    release_runtime.register_worker_lifecycle()

    worker_ready.send(sender=None)
    assert started == [True]

    # Calling again (or receiving worker_process_init after worker_ready) is a no-op.
    worker_process_init.send(sender=None)
    assert started == [True]


def test_dev_local_script_uses_watchfiles_for_celery_reload():
    repo_root = Path(__file__).resolve().parents[4]
    script = (repo_root / "duxue-server" / "scripts" / "dev_local.sh").read_text(encoding="utf-8")
    assert "-m watchfiles --filter python" in script
    assert "run_celery_worker" in script

    start_server = (repo_root / "duxue-admin" / "scripts" / "start_server.py").read_text(encoding="utf-8")
    assert "'--reload', '--reload-dir', 'app', '--reload-dir', 'agent_specs'" in start_server
    assert "ADMIN_EXECUTOR_NO_RELOAD" in start_server
