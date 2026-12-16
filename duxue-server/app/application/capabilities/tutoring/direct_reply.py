"""Review read-tool output before a standard Ward reply reaches the transcript."""

from app.application.capabilities.tutoring.pronunciation_guidance import (
    build_interaction,
)
from app.application.capabilities.tutoring.tutor_loop import (
    _check_text_leak,
    _check_visual_leak,
)
from app.application.capabilities.tutoring.tutor_visual import SearchPhoto, describe
from app.application.ports.companion import WorkflowOutcome
from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
from app.infrastructure.storage import object_storage


def allow_cropped_reply(answer, content, images, keys):
    if not images or len(images) != len(keys) or not all(images):
        return False
    try:
        result = _check_text_leak(QwenLeakJudge(), answer, None, content, images)
    except Exception:  # noqa: BLE001 - any inconclusive check requires the protected workflow.
        return False
    return (
        isinstance(result, dict)
        and result.get("leaks") is False
        and result.get("answer_protected") is False
    )


def standard_reply(invocation, answer, reads, *, continuing):
    text = (answer or "").strip()
    visual, keys = None, []
    if reads.searcher and reads.photo_ref:
        try:
            photo = SearchPhoto.from_result(
                "参考图片", reads.searcher.photo(reads.photo_ref)
            )
            if (
                _check_visual_leak(
                    QwenLeakJudge(),
                    describe(photo),
                    None,
                    invocation.turn["content"],
                    photo=photo,
                )
                is False
            ):
                keys.append(
                    object_storage.save_reviewed_photo(invocation.ward_id, photo.jpeg)
                )
                visual = photo.model_dump(exclude_none=True)
        except (ValueError, OSError):
            visual = None
    if not text:
        text = "请看这张参考图片。" if visual else "暂时没有找到适合展示的图片。"
    return WorkflowOutcome(
        run_status="waiting_for_ward" if continuing else "closed",
        outcome_type="response",
        response=build_interaction(
            invocation=invocation,
            kind="text_visual" if visual else "text",
            text=text,
            visual=visual,
        ),
        reviewed_photo_keys=keys,
        context_refs=invocation.context_refs,
    )
