"""Regressions found through the Android core-journey acceptance."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.application.tools.workflows.problem_solving import verification

from app.agent_specs.education_workspace import SkillChoice
from app.application.agent_entry.adult_turn import run_adult_composite_turn
from app.application.services.workspace import education_workspace as workspace


@pytest.mark.parametrize("comparison", ["consistent", "incomparable"])
def test_arithmetic_operator_can_verify_a_surviving_solver_candidate(
    monkeypatch, comparison
):
    solution = SimpleNamespace(
        status="low_confidence",
        confidence="low",
        final_answers={"main": "57"},
        evidence={"comparison": comparison, "stem_disputed": False},
    )
    engine = Mock()
    engine.check_arithmetic.return_value = ["equal"]
    monkeypatch.setattr(verification, "solve_and_verify_problem", lambda **_: solution)
    monkeypatch.setattr(verification, "_resolve_math_engine", lambda: engine)
    assert verification.verify("23 + 34 =") == {"main": "57"}
    engine.check_arithmetic.assert_called_once_with([("23 + 34", "57")], 3)


@pytest.mark.parametrize("verdict", ["unknown", "not_equal"])
def test_surviving_candidate_without_operator_proof_stays_unverified(
    monkeypatch, verdict
):
    solution = SimpleNamespace(
        status="low_confidence",
        confidence="low",
        final_answers={"main": "57"},
        evidence={"comparison": "incomparable", "stem_disputed": False},
    )
    engine = Mock()
    engine.check_arithmetic.return_value = [verdict]
    monkeypatch.setattr(verification, "solve_and_verify_problem", lambda **_: solution)
    monkeypatch.setattr(verification, "_resolve_math_engine", lambda: engine)
    assert verification.verify("题面缺少必要图形条件") == {}


def test_disputed_stem_cannot_be_certified_by_arithmetic_fallback(monkeypatch):
    solution = SimpleNamespace(
        status="low_confidence",
        confidence="low",
        final_answers={"main": "57"},
        evidence={"comparison": "incomparable", "stem_disputed": True},
    )
    engine = Mock()
    engine.check_arithmetic.return_value = ["equal"]
    monkeypatch.setattr(verification, "solve_and_verify_problem", lambda **_: solution)
    monkeypatch.setattr(verification, "_resolve_math_engine", lambda: engine)
    assert verification.verify("23 + 34 =") == {}
    engine.check_arithmetic.assert_not_called()


def test_high_confidence_ready_solution_is_verified_without_arithmetic_fallback(
    monkeypatch,
):
    solution = SimpleNamespace(
        status="ready",
        confidence="high",
        final_answers={"main": "22米"},
        evidence={"route_count": 2, "comparison": "consistent", "stem_disputed": False},
    )
    engine = Mock()
    monkeypatch.setattr(verification, "solve_and_verify_problem", lambda **_: solution)
    monkeypatch.setattr(verification, "_resolve_math_engine", lambda: engine)
    assert verification.verify("长方形长8米，宽3米，周长是多少？") == {"main": "22米"}
    engine.check_arithmetic.assert_not_called()


@pytest.mark.parametrize(
    "status,confidence,anchor_state",
    [
        ("ready", "medium", "not_applicable"),
        ("low_confidence", "low", "unknown"),
    ],
)
def test_dual_route_consistent_solution_without_contradiction_is_verified(
    monkeypatch, status, confidence, anchor_state
):
    solution = SimpleNamespace(
        status=status,
        confidence=confidence,
        final_answers={"main": "22米"},
        evidence={
            "route_count": 2,
            "comparison": "consistent",
            "stem_disputed": False,
            "anchor_verification": anchor_state,
            "subproblem_completeness": {"complete": True},
        },
    )
    engine = Mock()
    monkeypatch.setattr(verification, "solve_and_verify_problem", lambda **_: solution)
    monkeypatch.setattr(verification, "_resolve_math_engine", lambda: engine)
    assert verification.verify("长方形长8米，宽3米，周长是多少？") == {"main": "22米"}
    engine.check_arithmetic.assert_not_called()


@pytest.mark.parametrize(
    "status,confidence,evidence",
    [
        (
            "ready",
            "medium",
            {
                "route_count": 1,
                "comparison": "consistent",
                "stem_disputed": False,
                "anchor_verification": "verified",
            },
        ),
        (
            "ready",
            "medium",
            {
                "route_count": 2,
                "comparison": "incomparable",
                "stem_disputed": False,
                "anchor_verification": "not_applicable",
            },
        ),
        (
            "ready",
            "medium",
            {
                "route_count": 2,
                "comparison": "contradicted",
                "stem_disputed": False,
                "anchor_verification": "not_applicable",
            },
        ),
        (
            "ready",
            "medium",
            {
                "route_count": 2,
                "comparison": "consistent",
                "stem_disputed": True,
                "anchor_verification": "not_applicable",
            },
        ),
        (
            "low_confidence",
            "low",
            {
                "route_count": 2,
                "comparison": "consistent",
                "stem_disputed": False,
                "anchor_verification": "contradicted",
            },
        ),
        (
            "low_confidence",
            "low",
            {
                "route_count": 2,
                "comparison": "consistent",
                "stem_disputed": False,
                "anchor_verification": "unknown",
                "subproblem_completeness": {"complete": False},
            },
        ),
        (
            "failed",
            "low",
            {
                "route_count": 2,
                "comparison": "consistent",
                "stem_disputed": False,
                "anchor_verification": "not_applicable",
            },
        ),
    ],
)
def test_solution_failing_consensus_guards_stays_unverified(
    monkeypatch, status, confidence, evidence
):
    solution = SimpleNamespace(
        status=status,
        confidence=confidence,
        final_answers={"main": "22米"},
        evidence=evidence,
    )
    engine = Mock()
    engine.check_arithmetic.return_value = ["invalid_input"]
    monkeypatch.setattr(verification, "solve_and_verify_problem", lambda **_: solution)
    monkeypatch.setattr(verification, "_resolve_math_engine", lambda: engine)
    assert verification.verify("长方形长8米，宽3米，周长是多少？") == {}


def test_assess_forwards_request_and_accepts_partial_verdict_with_scores(monkeypatch):
    from app.agent_specs.education_workspace import Comparison
    from app.application.commands.workspace_documents import honest

    captured = {}

    def fake_proposal(unit, payload, images=None):
        captured["unit"] = unit
        captured["payload"] = payload
        return Comparison(
            verdict="partial",
            explanation="括号内 4+2=6 正确，末步 3×6 错算为 12，给部分分 2/4。",
            score_earned=2,
            score_possible=4,
        )

    monkeypatch.setattr(workspace, "verify", lambda stem: {"main": "18"})
    monkeypatch.setattr(workspace, "proposal", fake_proposal)
    item = {
        "kind": "grading_item",
        "label": "2",
        "page": 1,
        "stem": "3 x (4 + 2) =",
        "student_answer": "3 x 6 = 12",
        "legible": True,
        "points": 4,
    }
    blocks, evidence = workspace.verified_blocks([item], request="按卷面分值给部分分")
    assert captured["unit"] == "edu.answer-compare"
    assert captured["payload"]["request"] == "按卷面分值给部分分"
    assert blocks[0]["status"] == "partial"
    assert blocks[0]["needs_manual_review"] is False
    assert blocks[0]["score_earned"] == 2
    assert blocks[0]["score_possible"] == 4
    doc = workspace.Document("grading_report", "作业批改诊断", blocks, (), evidence)
    assert honest("write", doc) is True
    assert "1 题部分正确" in workspace.delivery_summary(doc)


def test_courseware_handoff_cannot_claim_generation_has_completed(monkeypatch):
    document = workspace.Document(
        "lesson_pack",
        "加法教案",
        [
            {
                "kind": "variant_question",
                "status": "needs_manual_review",
                "needs_manual_review": True,
            },
        ],
    )
    monkeypatch.setattr(workspace, "build_document", lambda **_: document)
    choices = iter(
        [
            SkillChoice(
                action="run_skill",
                skill="edu.interactive_courseware",
                sub_goal="演示加法",
            ),
            SkillChoice(
                action="finish",
                skill="general",
                finish_reason="all_done",
                answer="ALREADY_GENERATED_UNSAVED_COURSEWARE",
            ),
        ]
    )
    monkeypatch.setattr(workspace, "choose_skill", lambda **_: next(choices))
    result = run_adult_composite_turn(
        role="guardian",
        owner="test",
        thread_id=None,
        message="备课并制作演示",
        attachments=[],
        previous=None,
        invoke_domain=dict,
        initial_choice=SkillChoice(action="run_skill", skill="edu.lesson_pack"),
    )
    assert result.recommend_courseware
    assert result.documents == (document,)
    assert "ALREADY_GENERATED_UNSAVED_COURSEWARE" not in result.summary_content
    assert "1 题待人工复核" in result.summary_content
    assert "打开课件编辑器" in result.summary_content
