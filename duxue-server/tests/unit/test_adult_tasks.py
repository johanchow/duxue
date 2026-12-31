from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

from app.application.agent_entry.adult_turn import CompositeTurnOutcome
from app.application.commands import agent_tasks as cmd
from app.application.services import task_execution as worker
from app.application.services import task_planning as planner
from app.contexts.agent_tasks.domain.plan import Plan, Requirement, Schedule
from app.infrastructure.persistence.models import (
    AgentTask,
    AgentTaskRun,
    Guardian,
    User,
    now,
    uid,
)
from app.infrastructure.security.tokens import create_access_token


def guardian(db):
    user = User(id=uid(), type="guardian")
    db.add(user)
    db.flush()
    db.add(Guardian(id=user.id, name="teacher", email=user.id + "@example.org"))
    db.commit()
    return user.id


def headers(owner):
    return {
        "Authorization": "Bearer " + create_access_token(user_id=owner, role="guardian")
    }


def plan(schedule=None):
    return Plan(
        instruction="写一句寄语",
        schedule=schedule,
        requirements=[Requirement(goal="寄语", capabilities=[])],
    )


def test_clock():
    assert cmd.as_utc(datetime.fromisoformat("2026-12-28T16:00:00+08:00")) == datetime(
        2026, 12, 28, 8, tzinfo=UTC
    )
    schedule = Schedule(frequency="weekly", weekdays=[1, 5], at="16:00")
    assert schedule.next_after(datetime(2026, 12, 25, 8, tzinfo=UTC)) == datetime(
        2026, 12, 28, 8, tzinfo=UTC
    )
    spring = Schedule(frequency="daily", timezone="America/New_York", at="02:30")
    assert spring.next_after(datetime(2026, 3, 8, 5, tzinfo=UTC)) == datetime(
        2026, 3, 9, 6, 30, tzinfo=UTC
    )
    with pytest.raises(ValueError):
        Schedule(frequency="weekly", at="11:00")


def test_confirm_and_cancel(client, db, monkeypatch):
    monkeypatch.setattr(planner, "available", lambda *_: set())
    owner, other = guardian(db), guardian(db)
    body = {"command_id": str(uuid4()), "proposal": planner.sign(owner, plan())}
    assert (
        client.post("/v1/tasks", json=body, headers=headers(other)).status_code == 422
    )
    first = client.post("/v1/tasks", json=body, headers=headers(owner)).json()
    assert (
        client.post("/v1/tasks", json=body, headers=headers(owner)).json()["id"]
        == first["id"]
    )
    assert db.query(AgentTask).count() == 0
    url = "/v1/task-runs/" + first["id"] + "/cancel"
    assert client.post(url, headers=headers(other)).status_code == 404
    assert client.post(url, headers=headers(owner)).json()["status"] == "cancelled"
    assert cmd.claim(db, now()) is None


def test_due_and_trial(db, db_engine, monkeypatch):
    owner = guardian(db)
    task = cmd.submit(db, owner, uid(), plan(Schedule(frequency="daily", at="08:30")))
    task.next_run_at = now() - timedelta(days=4)
    db.commit()
    cmd.schedule_due(db, now())
    cmd.schedule_due(db, now())
    db.commit()
    assert db.query(AgentTaskRun).count() == 1
    factory = sessionmaker(
        bind=db_engine, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )

    def generate(*args):
        return (
            CompositeTurnOutcome(summary_content="done"),
            {"content": "done", "completion": "succeeded"},
            [uid()],
        )

    monkeypatch.setattr(worker, "generate", generate)
    assert worker.execute_next(factory)
    db.refresh(task)
    checkpoint = task.state_checkpoint_json
    assert len(checkpoint["recent_fingerprints"]) == 1
    cmd.enqueue(db, owner, uid(), Plan.model_validate(task.plan), "trial", task)
    db.commit()
    assert worker.execute_next(factory)
    db.refresh(task)
    assert task.state_checkpoint_json == checkpoint
    assert not worker.execute_next(factory)


def test_cancel_during_generation(db, db_engine, monkeypatch):
    owner = guardian(db)
    run = cmd.submit(db, owner, uid(), plan())
    db.commit()
    factory = sessionmaker(
        bind=db_engine, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )

    def generate(*args):
        with factory.begin() as writer:
            cmd.settle(writer, writer.get(AgentTaskRun, run.id), "cancelled", {}, now())
        return None, {}, []

    monkeypatch.setattr(worker, "generate", generate)
    assert not worker.execute_next(factory)
    db.refresh(run)
    assert run.status == "cancelled" and not run.result


def test_partial_preview_only_accepted_instructions(client, db, monkeypatch):
    from types import SimpleNamespace

    from app.contexts.agent_tasks.domain.plan import Proposal, Review

    owner = guardian(db)
    monkeypatch.setattr(
        planner.workspace,
        "load_definitions",
        lambda: SimpleNamespace(units={"task.plan_proposal": None}),
    )
    monkeypatch.setattr(planner, "available", lambda *_: {"web.search"})

    def evaluate(unit, payload):
        if unit == "task.review":
            return Review(missing=[], complete=True)
        return Proposal(
            schedule=Schedule(frequency="weekly", weekdays=[5], at="16:00"),
            clarification=None,
            requirements=[
                Requirement(goal="找一篇时评", capabilities=["web.search"]),
                Requirement(goal="发送到微信群", capabilities=["wechat.send"]),
            ],
        )

    monkeypatch.setattr(planner, "evaluate", evaluate)
    preview = client.post(
        "/v1/tasks/preview",
        headers=headers(owner),
        json={"instruction": "每周找一篇时评并发群"},
    ).json()
    assert preview["accepted"] == ["找一篇时评"]
    assert preview["excluded"][0]["goal"] == "发送到微信群"
    assert not db.query(AgentTask).count()
    confirmed = client.post(
        "/v1/tasks",
        headers=headers(owner),
        json={k: preview[k] for k in ["proposal", "command_id"]},
    ).json()
    assert confirmed["plan"]["instruction"] == "找一篇时评"
    assert db.query(AgentTask).count() == 1
    assert db.query(AgentTaskRun).count() == 0
    path = "/v1/tasks/" + confirmed["id"]
    assert (
        client.patch(
            path, headers=headers(owner), json={"action": "pause", "revision": 1}
        ).json()["next_run_at"]
        is None
    )
    assert (
        client.patch(
            path, headers=headers(owner), json={"action": "resume", "revision": 1}
        ).status_code
        == 409
    )
    assert client.patch(
        path, headers=headers(owner), json={"action": "resume", "revision": 2}
    ).json()["next_run_at"]


def test_worker_loss_and_idempotent_due(db):
    owner = guardian(db)
    schedule = Schedule(frequency="daily", at="08:00")
    task = cmd.submit(db, owner, uid(), plan(schedule))
    for day in range(3):
        instant = now() + timedelta(days=day + 1)
        cmd.schedule_due(db, instant)
        run = cmd.claim(db, instant)
        db.flush()
        cmd.recover_expired(db, instant + timedelta(minutes=6))
        db.flush()
        assert run.status == "failed" and not run.lease_token
    assert task.status == "auto_paused"
    assert not task.next_run_at


def test_search_deduplicates_across_runs(monkeypatch):
    item = {"source": "https://example.org/1", "title": "模拟卷"}
    monkeypatch.setattr(
        worker.LearningSearch,
        "search",
        lambda *_: {"status": "found", "results": [item, item]},
    )
    search = worker.FreshSearch([])
    assert search.search({})["results"] == [item]
    assert worker.FreshSearch(list(search.sources)).search({})["status"] == "no_match"
    assert worker.FreshSearch([], False).search({})["status"] == "unavailable"


@pytest.mark.parametrize("kind", ["grading", "courseware"])
@pytest.mark.parametrize("cancel", [True, False])
def test_existing_delivery_has_one_executor(db, client, kind, cancel):
    from uuid import UUID

    from app.contexts.tutoring.domain.mentor_courseware import MentorCourseware
    from app.infrastructure.persistence.models import (
        ConversationThread,
        GuardianConversationTurn,
        InteractiveCourseware,
        OutboxEvent,
    )

    owner = guardian(db)
    thread = ConversationThread(guardian_id=owner)
    db.add(thread)
    db.flush()
    mid = uid()
    if kind == "courseware":
        course = MentorCourseware.create(guardian_id=UUID(owner), prompt_text="演示")
        cid = str(course.courseware_id)
        answer = {"courseware_id": cid}
        artifact = InteractiveCourseware(
            artifact_id=cid,
            owner_id=owner,
            command_id=uid(),
            state_revision=1,
            title="演示",
            payload=course.to_dict(),
            photos=[],
            branch=[],
            cursor=-1,
            retention_status="temporary",
            updated_at=now(),
        )
        db.add(artifact)
    else:
        answer = {"grading_status": "pending"}
    turn = GuardianConversationTurn(
        id=mid,
        thread_id=thread.id,
        command_id=uid(),
        position=1,
        generation=0,
        content="委托",
        attachments=[],
        mode="default",
        reply=answer,
        continuation={},
    )
    db.add(turn)
    cmd.track_delivery(db, thread, mid, "委托", answer)
    db.commit()
    assert not db.query(OutboxEvent).filter_by(event_type=cmd.EVENT).count()
    if cancel:
        response = client.post(f"/v1/task-runs/{mid}/cancel", headers=headers(owner))
        assert response.json()["status"] == "cancelled"
        db.expire_all()
        if kind == "grading":
            assert turn.reply["grading_status"] == "cancelled"
        else:
            assert (
                artifact.state_revision == 2 and artifact.payload["status"] == "failed"
            )
    else:
        if kind == "grading":
            turn.reply = {"grading_status": "ready", "content": "完成"}
        else:
            artifact.payload = {**artifact.payload, "status": "ready"}
        db.flush()
        cmd.refresh_deliveries(db, now())
        db.commit()
        assert db.get(AgentTaskRun, mid).status == "succeeded"


def test_main_loop_and_background_reply(db, db_engine, monkeypatch):
    from app.agent_specs.education_workspace import MainAgentStep
    from app.contexts.agent_tasks.domain.plan import Review
    from app.infrastructure.persistence.models import GuardianConversationTurn

    owner = guardian(db)
    monkeypatch.setattr(planner.workspace, "has_main_agent", lambda: True)
    monkeypatch.setattr(
        planner.workspace,
        "run_main_step",
        lambda **kw: MainAgentStep(action="propose_task"),
    )
    turn = worker.run_adult_composite_turn(
        role="guardian",
        owner=owner,
        thread_id=uid(),
        message="每天写一句寄语",
        attachments=[],
        previous={},
        invoke_domain=lambda: pytest.fail(),
        propose_task=lambda: {"content": "请确认", "original": "每天写一句寄语"},
    )
    assert turn.reply["task_proposal"]["original"] == "每天写一句寄语"
    monkeypatch.setattr(
        planner.workspace,
        "run_main_step",
        lambda **kw: MainAgentStep(action="respond", answer="天天进步"),
    )
    monkeypatch.setattr(worker, "available", lambda *_: set())
    monkeypatch.setattr(
        worker, "evaluate", lambda *_: Review(missing=[], complete=True)
    )
    run = cmd.submit(db, owner, uid(), plan())
    db.commit()
    factory = sessionmaker(
        bind=db_engine, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    assert worker.execute_next(factory)
    db.refresh(run)
    assert run.status == "succeeded"
    assert (
        db.query(GuardianConversationTurn)
        .filter_by(thread_id=run.id)
        .one()
        .reply["content"]
        == "天天进步"
    )


def test_ward_cannot_access_and_revocation_stops_execution(
    client, db, db_engine, monkeypatch
):
    from app.infrastructure.persistence.models import ConversationThread, GuardianWard
    from tests.support.factories import create_guardian, create_ward

    owner = create_guardian(db)
    ward = create_ward(db, guardian=owner)
    thread = ConversationThread(guardian_id=owner.id, context_ward_id=ward.id)
    db.add(thread)
    db.commit()
    token = create_access_token(user_id=ward.id, role="ward", ward_session_version=1)
    assert (
        client.get(
            "/v1/tasks", headers={"Authorization": "Bearer " + token}
        ).status_code
        == 403
    )
    delegation = Plan(
        instruction="汇总错题",
        schedule=Schedule(frequency="daily", at="12:00"),
        ward_id=ward.id,
        thread_id=thread.id,
        requirements=[
            Requirement(goal="汇总错题", capabilities=["ward_context.read_summary"])
        ],
    )
    task = cmd.submit(db, owner.id, uid(), delegation)
    task.next_run_at = now() - timedelta(minutes=1)
    db.flush()
    cmd.schedule_due(db, now())
    db.delete(
        db.query(GuardianWard).filter_by(guardian_id=owner.id, ward_id=ward.id).one()
    )
    db.commit()
    monkeypatch.setattr(
        worker, "generate", lambda *_: pytest.fail("unauthorized generation")
    )
    factory = sessionmaker(bind=db_engine, join_transaction_mode="create_savepoint")
    assert worker.execute_next(factory)
    db.refresh(task)
    assert task.status == "auto_paused"
    assert db.query(AgentTaskRun).filter_by(task_id=task.id).one().result == {
        "error": "auth_revoked"
    }


def test_recurring_search_only_publishes_new_sources(db, db_engine, monkeypatch):
    from app.agent_specs.education_workspace import MainAgentStep
    from app.contexts.agent_tasks.domain.plan import Review

    owner = guardian(db)
    delegation = Plan(
        instruction="找联考试卷",
        schedule=Schedule(frequency="weekly", weekdays=[5], at="15:00"),
        requirements=[Requirement(goal="找联考试卷", capabilities=["web.search"])],
    )
    task = cmd.submit(db, owner, uid(), delegation)
    factory = sessionmaker(
        bind=db_engine, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    hits = [{"title": "第一期", "source": "https://example.org/1"}]
    monkeypatch.setattr(
        worker.LearningSearch, "search", lambda *_: {"status": "found", "results": hits}
    )
    monkeypatch.setattr(worker, "available", lambda *_: {"web.search"})
    monkeypatch.setattr(
        worker, "evaluate", lambda *_: Review(complete=True, missing=[])
    )
    monkeypatch.setattr(planner.workspace, "has_main_agent", lambda: True)

    def reply(**kw):
        if not kw.get("tool_results"):
            return MainAgentStep(
                action="call_read_tool",
                search={"query": "联考试卷", "learning_purpose": "备课"},
            )
        return MainAgentStep(action="respond", answer="本期检索")

    monkeypatch.setattr(planner.workspace, "run_main_step", reply)
    for index in range(3):
        task.next_run_at = now() - timedelta(days=3 - index)
        db.flush()
        cmd.schedule_due(db, now())
        db.commit()
        assert worker.execute_next(factory)
        db.expire_all()
        run = db.query(AgentTaskRun).order_by(AgentTaskRun.created_at.desc()).first()
        if index == 2:
            assert run.status == "skipped"
        else:
            assert run.status == "succeeded"
            assert run.result["sources"] == [hits[index]]
        if index == 0:
            hits.append({"title": "第二期", "source": "https://example.org/2"})
    assert len(task.state_checkpoint_json["recent_fingerprints"]) == 2


def test_ward_increment_uses_ingestion_time_and_skips_empty(db, db_engine, monkeypatch):
    from app.agent_specs.education_workspace import MainAgentStep
    from app.contexts.agent_tasks.domain.plan import Review
    from app.infrastructure.persistence.models import ConversationThread, LearningEvent
    from tests.support.factories import create_guardian, create_ward

    owner = create_guardian(db)
    ward = create_ward(db, guardian=owner)
    thread = ConversationThread(guardian_id=owner.id, context_ward_id=ward.id)
    db.add(thread)
    db.flush()
    delegation = Plan(
        instruction="汇总错题",
        schedule=Schedule(frequency="daily", at="12:00"),
        ward_id=ward.id,
        thread_id=thread.id,
        requirements=[
            Requirement(goal="汇总错题", capabilities=["ward_context.read_summary"])
        ],
    )
    task = cmd.submit(db, owner.id, uid(), delegation)
    factory = sessionmaker(
        bind=db_engine, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    seen = []

    def reply(**kw):
        rows = kw["previous"]["ward_summary"]["recent_learning_events"]
        seen.append([r["summary"] for r in rows])
        return MainAgentStep(action="respond", answer="本期错题")

    monkeypatch.setattr(worker, "available", lambda *_: {"ward_context.read_summary"})
    monkeypatch.setattr(
        worker, "evaluate", lambda *_: Review(complete=True, missing=[])
    )
    monkeypatch.setattr(planner.workspace, "has_main_agent", lambda: True)
    monkeypatch.setattr(planner.workspace, "run_main_step", reply)
    for index in range(3):
        if index < 2:
            db.add(
                LearningEvent(
                    ward_id=ward.id,
                    event_type="mistake",
                    source_type="test",
                    source_id=uid(),
                    source="test",
                    visibility="guardian",
                    occurred_at=now() - timedelta(days=10 + index),
                    payload={"title": str(index)},
                )
            )
        task.next_run_at = now() - timedelta(days=3 - index)
        db.flush()
        cmd.schedule_due(db, now())
        db.commit()
        assert worker.execute_next(factory)
        db.expire_all()
        run = db.query(AgentTaskRun).order_by(AgentTaskRun.created_at.desc()).first()
        assert run.status == ("skipped" if index == 2 else "succeeded")
    assert seen == [["0"], ["1"]]


def test_partial_delivery_keeps_limitations_in_reopened_thread(db):
    from app.infrastructure.persistence.models import GuardianConversationTurn

    run = cmd.submit(db, guardian(db), uid(), plan())
    assert cmd.claim(db, now()).id == run.id
    result = {
        "content": "资料草稿",
        "missing": ["未核实试卷原始页面"],
        "completion": "partial",
        "sources": [{"source": "https://example.org/1", "title": "目录"}],
    }
    worker.publish(
        db, run, CompositeTurnOutcome(summary_content="资料草稿"), result, [], now()
    )
    db.commit()
    reply = db.query(GuardianConversationTurn).filter_by(thread_id=run.id).one().reply
    assert reply["partial_failure"]
    assert reply["content"].index("未核实试卷原始页面") < reply["content"].index(
        "资料草稿"
    )
    assert "https://example.org/1" in reply["content"]
