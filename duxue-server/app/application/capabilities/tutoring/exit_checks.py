"""Independent exit checks shared by direct replies and protected tutoring."""

from app.application.capabilities.tutoring.tutor_turn import LeakJudgePort
from app.infrastructure.observability.telemetry import (
    agent_step_span,
    set_observation_payload,
)

LEAK_REASONS = frozenset(
    {
        "final_answer",
        "complete_solution",
        "choice_verdict",
        "incorrect_confirmation",
        "premature_conclusion",
    }
)


def _text_leak_result(result: bool | dict | None) -> tuple[bool | None, str | None]:
    if isinstance(result, bool):
        return result, None
    if isinstance(result, dict) and isinstance(result.get("leaks"), bool):
        reason = result.get("reason")
        return result["leaks"], reason if result["leaks"] and isinstance(
            reason, str
        ) and reason in LEAK_REASONS else None
    return None, None


def _check_visual_leak(
    leak_judge: LeakJudgePort, text: str, task_title, problem_summary, *, photo=None
) -> bool | None:
    """图泄露判官。任何异常都按"判不准"处理：图判不准只丢图，不影响文字。"""
    judge = getattr(leak_judge, "visual_leaks", None)
    if judge is None:
        return None
    with agent_step_span("check", "tutoring.visual_leak") as span:
        set_observation_payload(
            span,
            input={
                "visual": text,
                "task_title": task_title,
                "problem": problem_summary,
            },
        )
        try:
            result = judge(
                text=text,
                task_title=task_title,
                problem_summary=problem_summary,
                **({"image": photo.judge_image()} if photo else {}),
            )
        except Exception:  # noqa: BLE001 - unavailable optional judge drops the visual
            result = None
        span.set_attribute(
            "agent.check.result",
            "unknown" if result is None else "leak" if result else "pass",
        )
        set_observation_payload(span, output={"leaks": result})
        return result


def _check_text_leak(
    leak_judge: LeakJudgePort,
    text: str,
    task_title,
    problem_summary,
    judge_images: list[str],
    *,
    phase="response",
):
    with agent_step_span(
        "check", "tutoring.text_leak", **{"image.review.phase": phase}
    ) as span:
        set_observation_payload(
            span,
            input={
                "reply": text,
                "task_title": task_title,
                "problem": problem_summary,
                "review_phase": phase,
                # Keep image bytes out of trace payloads. The model call itself uses the
                # shared telemetry scrubber for its multimodal message.
                "judge_image_count": len(judge_images),
            },
        )
        result = leak_judge.leaks(
            text=text,
            task_title=task_title,
            problem_summary=problem_summary,
            images=judge_images,
        )
        leaks, reason = _text_leak_result(result)
        span.set_attribute(
            "agent.check.result",
            "unknown" if leaks is None else "leak" if leaks else "pass",
        )
        if reason:
            span.set_attribute("tutor.leak.reason", reason)
        set_observation_payload(span, output={"leaks": leaks, "reason": reason})
        return result
