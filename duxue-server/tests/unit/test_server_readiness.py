from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1 import system
from app.infrastructure.persistence.database import engine_options


@pytest.mark.parametrize("failure", [None, "runtime", "release", "database", "redis"])
def test_readiness_checks_dependencies_without_affecting_liveness(monkeypatch, failure):
    app = FastAPI()
    app.include_router(system.router)
    runtime = SimpleNamespace(current=None if failure == "release" else object())
    monkeypatch.setattr(system.release_runtime, "runtime", None if failure == "runtime" else runtime)
    db, redis = MagicMock(), MagicMock()
    monkeypatch.setattr(system, "engine", db)
    monkeypatch.setattr(system, "Redis", redis)
    ping = redis.from_url.return_value.__enter__.return_value.ping
    if failure == "database":
        db.connect.side_effect = SQLAlchemyError("private endpoint")
    if failure == "redis":
        ping.side_effect = RedisError("private endpoint")
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    db.connect.assert_not_called()
    ping.assert_not_called()
    response = client.get("/readyz")
    if failure:
        assert response.status_code == 503
        assert response.json() == {"detail": "not ready"}
    else:
        assert response.status_code == 200
        db.connect.return_value.__enter__.return_value.exec_driver_sql.assert_called_once_with("SELECT 1")
        ping.assert_called_once()


def test_postgres_pool_is_bounded_and_sqlite_keeps_its_own_pool():
    opts = engine_options("postgresql+psycopg://db", 2, 1)
    assert (opts["pool_size"], opts["max_overflow"]) == (2, 1)
    assert "pool_size" not in engine_options("sqlite://", 2, 1)
    for size, overflow in [(0, 1), (1, -1)]:
        with pytest.raises(ValueError):
            engine_options("postgresql://db", size, overflow)
