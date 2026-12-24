"""LEGACY / DO NOT EXTEND — 仅维持互动课件详情/修订过渡兼容（`/guardian/courseware/*`）。

资源库列表已统一至 `app/api/v1/artifacts.py`（`GET /v1/artifacts`）；新产物类型与通用工作台能力
必须接入 `artifacts.py`，严禁在此模块继续扩展新产物或新端点。
"""

from __future__ import annotations

import base64
import logging
import os
import threading
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from opentelemetry import context as otel_context
from opentelemetry import trace as otel_trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import Principal, current_guardian
from app.application.capabilities.courseware.mentor_courseware_orchestrator import (
    MentorCoursewareOrchestrator,
)
from app.application.capabilities.workspace.guardian_experience import owns_image
from app.application.commands.mentor_courseware import (
    CoursewareForbiddenError,
    CoursewareNotFoundError,
    CreateMentorCoursewareInput,
    MentorCoursewareCommandService,
    MoveCoursewareCursorInput,
    RequestCoursewareRevisionInput,
)
from app.application.queries.mentor_courseware import MentorCoursewareQueryService
from app.bootstrap.settings import settings
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareConflictError,
    CoursewareDomainError,
    CoursewareInvariantViolationError,
)
from app.infrastructure.ai.mentor_courseware_adapters import (
    ComponentSceneMediaRenderer,
    ModelDirectorAdapter,
    ModelPedagogicalJudgeAdapter,
    ProblemSolvingAclAdapter,
)
from app.infrastructure.ai.tutoring_safety import LocalSafetyScreening
from app.infrastructure.persistence.mentor_courseware_store import (
    build_default_courseware_stores,
)
from app.infrastructure.storage.object_storage import storage
from app.presentation.artifact import render_stage

router = APIRouter(prefix="/guardian/courseware", tags=["guardian-courseware"])
logger = logging.getLogger(__name__)

_safety = LocalSafetyScreening()
from app.infrastructure.persistence.pg_courseware import PgCoursewareRepository

_legacy_repo, _status_store = build_default_courseware_stores()
_repo = PgCoursewareRepository(legacy=_legacy_repo)
_commands = MentorCoursewareCommandService(_repo)
_queries = MentorCoursewareQueryService(_repo, _status_store, render_stage=render_stage)
_orchestrator = MentorCoursewareOrchestrator(
    repo=_repo,
    commands=_commands,
    status_store=_status_store,
    verifier=ProblemSolvingAclAdapter(),
    director=ModelDirectorAdapter(),
    judge=ModelPedagogicalJudgeAdapter(),
    renderer=ComponentSceneMediaRenderer(),
    safety=_safety,
)


def get_courseware_services():
    return _commands, _queries, _orchestrator


class CreateCoursewareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: str = Field(min_length=1, max_length=128)
    prompt_text: str = Field(default="", max_length=2400)
    attachment_keys: list[str] = Field(default_factory=list, max_length=8)
    target_grade_hint: str | None = Field(default=None, max_length=64)
    media_profile: Literal["interactive", "narrated"] = "interactive"

    @model_validator(mode="after")
    def _nonempty(self):
        self.prompt_text = self.prompt_text.strip()
        if not self.prompt_text and not self.attachment_keys:
            raise ValueError("a question or image is required")
        return self


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: str = Field(min_length=1, max_length=128)
    instruction: str = Field(min_length=1, max_length=1200)
    conversation_id: UUID | None = None
    base_version_no: int = Field(ge=1)
    expected_state_revision: int = Field(ge=1)
    target_step_id: str | None = Field(default=None, max_length=64)
    allow_unverified_override: bool = False


class CursorMoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: str = Field(min_length=1, max_length=128)
    expected_state_revision: int = Field(ge=1)


def _translate_error(exc: CoursewareDomainError) -> HTTPException:
    if isinstance(exc, CoursewareNotFoundError):
        return HTTPException(404, {"code": exc.code, "message": exc.message})
    if isinstance(exc, CoursewareForbiddenError):
        return HTTPException(403, {"code": exc.code, "message": exc.message})
    if isinstance(exc, CoursewareConflictError):
        return HTTPException(409, {"code": exc.code, "message": exc.message})
    if isinstance(exc, CoursewareInvariantViolationError):
        return HTTPException(422, {"code": exc.code, "message": exc.message})
    return HTTPException(400, {"code": exc.code, "message": exc.message})


def _capture_trace_context(request: Request | None):
    """Prefer the active server HTTP span context (already linked to inbound traceparent)."""
    if otel_trace.get_current_span().get_span_context().is_valid:
        return otel_context.get_current()
    if request is not None:
        tp = request.headers.get("traceparent")
        if tp:
            return TraceContextTextMapPropagator().extract({"traceparent": tp})
    return otel_context.get_current()


def _run_with_trace(ctx, fn, *args, **kwargs):
    token = otel_context.attach(ctx)
    try:
        return fn(*args, **kwargs)
    finally:
        otel_context.detach(token)


def _inject_traceparent(ctx) -> str | None:
    carrier: dict[str, str] = {}
    TraceContextTextMapPropagator().inject(carrier, context=ctx)
    return carrier.get("traceparent")


def _should_use_celery(orchestrator) -> bool:
    if settings.app_env == "production":
        return True
    if orchestrator is not _orchestrator:
        return False
    if os.getenv("COURSEWARE_INLINE_BACKGROUND") == "1":
        return False
    return not os.getenv("PYTEST_CURRENT_TEST") or os.getenv("COURSEWARE_FORCE_CELERY") == "1"


def _production_options(commands, orchestrator, trace_ctx, thread_id, *, as_child=False):
    if commands is not _commands or not _should_use_celery(orchestrator):
        return {}
    return {"dispatch": {"thread_id": thread_id, "as_child": as_child,
                         "traceparent": _inject_traceparent(trace_ctx)}}


def _queue_unavailable() -> HTTPException:
    return HTTPException(503, {"code": "courseware_queue_unavailable", "message": "课件任务提交失败，请稍后重试"})


def _dispatch_initial(
    *,
    commands: MentorCoursewareCommandService,
    orchestrator,
    courseware_id: UUID,
    trace_ctx,
    thread_id: str | None = None,
    as_child: bool = False,
    background_tasks: BackgroundTasks | None = None,
) -> None:
    if _should_use_celery(orchestrator):
        try:
            from app.workers.celery_tasks import produce_courseware_initial

            produce_courseware_initial.delay(
                courseware_id=str(courseware_id),
                thread_id=thread_id,
                as_child=as_child,
                traceparent=_inject_traceparent(trace_ctx),
            )
            return
        except Exception as exc:
            logger.exception("Courseware initial dispatch failed (courseware_id=%s)", courseware_id)
            try:
                commands.fail_production(courseware_id=courseware_id, reason_code="initial_dispatch_failed")
            except Exception:
                logger.exception("Failed to mark draft as failed (courseware_id=%s)", courseware_id)
            raise _queue_unavailable() from exc
    if background_tasks is not None:
        background_tasks.add_task(
            _run_with_trace,
            trace_ctx,
            orchestrator.run_initial,
            courseware_id,
            thread_id=thread_id,
            as_child=as_child,
        )
    else:
        thread = threading.Thread(
            target=_run_with_trace,
            args=(trace_ctx, orchestrator.run_initial, courseware_id),
            kwargs={"thread_id": thread_id, "as_child": as_child},
            daemon=True,
        )
        thread.start()


def _dispatch_revision(
    *,
    orchestrator,
    courseware_id: UUID,
    revision_id: str,
    base_version_no: int,
    started_state_revision: int,
    instruction: str,
    target_step_id: str | None,
    allow_unverified_override: bool,
    trace_ctx,
    thread_id: str | None = None,
    background_tasks: BackgroundTasks | None = None,
) -> None:
    if _should_use_celery(orchestrator):
        try:
            from app.workers.celery_tasks import produce_courseware_revision

            produce_courseware_revision.delay(
                courseware_id=str(courseware_id),
                revision_id=revision_id,
                base_version_no=base_version_no,
                started_state_revision=started_state_revision,
                instruction=instruction,
                target_step_id=target_step_id,
                allow_unverified_override=allow_unverified_override,
                thread_id=thread_id,
                traceparent=_inject_traceparent(trace_ctx),
            )
            return
        except Exception as exc:
            # The caller releases the revision lock before propagating the error.
            raise _queue_unavailable() from exc
    if background_tasks is not None:
        background_tasks.add_task(
            _run_with_trace,
            trace_ctx,
            orchestrator.run_revision,
            courseware_id=courseware_id,
            revision_id=revision_id,
            base_version_no=base_version_no,
            started_state_revision=started_state_revision,
            instruction=instruction,
            target_step_id=target_step_id,
            allow_unverified_override=allow_unverified_override,
            thread_id=thread_id,
        )
    else:
        thread = threading.Thread(
            target=_run_with_trace,
            args=(trace_ctx, orchestrator.run_revision),
            kwargs={
                "courseware_id": courseware_id,
                "revision_id": revision_id,
                "base_version_no": base_version_no,
                "started_state_revision": started_state_revision,
                "instruction": instruction,
                "target_step_id": target_step_id,
                "allow_unverified_override": allow_unverified_override,
                "thread_id": thread_id,
            },
            daemon=True,
        )
        thread.start()


def submit_and_dispatch_revision(
    *,
    commands: MentorCoursewareCommandService,
    orchestrator: MentorCoursewareOrchestrator,
    guardian_id: UUID,
    courseware_id: UUID,
    command_id: str,
    instruction: str,
    base_version_no: int,
    expected_state_revision: int,
    target_step_id: str | None = None,
    allow_unverified_override: bool = False,
    conversation_id: UUID | None = None,
    trace_ctx=None,
    thread_id: str | None = None,
    background_tasks: BackgroundTasks | None = None,
):
    """Single application entry point: safety check -> CAS register -> async dispatch (with failure recovery)."""
    cleaned = (instruction or "").strip()[:1200]
    if not cleaned:
        raise HTTPException(400, {"code": "invalid_instruction", "message": "修订指令不能为空"})
    if _safety.blocks_input(text=cleaned):
        raise HTTPException(400, {"code": "input_safety_blocked", "message": "修订指令未通过安全检查"})

    effective_trace_ctx = trace_ctx if trace_ctx is not None else _capture_trace_context(None)
    options = _production_options(commands, orchestrator, effective_trace_ctx, thread_id)
    res = commands.request_revision(
        RequestCoursewareRevisionInput(
            guardian_id=guardian_id,
            courseware_id=courseware_id,
            command_id=command_id,
            instruction=cleaned,
            base_version_no=base_version_no,
            conversation_id=conversation_id,
            expected_state_revision=expected_state_revision,
            target_step_id=target_step_id,
            allow_unverified_override=allow_unverified_override,
        ), **options
    )

    if not res.idempotent_replay and not options:
        try:
            _dispatch_revision(
                orchestrator=orchestrator,
                courseware_id=courseware_id,
                revision_id=res.revision_id,
                base_version_no=res.base_version_no,
                started_state_revision=res.started_state_revision,
                instruction=cleaned,
                target_step_id=target_step_id,
                allow_unverified_override=allow_unverified_override,
                trace_ctx=effective_trace_ctx,
                thread_id=thread_id,
                background_tasks=background_tasks,
            )
        except Exception:
            logger.exception(
                "Courseware revision dispatch failed; releasing active revision lock (courseware_id=%s revision_id=%s)",
                courseware_id,
                res.revision_id,
            )
            try:
                commands.fail_production(
                    courseware_id=courseware_id,
                    reason_code="revision_dispatch_failed",
                    revision_id=res.revision_id,
                )
            except Exception:
                logger.warning("Failed to release revision lock after dispatch error", exc_info=True)
            raise
    return res


def revise_courseware_from_turn(
    *,
    guardian_id: UUID,
    courseware_id: UUID,
    command_id: str,
    instruction: str,
    base_version_no: int,
    expected_state_revision: int,
    target_step_id: str | None = None,
    thread_id: str | None = None,
) -> dict:
    """Register and dispatch a courseware revision from `/v1/agent/turns` using the shared service.

    Do not pass `conversation_id` here: `/v1/agent/turns` owns writing the turn row and
    bumping `conversation_threads.version`; recording a revision receipt inside `pg_courseware`
    would increment `thread.version` mid-turn and trigger a 409 self-conflict on turn commit.
    """
    res = submit_and_dispatch_revision(
        commands=_commands,
        orchestrator=_orchestrator,
        guardian_id=guardian_id,
        courseware_id=courseware_id,
        command_id=command_id,
        instruction=instruction,
        base_version_no=base_version_no,
        expected_state_revision=expected_state_revision,
        target_step_id=target_step_id,
        allow_unverified_override=False,
        conversation_id=None,
        trace_ctx=otel_context.get_current(),
        thread_id=thread_id,
        background_tasks=None,
    )
    return {
        "courseware_id": str(res.courseware_id),
        "revision_id": res.revision_id,
        "base_version_no": res.base_version_no,
        "state_revision": res.started_state_revision,
        "idempotent_replay": res.idempotent_replay,
    }


def start_courseware_from_turn(
    *,
    guardian_id: UUID,
    command_id: str,
    prompt_text: str,
    attachment_keys: list[str],
    material_refs=(),
    thread_id: str | None = None,
) -> str:
    """Create courseware draft and enqueue async production directly under the active skill span."""
    prompt = (prompt_text or "").strip() or "请看这张图片，生成分步深度教学课件。"
    if _safety.blocks_input(text=prompt):
        raise HTTPException(400, {"code": "input_safety_blocked", "message": "输入内容未通过安全检查"})
    trace_ctx = otel_context.get_current()
    options = _production_options(_commands, _orchestrator, trace_ctx, thread_id, as_child=True)
    res = _commands.create(
        CreateMentorCoursewareInput(
            guardian_id=guardian_id,
            command_id=command_id,
            prompt_text=prompt[:2400],
            material_refs=list(material_refs),
            attachment_keys=attachment_keys,
        ), **options
    )
    if not res.idempotent_replay and not options:
        _dispatch_initial(
            commands=_commands,
            orchestrator=_orchestrator,
            courseware_id=res.courseware_id,
            trace_ctx=trace_ctx,
            thread_id=thread_id,
            as_child=True,
        )
    return str(res.courseware_id)


@router.post("", status_code=202)
def create_courseware(
    body: CreateCoursewareRequest,
    background_tasks: BackgroundTasks,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
    request: Request = None,
):
    commands, _, orchestrator = services
    if body.prompt_text and _safety.blocks_input(text=body.prompt_text):
        raise HTTPException(400, {"code": "input_safety_blocked", "message": "输入内容未通过安全检查"})
    if any(not owns_image(principal.user_id, key) or not storage.exists(key) for key in body.attachment_keys):
        raise HTTPException(400, {"code": "invalid_attachment", "message": "无效的图片附件"})

    trace_ctx = _capture_trace_context(request)
    thread_id = request.headers.get("x-duxue-thread-id") if request is not None else None
    options = _production_options(commands, orchestrator, trace_ctx, thread_id)
    try:
        res = commands.create(
            CreateMentorCoursewareInput(
                guardian_id=UUID(principal.user_id),
                command_id=body.command_id,
                prompt_text=body.prompt_text or "请看这张图片，生成分步深度教学课件。",
                attachment_keys=body.attachment_keys,
                target_grade_hint=body.target_grade_hint,
                media_profile=body.media_profile,
            ), **options
        )
    except CoursewareDomainError as exc:
        raise _translate_error(exc) from exc

    if not res.idempotent_replay and not options:
        _dispatch_initial(
            commands=commands,
            orchestrator=orchestrator,
            courseware_id=res.courseware_id,
            trace_ctx=trace_ctx,
            thread_id=thread_id,
            background_tasks=background_tasks,
        )

    return {
        "courseware_id": str(res.courseware_id),
        "status": res.status,
        "state_revision": res.state_revision,
    }


class LibraryMutation(CursorMoveRequest):
    title: str = Field(default="", max_length=80)


def _load_photos(keys):
    from io import BytesIO

    from PIL import Image
    photos = []
    thumbnail = None
    for key in keys:
        data = storage.read_limited(key, 12 * 1024 * 1024)
        if not photos:
            with Image.open(BytesIO(data)) as image:
                image.thumbnail((96, 96))
                output = BytesIO()
                image.convert("RGB").save(output, "JPEG", quality=72)
                thumbnail = base64.b64encode(output.getvalue()).decode("ascii")
        photos.append(base64.b64encode(data).decode("ascii"))
    return photos, thumbnail


def change_library(action, cid, body, principal):
    owner = UUID(principal.user_id)
    try:
        _commands.change_library(owner, cid, action, body.command_id, body.title, body.expected_state_revision, _load_photos)
        if action != "delete":
            return _queries.get_view(courseware_id=cid, guardian_id=owner)
    except OSError:
        raise HTTPException(503, {"code": "courseware_asset_unavailable", "message": "暂时无法读取题图，请重试"}) from None
    except CoursewareDomainError as exc:
        if action == "delete" and isinstance(exc, CoursewareNotFoundError):
            return
        raise _translate_error(exc) from exc


@router.post("/{courseware_id}/save")
def save_courseware(courseware_id: UUID, body: LibraryMutation, principal: Annotated[Principal, Depends(current_guardian)]):
    return change_library("save", courseware_id, body, principal)


@router.patch("/{courseware_id}")
def rename_courseware(courseware_id: UUID, body: LibraryMutation, principal: Annotated[Principal, Depends(current_guardian)]):
    return change_library("rename", courseware_id, body, principal)


@router.delete("/{courseware_id}", status_code=204)
def delete_courseware(courseware_id: UUID, body: LibraryMutation, principal: Annotated[Principal, Depends(current_guardian)]):
    change_library("delete", courseware_id, body, principal)


@router.get("/{courseware_id}/photos")
def get_saved_photos(
    courseware_id: UUID,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
):
    owner = UUID(principal.user_id)
    _, queries, _ = services
    saved = queries.get_saved_photos(owner, courseware_id)
    if saved:
        return {"photos": saved}
    cw = queries._repo.get(courseware_id)
    if cw is None:
        raise HTTPException(404, {"code": "courseware_not_found", "message": "课件不存在或已过期"})
    if cw.guardian_id != owner:
        raise HTTPException(403, {"code": "courseware_forbidden", "message": "无权访问该导师课件"})
    photos: list[str] = []
    for key in cw.attachment_keys:
        try:
            raw = storage.read_limited(key, 12 * 1024 * 1024)
            photos.append(base64.b64encode(raw).decode("ascii"))
        except OSError:
            continue
    return {"photos": photos}


@router.get("/{courseware_id}")
def get_courseware_view(
    courseware_id: UUID,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
    version: int | None = None,
):
    _, queries, _ = services
    try:
        kwargs = {"version": version} if version is not None else {}
        return queries.get_view(courseware_id=courseware_id, guardian_id=UUID(principal.user_id), **kwargs)
    except CoursewareDomainError as exc:
        raise _translate_error(exc) from exc


@router.get("/{courseware_id}/status")
def get_courseware_status(
    courseware_id: UUID,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
):
    _, queries, _ = services
    try:
        return queries.get_status(courseware_id=courseware_id, guardian_id=UUID(principal.user_id))
    except CoursewareDomainError as exc:
        raise _translate_error(exc) from exc


@router.post("/{courseware_id}/revisions", status_code=202)
def request_revision(
    courseware_id: UUID,
    body: RevisionRequest,
    background_tasks: BackgroundTasks,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
    request: Request = None,
):
    commands, _, orchestrator = services
    thread_id = request.headers.get("x-duxue-thread-id") if request is not None else None
    try:
        res = submit_and_dispatch_revision(
            commands=commands,
            orchestrator=orchestrator,
            guardian_id=UUID(principal.user_id),
            courseware_id=courseware_id,
            command_id=body.command_id,
            instruction=body.instruction,
            base_version_no=body.base_version_no,
            expected_state_revision=body.expected_state_revision,
            target_step_id=body.target_step_id,
            allow_unverified_override=body.allow_unverified_override,
            conversation_id=body.conversation_id,
            trace_ctx=_capture_trace_context(None),
            thread_id=thread_id,
            background_tasks=background_tasks,
        )
    except CoursewareDomainError as exc:
        raise _translate_error(exc) from exc

    return {
        "courseware_id": str(res.courseware_id),
        "revision_id": res.revision_id,
        "base_version_no": res.base_version_no,
        "state_revision": res.started_state_revision,
    }


@router.post("/{courseware_id}/undo")
def undo_courseware(
    courseware_id: UUID,
    body: CursorMoveRequest,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
):
    commands, queries, _ = services
    try:
        commands.undo(
            MoveCoursewareCursorInput(
                guardian_id=UUID(principal.user_id),
                courseware_id=courseware_id,
                command_id=body.command_id,
                expected_state_revision=body.expected_state_revision,
            )
        )
        return queries.get_view(courseware_id=courseware_id, guardian_id=UUID(principal.user_id))
    except CoursewareDomainError as exc:
        raise _translate_error(exc) from exc


@router.post("/{courseware_id}/redo")
def redo_courseware(
    courseware_id: UUID,
    body: CursorMoveRequest,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
):
    commands, queries, _ = services
    try:
        commands.redo(
            MoveCoursewareCursorInput(
                guardian_id=UUID(principal.user_id),
                courseware_id=courseware_id,
                command_id=body.command_id,
                expected_state_revision=body.expected_state_revision,
            )
        )
        return queries.get_view(courseware_id=courseware_id, guardian_id=UUID(principal.user_id))
    except CoursewareDomainError as exc:
        raise _translate_error(exc) from exc


@router.post("/{courseware_id}/accept")
def accept_courseware_version(
    courseware_id: UUID,
    body: CursorMoveRequest,
    principal: Annotated[Principal, Depends(current_guardian)],
    services: Annotated[tuple, Depends(get_courseware_services)],
):
    commands, queries, _ = services
    try:
        commands.accept(
            MoveCoursewareCursorInput(
                guardian_id=UUID(principal.user_id),
                courseware_id=courseware_id,
                command_id=body.command_id,
                expected_state_revision=body.expected_state_revision,
            )
        )
        return queries.get_view(courseware_id=courseware_id, guardian_id=UUID(principal.user_id))
    except CoursewareDomainError as exc:
        raise _translate_error(exc) from exc
