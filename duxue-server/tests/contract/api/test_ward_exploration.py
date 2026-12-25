from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.agent_specs.education_workspace import MainAgentStep
from app.application.agent_entry import companion_coordinator as entry
from app.application.agent_entry import ward_routing
from app.application.services.workspace import education_workspace as ws
from app.infrastructure.persistence.models import (
    StudySession,
    TutoringProblem,
    TutoringSession,
)
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_ward


@pytest.mark.parametrize("status", ["open", "submitted", "abandoned"])
def test_standard_reply_respects_live_problem(client, db, monkeypatch, status):
    ward = create_ward(db)
    study = StudySession(ward_id=ward.id, status="active")
    db.add(study)
    db.flush()
    tutor = TutoringSession(ward_id=ward.id, study_session_id=study.id)
    db.add(tutor)
    db.flush()
    problem = TutoringProblem(
        tutoring_session_id=tutor.id, status=status, summary="求长方形面积"
    )
    db.add(problem)
    db.commit()
    headers = {
        "Authorization": "Bearer "
        + create_access_token(user_id=ward.id, role="ward", ward_session_version=1)
    }
    units = {**ward_routing.load_definitions().units, "edu.main-agent": object()}
    monkeypatch.setattr(ward_routing, "load_definitions", lambda: SimpleNamespace(units=units))
    steps = iter(
        [
            MainAgentStep(
                action="run_skill",
                skill="edu.homework_tutoring",
                teaching_policy="homework",
            ),
            MainAgentStep(
                action="respond", answer="面积是24。", teaching_policy="standard"
            ),
        ]
    )
    monkeypatch.setattr(ws, "run_main_step", lambda **kw: next(steps))
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
    monkeypatch.setattr(QwenLeakJudge, "leaks", lambda self, **kw: {"leaks": False, "answer_protected": False})
    policies = []

    def tutor_reply(self, invocation):
        policies.append(invocation.turn["teaching_policy"])
        return entry.WorkflowOutcome(
            run_status="waiting_for_ward",
            outcome_type="waiting",
            context_refs=[f"tutoring_session:{tutor.id}"],
            next_interaction={"kind": "text", "content": "你会怎么列式？"},
        )

    monkeypatch.setattr(entry.SqlAlchemyWorkflowDispatcher, "invoke", tutor_reply)
    thread = client.post("/v1/conversations", headers=headers, json={}).json()[
        "thread_id"
    ]
    for question in ("作业求长6宽4的长方形面积", "只是好奇，刚才那个面积是多少？"):
        result = client.post(
            "/v1/agent/turns",
            headers=headers,
            json={"thread_id": thread, "command_id": str(uuid4()), "content": question},
        )
        assert result.is_success, result.text
    protected = status != "abandoned"
    assert policies == (["homework", "standard"] if protected else ["homework"])
    assert result.json()["interaction"]["content"] == (
        "你会怎么列式？" if protected else "面积是24。"
    )
    assert problem.status == status


@pytest.mark.parametrize("verdict", [
    {"leaks": True, "answer_protected": True},
    {"leaks": False, "answer_protected": True},
    None,
    {"leaks": False, "answer_protected": False},
])
def test_first_turn_is_reviewed_outside_transaction(client, db, monkeypatch, verdict):
    from app.infrastructure.ai.client import remaining_model_time
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
    ward = create_ward(db)
    db.commit()
    headers = {"Authorization": "Bearer " + create_access_token(
        user_id=ward.id, role="ward", ward_session_version=1)}
    tid = client.post("/v1/conversations", headers=headers, json={}).json()["thread_id"]
    units = {**ward_routing.load_definitions().units, "edu.main-agent": object()}
    monkeypatch.setattr(ward_routing, "load_definitions", lambda: SimpleNamespace(units=units))
    calls = []

    def choose(**kwargs):
        calls.append(("plan", db.in_transaction()))
        return MainAgentStep(action="respond", answer="面积是24。", teaching_policy="standard")

    def judge(self, **kwargs):
        calls.append(("judge", db.in_transaction(), remaining_model_time()))
        return verdict

    monkeypatch.setattr(ws, "run_main_step", choose)
    monkeypatch.setattr(QwenLeakJudge, "leaks", judge)
    payload = {"thread_id": tid, "command_id": str(uuid4()), "content": "作业求长6宽4的长方形面积"}
    result = client.post("/v1/agent/turns", headers=headers, json=payload)
    assert result.is_success, result.text
    assert len(calls) == 2 and calls[0] == ("plan", False)
    assert calls[1][:2] == ("judge", False)
    assert 3.5 < calls[1][2] <= 4
    assert ("面积是24。" in result.text) == bool(verdict and not verdict["answer_protected"])
    assert client.post("/v1/agent/turns", headers=headers, json=payload).json() == result.json()
    assert len(calls) == 2
