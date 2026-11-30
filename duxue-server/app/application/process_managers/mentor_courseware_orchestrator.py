"""Process Manager: MentorCoursewareOrchestrator (cross-domain ProblemSolving -> Tutoring)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from app.agent_specs.release_runtime import configured_call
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
from app.infrastructure.observability.telemetry import set_agent_context, trace_agent_turn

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

    @configured_call
    @trace_agent_turn
    def run_initial(self, courseware_id: UUID, *, thread_id: str | None = None) -> None:
        if thread_id:
            set_agent_context(thread_id=thread_id)
        self._run(courseware_id)

    @configured_call
    @trace_agent_turn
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

    def _run(self, courseware_id: UUID, **revision) -> None:
        from app.application.process_managers.mathstage_workflow import produce

        cw = self._repo.get(courseware_id)
        if cw is None or (not revision and cw.status != "drafting"):
            return
        revision_id = revision.get("revision_id")
        try:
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
        reason = getattr(error, "code", "production_failed")
        current = self._repo.get(courseware_id)
        baseline = current.current_baseline if current else None
        try:
            self._commands.fail_production(
                courseware_id=courseware_id,
                reason_code=reason,
                revision_id=revision_id,
                degraded_text=baseline.summary_answer if baseline else None,
            )
        except Exception:
            logger.exception("Failed to persist courseware failure: %s", courseware_id)
        self._set_stage(
            courseware_id,
            "failed",
            "修订或制作未完成，已保留可用内容",
            revision_id=revision_id,
            error_code=reason,
        )
