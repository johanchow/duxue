"""Tests for courseware Celery dispatch, long-output streaming, and baseline reuse."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi import BackgroundTasks

from app.api.v1 import guardian_courseware as gc_api
from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
from app.infrastructure.ai.components import complete_json_chat
from app.infrastructure.ai.mentor_courseware_adapters import ProblemSolvingAclAdapter
from app.infrastructure.persistence.mentor_baseline_cache import (
    clear_memory_baseline_cache,
    put_cached_baseline,
)
from app.workers import celery_tasks


def test_courseware_dispatch_enqueues_celery_and_falls_back_on_broker_error(monkeypatch):
    cid = uuid4()
    fake_delay = MagicMock()
    monkeypatch.setenv("COURSEWARE_FORCE_CELERY", "1")
    monkeypatch.delenv("COURSEWARE_INLINE_BACKGROUND", raising=False)
    monkeypatch.setattr(celery_tasks.produce_courseware_initial, "delay", fake_delay)

    bg = BackgroundTasks()
    gc_api._dispatch_initial(
        orchestrator=gc_api._orchestrator,
        courseware_id=cid,
        trace_ctx=gc_api.otel_context.get_current(),
        thread_id="t-1",
        background_tasks=bg,
    )
    fake_delay.assert_called_once()
    assert fake_delay.call_args.kwargs["courseware_id"] == str(cid)
    assert fake_delay.call_args.kwargs["thread_id"] == "t-1"
    assert len(bg.tasks) == 0

    # If Celery broker fails, gracefully fall back to BackgroundTasks
    failing_delay = MagicMock(side_effect=RuntimeError("broker down"))
    monkeypatch.setattr(celery_tasks.produce_courseware_initial, "delay", failing_delay)
    gc_api._dispatch_initial(
        orchestrator=gc_api._orchestrator,
        courseware_id=cid,
        trace_ctx=gc_api.otel_context.get_current(),
        thread_id="t-2",
        background_tasks=bg,
    )
    assert len(bg.tasks) == 1


def test_celery_courseware_tasks_delegate_to_orchestrator(monkeypatch):
    cid = uuid4()
    fake_orch = MagicMock()
    monkeypatch.setattr(
        gc_api,
        "get_courseware_services",
        lambda: (None, None, fake_orch),
    )

    celery_tasks.produce_courseware_initial(
        courseware_id=str(cid),
        thread_id="thread-abc",
        as_child=True,
    )
    fake_orch.run_initial.assert_called_once_with(cid, thread_id="thread-abc", as_child=True)

    celery_tasks.produce_courseware_revision(
        courseware_id=str(cid),
        revision_id="rev-1",
        base_version_no=1,
        started_state_revision=3,
        instruction="补充提问",
        target_step_id="s1",
        allow_unverified_override=False,
        thread_id="thread-abc",
    )
    fake_orch.run_revision.assert_called_once_with(
        courseware_id=cid,
        revision_id="rev-1",
        base_version_no=1,
        started_state_revision=3,
        instruction="补充提问",
        target_step_id="s1",
        allow_unverified_override=False,
        thread_id="thread-abc",
    )


def test_complete_json_chat_streams_for_long_non_thinking_outputs():
    captured_kwargs: dict = {}

    def _fake_create(**kwargs):
        captured_kwargs.update(kwargs)
        return iter(
            [
                SimpleNamespace(
                    id="req-stream-1",
                    usage=None,
                    choices=[SimpleNamespace(delta=SimpleNamespace(content='{"ok":'), finish_reason=None)],
                ),
                SimpleNamespace(
                    id="req-stream-1",
                    usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
                    choices=[SimpleNamespace(delta=SimpleNamespace(content=" true}"), finish_reason="stop")],
                ),
            ]
        )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=_fake_create)))
    res = complete_json_chat(
        client=fake_client,
        model="deepseek-v4-pro",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.0,
        max_tokens=24576,
        enable_thinking=False,
    )
    assert captured_kwargs["stream"] is True
    assert captured_kwargs["extra_body"] == {"enable_thinking": False}
    assert captured_kwargs["response_format"] == {"type": "json_object"}
    assert res.raw == '{"ok": true}'
    assert res.finish_reason == "stop"
    assert res.stream_completed is True


def test_problem_solving_acl_reuses_cached_baseline_without_resolving():
    clear_memory_baseline_cache()
    try:
        baseline = VerificationBaseline.create(
            confidence="high",
            summary_answer="√2/3",
            stem_text="四棱锥 P-ABCD",
            subject="数学",
            final_answers=["√2/3"],
        )
        put_cached_baseline(
            prompt_text="这个题目展出解答过程和计算结果。",
            images=["data:image/png;base64,AAA"],
            baseline=baseline,
        )
        adapter = ProblemSolvingAclAdapter()
        with (
            patch("app.infrastructure.ai.mentor_courseware_adapters._image", return_value="data:image/png;base64,AAA"),
            patch("app.infrastructure.ai.mentor_courseware_adapters._solve_for_mentor") as mock_solve,
        ):
            reused = adapter.solve_and_verify(
                prompt_text="这个题目展出解答过程和计算结果。",
                attachment_keys=("guardian/g1/experience/a.png",),
                guardian_id=uuid4(),
            )
        mock_solve.assert_not_called()
        assert reused.baseline_hash == baseline.baseline_hash
        assert reused.summary_answer == "√2/3"
    finally:
        clear_memory_baseline_cache()


def test_redis_courseware_stores_apply_test_acl_key_prefix():
    from app.infrastructure.persistence.mentor_courseware_store import (
        RedisCoursewareRepository,
        RedisProductionStatusStore,
        _resolve_redis_key_prefix,
    )

    assert _resolve_redis_key_prefix("redis://duxue_test:secret@127.0.0.1:16379/1") == "duxue:test:"
    assert _resolve_redis_key_prefix("redis://duxue:secret@127.0.0.1:6379/0") == ""

    class _DummyRedis:
        def register_script(self, script):
            return lambda **kwargs: 1

    cid = uuid4()
    gid = uuid4()
    repo = RedisCoursewareRepository(_DummyRedis(), key_prefix="duxue:test:")
    status_store = RedisProductionStatusStore(_DummyRedis(), key_prefix="duxue:test:")
    assert repo._key(cid) == f"duxue:test:duxue:mentor_courseware:{cid}"
    assert repo._cmd_key(gid, "cmd-1") == f"duxue:test:duxue:mentor_courseware_cmd:{gid}:cmd-1"
    assert status_store._key(cid) == f"duxue:test:duxue:mentor_courseware_status:{cid}"
