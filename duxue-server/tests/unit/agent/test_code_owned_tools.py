import json
from pathlib import Path
from typing import get_type_hints

import pytest
from jsonschema import Draft202012Validator

from app.agent_runtime.tool_definition import input_schema
from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.definitions import use_definitions
from app.application.tools.catalog import CREATIVE_AUDIO_TOOL
from app.application.tools.registry import build_default_registries, handlers


def test_every_runtime_schema_comes_from_its_handler():
    registry, _ = build_default_registries()
    assert len(handlers()) == len(registry.list_specs()) == 18
    for handler in handlers():
        spec = registry.get_spec(handler.tool_spec["id"])
        assert registry.get_handler(spec.id) is handler
        assert spec.input_schema == input_schema(
            get_type_hints(handler, include_extras=True)["args"]
        )
        Draft202012Validator.check_schema(spec.input_schema)
    audio = Draft202012Validator(registry.get_spec("media.generate_audio").input_schema)
    assert audio.is_valid({"text": "朗读"})
    assert not audio.is_valid({"text": "x" * 1501})
    assert not audio.is_valid({"text": "test", "unregistered": "extra"})


def _without_declarations():
    bundle = json.loads(Path("tests/fixtures/mathstage-admin.json").read_text())[
        "bundle"
    ]
    bundle["files"] = {
        k: v
        for k, v in bundle["files"].items()
        if not k.startswith("skills/") and k != CREATIVE_AUDIO_TOOL
    }
    return bundle


def test_snapshot_does_not_need_skill_or_tool_copies_and_still_checks_review():
    bundle = _without_declarations()
    with use_definitions(compile_bundle(bundle).catalog):
        tools, skills = build_default_registries()
        assert len(tools.list_specs()) == 18
        assert len(skills.list_specs()) == 5
    bundle["files"]["gates/tutoring.leak-judge.json"]["models"][1][
        "thinking_effort"
    ] = "low"
    with pytest.raises(ValueError, match="text review requires"):
        compile_bundle(bundle)


def test_sparse_policy_can_narrow_but_cannot_redefine_tool_inputs():
    bundle = _without_declarations()
    bundle["files"]["skills/edu.lesson_pack.json"] = {"allowed_roles": ["teacher"]}
    bundle["files"][CREATIVE_AUDIO_TOOL] = {
        "timeout_ms": 1000,
        "input_schema": {"type": "string"},
    }
    with use_definitions(compile_bundle(bundle).catalog):
        tools, skills = build_default_registries()
        assert skills.get("edu.lesson_pack").allowed_roles == ["teacher"]
        assert skills.get("edu.worksheet_review")
        audio = tools.get_spec("media.generate_audio")
        assert audio.timeout_ms == 1000
        assert audio.input_schema["required"] == ["text"]
    bundle["files"]["skills/edu.lesson_pack.json"]["allowed_roles"].append("ward")
    with pytest.raises(ValueError):
        compile_bundle(bundle)
