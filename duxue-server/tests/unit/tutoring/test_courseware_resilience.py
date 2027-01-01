"""Tests for courseware Celery dispatch, long-output streaming, and baseline reuse."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, HTTPException

from app.api.v1 import guardian_courseware as gc_api
from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
from app.infrastructure.ai.components import complete_json_chat
from app.infrastructure.ai.mentor_courseware_adapters import ProblemSolvingAclAdapter
from app.infrastructure.persistence.mentor_baseline_cache import (
    clear_memory_baseline_cache,
    put_cached_baseline,
)
from app.workers import celery_tasks


def test_courseware_dispatch_enqueues_celery_and_fails_closed(monkeypatch):
    cid = uuid4()
    fake_delay = MagicMock()
    monkeypatch.setenv("COURSEWARE_FORCE_CELERY", "1")
    monkeypatch.delenv("COURSEWARE_INLINE_BACKGROUND", raising=False)
    monkeypatch.setattr(celery_tasks.produce_courseware_initial, "delay", fake_delay)

    bg = BackgroundTasks()
    gc_api._dispatch_initial(
        commands=gc_api._commands,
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

    monkeypatch.setattr(gc_api, "settings", SimpleNamespace(app_env="production"))
    monkeypatch.setenv("COURSEWARE_INLINE_BACKGROUND", "1")
    failing_delay = MagicMock(side_effect=RuntimeError("broker down"))
    monkeypatch.setattr(celery_tasks.produce_courseware_initial, "delay", failing_delay)
    commands = MagicMock()
    with pytest.raises(HTTPException) as error:
        gc_api._dispatch_initial(
            commands=commands, orchestrator=gc_api._orchestrator, courseware_id=cid,
            trace_ctx=gc_api.otel_context.get_current(), background_tasks=bg,
        )
    assert error.value.status_code == 503
    failing_delay.assert_called_once()
    commands.fail_production.assert_called_once_with(courseware_id=cid, reason_code="initial_dispatch_failed")
    assert not bg.tasks


def test_production_revision_broker_failure_releases_lock_without_thread(monkeypatch):
    monkeypatch.setattr(gc_api, "settings", SimpleNamespace(app_env="production"))
    commands = MagicMock()
    commands.request_revision.return_value = SimpleNamespace(
        idempotent_replay=False, revision_id="r1", base_version_no=1, started_state_revision=3,
    )
    cid = uuid4()
    with (
        patch.object(celery_tasks.produce_courseware_revision, "delay", side_effect=RuntimeError("down")),
        patch.object(gc_api.threading, "Thread") as thread,
        pytest.raises(HTTPException) as error,
    ):
        gc_api.submit_and_dispatch_revision(
            commands=commands, orchestrator=gc_api._orchestrator, guardian_id=uuid4(),
            courseware_id=cid, command_id="edit", instruction="调整字体", base_version_no=1,
            expected_state_revision=2,
        )
    assert error.value.status_code == 503
    thread.assert_not_called()
    commands.fail_production.assert_called_once_with(
        courseware_id=cid, reason_code="revision_dispatch_failed", revision_id="r1",
    )


@pytest.mark.parametrize("url", ["", "redis://redis/0"])
def test_production_courseware_store_requires_redis(url):
    from app.infrastructure.persistence import mentor_courseware_store as stores

    config = SimpleNamespace(app_env="production", redis_url=url)
    with (
        patch("app.bootstrap.settings.settings", config),
        patch("redis.Redis.from_url") as connect,
        pytest.raises(RuntimeError, match="Redis"),
    ):
        connect.return_value.ping.side_effect = ConnectionError("down")
        stores.build_default_courseware_stores()
    assert connect.call_count == int(bool(url))


def test_courseware_deadlines_and_worker_routes():
    app = celery_tasks.celery_app
    assert app.conf.worker_prefetch_multiplier == 1
    router = app.amqp.Router()
    for task in (celery_tasks.produce_courseware_initial, celery_tasks.produce_courseware_revision):
        assert router.route({}, task.name)["queue"].name == "celery"
        assert (task.soft_time_limit, task.time_limit) == (300, 360)
    assert router.route({}, celery_tasks.SOLVE_TASK_NAME)["queue"].name == "solving"
    assert app.conf.task_time_limit is None
    assert app.conf.task_soft_time_limit is None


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
        owner = uuid4()
        put_cached_baseline(
            owner=str(owner),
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
                guardian_id=owner,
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
    )

    class _DummyRedis:
        def register_script(self, script):
            return lambda **kwargs: 1

    cid = uuid4()
    gid = uuid4()
    repo = RedisCoursewareRepository(_DummyRedis(), key_prefix="duxue:test:")
    status_store = RedisProductionStatusStore(_DummyRedis(), key_prefix="duxue:test:")
    assert repo._key(cid) == f"duxue:test:mentor_courseware:{cid}"
    assert repo._cmd_key(gid, "cmd-1") == f"duxue:test:mentor_courseware_cmd:{gid}:cmd-1"
    assert status_store._key(cid) == f"duxue:test:mentor_courseware_status:{cid}"


def test_local_delivery_scheduler_only_polls_agent_outboxes():
    from scripts.dev_agent_beat import delivery_schedule

    schedule = celery_tasks.celery_app.conf.beat_schedule
    selected = delivery_schedule(schedule)
    assert {entry["task"] for entry in selected.values()} == {
        "duxue.produce_pending_courseware", "duxue.solve_problem_dossier", "duxue.grade_pending_page", "duxue.dispatch_adult_tasks",
    }
    assert selected["dispatch-pending-solves"]["options"]["queue"] == "solving"
    assert set(delivery_schedule(schedule, skip_solving=True)) == {"dispatch-pending-courseware", "dispatch-pending-grading", "dispatch-adult-tasks"}
