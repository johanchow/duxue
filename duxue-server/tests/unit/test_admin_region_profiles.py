from __future__ import annotations

import copy
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.agent_specs.admin_bundle import (
    MODEL_PROFILES_FILE,
    compile_bundle,
    contract_compatibility,
    digest,
)
from app.agent_specs.definitions import use_definitions
from app.agent_specs.release_runtime import ReleaseRuntime
from app.infrastructure.ai.components import COMPONENTS

FIXTURE_RELEASE = Path(__file__).resolve().parents[1] / "fixtures" / "admin-release.json"


def _load_fixture_bundle() -> dict:
    raw = json.loads(FIXTURE_RELEASE.read_text(encoding="utf-8"))
    return raw.get("bundle", raw)


def test_legacy_bundle_without_profiles_remains_compatible_and_defaults_to_dashscope():
    bundle = _load_fixture_bundle()
    turn_component_id = bundle["files"]["agents/tutoring.turn.json"]["models"][0]["component_id"]
    compiled = compile_bundle(bundle, region="cn")

    assert compiled.catalog.active_region == "cn"
    assert compiled.catalog.model_profiles is None
    with use_definitions(compiled.catalog):
        spec = COMPONENTS.get(turn_component_id)
        assert spec.provider == "dashscope"
        assert spec.model


def test_single_bundle_expands_profiles_per_region_without_breaking_compatibility():
    bundle = _load_fixture_bundle()
    original_compat = bundle["compatibility"]
    assert contract_compatibility(bundle["files"]) == original_compat

    upgraded = copy.deepcopy(bundle)
    upgraded["files"][MODEL_PROFILES_FILE] = {
        "profiles": {
            "tutor_primary_slot": {
                "cn": [
                    {
                        "provider": "dashscope",
                        "name": "qwen4-max",
                        "thinking_effort": "medium",
                        "timeout_ms": 90000,
                    }
                ],
                "sg": [
                    {
                        "provider": "bedrock",
                        "name": "apac.anthropic.claude-sonnet-4-20250514-v1:0",
                        "thinking_effort": "medium",
                        "timeout_ms": 110000,
                    },
                    {
                        "provider": "bedrock",
                        "name": "apac.amazon.nova-pro-v1:0",
                        "thinking_effort": "off",
                        "timeout_ms": 60000,
                    },
                ],
            },
            "leak_judge_slot": {
                "cn": [
                    {
                        "provider": "dashscope",
                        "name": "qwen3.8-flash",
                        "thinking_effort": "off",
                        "timeout_ms": 30000,
                    }
                ],
                "sg": [
                    {
                        "provider": "bedrock",
                        "name": "apac.amazon.nova-lite-v1:0",
                        "thinking_effort": "off",
                        "timeout_ms": 30000,
                    }
                ],
            },
        }
    }
    upgraded["files"]["agents/tutoring.turn.json"]["models"][0]["profile"] = "tutor_primary_slot"
    upgraded["files"]["agents/tutoring.turn.json"]["models"][0]["region_overrides"] = {
        "sg": {"timeout_ms": 150000}
    }
    upgraded["files"]["gates/tutoring.leak-judge.json"]["models"][0]["profile"] = "leak_judge_slot"

    turn_component_id = upgraded["files"]["agents/tutoring.turn.json"]["models"][0]["component_id"]
    judge_component_id = upgraded["files"]["gates/tutoring.leak-judge.json"]["models"][0]["component_id"]

    # Compatibility fingerprint must NOT change when adding/editing model profiles or overrides.
    assert contract_compatibility(upgraded["files"]) == original_compat

    cn_compiled = compile_bundle(upgraded, region="cn")
    with use_definitions(cn_compiled.catalog):
        cn_turn = COMPONENTS.get(turn_component_id)
        cn_judge = COMPONENTS.get(judge_component_id)
        assert cn_turn.provider == "dashscope"
        assert cn_turn.model == "qwen4-max"
        assert cn_turn.timeout_seconds == 90
        assert cn_judge.provider == "dashscope"
        assert cn_judge.model == "qwen3.8-flash"

    sg_compiled = compile_bundle(upgraded, region="sg")
    sg_turn_unit = sg_compiled.catalog.units["tutoring.turn"]
    assert sg_turn_unit.models[0].provider == "bedrock"
    assert sg_turn_unit.models[0].name == "apac.anthropic.claude-sonnet-4-20250514-v1:0"
    # region_overrides applied to sg primary slot
    assert sg_turn_unit.models[0].timeout_ms == 150000
    # fallback model expanded with unique component_id
    assert sg_turn_unit.models[1].component_id == f"{turn_component_id}#fallback-1"
    assert sg_turn_unit.models[1].name == "apac.amazon.nova-pro-v1:0"
    with use_definitions(sg_compiled.catalog):
        sg_spec = COMPONENTS.get(turn_component_id)
        sg_judge = COMPONENTS.get(judge_component_id)
        assert sg_spec.provider == "bedrock"
        assert sg_spec.model == "apac.anthropic.claude-sonnet-4-20250514-v1:0"
        assert sg_judge.provider == "bedrock"
        assert sg_judge.model == "apac.amazon.nova-lite-v1:0"


def test_compile_bundle_rejects_missing_region_in_profile():
    bundle = _load_fixture_bundle()
    upgraded = copy.deepcopy(bundle)
    upgraded["files"][MODEL_PROFILES_FILE] = {
        "profiles": {
            "cn_only_slot": {
                "cn": [{"provider": "dashscope", "name": "qwen4-max"}],
            }
        }
    }
    upgraded["files"]["agents/tutoring.turn.json"]["models"][0]["profile"] = "cn_only_slot"

    with pytest.raises(ValueError, match="no mapping for region 'sg'"):
        compile_bundle(upgraded, region="sg")


def test_release_runtime_enforces_prod_guard_for_sg_and_rejects_region_mismatch(tmp_path):
    bundle = _load_fixture_bundle()
    bundle_digest = digest(bundle)
    release_payload = {
        "id": "rel-1",
        "kind": "release",
        "environment": "prod",
        "region": "sg",
        "digest": bundle_digest,
        "bundle": bundle,
    }

    rt_sg = ReleaseRuntime(
        "http://127.0.0.1:3021/api/internal",
        "t" * 32,
        tmp_path / "sg-cache.json",
        expected_environment="prod",
        expected_region="sg",
    )
    with patch("app.application.capabilities.tutoring.image_review.require_configuration") as mock_req:
        rt_sg.accept(release_payload)
        # Critical production guard MUST still run when environment=="prod" and region=="sg"
        mock_req.assert_called_once_with(bundle)

    # Region mismatch must be rejected
    wrong_region_payload = {**release_payload, "region": "cn"}
    with pytest.raises(ValueError, match="区域不匹配"):
        rt_sg.accept(wrong_region_payload)

    # Legacy release without region field remains accepted by cn runtime
    rt_cn = ReleaseRuntime(
        "http://127.0.0.1:3021/api/internal",
        "t" * 32,
        tmp_path / "cn-cache.json",
        expected_environment="test",
        expected_region="cn",
    )
    legacy_payload = {
        "id": "rel-legacy",
        "kind": "release",
        "environment": "test",
        "digest": bundle_digest,
        "bundle": bundle,
    }
    rt_cn.accept(legacy_payload)
    assert rt_cn.current is not None
