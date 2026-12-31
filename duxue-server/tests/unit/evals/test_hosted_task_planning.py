from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app.application.services import task_planning as planner
from evals.platform.execution import execute_item
from evals.platform.protocol import VERSION, hydrate


def item():
    return SimpleNamespace(
        input={
            "schema_version": VERSION,
            "execution_target": "task_planning",
            "record": {
                "id": "preview",
                "type": "single_turn",
                "parameters": {"role": "guardian", "now": "2026-12-30T10:00:00+08:00"},
                "messages": [{"content": "每周写寄语"}],
                "checks": [{"id": "check", "component": "task.plan_proposal"}],
            },
        },
        expected_output={
            "checks": {
                "check": {
                    "deterministic": [
                        {
                            "field": "reason",
                            "op": "eq",
                            "expected": "confirmable",
                            "id": "decision",
                        }
                    ],
                    "case_criteria": ["never_sent_to_planner"],
                    "evaluators": {"eval.deterministic_pass": {"equals": True}},
                }
            }
        },
    )


def test_preview_replay_isolated(monkeypatch):
    def preview(owner, message, schedule, ward, *, as_of):
        assert (
            message == "每周写寄语" and as_of.isoformat() == "2026-12-30T10:00:00+08:00"
        )
        assert schedule is ward is None
        return {
            "proposal": "secret",
            "command_id": "request",
            "excluded": [],
            "accepted": ["写寄语"],
        }

    def evaluate(**kwargs):
        assert kwargs["observed"]["reason"] == "confirmable"
        assert kwargs["evidence"]["response"] == {
            "excluded": [],
            "accepted": ["写寄语"],
        }
        assert "never_sent_to_planner" not in str(kwargs["evidence"])
        return {"status": "pass"}

    monkeypatch.setattr(planner, "plan_request", preview)
    scorer = SimpleNamespace(
        capture_execution=lambda **kw: nullcontext(), evaluate=evaluate
    )
    assert execute_item(None, item(), scorer, {})["status"] == "pass"


@pytest.mark.parametrize(
    "params", [{"role": "ward"}, {"role": "guardian", "now": "2026-12-30"}]
)
def test_invalid_preview_cannot_run(params):
    row = item()
    row.input["record"]["parameters"] = params
    with pytest.raises(ValueError):
        hydrate(row)


@pytest.mark.parametrize(
    "key,stage",
    [
        ("plan", "plan_coverage_before_execution"),
        ("result", "delivery_after_execution"),
    ],
)
def test_review_wire_exposes_stage_and_schema(monkeypatch, key, stage):
    model = SimpleNamespace(component_id="task.review")
    definitions = SimpleNamespace(
        units={"task.review": SimpleNamespace(models=[model])}
    )
    monkeypatch.setattr(planner.workspace, "load_definitions", lambda: definitions)
    monkeypatch.setattr(planner, "build_context", lambda unit, payload: payload)
    monkeypatch.setattr(planner.components, "COMPONENTS", {"task.review": model})

    def invoke(spec, user):
        assert user["review_stage"] == stage
        assert set(user["response_schema"]["required"]) == {"complete", "missing"}
        return {"complete": True, "missing": []}

    monkeypatch.setattr(planner.components, "invoke_json_component", invoke)
    assert planner.evaluate("task.review", {key: {}}).complete
    with pytest.raises(ValueError):
        planner.evaluate("task.review", {"result": {}, "plan": {}})
