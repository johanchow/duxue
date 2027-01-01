import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import yaml
from celery.signals import before_task_publish, heartbeat_sent, task_prerun
from kombu.transport.redis import Channel

from app.infrastructure.observability import telemetry
from app.workers import redis_config

ROOT = Path(__file__).resolve().parents[3]


def test_depth_sums_priority_lists_per_queue_and_preserves_namespace(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    config = SimpleNamespace(redis_url="redis://unused", redis_key_prefix="duxue:test:")
    with patch("app.bootstrap.settings.settings", config), patch("redis.Redis.from_url") as connect:
        pipe = connect.return_value.__enter__.return_value.pipeline.return_value
        pipe.execute.return_value = [0, 1, 2, 3, 0, 0, 0, 1]
        result = telemetry._observe_celery_queue(None)
        assert [obs.value for obs in result] == [6, 1]
        assert [obs.attributes["celery.queue"] for obs in result] == ["celery", "solving"]
        assert all(obs.attributes["celery.environment"] == "test" for obs in result)
        assert [call.args[0] for call in pipe.llen.call_args_list] == [
            f"duxue:test:{q}{suffix}"
            for q in ("celery", "solving")
            for suffix in ("", Channel.sep + "3", Channel.sep + "6", Channel.sep + "9")
        ]
        pipe.execute.side_effect = ConnectionError("down")
        assert telemetry._observe_celery_queue(None) == []


@pytest.mark.parametrize("queue", ["celery", "solving"])
def test_wait_uses_only_publish_timestamp_and_known_queue(queue, monkeypatch):
    headers = {}
    record = MagicMock()
    monkeypatch.setattr(redis_config, "time_ns", lambda: 1_000_000_000)
    monkeypatch.setattr(telemetry, "_celery_wait", record)
    monkeypatch.setenv("APP_ENV", "production")
    before_task_publish.send(sender="duxue.test", headers=headers, routing_key=queue)
    assert headers["duxue_enqueued_ms"] == 1000
    request = SimpleNamespace(headers=headers, delivery_info={"routing_key": queue}, eta=None)
    monkeypatch.setattr(redis_config, "time_ns", lambda: 1_456_000_000)
    task_prerun.send(sender=None, task=SimpleNamespace(request=request))
    record.record.assert_called_once_with(
        456, attributes={"celery.queue": queue, "celery.environment": "production"},
    )
    request.eta = "scheduled"
    redis_config.observe_queue_wait(task=SimpleNamespace(request=request))
    request.eta = None
    headers["duxue_enqueued_ms"] = 2000
    redis_config.observe_queue_wait(task=SimpleNamespace(request=request))
    request.headers = {}
    redis_config.observe_queue_wait(task=SimpleNamespace(request=request))
    assert record.record.call_count == 1


def test_compose_probe_requires_fresh_celery_heartbeat(tmp_path, monkeypatch):
    services = yaml.safe_load((ROOT / "duxue-server/docker-compose.yml").read_text())["services"]
    probe = services["worker"]["healthcheck"]
    assert probe == services["solving-worker"]["healthcheck"]
    stamp = tmp_path / "heartbeat"
    path = "/tmp/duxue-worker-heartbeat"
    code = probe["test"][-1].replace(path, str(stamp))
    monkeypatch.setenv("OTEL_SERVICE_COMPONENT", "solving-worker")
    with patch.object(redis_config, "Path", return_value=stamp) as file:
        heartbeat_sent.send(sender=None)
        file.assert_called_once_with(path)
    import sys

    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
    assert subprocess.run([sys.executable, "-c", code.replace("time.time()", "(time.time()+31)")],
                          check=False).returncode == 1


def test_production_rules_cover_both_queues_and_scheduled_work():
    grafana = ROOT / "ops/observability/grafana"
    dashboard = json.loads((grafana / "dashboards/duxue-server.json").read_text())
    assert len({p["id"] for p in dashboard["panels"]}) == len(dashboard["panels"])
    rules = yaml.safe_load((grafana / "alerts/duxue-server.yaml").read_text())["groups"][0]["rules"]
    queries = {rule["uid"]: rule["data"][0]["model"]["expr"] for rule in rules}
    assert "duxue_celery_queue_depth" in queries["duxue-celery-backlog"]
    assert "duxue_celery_queue_wait_milliseconds_sum" in queries["duxue-celery-wait"]
    assert "expire_study_sprints" in queries["duxue-celery-schedule"]
    assert "duxue_agent_run_duration_milliseconds_bucket" in queries["duxue-agent-turn-p95-latency"]
    assert "duxue-batch-fallback" not in queries
    assert 'celery_result="error"' in queries["duxue-celery-errors"]
    assert all('celery_environment="production"' in query
               for uid, query in queries.items() if uid.startswith("duxue-celery-"))
