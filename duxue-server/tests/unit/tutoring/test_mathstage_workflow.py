"""Admin owns topology, while mandatory gates and execution budgets remain code-owned."""

import copy
import json
from pathlib import Path

import pytest

from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.catalog import AgentSpec
from app.agent_specs.mathstage import FLOW, validate_safety


def snapshot():
    return json.loads(
        (Path(__file__).parents[2] / "fixtures/mathstage-admin.json").read_text()
    )


def test_admin_export_compiles_with_real_courseware_workflow():
    record = snapshot()
    compiled = compile_bundle(record["bundle"])
    assert compiled.digest == record["digest"]
    spec = compiled.catalog.workflow_catalog.spec(FLOW)
    assert spec.node("sandbox").ref == "media.script_sandbox_prerun"
    assert spec.node("review").ref == "courseware.review"
    assert spec.limits["model_calls"] == 6


@pytest.mark.parametrize("workflow,budget,allowed", [(FLOW, 6, True), (FLOW, 7, False), ("other", 5, False)])
def test_only_mathstage_can_use_six_model_calls(workflow, budget, allowed):
    doc = {
        "id": workflow, "kind": "workflow", "version": "test", "handler": workflow,
        "entry": f"{workflow}.step",
        "nodes": [{"id": f"{workflow}.step", "kind": "action", "handler_id": "test"}],
        "edges": [{"from": "START", "to": f"{workflow}.step"},
                  {"from": f"{workflow}.step", "to": "END"}],
        "limits": {"model_calls": budget},
    }
    if allowed:
        assert AgentSpec.model_validate(doc).limits["model_calls"] == budget
    else:
        with pytest.raises(ValueError, match="unsafe limit"):
            AgentSpec.model_validate(doc)


@pytest.mark.parametrize("target", ["sandbox", "review"])
def test_admin_cannot_remove_mandatory_gate(target):
    record = snapshot()
    doc = copy.deepcopy(record["bundle"]["files"][f"workflows/{FLOW}.json"])
    doc["nodes"] = [n for n in doc["nodes"] if n["id"] != f"{FLOW}.{target}"]
    with pytest.raises(ValueError):
        validate_safety(doc)


def test_admin_cannot_route_to_publish_without_review():
    record = snapshot()
    doc = copy.deepcopy(record["bundle"]["files"][f"workflows/{FLOW}.json"])
    doc["edges"].append(
        {
            "from": f"{FLOW}.sandbox",
            "to": f"{FLOW}.publish",
            "condition_id": "sandbox_passed",
        }
    )
    with pytest.raises(ValueError):
        validate_safety(doc)


@pytest.mark.parametrize(
    "environment,database",
    [
        ("production", "duxue-prod"),
        ("test", "duxue-prod"),
        ("development", "duxue-test"),
    ],
)
def test_live_qa_account_creation_refuses_other_environments(environment, database):
    from scripts.prepare_mathstage_test_login import require_test_target

    with pytest.raises(ValueError):
        require_test_target(environment, database)


def test_v2_visual_judge_cannot_silently_drop_image_input():
    from app.agent_specs.admin_bundle import contract_compatibility

    record = snapshot()
    bundle = copy.deepcopy(record["bundle"])
    judge = bundle["files"]["gates/courseware.review.json"]
    assert judge["input_contract"] == "courseware.review.input.v2"
    judge["accepts_images"] = False
    bundle["compatibility"] = contract_compatibility(bundle["files"])
    with pytest.raises(ValueError):
        compile_bundle(bundle)
