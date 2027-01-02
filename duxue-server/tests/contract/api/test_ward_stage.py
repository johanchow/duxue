from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.agent_specs.education_workspace import MainAgentStep
from app.application.agent_entry import companion_coordinator as entry
from app.application.agent_entry import ward_routing
from app.application.commands import ward_stage as studio
from app.application.ports.mentor_courseware import (
    DirectorDraftResult,
    PedagogicalJudgeResult,
)
from app.application.services.workspace import education_workspace as ws
from app.infrastructure.persistence.models import InteractiveCourseware
from tests.contract.api.test_artifact_delivery import login
from tests.unit.test_stage_state import ORBIT


@pytest.fixture
def stage(client, db, monkeypatch):
    import json
    from pathlib import Path

    from app.agent_specs.admin_bundle import compile_bundle
    from app.application.tools.workflows.courseware import mathstage_workflow

    record = json.loads(
        (Path(__file__).parents[2] / "fixtures/mathstage-admin.json").read_text()
    )
    catalog = compile_bundle(record["bundle"]).catalog.workflow_catalog
    monkeypatch.setattr(mathstage_workflow, "load_catalog", lambda: catalog)
    monkeypatch.setattr(ws, "load_catalog", lambda: catalog)
    monkeypatch.setattr(ws, "load_definitions", lambda: SimpleNamespace(units=units))
    _, headers = login(db, ward=True)
    thread = client.post("/v1/conversations", headers=headers, json={}).json()[
        "thread_id"
    ]
    units = {
        **ward_routing.load_definitions().units,
        "edu.main-agent": SimpleNamespace(
            output_schema=MainAgentStep.model_json_schema()
        ),
    }
    monkeypatch.setattr(ward_routing, "load_definitions", lambda: SimpleNamespace(units=units))
    monkeypatch.setattr(
        ws,
        "run_main_step",
        lambda **kw: MainAgentStep(
            action="run_skill",
            skill="edu.interactive_courseware",
            teaching_policy="standard",
        ),
    )
    monkeypatch.setattr(studio, "permitted", lambda *a: True)
    monkeypatch.setattr(
        studio.ModelDirectorAdapter,
        "plan_primitives",
        lambda *a, **kw: ((), "standard"),
    )

    def draft(*a, **kw):
        assert kw["baseline"].subject == "principle_demo"
        html = (
            ORBIT
            if "current_version" not in kw
            else ORBIT.replace('stroke="red"', 'stroke="green"')
        )
        return DirectorDraftResult(
            change_summary="颜色",
            methodology_key="演示",
            html_document=html,
            short_title="地轴方向",
        )

    monkeypatch.setattr(studio.ModelDirectorAdapter, "draft_initial", draft)
    monkeypatch.setattr(studio.ModelDirectorAdapter, "draft_revision", draft)
    monkeypatch.setattr(
        studio.ModelPedagogicalJudgeAdapter,
        "review",
        lambda *a, **kw: PedagogicalJudgeResult(passed=True),
    )

    def create(**extra):
        answer = client.post(
            "/v1/agent/turns",
            headers=headers,
            json={
                "thread_id": thread,
                "content": "制作可拖动的公转演示",
                **extra,
                "command_id": str(uuid4()),
            },
        )
        assert answer.is_success, answer.text
        return answer.json()["interaction"]

    return headers, create


def test_student_stage_round_trip(client, db, stage):
    headers, create = stage
    msg = create()
    assert msg.get("artifact_type") == "interactive_courseware", msg
    assert "html_document" not in str(msg)
    path = "/v1/artifacts/" + msg["artifact_id"]
    res = client.get(
        path + "/versions/1/delivery?mode=study&audience=student&stage=study",
        headers=headers,
    )
    assert res.status_code == 200, res.text
    assert "data-dx-axis" in res.json()["stage"]["html"]


def test_stage_snapshot_is_not_reused_as_a_future_revision_prompt(stage, db):
    _, create = stage
    first = db.get(InteractiveCourseware, create()["artifact_id"])
    second = create(
        stage_observation={
            "thread_id": first.source_thread_id,
            "artifact_id": first.id,
            "version": 1,
            "parameters": {"phase": 137},
        }
    )
    assert (
        db.get(InteractiveCourseware, second["artifact_id"]).payload["prompt_text"]
        == "制作可拖动的公转演示"
    )


def test_no_publication_on_denial(stage, db, monkeypatch):
    _, create = stage
    monkeypatch.setattr(studio, "permitted", lambda *a: False)
    answer = create()
    assert answer["kind"] == "text" and "artifact_id" not in answer
    assert not db.query(InteractiveCourseware).count()


def test_ward_commands_are_private_idempotent_and_versioned(
    client, db, stage, monkeypatch
):
    headers, create = stage
    msg = create()
    path = "/v1/artifacts/" + msg["artifact_id"]
    other = login(db, ward=True)[1]
    for stranger in (other, login(db)[1]):
        assert client.get(path, headers=stranger).status_code == 404

    def command(action, rev, key=None):
        return client.post(
            path + "/commands",
            headers=headers,
            json={
                "action": action,
                "command_id": key or str(uuid4()),
                "expected_revision": rev,
                "instruction": "改成绿色",
            },
        )

    doc = client.get(path, headers=headers).json()
    assert doc["version"] == 1 and "html_document" not in str(doc)
    saved = command("save", doc["state_revision"])
    assert saved.is_success, saved.text
    library = client.get("/v1/artifacts", headers=headers).json()
    assert library["items"][0]["artifact_id"] == msg[
        "artifact_id"
    ] and "prompt_text" not in str(library)
    rev = saved.json()["state_revision"]
    updated = command("revise", rev, "again")
    assert updated.is_success, updated.text
    assert updated.json()["version"] == 2
    assert command("revise", rev, "again").json() == updated.json()
    assert command("undo", rev).status_code == 409

    def view(v):
        return client.get(
            path + f"/versions/{v}/delivery?mode=study&audience=student&stage=study",
            headers=headers,
        )

    assert 'stroke="green"' in view(2).json()["stage"]["html"]
    undone = command("undo", rev + 1)
    assert undone.json()["version"] == 1
    assert command("redo", rev + 2).json()["version"] == 2
    monkeypatch.setattr(studio, "permitted", lambda *a: False)
    assert command("revise", rev + 3).status_code == 422
    assert client.get(path, headers=headers).json()["state_revision"] == rev + 3
    from app.infrastructure.persistence.models import ConversationThread, OutboxEvent

    assert (
        db.query(OutboxEvent)
        .filter_by(
            aggregate_id=msg["artifact_id"], event_type="CreationFootprintRecorded.v1"
        )
        .count()
        == 2
    )
    thread = db.get(ConversationThread, doc["source_thread_id"])
    thread.clear_version = thread.version
    db.commit()
    assert view(2).is_success
    assert (
        client.post(
            "/v1/agent/turns",
            headers=headers,
            json={
                "command_id": str(uuid4()),
                "content": "为什么？",
                "thread_id": thread.id,
                "stage_observation": {
                    "thread_id": thread.id,
                    "artifact_id": msg["artifact_id"],
                    "version": 2,
                    "parameters": {"phase": 137},
                },
            },
        ).status_code
        == 404
    )
    assert client.request(
        "DELETE",
        path,
        headers=headers,
        json={"command_id": "del", "expected_state_revision": rev + 3},
    ).is_success
    assert view(1).status_code == 404


def test_open_task_cannot_be_downgraded_to_exploration(stage, db, monkeypatch):
    _, create = stage
    monkeypatch.setattr(studio, "protected_thread", lambda *a: True)
    monkeypatch.setattr(
        studio,
        "generate",
        lambda *a, **kw: pytest.fail("protected work reached author"),
    )
    calls = []

    def tutor(self, invocation):
        calls.append(invocation.turn["teaching_policy"])
        return entry.WorkflowOutcome(
            run_status="closed",
            outcome_type="response",
            response={"kind": "text", "content": "说说你的思路。"},
        )

    monkeypatch.setattr(entry.SqlAlchemyWorkflowDispatcher, "invoke", tutor)
    assert create()["content"] == "说说你的思路。"
    assert calls == ["homework"]
    assert not db.query(InteractiveCourseware).count()


def test_failed_review_never_publishes_an_adult_fallback(stage, db, monkeypatch):
    _, create = stage
    monkeypatch.setattr(
        studio.ModelPedagogicalJudgeAdapter,
        "review",
        lambda *a, **kw: PedagogicalJudgeResult(
            passed=False, issues=("judge_unavailable",)
        ),
    )
    assert "artifact_id" not in create()
    assert not db.query(InteractiveCourseware).count()


def test_final_authorship_rejection_discards_html(stage, db, monkeypatch):
    _, create = stage
    checks = []

    def check(payload, images):
        is_post_render = "candidate_review" in payload
        assert "candidate_html" not in payload
        if is_post_render:
            assert payload["candidate_review"]["has_rendered_preview"] is True
            assert images and str(images[-1]).startswith("data:image/")
        checks.append(is_post_render)
        return not is_post_render

    monkeypatch.setattr(studio, "permitted", check)
    assert "artifact_id" not in create()
    assert checks == [False, True]
    assert not db.query(InteractiveCourseware).count()


def test_reviewed_teaching_reaches_student_and_binds_turn(
    stage, client, db, monkeypatch
):
    from fastapi import HTTPException

    from app.application.ports.stage_observation import StageObservation
    from app.application.queries.stage_observation import resolve_observation
    from tests.unit.test_live_teaching import EXPLORE

    headers, create = stage
    reviewed = []
    monkeypatch.setattr(
        studio.ModelDirectorAdapter,
        "draft_initial",
        lambda *a, **kw: DirectorDraftResult(
            change_summary="讲解",
            methodology_key="演示",
            html_document=EXPLORE,
            runtime_libs=("kit", "shell"),
            short_title="观察起点",
        ),
    )

    def judge(*args, **kwargs):
        reviewed.append(kwargs["teaching"])
        return PedagogicalJudgeResult(passed=True)

    monkeypatch.setattr(studio.ModelPedagogicalJudgeAdapter, "review", judge)
    msg = create()
    assert msg.get("artifact_type") == "interactive_courseware", msg
    identifier = msg["artifact_id"]
    path = f"/v1/artifacts/{identifier}/versions/1/delivery?mode=study&audience=student&stage=study"
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["stage"]["teaching"] == reviewed[-1]
    row = db.get(InteractiveCourseware, identifier)

    def resolve(length):
        obs = StageObservation(
            thread_id=row.source_thread_id,
            artifact_id=identifier,
            version=1,
            parameters={"length": length},
            observations={"area": length**2},
        )
        return resolve_observation(db, row.owner_id, "ward", row.source_thread_id, obs)

    assert reviewed[-1]["intro"] == "当前长度三厘米"
    assert reviewed[-1]["guides"] == ["拖动边长看看面积。", "比较面积。"]
    assert resolve(4)["parameters"]["length"] == {"value": 4, "unit": "cm"}
    with pytest.raises(HTTPException) as error:
        resolve(11)
    assert error.value.status_code == 422
