import pytest

from app.bootstrap.settings import ConfigurationError, Settings

URL = "redis://duxue_test:example@127.0.0.1:16380/1"
PROD_URL = "redis://duxue_prod:example@redis/0"
PG = "postgresql+psycopg://local/duxue-test"


@pytest.mark.parametrize("url,database,env", [
    (URL[:-1] + "0", PG, "test"),
    (URL[:-1] + "3", PG, "test"),
    (URL.replace(":example", ""), PG, "test"),
    (URL + "?db=0", PG, "test"),
    (URL.replace("duxue_test", "default"), PG, "test"),
    (URL, PG.replace("-test", "-prod"), "test"),
    (URL, PG, "production"),
])
def test_shared_debug_rejects_mismatched_connections(url, database, env):
    with pytest.raises(ConfigurationError):
        Settings(redis_url=url, database_url=database, app_env=env)


def test_debug_prefix_for_broker_and_results():
    from app.workers.redis_config import create_celery_app

    app = create_celery_app(Settings(redis_url=URL, database_url=PG, app_env="test"))
    assert app.conf.broker_transport_options["global_keyprefix"] == "duxue:test:"
    assert app.conf.result_backend_transport_options["global_keyprefix"] == "duxue:test:"
    assert app.conf.result_expires == 3600
    prod = create_celery_app(Settings(redis_url=PROD_URL, database_url=PG.replace("-test", "-prod"), app_env="production"))
    assert prod.conf.broker_transport_options["global_keyprefix"] == "duxue:prod:"
    assert prod.backend.get_key_for_task("same") == b"duxue:prod:celery-task-meta-same"
    assert app.backend.get_key_for_task("same") == b"duxue:test:celery-task-meta-same"


@pytest.mark.parametrize("url", [
    PROD_URL[:-1] + "1", PROD_URL[:-1] + "2", PROD_URL + "?db=2",
    PROD_URL.replace("duxue_prod", "other_prod"), PROD_URL.replace(":example", ""),
])
def test_production_rejects_wrong_account_or_db(url):
    with pytest.raises(ConfigurationError):
        Settings(redis_url=url, database_url=PG.replace("-test", "-prod"), app_env="production")


@pytest.mark.parametrize("env", ["test", "prod", "staging", "prod:other"])
def test_production_account_cannot_be_reused(env):
    with pytest.raises(ConfigurationError):
        Settings(redis_url="redis://duxue_prod:example@redis/0", database_url="sqlite://", app_env=env)


def test_production_credentials_copied_to_local_dotenv_fail_before_startup(tmp_path):
    import os
    import subprocess
    import sys

    local = tmp_path / ".env"
    local.write_text(f"APP_ENV=production\nDATABASE_URL=postgresql://db/duxue-prod\nREDIS_URL={PROD_URL}\n")
    env = {k: v for k, v in os.environ.items() if k not in {"APP_ENV", "DATABASE_URL", "REDIS_URL"}}
    result = subprocess.run(
        [sys.executable, "-c", "from app.bootstrap.settings import settings"],
        env={**env, "ENV_FILE": str(local), "STORAGE_BACKEND": "local", "SECRET_KEY": "unit", "VLM_API_KEY": "unit"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert "local .env" in result.stderr


@pytest.mark.parametrize("variable", ["CELERY_BROKER_URL", "CELERY_RESULT_BACKEND", "CELERY_BROKER_READ_URL", "CELERY_BROKER_WRITE_URL"])
def test_celery_environment_override_cannot_redirect_debug_traffic(monkeypatch, variable):
    monkeypatch.setenv(variable, "redis://redis/0")
    with pytest.raises(ConfigurationError, match="endpoints"):
        Settings(redis_url=URL, database_url=PG, app_env="test")


def test_local_redis_rejects_production_config(tmp_path):
    from scripts.start_local_redis import start

    env = tmp_path / ".env"
    env.write_text("APP_ENV=production\nDATABASE_URL=postgresql://db/duxue-prod\n")
    with pytest.raises(SystemExit, match="Only a test"):
        start(tmp_path)
    assert "REDIS_" not in env.read_text()


def test_local_redis_stages_config_until_authenticated(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from dotenv import dotenv_values

    from scripts import start_local_redis as local

    env = tmp_path / ".env"
    original = f"APP_ENV=test\nDATABASE_URL={PG}\nREDIS_PASSWORD=old\nREDIS_URL=redis://old/1\n"
    env.write_text(original)
    monkeypatch.setattr(local.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(local.socket.socket, "connect_ex", lambda *_: 1)
    run = Mock()
    monkeypatch.setattr(local.subprocess, "run", run)
    client = Mock()
    monkeypatch.setattr(local, "Redis", Mock(return_value=client))
    client.ping.side_effect = RuntimeError("authentication failed")
    with pytest.raises(RuntimeError):
        local.start(tmp_path)
    assert env.read_text() == original
    client.ping.side_effect = None
    local.start(tmp_path)
    config = dotenv_values(env)
    assert config["REDIS_URL"] == ""
    assert config["REDIS_PASSWORD"] != "old"
    assert config["REDIS_PASSWORD"] not in str(run.call_args)
    assert env.stat().st_mode & 0o777 == 0o600
    assert "~duxue:test:* &* " in run.call_args.kwargs["input"]
    fingerprint = (tmp_path / ".local" / "share" / "duxue" / "redis-test" / "redis.config.sha256").read_text().strip()
    assert fingerprint == local._config_fingerprint()


def test_local_redis_restarts_when_config_fingerprint_is_stale(tmp_path, monkeypatch):
    import signal
    from unittest.mock import Mock

    from scripts import start_local_redis as local

    env = tmp_path / ".env"
    env.write_text(
        f"APP_ENV=test\nDATABASE_URL={PG}\nREDIS_HOST=127.0.0.1\nREDIS_PORT=16380\nREDIS_PASSWORD=secret\nREDIS_URL=\n"
    )
    data = tmp_path / ".local" / "share" / "duxue" / "redis-test"
    data.mkdir(parents=True)
    (data / "redis.pid").write_text("42424\n")
    (data / "redis.config.sha256").write_text("outdated-digest\n")

    monkeypatch.setattr(local.Path, "home", lambda: tmp_path)
    port_state = {"open": True}
    monkeypatch.setattr(local, "_port_open", lambda host, port: port_state["open"])

    killed = []

    def fake_kill(pid, sig):
        killed.append((pid, sig))
        port_state["open"] = False

    monkeypatch.setattr(local.os, "kill", fake_kill)
    run = Mock()
    monkeypatch.setattr(local.subprocess, "run", run)
    client = Mock()
    client.ping.return_value = True
    monkeypatch.setattr(local, "Redis", Mock(return_value=client))

    local.start(tmp_path)

    assert killed == [(42424, signal.SIGTERM)]
    assert run.call_count == 1
    assert "~duxue:test:* &* " in run.call_args.kwargs["input"]
    assert (data / "redis.config.sha256").read_text().strip() == local._config_fingerprint()


def test_local_redis_skips_restart_when_fingerprint_matches(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from scripts import start_local_redis as local

    env = tmp_path / ".env"
    env.write_text(
        f"APP_ENV=test\nDATABASE_URL={PG}\nREDIS_HOST=127.0.0.1\nREDIS_PORT=16380\nREDIS_PASSWORD=secret\nREDIS_URL=\n"
    )
    data = tmp_path / ".local" / "share" / "duxue" / "redis-test"
    data.mkdir(parents=True)
    (data / "redis.config.sha256").write_text(f"{local._config_fingerprint()}\n")

    monkeypatch.setattr(local.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(local, "_port_open", lambda host, port: True)
    run = Mock()
    monkeypatch.setattr(local.subprocess, "run", run)
    client = Mock()
    client.ping.return_value = True
    monkeypatch.setattr(local, "Redis", Mock(return_value=client))

    local.start(tmp_path)

    assert run.call_count == 0
