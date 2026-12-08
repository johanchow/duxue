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


def test_action_plan_upgrade_preserves_legacy_bundle_and_rejects_empty_v3_plan():
    from pydantic import ValidationError

    from app.agent_specs.mathstage import PLAN, ActionCoursewarePlan
    from scripts.upgrade_mathstage import upgrade_learning_actions

    original = snapshot()
    revised = upgrade_learning_actions(original)
    assert compile_bundle(original["bundle"]).digest == original["digest"]
    assert compile_bundle(revised["bundle"]).digest == revised["digest"]
    assert upgrade_learning_actions(revised)["digest"] == revised["digest"]
    spec = revised["bundle"]["files"]["agents/courseware.plan.json"]
    assert spec["output_contract"] == PLAN + ".output.v3"
    with pytest.raises(ValidationError):
        ActionCoursewarePlan.model_validate({"learning_actions": []})


def test_classify_failure_reason_maps_revision_contract_errors_to_model_output_invalid():
    from app.application.capabilities.courseware.mentor_courseware_orchestrator import (
        _classify_failure_reason,
    )
    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareInvariantViolationError,
    )

    for code in (
        "html_patch_failed",
        "html_revision_empty",
        "html_revision_unchanged",
        "scene_spec_invalid",
    ):
        assert (
            _classify_failure_reason(CoursewareInvariantViolationError(code, "detail"))
            == "model_output_invalid"
        )


def test_upgrade_mathstage_prompts_align_with_v2_native_web_and_revise_full_html():
    from app.agent_specs.mathstage import AUTHOR, PLAN, REVISE
    from scripts.upgrade_mathstage import PROMPTS

    assert "board-v1" not in PROMPTS[PLAN]
    assert "优先直接填 `scene_spec`" not in PROMPTS[AUTHOR]
    assert "网格线显隐" in PROMPTS[AUTHOR]
    assert "跨多处联动重构" in PROMPTS[REVISE]
    assert "严禁不同补丁的 `search` 区间重叠" in PROMPTS[REVISE]


def test_upgrade_mathstage_plan_contract_matches_prompt_and_fast_path_guard(monkeypatch):
    import json
    import re

    from jsonschema import validate

    from app.agent_specs.mathstage import AUTHOR, PLAN, REVISE
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter
    from app.infrastructure.media.html_sandbox import primitive_docs_for
    from scripts.upgrade_mathstage import upgrade

    upgraded = upgrade(snapshot())
    compile_bundle(upgraded["bundle"])

    plan_doc = upgraded["bundle"]["files"][f"agents/{PLAN}.json"]
    author_doc = upgraded["bundle"]["files"][f"agents/{AUTHOR}.json"]
    revise_doc = upgraded["bundle"]["files"][f"agents/{REVISE}.json"]

    assert plan_doc["output_contract"] == f"{PLAN}.output.v1"
    assert "learning_actions" not in plan_doc["output_schema"]["properties"]
    assert "board-v1" not in plan_doc["output_schema"]["properties"]["recommended_primitives"]["items"]["enum"]
    assert "scene_spec" not in author_doc["output_schema"]["properties"]
    assert "scene_spec" not in revise_doc["output_schema"]["properties"]

    # Prompt example JSON must satisfy the upgraded output_schema.
    match = re.search(r"示例：(\{.*\})", plan_doc["prompt"]["template"])
    assert match is not None
    validate(instance=json.loads(match.group(1)), schema=plan_doc["output_schema"])

    # Fast-path guard: only pure arith (optionally with katex) takes standard fast path.
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    adapter = ModelDirectorAdapter()
    for resp, expected_complexity in [
        ({"recommended_primitives": ["arith"], "complexity": "standard"}, "standard"),
        ({"recommended_primitives": ["arith", "katex"], "complexity": "standard"}, "standard"),
        ({"recommended_primitives": ["arith", "physics"], "complexity": "standard"}, "complex"),
        ({"recommended_primitives": ["katex"], "complexity": "standard"}, "complex"),
    ]:
        monkeypatch.setattr(
            "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
            lambda **kw: resp,
        )
        monkeypatch.setattr(
            "app.agent_specs.definitions.load_definitions",
            lambda: compile_bundle(upgraded["bundle"]).catalog,
        )
        _, complexity = adapter.plan_primitives(prompt_text="竖式", baseline=baseline)
        assert complexity == expected_complexity

    physics_doc = primitive_docs_for(["physics"])[0]["usage"]
    assert "无需额外声明 `reactive`" in physics_doc


def test_plan_primitives_falls_back_to_complex_even_on_legacy_v3_contract_error(
    monkeypatch,
):
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai.errors import ModelGatewayError
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter
    from scripts.upgrade_mathstage import upgrade_learning_actions

    legacy_v3 = upgrade_learning_actions(snapshot())
    monkeypatch.setattr(
        "app.agent_specs.definitions.load_definitions",
        lambda: compile_bundle(legacy_v3["bundle"]).catalog,
    )

    def _boom(**kw):
        raise ModelGatewayError("schema mismatch", outcome="contract_error")

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _boom,
    )
    baseline = VerificationBaseline.create(
        confidence="low", stem_text="平行金属板复合场", summary_answer="物理压轴题"
    )
    primitives, complexity = ModelDirectorAdapter().plan_primitives(
        prompt_text="制作解答该题的课件", baseline=baseline
    )
    assert primitives == ()
    assert complexity == "complex"



