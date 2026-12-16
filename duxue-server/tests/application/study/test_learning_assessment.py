from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.application.capabilities.tutoring import learning_assessment as assessment
from app.application.commands import tutoring_assessment as worker
from app.infrastructure.persistence.models import (
    CompanionCommand,
    CompanionMessage,
    ConversationThread,
    OutboxEvent,
    TutoringMessage,
    TutoringProblem,
    TutoringSession,
    now,
)
from tests.support.factories import create_study_session, create_ward


def result():
    return {
        "status": "progressed",
        "independence": "with_hint",
        "demonstrated": "提出角度假设",
        "remaining_gap": "地轴与昼长",
        "evidence": "角度",
        "guidance": "targeted",
    }


@pytest.fixture
def episode(db, monkeypatch, request):
    settings = SimpleNamespace(tutoring_assessment_mode="active")
    for module in (worker, assessment):
        monkeypatch.setattr(module, "settings", settings)
    monkeypatch.setattr(
        worker,
        "load_definitions",
        lambda: SimpleNamespace(
            units={worker.ASSESSOR}, definition_digest=lambda _: "v1"
        ),
    )
    monkeypatch.setattr(assessment, "load_definitions", worker.load_definitions)
    ward = create_ward(db)
    session = create_study_session(db, ward=ward)
    tutor = TutoringSession(ward_id=ward.id, study_session_id=session.id)
    thread = ConversationThread(ward_id=ward.id, version=4)
    db.add_all([thread, tutor])
    db.flush()
    problem = TutoringProblem(tutoring_session_id=tutor.id)
    db.add(problem)
    db.flush()
    first, second = str(uuid4()), str(uuid4())
    for cid in (first, second):
        db.add(
            CompanionCommand(
                id=cid, ward_id=ward.id, thread_id=thread.id, payload_digest="test"
            )
        )
    db.flush()
    before, hint, after = "夏天离太阳近吧", "那么南北半球呢？", "可能是角度不同"
    for n, (cid, role, text) in enumerate(
        [
            (first, "ward", before),
            (first, "companion", hint),
            (second, "ward", after),
            (second, "companion", "禁止倒灌的后续讲解"),
        ],
        1,
    ):
        db.add(
            CompanionMessage(
                ward_id=ward.id,
                thread_id=thread.id,
                command_id=cid,
                author_type=role,
                thread_version=n,
                content=text,
            )
        )
    guide = TutoringMessage(
        tutoring_session_id=tutor.id,
        problem_id=problem.id,
        role="assistant",
        evidence_kind=getattr(request, "param", "guide"),
        content=hint,
        created_at=now() - timedelta(seconds=1),
        assessment_context={"command_id": first, "thread_id": thread.id},
    )
    attempt = TutoringMessage(
        tutoring_session_id=tutor.id,
        problem_id=problem.id,
        role="ward",
        evidence_kind="attempt",
        content=after,
    )
    db.add_all([guide, attempt])
    db.flush()
    invocation = SimpleNamespace(
        command_id=second, thread_id=thread.id, ward_id=ward.id
    )
    worker.enqueue(db, invocation, attempt)
    db.commit()
    return invocation, thread, problem, attempt


def test_assessment_uses_only_contribution_and_committed_hint(db, episode):
    invocation, thread, problem, attempt = episode
    assert not attempt.assessment_context

    def judge(payload):
        assert not db.in_transaction()
        assert payload == {
            "before": "夏天离太阳近吧",
            "guide": "那么南北半球呢？",
            "after": "可能是角度不同",
        }
        return result()

    assert worker.process_one(db, judge)
    assert not worker.process_one(db, judge)
    assert assessment.latest_progress(db, invocation, problem)["status"] == "progressed"
    thread.clear_version = 2
    db.commit()
    assert not assessment.latest_progress(db, invocation, problem)


def test_revocation_during_model_call_discards_result(db, episode):
    _, thread, _, attempt = episode

    def revoke(_):
        thread.deleted = True
        db.commit()
        return result()

    worker.process_one(db, revoke)
    assert (
        db.query(OutboxEvent).filter_by(event_type=worker.EVENT).one().status
        == "skipped"
    )
    assert not attempt.assessment_context


def test_shadow_never_becomes_live_after_switch(db, episode):
    invocation, _, problem, attempt = episode
    job = db.query(OutboxEvent).filter_by(event_type=worker.EVENT).one()
    job.payload = {**job.payload, "mode": "shadow"}
    db.commit()
    worker.settings.tutoring_assessment_mode = "shadow"
    worker.process_one(db, lambda _: result())
    assert attempt.assessment_context["mode"] == "shadow"
    worker.settings.tutoring_assessment_mode = "active"
    assert assessment.latest_progress(db, invocation, problem) is None


def test_late_completion_does_not_override_newer_contribution(db, episode):
    invocation, _, problem, attempt = episode
    pending = TutoringMessage(
        tutoring_session_id=attempt.tutoring_session_id,
        problem_id=problem.id,
        role="ward",
        evidence_kind="attempt",
        content="又有新想法",
    )
    db.add(pending)
    db.commit()
    worker.process_one(db, lambda _: result())
    assert attempt.assessment_context
    assert assessment.latest_progress(db, invocation, problem) is None


def test_bad_evidence_retries_bounded_without_fabricating_progress(db, episode):
    job = db.query(OutboxEvent).filter_by(event_type=worker.EVENT).one()
    for _ in range(3):
        job.available_at = now() - timedelta(seconds=1)
        db.commit()
        worker.process_one(db, lambda _: {**result(), "evidence": "不存在的解释"})
    assert (job.status, job.attempts) == ("failed", 3)
    assert not episode[-1].assessment_context


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "demonstrated"},
        {"independence": "repeated"},
        {"demonstrated": ""},
    ],
)
def test_unsupported_progress_is_rejected(changes):
    with pytest.raises(ValueError):
        assessment.verified_observation({**result(), **changes}, "角度")


@pytest.mark.parametrize("submission", [False, True])
def test_reopened_turn_detects_new_evidence_against_reset_counters(
    db, episode, submission
):
    from app.application.capabilities.tutoring.tutor_turn import TutorTurnCandidate
    from app.application.capabilities.tutoring.tutoring_workflow import TutoringWorkflow
    from tests.support.fakes import tutor_raw

    invocation, _, problem, _ = episode
    invocation.turn_id = str(uuid4())
    problem.status = "submitted"
    problem.hints_given = 2
    problem.substantive_attempts = 1
    candidate = TutorTurnCandidate.model_validate(
        tutor_raw(
            student_move="attempt" if submission else "request_hint",
            progress="submitted" if submission else None,
            evidence="12是两条宽的总和，所以一条宽6厘米" if submission else None,
        )
    )
    outcome = TutoringWorkflow(db)._apply_problem(
        None,
        problem,
        candidate,
        None,
        invocation,
        has_work_input=True,
        summary="检查",
    )
    assert outcome[2] is submission
    assert outcome[1] == (None if submission else 1)


def test_assessor_version_change_invalidates_feedback(db, episode, monkeypatch):
    invocation, _, problem, _ = episode
    assert worker.process_one(db, lambda _: result())
    monkeypatch.setattr(
        assessment, "load_definitions", lambda: SimpleNamespace(units={})
    )
    assert assessment.latest_progress(db, invocation, problem) is None


def test_correction_uses_intervening_feedback_without_counting_another_hint(
    db, episode
):
    _, thread, problem, attempt = episode
    previous = db.query(TutoringMessage).filter_by(evidence_kind="guide").one()
    previous.evidence_kind = "reply"
    anchor = TutoringMessage(
        tutoring_session_id=attempt.tutoring_session_id,
        problem_id=problem.id,
        role="assistant",
        evidence_kind="guide",
        content="初始提示",
        created_at=previous.created_at - timedelta(seconds=1),
        assessment_context={"thread_id": thread.id, "command_id": str(uuid4())},
    )
    db.add(anchor)
    db.flush()
    event = db.query(OutboxEvent).filter_by(event_type=worker.EVENT).one()
    event.payload = {**event.payload, "guide_id": anchor.id}
    db.commit()
    seen = []
    assert worker.process_one(db, lambda payload: seen.append(payload) or result())
    assert seen == [
        {
            "before": "夏天离太阳近吧",
            "guide": "那么南北半球呢？",
            "after": "可能是角度不同",
        }
    ]


@pytest.mark.parametrize("episode", ["reply"], indirect=True)
def test_followup_after_initial_reply_feedback_is_assessed(db, episode):
    assert db.query(TutoringMessage).filter_by(evidence_kind="guide").count() == 0
    event = db.query(OutboxEvent).filter_by(event_type=worker.EVENT).one()
    assert (
        event.payload["guide_id"]
        == db.query(TutoringMessage).filter_by(evidence_kind="reply").one().id
    )
    seen = []
    assert worker.process_one(db, lambda payload: seen.append(payload) or result())
    assert seen == [
        {
            "before": "夏天离太阳近吧",
            "guide": "那么南北半球呢？",
            "after": "可能是角度不同",
        }
    ]


def test_admin_upgrade_preserves_edits_and_keeps_assessment_out_of_live_graph(
    monkeypatch,
):
    import json
    from pathlib import Path

    from app.agent_specs.admin_bundle import compile_bundle, contract_compatibility
    from scripts.upgrade_adaptive_tutoring import upgrade
    from scripts.upgrade_edu_workspace import upgrade as upgrade_workspace
    from scripts.upgrade_tutoring_turn import upgrade as upgrade_turn

    source = Path(__file__).resolve().parents[2] / "fixtures/admin-release.json"
    record = upgrade_turn(json.loads(source.read_text()))
    bundle = record["bundle"]
    intent = bundle["files"]["agents/companion.intent.json"]["output_schema"]
    intent["properties"]["teaching_policy"] = {
        "enum": ["homework", "pronunciation", "standard"]
    }
    intent["required"] = [*intent["required"], "teaching_policy"]
    bundle["compatibility"] = contract_compatibility(bundle["files"])
    record["digest"] = compile_bundle(bundle).digest
    base = upgrade_workspace({**record, "kind": "draft", "revision": 1})
    files = base["bundle"]["files"]
    path = "agents/tutoring.turn.json"
    files[path]["prompt"]["template"] += "\n保留自定义教学配置"
    upgraded = upgrade(base)
    next_files = upgraded["bundle"]["files"]
    assert next_files[path]["prompt"]["template"].startswith(
        files[path]["prompt"]["template"]
    )
    assert next_files["workflows/tutoring.json"] == files["workflows/tutoring.json"]
    assert next_files[f"agents/{worker.ASSESSOR}.json"]["tools"] == []
    assert upgrade(upgraded)["digest"] == upgraded["digest"]

    from app.agent_specs.definitions import use_definitions
    from app.infrastructure.ai import components
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
    from tests.support.fakes import leak_judge_facts

    captured = []

    def judge(*, spec, **kwargs):
        captured.append((spec.prompt.id.split("+", 1)[0], spec.thinking_effort))
        return leak_judge_facts()

    monkeypatch.setattr(components, "invoke_json_component", judge)
    with use_definitions(compile_bundle(upgraded["bundle"]).catalog):
        gate = QwenLeakJudge()
        plain = {"current_request": "为什么"}
        sheet = {**plain, "image_review": {"conclusion": "uncertain"}}
        for body, text, images in (
            (plain, "解释", []),
            (
                {**plain, "image_review": {"conclusion": "not_checking"}},
                "引导",
                ["img"],
            ),
            ({**sheet, "image_review_phase": "evidence_only"}, "", ["img"]),
            (sheet, "已核对", ["img"]),
        ):
            gate.leaks(
                text=text,
                task_title=None,
                problem_summary=json.dumps(body),
                images=images,
            )
    assert captured[0][1] == captured[1][1]
    assert captured[2] == ("tutoring.leak-judge.fragment.worksheet_evidence", "low")
    assert captured[3][1] == "low"
    assert captured[3][0] != captured[2][0]


def test_disabled_assessment_skips_feedback_lookup(monkeypatch):
    monkeypatch.setattr(
        worker, "settings", SimpleNamespace(tutoring_assessment_mode="off")
    )
    worker.enqueue(None, None, None)


def test_invalid_assessment_mode_is_rejected():
    from dataclasses import replace

    from app.bootstrap.settings import ConfigurationError, settings

    with pytest.raises(ConfigurationError, match="TUTORING_ASSESSMENT_MODE"):
        replace(settings, tutoring_assessment_mode="shdaow")
