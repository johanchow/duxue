"""Process Manager: MentorCoursewareOrchestrator (cross-domain ProblemSolving -> Tutoring)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from app.agent_specs.release_runtime import pin_release
from app.application.commands.mentor_courseware import MentorCoursewareCommandService
from app.application.ports.mentor_courseware import (
    CoursewareMediaRenderPort,
    DirectorDraftResult,
    MentorCoursewareRepository,
    PedagogicalDirectorPort,
    PedagogicalJudgePort,
    ProblemVerificationPort,
    ProductionStage,
    ProductionStatusSnapshot,
    ProductionStatusStore,
)
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareConflictError,
    CoursewareStep,
)
from app.infrastructure.ai.tutoring_safety import LocalSafetyScreening
from app.infrastructure.observability.telemetry import (
    agent_turn_span,
    child_workflow_span,
    set_agent_context,
)

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MentorCoursewareOrchestrator:
    """Coordinates out-of-transaction solving, directing, sandbox prerun, and judging.

    Never mutates MentorCourseware directly; all state changes go through
    MentorCoursewareCommandService with strict CAS and idempotency.
    """

    def __init__(
        self,
        *,
        repo: MentorCoursewareRepository,
        commands: MentorCoursewareCommandService,
        status_store: ProductionStatusStore,
        verifier: ProblemVerificationPort,
        director: PedagogicalDirectorPort,
        judge: PedagogicalJudgePort,
        renderer: CoursewareMediaRenderPort,
        safety: LocalSafetyScreening | None = None,
    ) -> None:
        self._repo = repo
        self._commands = commands
        self._status = status_store
        self._verifier = verifier
        self._director = director
        self._judge = judge
        self._renderer = renderer
        self._safety = safety or LocalSafetyScreening()

    def _set_stage(
        self,
        courseware_id: UUID,
        stage: ProductionStage,
        message: str,
        *,
        revision_id: str | None = None,
        error_code: str | None = None,
    ) -> None:
        logger.info(
            "courseware.stage courseware_id=%s stage=%s revision_id=%s error_code=%s message=%s",
            courseware_id,
            stage,
            revision_id,
            error_code,
            message,
        )
        self._status.set_status(
            ProductionStatusSnapshot(
                courseware_id=str(courseware_id),
                stage=stage,
                message=message,
                revision_id=revision_id,
                updated_at=_now_iso(),
                error_code=error_code,
            )
        )

    def _prepare_steps(
        self,
        steps: tuple[CoursewareStep, ...],
        *,
        preserved_by_id: dict[str, CoursewareStep] | None = None,
        target_step_ids: tuple[str, ...] = (),
    ) -> tuple[CoursewareStep, ...]:
        """Validate/prepare legacy step visual specs; reuse untouched steps verbatim on revision."""
        targets = set(target_step_ids)
        prepared: list[CoursewareStep] = []
        for step in steps:
            if (
                preserved_by_id
                and step.step_id in preserved_by_id
                and targets
                and step.step_id not in targets
            ):
                prepared.append(preserved_by_id[step.step_id])
                continue
            visual = step.visual_spec
            if visual is not None:
                visual = self._renderer.validate_and_prepare(visual)
            prepared.append(
                CoursewareStep(
                    step_id=step.step_id,
                    title=step.title,
                    action_what=step.action_what,
                    thinking_why=step.thinking_why,
                    pedagogical_role=step.pedagogical_role,
                    visual_spec=visual,
                )
            )
        return tuple(prepared)

    def _check_output_safety(
        self, draft: DirectorDraftResult, *, text_preview: str = ""
    ) -> bool:
        parts: list[str] = [draft.change_summary]
        if draft.methodology_key:
            parts.append(draft.methodology_key)
        if draft.fallback_summary:
            parts.append(draft.fallback_summary)
        if text_preview:
            parts.append(text_preview)
        for s in draft.steps:
            parts.append(s.title)
            if s.thinking_why:
                parts.append(s.thinking_why)
            parts.append(s.action_what)
            if s.visual_spec:
                if s.visual_spec.title:
                    parts.append(s.visual_spec.title)
                if s.visual_spec.alt:
                    parts.append(s.visual_spec.alt)
                if s.visual_spec.static_fallback_text:
                    parts.append(s.visual_spec.static_fallback_text)
        joined = "\n".join(parts)
        return not self._safety.blocks_output(text=joined)

    def run_initial(
        self,
        courseware_id: UUID,
        *,
        thread_id: str | None = None,
        as_child: bool = False,
    ) -> None:
        try:
            with pin_release():
                if as_child:
                    with child_workflow_span("interactive-courseware", thread_id=thread_id):
                        self._run(courseware_id, as_child=True)
                    return
                with agent_turn_span():
                    if thread_id:
                        set_agent_context(thread_id=thread_id)
                    self._run(courseware_id, as_child=False)
        except Exception as exc:  # noqa: BLE001 - never leave drafting stuck if config/tracing fails
            self._record_failure(courseware_id, None, exc)

    def run_revision(
        self,
        *,
        courseware_id: UUID,
        revision_id: str,
        base_version_no: int,
        started_state_revision: int,
        instruction: str,
        target_step_id: str | None = None,
        allow_unverified_override: bool = False,
        thread_id: str | None = None,
    ) -> None:
        try:
            with pin_release(), agent_turn_span():
                if thread_id:
                    set_agent_context(thread_id=thread_id)
                self._run(
                    courseware_id,
                    revision_id=revision_id,
                    base_version_no=base_version_no,
                    started_state_revision=started_state_revision,
                    instruction=instruction,
                    target_step_id=target_step_id,
                    allow_unverified_override=allow_unverified_override,
                )
        except Exception as exc:  # noqa: BLE001 - never leave active revision stuck if config/setup fails
            self._record_failure(courseware_id, revision_id, exc)

    def _run(self, courseware_id: UUID, **revision) -> None:
        from app.application.capabilities.courseware.mathstage_workflow import produce

        cw = self._repo.get(courseware_id)
        revision_id = revision.get("revision_id")
        if cw is None or (not revision_id and cw.status != "drafting"):
            return
        if revision_id and (not cw.active_revision or cw.active_revision.revision_id != revision_id):
            return
        try:
            from app.agent_specs.execution_trace import private_materials

            with private_materials(cw.material_refs):
                if cw.material_refs and not revision_id:
                    from app.application.ports.materials import MaterialRef
                    from app.application.queries.materials import resolve
                    from app.infrastructure.persistence.database import SessionLocal

                    with SessionLocal() as reader:
                        selected = resolve(reader, str(cw.guardian_id), "guardian",
                                           [MaterialRef.model_validate(ref) for ref in cw.material_refs])
                    revision["selected_materials"] = selected
                    from app.application.capabilities.workspace.guardian_experience import pinned_images
                    with pinned_images(str(cw.guardian_id), selected.images):
                        produce(self, cw, **revision)
                else:
                    produce(self, cw, **revision)
        except CoursewareConflictError as exc:
            if exc.code == "revision_base_changed":
                self._set_stage(
                    courseware_id,
                    "ready",
                    "旧修订因版本切换已自动放弃",
                    revision_id=revision_id,
                )
                return
            self._record_failure(courseware_id, revision_id, exc)
        except Exception as exc:  # noqa: BLE001 - retain a usable version after any production failure
            self._record_failure(courseware_id, revision_id, exc)

    def _record_failure(self, courseware_id, revision_id, error):
        logger.error("MathStage production failed: %s", courseware_id, exc_info=error)
        reason = _classify_failure_reason(error)
        current = self._repo.get(courseware_id)
        baseline = current.current_baseline if current else None
        degraded_text = (
            baseline.summary_answer
            if baseline and baseline.final_answers
            else None
        )
        try:
            self._commands.fail_production(
                courseware_id=courseware_id,
                reason_code=reason,
                revision_id=revision_id,
                degraded_text=degraded_text,
            )
        except Exception:
            logger.exception("Failed to persist courseware failure: %s", courseware_id)
        self._set_stage(
            courseware_id,
            "failed",
            _failure_message(reason, is_revision=revision_id is not None, error=error),
            revision_id=revision_id,
            error_code=reason,
        )


from app.contexts.artifact_workspace.domain.delivery import PRODUCTION_FAILURE_REASONS

_INITIAL_FAILURE_MESSAGES: dict[str, str] = {
    "problem_context_missing": "缺少具体题目内容或题图，请补充完整题目或上传题图后重试。",
    "output_length_truncated": "本次要求的互动功能较多，单次生成的课件代码超出长度上限，未能完整输出。",
    "model_timeout": "生成服务响应超时，可能是当前任务耗时较长或服务短暂繁忙。",
    "model_output_invalid": "模型未返回符合格式的课件结构，未能完成生成。",
    "output_safety_blocked": "内容未通过安全审核，请调整描述后重试。",
    "production_failed": "互动课件未能完成生成，请调整要求或重试。",
}


def _classify_failure_reason(error: Exception) -> str:
    from app.infrastructure.ai.errors import ModelGatewayError, ModelTimeBudgetExceeded

    code = getattr(error, "code", None)
    if code in PRODUCTION_FAILURE_REASONS:
        return code
    if code in {
        "html_patch_failed",
        "html_revision_empty",
        "html_revision_unchanged",
        "scene_spec_invalid",
    }:
        return "model_output_invalid"
    if isinstance(error, (TimeoutError, ModelTimeBudgetExceeded)):
        return "model_timeout"
    if isinstance(error, ModelGatewayError):
        outcome = getattr(error, "outcome", None)
        if outcome == "length_truncated":
            return "output_length_truncated"
        if outcome == "timeout":
            return "model_timeout"
        if outcome in {
            "json_parse_error",
            "contract_error",
            "non_stop_finish",
            "stop_wire_gap",
            "incomplete_stream",
        }:
            return "model_output_invalid"
    return "production_failed"


_USER_FACING_REVISION_CODES = frozenset({
    "revision_needs_clarification",
    "localized_target_ambiguous",
    "localized_patch_failed",
    "localized_anchor_not_found",
})


def _failure_message(reason: str, *, is_revision: bool, error: Exception | None = None) -> str:
    if is_revision and error is not None:
        err_code = getattr(error, "code", None)
        err_msg = str(getattr(error, "message", "") or "").strip()
        if err_code in _USER_FACING_REVISION_CODES and err_msg:
            return err_msg
    detail = _INITIAL_FAILURE_MESSAGES.get(reason, _INITIAL_FAILURE_MESSAGES["production_failed"])
    if is_revision:
        return f"本次修订未完成（{detail.rstrip('。')}），已保留当前可用版本。"
    return detail
