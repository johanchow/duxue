from __future__ import annotations

import io
import pytest
from fastapi import HTTPException

from app.infrastructure.storage.object_storage import LocalStorage, S3Storage


def test_celery_beat_schedule_tasks_are_all_registered():
    from app.workers import celery_tasks

    registered = set(celery_tasks.celery_app.tasks.keys())
    schedule = celery_tasks.celery_app.conf.beat_schedule
    assert "maintain-memory-lifecycle" in schedule
    retired_camera_tasks = {
        "cleanup-gateway-orphans",
        "submit-daily-batches",
        "poll-batches",
        "offline-devices",
        "purge-expired-frames",
        "observation-scan",
        "observation-jobs",
        "observation-events",
    }
    assert retired_camera_tasks.isdisjoint(schedule.keys())
    missing = {
        name: entry["task"]
        for name, entry in schedule.items()
        if entry["task"] not in registered
    }
    assert missing == {}, f"Unregistered beat tasks: {missing}"


def test_sandbox_in_process_fallback_only_allowed_in_local_and_test(monkeypatch):
    from app.infrastructure.media import html_sandbox

    monkeypatch.delenv("HTML_SANDBOX_SOCKET", raising=False)
    for blocked_env in ("production", "prod", "staging", "development", ""):
        monkeypatch.setenv("APP_ENV", blocked_env)
        result = html_sandbox.prerun_html_sandbox(
            "<div id='app'>hi</div>",
            runtime_libs=(),
        )
        assert not result.passed
        assert result.stage == "sandbox_transport"


def test_s3_read_limited_rejects_oversized_via_head_before_get():
    class _SpyS3:
        def __init__(self) -> None:
            self.get_called = False

        def head_object(self, *, Bucket: str, Key: str) -> dict:
            return {"ContentLength": 100}

        def get_object(self, *, Bucket: str, Key: str) -> dict:
            self.get_called = True
            return {"Body": io.BytesIO(b"x" * 100)}

    spy = _SpyS3()
    store = S3Storage("bucket", client=spy)
    with pytest.raises(HTTPException) as exc:
        store.read_limited("ward/1/huge.jpg", 10)
    assert exc.value.status_code == 413
    assert spy.get_called is False


def test_local_storage_read_limited_enforces_maximum(tmp_path, monkeypatch):
    from app.bootstrap import settings as settings_module

    monkeypatch.setattr(settings_module, "settings", settings_module.Settings(
        database_url="sqlite:///:memory:",
        secret_key="test-secret",
        redis_url="redis://127.0.0.1:6379/0",
        app_env="test",
        upload_dir=tmp_path,
    ))
    store = LocalStorage()
    store.write_uploaded("ward/1/sample.jpg", b"a" * 32)
    assert store.read_limited("ward/1/sample.jpg", 32) == b"a" * 32
    with pytest.raises(HTTPException) as exc:
        store.read_limited("ward/1/sample.jpg", 16)
    assert exc.value.status_code == 413


def test_db_pool_defaults_and_timeout():
    from app.bootstrap.settings import Settings
    from app.infrastructure.persistence.database import engine_options

    cfg = Settings(
        database_url="postgresql+psycopg://u:p@localhost:5432/duxue",
        secret_key="test-secret",
        redis_url="redis://127.0.0.1:6379/0",
        app_env="test",
    )
    assert cfg.db_pool_size >= 20
    assert cfg.db_max_overflow >= 20
    opts = engine_options(cfg.database_url, cfg.db_pool_size, cfg.db_max_overflow)
    assert opts["pool_size"] == cfg.db_pool_size
    assert opts["max_overflow"] == cfg.db_max_overflow
    assert opts["pool_timeout"] >= 10


def test_tutoring_workflow_releases_db_transaction_before_model_call(db, monkeypatch):
    from app.application.services.tutoring.tutoring_workflow import TutoringWorkflow
    from app.infrastructure.persistence.models import Ward, uid

    # Start an active read-only transaction on `db`.
    db.query(Ward).count()
    assert db.in_transaction() is True

    observed_in_tx: list[bool] = []

    def fake_run_tutor_turn(*_args, **_kwargs):
        observed_in_tx.append(db.in_transaction())
        return None

    monkeypatch.setattr(
        "app.application.services.tutoring.tutoring_workflow.run_tutor_turn",
        fake_run_tutor_turn,
    )
    wf = TutoringWorkflow(
        db, turn_model=object(), leak_judge=object(), release_db_before_model=True
    )
    wf._run_model({}, "inst", [], [], object())
    assert observed_in_tx == [False]

    # When dirty objects exist, _run_model must NOT prematurely commit or rollback them.
    ward = Ward(id=uid(), display_name="uncommitted")
    db.add(ward)
    observed_in_tx.clear()
    wf._run_model({}, "inst", [], [], object())
    assert observed_in_tx == [True]
    assert ward in db.new

    # Even after flush() clears db.new/dirty/deleted, _run_model must NOT rollback flushed writes.
    db.flush()
    assert not db.new and not db.dirty and not db.deleted
    observed_in_tx.clear()
    wf._run_model({}, "inst", [], [], object())
    assert observed_in_tx == [True]
    assert db.get(Ward, ward.id) is not None

    # A nested SAVEPOINT commit must NOT clear the outer transaction's write tracking.
    with db.begin_nested():
        db.query(Ward).count()
    observed_in_tx.clear()
    wf._run_model({}, "inst", [], [], object())
    assert observed_in_tx == [True]
    assert db.get(Ward, ward.id) is not None
    db.rollback()

    # Direct SQL / bulk ORM updates without ORM flush must also block rollback.
    from sqlalchemy import text, update

    seed = Ward(id=uid(), display_name="before")
    db.add(seed)
    db.commit()
    db.execute(
        update(Ward).where(Ward.id == seed.id).values(display_name="after-core-update")
    )
    observed_in_tx.clear()
    wf._run_model({}, "inst", [], [], object())
    assert observed_in_tx == [True]
    db.expire_all()
    assert db.get(Ward, seed.id).display_name == "after-core-update"
    db.rollback()

    db.execute(text("UPDATE user_wards SET display_name = 'after-raw-sql'"))
    observed_in_tx.clear()
    wf._run_model({}, "inst", [], [], object())
    assert observed_in_tx == [True]
    db.expire_all()
    assert db.get(Ward, seed.id).display_name == "after-raw-sql"
    db.rollback()


def test_root_dockerignore_allows_requirements_lock():
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    lines = {
        line.strip()
        for line in (root / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert "!duxue-server/requirements.lock" in lines


def test_image_data_url_enforces_size_limit(tmp_path, monkeypatch):
    from app.bootstrap import settings as settings_module
    from app.infrastructure.storage import image_data, object_storage

    monkeypatch.setattr(settings_module, "settings", settings_module.Settings(
        database_url="sqlite:///:memory:",
        secret_key="test-secret",
        redis_url="redis://127.0.0.1:6379/0",
        app_env="test",
        upload_dir=tmp_path,
    ))
    store = LocalStorage()
    store.write_uploaded("ward/1/too-big.jpg", b"x" * 64)
    monkeypatch.setattr(image_data, "storage", store)
    monkeypatch.setattr(image_data, "MAX_UPLOAD_IMAGE_BYTES", 32)
    image_data.clear_data_url_cache()
    with pytest.raises(HTTPException) as exc:
        image_data.data_url("ward/1/too-big.jpg")
    assert exc.value.status_code == 413


