from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.infrastructure.ai.asr import MessageAsr
from app.infrastructure.ai.asr_context import (
    correct_k12_transcript,
    load_thread_asr_context,
)
from app.infrastructure.persistence.models import (
    Base,
    CompanionMessage,
    ConversationThread,
    Guardian,
    GuardianWard,
    User,
    Ward,
)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as db:
        yield db


def _seed_thread(db):
    g_user = User(id="00000000-0000-0000-0000-000000000001", type="guardian")
    w1_user = User(id="00000000-0000-0000-0000-000000000002", type="ward")
    w2_user = User(id="00000000-0000-0000-0000-000000000003", type="ward")
    db.add_all([g_user, w1_user, w2_user])
    db.flush()

    guardian = Guardian(id=g_user.id, name="家长", email="g@example.com")
    ward1 = Ward(id=w1_user.id, owner_guardian_id=g_user.id, display_name="小宇", grade_stage="junior")
    ward2 = Ward(id=w2_user.id, owner_guardian_id=g_user.id, display_name="小明", grade_stage="primary")
    db.add_all([guardian, ward1, ward2])
    db.flush()
    db.add(GuardianWard(guardian_id=guardian.id, ward_id=ward1.id))

    thread = ConversationThread(
        id="11111111-1111-1111-1111-111111111111",
        ward_id=ward1.id,
        title="中考二次函数",
    )
    db.add(thread)
    db.flush()

    db.add_all(
        [
            CompanionMessage(
                id="22222222-2222-2222-2222-222222222221",
                ward_id=ward1.id,
                thread_id=thread.id,
                command_id="33333333-3333-3333-3333-333333333331",
                thread_version=1,
                author_type="ward",
                content="请看抛物线 y = x^2 - 2x - 3",
            ),
            CompanionMessage(
                id="22222222-2222-2222-2222-222222222222",
                ward_id=ward1.id,
                thread_id=thread.id,
                command_id="33333333-3333-3333-3333-333333333331",
                thread_version=2,
                author_type="companion",
                content="先求抛物线与 x 轴交点 A、B 的坐标。",
            ),
        ]
    )
    db.commit()
    return thread, ward1, ward2, guardian


def test_load_thread_asr_context_enforces_ownership(db_session):
    thread, ward1, ward2, guardian = _seed_thread(db_session)

    ctx, stage = load_thread_asr_context(
        db_session,
        principal=SimpleNamespace(role="ward", user_id=ward1.id),
        thread_id=thread.id,
    )
    assert stage == "junior"
    assert "抛物线" in ctx
    assert "A、B 的坐标" in ctx

    # Different ward must not see ward1's thread context.
    ctx_other, stage_other = load_thread_asr_context(
        db_session,
        principal=SimpleNamespace(role="ward", user_id=ward2.id),
        thread_id=thread.id,
    )
    assert (ctx_other, stage_other) == ("", "")

    # Linked guardian can access, invalid UUID returns empty safely.
    ctx_g, _ = load_thread_asr_context(
        db_session,
        principal=SimpleNamespace(role="guardian", user_id=guardian.id),
        thread_id=thread.id,
    )
    assert "抛物线" in ctx_g
    assert load_thread_asr_context(
        db_session,
        principal=SimpleNamespace(role="ward", user_id=ward1.id),
        thread_id="not-a-uuid",
    ) == ("", "")


def test_correct_k12_transcript_applies_and_falls_back_safely():
    def ok_completer(**kwargs):
        assert "抛物线" in kwargs["messages"][1]["content"]
        return SimpleNamespace(raw=json.dumps({"corrected": "A(-3, 0), B(1, 0)"}))

    assert (
        correct_k12_transcript(
            raw_text="A负3逗号0 B1逗号0",
            context_summary="老师: 先求抛物线与 x 轴交点坐标",
            grade_stage="junior",
            completer=ok_completer,
        )
        == "A(-3, 0), B(1, 0)"
    )

    def failing_completer(**_kwargs):
        raise TimeoutError("timed out")

    assert (
        correct_k12_transcript(
            raw_text="勾股定里",
            completer=failing_completer,
        )
        == "勾股定里"
    )

    def bloated_completer(**_kwargs):
        return SimpleNamespace(raw=json.dumps({"corrected": "x" * 500}))

    assert (
        correct_k12_transcript(
            raw_text="短句",
            completer=bloated_completer,
        )
        == "短句"
    )


@pytest.mark.anyio
async def test_message_asr_passes_optional_vocabulary_id():
    mock_open = AsyncMock(return_value=SimpleNamespace(connection=None))
    with patch("app.infrastructure.ai.speech_task.SpeechTask.open", new=mock_open):
        await MessageAsr.connect(vocabulary_id="vocab-k12-001")
        _, kwargs = mock_open.call_args
        assert kwargs["parameters"]["vocabulary_id"] == "vocab-k12-001"

        mock_open.reset_mock()
        await MessageAsr.connect()
        _, kwargs = mock_open.call_args
        assert "vocabulary_id" not in kwargs["parameters"]
