"""CQRS Read Queries for Tutoring.MentorCourseware."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.application.commands.mentor_courseware import (
    CoursewareForbiddenError,
    CoursewareNotFoundError,
)
from app.application.ports.mentor_courseware import (
    MentorCoursewareRepository,
    ProductionStatusStore,
)
from app.infrastructure.media.html_sandbox import assemble_sandbox_html


def _derive_teaching_mode(cw, baseline) -> str:
    if baseline is not None and baseline.subject == "principle_demo" and not cw.attachment_keys:
        return "concept_exploration"
    return "problem_walkthrough"


def _build_problem_source(cw, baseline) -> dict[str, Any] | None:
    """Build clean host problem card data without leaking raw prompt_text creation instructions."""
    photo_count = len(cw.attachment_keys)
    is_problem = baseline is not None and baseline.subject != "principle_demo"
    stem = (baseline.stem_text or "").strip() if is_problem else ""
    subquestions: list[dict[str, str]] = []
    if is_problem:
        # Extract structured subquestion items from solver final_answers or first approach milestones
        # without invoking any extra LLM or regex-parsing raw prompt_text.
        if baseline.final_answers and len(baseline.final_answers) > 1:
            for idx, _ans in enumerate(baseline.final_answers, start=1):
                subquestions.append({"id": f"q{idx}", "label": f"第 ({idx}) 问"})
        elif baseline.approaches:
            first_app = baseline.approaches[0] if isinstance(baseline.approaches[0], dict) else {}
            milestones = first_app.get("milestones") if isinstance(first_app, dict) else None
            if isinstance(milestones, list) and len(milestones) > 1:
                for idx, m in enumerate(milestones[:6], start=1):
                    if isinstance(m, dict) and m.get("goal"):
                        subquestions.append(
                            {
                                "id": str(m.get("id") or f"q{idx}"),
                                "label": f"第 ({idx}) 问",
                                "goal": str(m["goal"]).strip(),
                            }
                        )
    if not stem and photo_count == 0 and not subquestions:
        return None
    has_verified_solution = bool(
        is_problem
        and baseline.confidence in {"high", "medium"}
        and (baseline.summary_answer or baseline.final_answers or baseline.approaches)
    )
    return {
        "stem_text": stem,
        "photo_count": photo_count,
        "subquestions": subquestions,
        "has_verified_solution": has_verified_solution,
    }


class MentorCoursewareQueryService:
    """Read-only projection service; never mutates aggregate state."""

    def __init__(
        self,
        repo: MentorCoursewareRepository,
        status_store: ProductionStatusStore,
        *,
        render_stage=assemble_sandbox_html,
    ) -> None:
        self._render_stage = render_stage
        self._repo = repo
        self._status_store = status_store

    def list_saved(self, guardian_id, before=None):
        rows = self._repo.list_saved(guardian_id, before, 31)
        page = rows[:30]
        return {"items": page, "next_cursor": (
            f"{page[-1]['updated_at'].isoformat()}|{page[-1]['courseware_id']}" if len(rows) > 30 else None)}

    def get_saved_photos(self, guardian_id, courseware_id):
        return self._repo.saved_photos(guardian_id, courseware_id)

    def get_view(self, *, courseware_id: UUID, guardian_id: UUID, version: int | None = None) -> dict[str, Any]:
        cw = self._repo.get(courseware_id)
        if cw is None:
            raise CoursewareNotFoundError(courseware_id)
        if cw.guardian_id != guardian_id:
            raise CoursewareForbiddenError()

        cur = cw.current_version
        if version is not None:
            cur = next((item for item in cw.versions if item.version_no == version), None)
            if cur is None and hasattr(self._repo, "historical_version"):
                cur = self._repo.historical_version(courseware_id, version)
            if cur is None:
                raise CoursewareNotFoundError(courseware_id)
        baseline = cw.baselines.get(cur.baseline_hash) if cur else cw.current_baseline
        production = self._status_store.get_status(courseware_id)

        verification_summary = (
            {
                "baseline_hash": baseline.baseline_hash,
                "confidence": baseline.confidence,
                "summary_answer": baseline.summary_answer,
                "stem_text": baseline.stem_text,
                "subject": baseline.subject,
                "final_answers": list(baseline.final_answers),
                "approaches": list(baseline.approaches),
            }
            if baseline is not None
            else None
        )

        current_version_dto = (
            {
                "version_no": cur.version_no,
                "parent_version_no": cur.parent_version_no,
                "baseline_hash": cur.baseline_hash,
                "change_summary": cur.change_summary,
                "verification_status": cur.verification_status,
                "methodology_key": cur.methodology_key,
                "html_document": cur.html_document,
                "rendered_html": (
                    self._render_stage(cur.html_document, cur.runtime_libs, guardian_view=True)
                    if cur.html_document.strip()
                    else ""
                ),
                "runtime_libs": list(cur.runtime_libs),
                "fallback_screenshot": cur.fallback_screenshot,
                "fallback_summary": cur.fallback_summary,
                **({"teaching": cur.teaching} if cur.teaching and cur.delivery_grade == "verified" else {}),
                "delivery_grade": cur.delivery_grade,
                "review_warnings": list(cur.review_warnings),
                "review_notes": list(cur.review_notes),
                "outline": [
                    {
                        "step_id": s.step_id,
                        "title": s.title,
                        "pedagogical_role": s.pedagogical_role,
                        "has_visual": s.visual_spec is not None,
                    }
                    for s in cur.steps
                ],
                "steps": [s.to_dict() for s in cur.steps],
                "localized_diff": cur.localized_diff,
                "created_at": cur.created_at,
            }
            if cur is not None
            else None
        )

        teaching_mode = _derive_teaching_mode(cw, baseline)
        problem_source = _build_problem_source(cw, baseline)

        return {
            "courseware_id": str(cw.courseware_id),
            "status": cw.status,
            "teaching_mode": teaching_mode,
            "problem_source": problem_source,
            "title": cw.display_title,
            "prompt_text": cw.prompt_text,
            **({"material_refs": list(cw.material_refs)} if cw.material_refs else {}),
            "photo_count": len(cw.attachment_keys),
            "retention_status": cw.retention_status,
            "saved_at": cw.saved_at,
            "updated_at": getattr(cw, "updated_at", None),
            "expires_at": getattr(cw, "expires_at", None),
            "state_revision": cw.state_revision,
            "verification_summary": verification_summary,
            "current_version": current_version_dto,
            "active_version": cw.current_version.version_no if cw.current_version else None,
            "accepted_version": cw.accepted_version_no,
            "history_controls": {
                "cursor": cw.cursor,
                "total_versions": len(cw.versions),
                "can_undo": cw.cursor > 0,
                "can_redo": 0 <= cw.cursor < len(cw.versions) - 1,
                "version_summaries": [
                    {
                        "version_no": v.version_no,
                        "change_summary": v.change_summary,
                        "verification_status": v.verification_status,
                    }
                    for v in cw.versions
                ],
            },
            "active_revision_pending": cw.active_revision is not None,
            "active_revision_id": cw.active_revision.revision_id if cw.active_revision else None,
            "failure_reason": cw.failure_reason,
            "degraded_text": cw.degraded_text,
            "production_status": production.to_dict() if production else None,
        }

    def get_status(self, *, courseware_id: UUID, guardian_id: UUID) -> dict[str, Any]:
        cw = self._repo.get(courseware_id)
        if cw is None:
            raise CoursewareNotFoundError(courseware_id)
        if cw.guardian_id != guardian_id:
            raise CoursewareForbiddenError()
        snap = self._status_store.get_status(courseware_id)
        if snap is not None:
            return snap.to_dict()
        return {
            "courseware_id": str(courseware_id),
            "stage": "ready" if cw.status == "ready" else ("failed" if cw.status == "failed" else "queued"),
            "message": "课件已就绪" if cw.status == "ready" else ("制作失败" if cw.status == "failed" else "正在排队准备"),
            "revision_id": cw.active_revision.revision_id if cw.active_revision else None,
            "updated_at": cw.created_at,
            "error_code": cw.failure_reason,
        }
