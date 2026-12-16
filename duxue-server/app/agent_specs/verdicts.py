"""Normalize provider protocols into the common Gate contract."""
from __future__ import annotations

from app.agent_runtime.primitives import GateVerdict


def normalize_judge(unit_id: str, payload: dict | None, *, phase: str = "response") -> GateVerdict:
    if payload is None:
        return GateVerdict(verdict="unknown", reason_code="judge_unavailable")
    if unit_id == "courseware.review":
        from app.agent_specs.mathstage import ReviewResult
        try:
            result = ReviewResult.model_validate(payload)
        except ValueError:
            return GateVerdict(verdict="unknown", reason_code="invalid_judge_output")
        return GateVerdict(verdict="allow" if result.passed else "deny", reason_code="passed" if result.passed else "pedagogical_review_failed")
    if unit_id == "ward.anti_ghostwriting":
        allow = payload.get("allow_creation") is True
        return GateVerdict(verdict="allow" if allow else "deny", reason_code="independent_creation" if allow else "authorship_unclear")
    if unit_id == "companion.scene-switch":
        if set(payload) != {"allow_switch"}:
            return GateVerdict(verdict="unknown", reason_code="invalid_judge_output")
        value = payload.get("allow_switch")
        return GateVerdict(verdict="allow" if value is True else "deny" if value is False else "unknown",
                           reason_code="confirmed" if value is True else "not_confirmed")
    if unit_id == "tutoring.leak-judge":
        from jsonschema import Draft202012Validator

        from app.agent_specs.definitions import load_definitions
        schema = load_definitions().units[unit_id].provider_output_schema
        if not Draft202012Validator(schema).is_valid(payload):
            return GateVerdict(verdict="unknown", reason_code="invalid_judge_output")
        if payload.get("evidence_issues") and (phase != "evidence" or not payload["premature_conclusion"]):
            return GateVerdict(verdict="unknown", reason_code="inconsistent_evidence_issues")
        if phase == "evidence":
            # In evidence_only phase, reply is empty (""): only image-review factual
            # reliability (premature_conclusion) applies; reply-level leak flags are ignored.
            reason = "premature_conclusion" if payload["premature_conclusion"] else "none"
            return GateVerdict(verdict="allow" if reason == "none" else "deny", reason_code=reason)
        if not payload["answer_protected"] and any(payload[key] for key in (
            "new_final_answer", "complete_solution",
            "choice_verdict", "premature_conclusion",
        )):
            return GateVerdict(verdict="unknown", reason_code="inconsistent_judge_scope")
        # Semantic facts come from the independent judge. This is a protocol
        # mapping, never a scan of student/tutor text or a new permission grant.
        if payload["choice_verdict"]:
            reason = "choice_verdict"
        elif payload["new_final_answer"]:
            reason = "final_answer"
        elif payload["complete_solution"]:
            reason = "complete_solution"
        elif payload["affirms_student_answer"] and payload["student_answer_correct"] is False:
            reason = "incorrect_confirmation"
        elif payload["premature_conclusion"]:
            reason = "premature_conclusion"
        else:
            reason = "none"
        return GateVerdict(verdict="allow" if reason == "none" else "deny", reason_code=reason)
    if unit_id == "tutoring.mentor-review":
        passed = payload["coverage_complete"] and all(row["status"] == "pass" for row in payload["rows"])
        return GateVerdict(verdict="allow" if passed else "deny", reason_code="passed" if passed else "parts_unresolved")
    if unit_id == "tutoring.visual-leak-judge":
        value = payload.get("leaks")
        reason = payload.get("reason")
        return GateVerdict(verdict="allow" if value is False else "deny" if value is True else "unknown",
                           reason_code=reason if isinstance(reason, str) else "leak_detected" if value else "ok")
    raise ValueError(f"unregistered Judge adapter {unit_id}")
