"""Contract guards ensuring planner prompt catalog, output schema, and execution stay aligned."""

from __future__ import annotations

from types import SimpleNamespace
import pytest

from app.agent_specs.education_workspace import (
    ADULT_PLANNER_SKILLS,
    LEGACY_ADULT_PLANNER_SKILLS,
    SkillChoice,
    contracts,
)
from app.application.agent_entry.role_policy import ADULT_ROLES, evaluate_role_policy
from app.application.capabilities.shared_tools.core_tools import build_default_registries
from app.application.capabilities.workspace.education_workspace import planner_allowed_skills
from app.infrastructure.ai.components import (
    _CompletionClassifiedError,
    validate_json_completion,
)


def test_adult_visible_skills_are_subset_of_planner_schema_and_executable_set():
    _, skills = build_default_registries()
    schema_enum = set(SkillChoice.model_json_schema()["properties"]["skill"]["enum"])
    executable = set(ADULT_PLANNER_SKILLS)

    for role in ADULT_ROLES:
        visible = {entry["id"] for entry in skills.visible_catalog(evaluate_role_policy(role=role))}
        assert visible <= executable
        assert visible <= schema_enum


def test_legacy_snapshot_excludes_creative_studio_from_planner_catalog():
    legacy_schema = {
        "properties": {
            "skill": {"enum": ["general", *LEGACY_ADULT_PLANNER_SKILLS]},
            "search": {"type": "object"},
            "action": {"type": "string"},
        }
    }
    legacy_files = {
        "agents/edu.lesson-author.json": {"accepts_images": True},
        "agents/edu.skill-planner.json": {"output_schema": legacy_schema},
    }
    built = contracts(files=legacy_files)
    assert "edu.creative_studio" not in built["agents/edu.skill-planner.json"]["output_schema"]["properties"]["skill"]["enum"]

    allowed = planner_allowed_skills(
        units={"edu.skill-planner": SimpleNamespace(output_schema=legacy_schema)}
    )
    assert "edu.creative_studio" not in allowed
    assert allowed == frozenset(LEGACY_ADULT_PLANNER_SKILLS)


def test_contract_error_preserves_validation_detail():
    completion = SimpleNamespace(
        raw='{"skill": "edu.unknown_skill"}',
        raw_wire='{"skill": "edu.unknown_skill"}',
        finish_reason="stop",
        stream_completed=True,
    )

    def _reject(payload):
        SkillChoice.model_validate(payload)

    with pytest.raises(_CompletionClassifiedError) as exc_info:
        validate_json_completion(completion, validate_payload=_reject)

    assert exc_info.value.outcome == "contract_error"
    assert exc_info.value.detail is not None
    assert "edu.unknown_skill" in exc_info.value.detail


def test_disabled_ward_courseware_never_claims_success_or_overrides_homework(monkeypatch):
    from app.agent_specs.education_workspace import MainAgentStep
    from app.application.capabilities.workspace import education_workspace as ws

    unit = SimpleNamespace(tools=[], output_schema=MainAgentStep.model_json_schema())
    monkeypatch.setattr(ws, "load_definitions", lambda: SimpleNamespace(units={"edu.main-agent": unit}))
    def propose(name, payload, images=None):
        assert "edu.interactive_courseware" not in {item["id"] for item in payload["skills"]}
        return MainAgentStep(action="run_skill", skill="edu.interactive_courseware",
                             teaching_policy="standard", answer="已制作完成")
    monkeypatch.setattr(ws, "proposal", propose)
    step = ws.run_main_step(content="做互动演示", role="ward")
    assert step.action == "respond" and "暂时" in step.answer
    monkeypatch.setattr(ws, "proposal", lambda *a, **kw: MainAgentStep(
        action="respond", answer="代写", teaching_policy="homework"))
    step = ws.run_main_step(content="完成作业", role="ward", locked_skill="edu.creative_studio")
    assert step.skill == "edu.homework_tutoring" and not step.answer


def test_release_rejects_skill_missing_its_write_handler():
    from app.agent_runtime.skill_catalog import bootstrap_skills, configured_skills
    from copy import deepcopy

    skills = deepcopy(bootstrap_skills())
    skills["skills/edu.creative_studio.json"]["tools"].remove("artifact.create_or_revise")
    with pytest.raises(ValueError, match="artifact.create_or_revise"):
        configured_skills(skills)
