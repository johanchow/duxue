from datetime import timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

from app.infrastructure.persistence.models import (
    AnalysisBatch,
    Device,
    Frame,
    OutboxEvent,
    User,
    Ward,
    now,
)
from app.workers import celery_tasks as tasks


@pytest.fixture
def sessions(db_engine, monkeypatch):
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    monkeypatch.setattr(tasks, "SessionLocal", factory)
    return factory


@pytest.fixture
def frame(sessions):
    with sessions.begin() as db:
        user = User(type="ward")
        db.add(user)
        db.flush()
        db.add(Ward(id=user.id, display_name="Test"))
        db.flush()
        device = Device(ward_id=user.id)
        db.add(device)
        db.flush()
        item = Frame(device_id=device.id, ward_id=user.id, captured_at=now(),
                     purge_after=now() + timedelta(days=1), oss_key="test-frame")
        db.add(item)
    return item


def test_lost_provider_reply_keeps_claim(sessions, frame, monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(tasks, "DashscopeInference", lambda: client)
    client.submit.side_effect = TimeoutError("reply lost")
    day = frame.captured_at.date().isoformat()
    with pytest.raises(TimeoutError):
        tasks.submit_daily_batches(day)
    assert tasks.submit_daily_batches(day) == tasks.poll_batches() == 0
    client.submit.assert_called_once()
    client.retrieve.assert_not_called()
    with sessions() as db:
        batch = db.query(AnalysisBatch).one()
        assert batch.status == "submitting"
        assert db.get(Frame, frame.id).batch_id == batch.id


def test_batch_creation_disables_sdk_retries_and_carries_reconciliation_id(frame, monkeypatch):
    from app.infrastructure.ai import inference

    client = MagicMock()
    monkeypatch.setattr(inference, "_request", lambda *_: {})
    provider = inference.DashscopeInference.__new__(inference.DashscopeInference)
    provider.client = client
    frame.batch_id = str(uuid4())
    create = client.with_options.return_value.batches.create
    create.return_value.id = "provider-id"
    assert provider.submit([frame], {}) == "provider-id"
    client.with_options.assert_called_once_with(max_retries=0)
    assert create.call_args.kwargs["metadata"]["ds_name"] == f"duxue-{frame.batch_id}"


def test_submit_and_poll_once(sessions, frame, monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(tasks, "DashscopeInference", lambda: client)
    client.submit.return_value = "provider-id"
    client.retrieve.return_value = ("completed", {frame.id: {"seat_status": "在座"}})
    day = frame.captured_at.date().isoformat()
    assert tasks.submit_daily_batches(day) == 1
    assert tasks.submit_daily_batches(day) == 0
    assert tasks.poll_batches() == 1
    assert tasks.poll_batches() == 0
    client.retrieve.assert_called_once_with("provider-id")
    with sessions() as db:
        assert db.get(Frame, frame.id).analyzed
        assert db.query(AnalysisBatch).one().status == "completed"


def test_purge_only_deletes_live_keys_once(sessions, frame, monkeypatch):
    delete = MagicMock()
    monkeypatch.setattr("app.infrastructure.storage.object_storage.storage.delete", delete)
    with sessions.begin() as db:
        db.get(Frame, frame.id).purge_after = now() - timedelta(days=1)
    assert tasks.purge_expired_frames() == 1
    assert tasks.purge_expired_frames() == 0
    delete.assert_called_once_with("test-frame")


def test_invalid_memory_fact_is_dead_lettered_without_retry(sessions):
    with sessions.begin() as db:
        db.add(OutboxEvent(aggregate_type="test", aggregate_id=str(uuid4()),
                           event_type="LearningFactRecorded.v1", payload={}))
    assert tasks.consume_memory_facts() == 0
    assert tasks.consume_memory_facts() == 0
    with sessions() as db:
        event = db.query(OutboxEvent).one()
        assert (event.status, event.attempts) == ("dead", 1)
        assert event.last_error


def test_transient_memory_fact_failure_retries_then_dead_letters(sessions, monkeypatch):
    from app.application.commands.memory import SqlAlchemyMemoryCommandService

    def fail(*_):
        raise RuntimeError("temporary database failure")

    monkeypatch.setattr(SqlAlchemyMemoryCommandService, "ingest_learning_fact", fail)
    aggregate_id, ward_id = str(uuid4()), str(uuid4())
    with sessions.begin() as db:
        db.add(OutboxEvent(
            aggregate_type="test", aggregate_id=aggregate_id,
            event_type="LearningFactRecorded.v1",
            payload={
                "schema_version": "LearningFactRecorded.v1", "ward_id": ward_id,
                "event_type": "tutoring.session_closed", "source_type": "tutoring_session",
                "source_id": aggregate_id, "source_version": 1, "occurred_at": now().isoformat(),
                "source": "system",
            },
        ))
    assert tasks.consume_memory_facts() == 0
    with sessions.begin() as db:
        event = db.query(OutboxEvent).one()
        assert (event.status, event.attempts) == ("retry", 1)
        assert event.last_error == "temporary database failure"
        event.available_at = now() - timedelta(seconds=1)
        event.attempts = 7
    assert tasks.consume_memory_facts() == 0
    with sessions() as db:
        event = db.query(OutboxEvent).one()
        assert (event.status, event.attempts) == ("dead", 8)
