"""Unit tests for unified agent_runtime primitives and tiered GateRunner."""

from __future__ import annotations

import time

import pytest

from app.agent_runtime.gates import GateRunner
from app.agent_runtime.primitives import (
    TOOL_ERROR_CODES,
    GatePolicy,
    GateVerdict,
    ToolResult,
)
from app.agent_runtime.registry import ToolResult as RegistryToolResult
from app.agent_specs.definitions import CodeGateDefinition
from app.agent_specs.verdicts import GateVerdict as SpecsGateVerdict


def test_primitives_are_single_source_of_truth():
    assert SpecsGateVerdict is GateVerdict
    assert RegistryToolResult is ToolResult
    assert "tool_timeout" in TOOL_ERROR_CODES
    assert "skill_not_permitted" in TOOL_ERROR_CODES


def test_protected_gate_policy_cannot_relax():
    with pytest.raises(ValueError, match="protected Gate cannot relax on_deny"):
        GatePolicy(safety_class="protected", on_deny="deliver_with_warning")
    with pytest.raises(ValueError, match="protected Gate cannot relax on_error"):
        GatePolicy(safety_class="protected", on_error="deliver_with_warning")

    with pytest.raises(ValueError, match="protected Gate cannot use deliver_with_warning"):
        CodeGateDefinition(
            id="tutoring.authority",
            version="1",
            kind="gate",
            implementation="code",
            handler_id="tutoring.check_authority",
            input_schema={"type": "object"},
            verdict_schema={"type": "object"},
            on_error="deliver_with_warning",
            safety_class="protected",
        )


def test_standard_gate_allows_deliver_with_warning_on_deny_and_unknown():
    soft = GatePolicy(
        safety_class="standard",
        on_deny="deliver_with_warning",
        on_error="deliver_with_warning",
    )

    def deny_handler(_phase, _candidate):
        return GateVerdict(verdict="deny", reason_code="pedagogical_review_failed")

    def slow_handler(_phase, _candidate):
        time.sleep(0.2)
        return True

    runner = GateRunner(
        handlers={
            "soft.review": deny_handler,
            "soft.slow": slow_handler,
        },
        policies={"soft.review": soft, "soft.slow": soft},
        timeouts={"soft.slow": 0.02},
    )

    evaluation = runner.evaluate(
        ["soft.review", "soft.slow"], phase="respond", candidate="draft"
    )
    assert evaluation.allowed is True
    assert not evaluation.blocking
    assert len(evaluation.warnings) == 2
    by_id = {w.gate_id: w for w in evaluation.warnings}
    assert by_id["soft.review"].verdict == "deny"
    assert by_id["soft.review"].reason_code == "pedagogical_review_failed"
    assert by_id["soft.slow"].verdict == "unknown"
    assert by_id["soft.slow"].reason_code == "gate_timeout"


def test_protected_gate_blocks_on_deny_and_timeout():
    def slow_handler(_phase, _candidate):
        time.sleep(0.2)
        return True

    runner = GateRunner(
        handlers={
            "hard.deny": lambda _p, _c: GateVerdict(verdict="deny", reason_code="leak_detected"),
            "hard.slow": slow_handler,
        },
        policies={
            "hard.deny": GatePolicy(safety_class="protected"),
            "hard.slow": GatePolicy(safety_class="protected"),
        },
        timeouts={"hard.slow": 0.02},
    )

    ev_deny = runner.evaluate(["hard.deny"], phase="respond", candidate="draft")
    assert ev_deny.allowed is False
    assert ev_deny.blocking[0].reason_code == "leak_detected"

    ev_slow = runner.evaluate(["hard.slow"], phase="respond", candidate="draft")
    assert ev_slow.allowed is False
    assert ev_slow.blocking[0].verdict == "unknown"
    assert ev_slow.blocking[0].reason_code == "gate_timeout"


def test_orchestrator_protected_gate_feedback_allows_repair_and_soft_gate_warns():
    from app.agent_runtime.loop import (
        EduAgentOrchestrator,
        OrchestratorStep,
    )
    from app.agent_runtime.registry import ToolContext
    from app.application.tools.registry import build_default_registries

    tools, skills = build_default_registries()

    def hard_gate(_phase, candidate):
        if "DIRECT_ANSWER" in candidate.content:
            return GateVerdict(verdict="deny", reason_code="final_answer")
        return GateVerdict(verdict="allow", reason_code="ok")

    def soft_gate(_phase, _candidate):
        return GateVerdict(verdict="deny", reason_code="pedagogical_review_failed")

    orch = EduAgentOrchestrator(
        tool_registry=tools,
        skill_registry=skills,
        gates=GateRunner(
            handlers={
                "artifact.verification_honesty": hard_gate,
                "media.script_sandbox_prerun": soft_gate,
            },
            policies={
                "artifact.verification_honesty": GatePolicy(safety_class="protected"),
                "media.script_sandbox_prerun": GatePolicy(
                    safety_class="standard",
                    on_deny="deliver_with_warning",
                    on_error="deliver_with_warning",
                ),
            },
        ),
    )

    def planner(state):
        if not state["active_skill"]:
            return OrchestratorStep(action="load_skill", skill_id="edu.interactive_courseware")
        if not state["gate_feedback"]:
            return OrchestratorStep(action="respond", content="DIRECT_ANSWER")
        return OrchestratorStep(action="respond", content="已按提示改为引导式步骤草稿。")

    outcome = orch.run(
        ctx=ToolContext(actor_id="teacher-1", actor_role="teacher"),
        message="做一份分数除法课件",
        planner=planner,
    )
    assert outcome.status == "completed"
    assert outcome.content == "已按提示改为引导式步骤草稿。"
    assert outcome.degraded is True
    assert len(outcome.warnings) == 1
    assert outcome.warnings[0]["reason_code"] == "pedagogical_review_failed"


def test_orchestrator_final_synthesis_on_step_budget_exhausted():
    from app.agent_runtime.loop import (
        EduAgentOrchestrator,
        OrchestratorStep,
    )
    from app.agent_runtime.registry import ToolContext
    from app.application.tools.registry import build_default_registries

    tools, skills = build_default_registries()
    tools.register_handler("web.search", lambda *_: {"results": [{"title": "ok"}]})
    orch = EduAgentOrchestrator(
        tool_registry=tools,
        skill_registry=skills,
        max_steps=2,
    )

    def planner(state):
        if state["force_respond"]:
            return OrchestratorStep(
                action="respond",
                content=f"已执行 {len(state['tool_results'])} 次检索，先交付当前整理结果。",
            )
        return OrchestratorStep(
            action="call_tool", tool_id="web.search", tool_args={"query": "分数"}
        )

    outcome = orch.run(
        ctx=ToolContext(actor_id="teacher-1", actor_role="teacher"),
        message="查资料",
        planner=planner,
    )
    assert outcome.status == "completed"
    assert outcome.degraded is True
    assert "已执行 2 次检索" in outcome.content


def test_collect_inline_media_supports_photo_ref_and_extensible_audio_video():
    from app.application.agent_entry.turn_reads import _collect_inline_media

    class FakeSearcher:
        def photo(self, ref: str):
            if ref == "ref_ok":
                return ("https://example.org/school", "荔林小学官网", b"fake-jpeg-bytes")
            raise ValueError("download failed")

    tool_results = [
        {
            "tool_id": "web.search",
            "status": "ok",
            "data": {
                "status": "found",
                "results": [
                    {"photo_ref": "ref_ok", "title": "校园大门"},
                    {"photo_ref": "ref_bad", "title": "失效图"},
                    {
                        "kind": "audio",
                        "url": "https://cdn.example.org/clip.mp3",
                        "title": "课文朗读",
                        "duration_ms": 12000,
                    },
                    {
                        "kind": "video",
                        "url": "https://cdn.example.org/demo.mp4",
                        "poster_url": "https://cdn.example.org/poster.jpg",
                        "title": "实验演示",
                    },
                    {
                        "kind": "video",
                        "url": "javascript:alert(1)",
                        "title": "unsafe",
                    },
                ],
            },
        }
    ]
    media = _collect_inline_media(tool_results, FakeSearcher(), limit=4)
    assert [m["kind"] for m in media] == ["image", "audio", "video"]
    assert media[0]["url"].startswith("data:image/jpeg;base64,")
    assert media[0]["source_url"] == "https://example.org/school"
    assert media[1]["duration_ms"] == 12000
    assert media[2]["poster_url"] == "https://cdn.example.org/poster.jpg"


@pytest.mark.parametrize("claimed_id, verdict", [("required", "deny"), ("other", "allow")])
def test_handler_cannot_replace_required_gate_or_relax_its_policy(claimed_id, verdict):
    from app.agent_runtime.primitives import GateOutcome

    soft = GatePolicy(safety_class="standard", on_deny="deliver_with_warning")
    forged = GateOutcome(claimed_id, verdict, "untrusted", soft)
    runner = GateRunner({"required": lambda *_: forged})
    result = runner.evaluate(["required"], phase="write", candidate=None)
    assert not result.allowed
    assert result.blocking[0].gate_id == "required"
    assert result.blocking[0].policy == GatePolicy()
    assert result.blocking[0].verdict == ("deny" if claimed_id == "required" else "unknown")


def test_declared_policy_cannot_be_overridden_by_runner_or_another_id():
    from app.application.gates.catalog import POLICIES

    spec = POLICIES[0]
    with pytest.raises(ValueError, match="conflicting"):
        GateRunner(definitions={"another": spec})
    with pytest.raises(ValueError, match="conflicting"):
        GateRunner(definitions={spec.id: spec}, policies={spec.id: GatePolicy(safety_class="standard")})
