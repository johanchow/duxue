from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

from app.agent_specs.education_workspace import SkillChoice
from app.application.agent_entry.adult_turn import run_adult_composite_turn
from app.application.commands import grading_jobs as jobs
from app.infrastructure.persistence.models import (
    ConversationThread,
    GradingReport,
    GuardianConversationTurn,
    OutboxEvent,
    now,
)
from tests.support.factories import create_guardian


def test_main_loop_defers_standalone_multi_page_report(monkeypatch):
    choice = SkillChoice(
        action="run_skill", skill="edu.worksheet_review", sub_goal="批改三页"
    )
    monkeypatch.setattr(jobs.ws, "choose_skill", lambda **kwargs: choice)
    monkeypatch.setattr(
        jobs.ws, "build_document", lambda **kwargs: pytest.fail("no inline grading")
    )
    outcome = run_adult_composite_turn(
        role="teacher",
        owner="u1",
        thread_id="t",
        message="批改三页",
        attachments=["a", "b", "c"],
        previous={},
        invoke_domain=lambda: None,
        allow_batch_grading=True,
    )
    assert outcome.grading_request == "批改三页"
    assert outcome.reply["grading_status"] == "pending" and not outcome.documents


@pytest.fixture
def factory(monkeypatch, db_engine):
    from app.workers.celery_tasks import grade_pending_page
    wakes = []
    monkeypatch.setattr(grade_pending_page, "apply_async", lambda **kw: wakes.append(kw))
    factory = sessionmaker(db_engine, join_transaction_mode="create_savepoint")
    with factory.begin() as db:
        row = ConversationThread(guardian_id=create_guardian(db).id)
        db.add(row)
        db.flush()
        mid = str(uuid4())
        db.add(
            GuardianConversationTurn(
                id=mid,
                thread_id=row.id,
                command_id="c",
                position=1,
                generation=0,
                content="三页",
                attachments=["a", "b", "c"],
                mode="default",
                reply={"grading_status": "pending"},
                continuation={},
            )
        )
        jobs.enqueue(db, row, mid, "全部批改", "teacher")
        assert not wakes
    assert len(wakes) == 1
    factory.wakes = wakes
    monkeypatch.setattr(jobs.ws, "_image", lambda owner, key: key)
    monkeypatch.setattr(jobs.ws, "proposal", lambda *args: None)
    return factory


def test_reclaim_one_page_publish_once(factory, monkeypatch):
    seen = []
    monkeypatch.setattr(
        jobs.ws, "proposal", lambda unit, payload, images: seen.append(payload["page"])
    )
    assert jobs.grade_next(factory) == "progress"
    with factory.begin() as db:
        key, first, *_ = jobs.claim(db)
    assert jobs.grade_next(factory) == "idle"
    with factory.begin() as db:
        db.get(OutboxEvent, key).available_at = now()
    assert jobs.grade_next(factory) == "progress"
    with factory.begin() as db:
        assert jobs._leased(db, key, first) is None
    assert jobs.grade_next(factory) == "published"
    assert jobs.grade_next(factory) == "idle"
    with factory() as db:
        assert db.query(GradingReport).count() == 1
        assert (
            db.query(GuardianConversationTurn).one().reply["grading_status"] == "ready"
        )
        assert db.get(OutboxEvent, key).payload == {}
    assert seen == [1, 2, 3]
    assert len(factory.wakes) == 3


def test_clear_during_page_prevents_delivery(factory, monkeypatch):
    def clear(*args):
        with factory.begin() as db:
            db.query(ConversationThread).one().history_generation += 1

    monkeypatch.setattr(jobs.ws, "proposal", clear)
    assert jobs.grade_next(factory) == "obsolete"
    with factory() as db:
        assert db.query(GradingReport).count() == 0
        assert db.query(OutboxEvent).one().payload == {}


def test_failed_page_is_marked_for_manual_review_without_regrading_earlier_pages(
    factory, monkeypatch
):
    from app.infrastructure.ai.errors import ModelGatewayError
    from app.infrastructure.persistence.models import ArtifactVersion

    seen = []

    def fail_middle(unit, payload, images):
        seen.append(payload["page"])
        if payload["page"] == 2:
            raise ModelGatewayError("model_transport_error")

    monkeypatch.setattr(jobs.ws, "proposal", fail_middle)
    assert jobs.grade_next(factory) == "progress"
    for _ in range(2):
        assert jobs.grade_next(factory) == "retry"
        with factory.begin() as db:
            db.query(OutboxEvent).one().available_at = now()
    assert jobs.grade_next(factory) == "progress"
    assert jobs.grade_next(factory) == "published"
    with factory() as db:
        blocks = db.query(ArtifactVersion).one().payload["blocks"]
        assert [b["page"] for b in blocks] == [1, 2, 3]
        assert blocks[1]["needs_manual_review"]
    assert seen == [1, 2, 2, 2, 3]


def test_changed_release_cannot_mix_reviews(factory, monkeypatch):
    assert jobs.grade_next(factory) == "progress"
    with factory.begin() as db:
        event = db.query(OutboxEvent).one()
        event.payload = {**event.payload, "digest": "other-release"}
    assert jobs.grade_next(factory) == "idle"
    with factory() as db:
        assert (
            db.query(GuardianConversationTurn).one().reply["grading_status"] == "failed"
        )
        assert db.query(OutboxEvent).one().payload == {}
        assert db.query(GradingReport).count() == 0
