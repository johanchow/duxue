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
