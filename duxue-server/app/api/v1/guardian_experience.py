"""LEGACY / DO NOT EXTEND — 仅维持成人端附件上传与朗读过渡兼容（`execute_turn` 供 `/v1/agent/turns` 调用）。

新成人对话回合统一走 `app/api/v1/agent.py`（`POST /v1/agent/turns`）。
严禁在此模块新增 HTTP 端点；严格隔离于 Ward 聚合。
"""

import hashlib
import secrets
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from app.agent_specs.execution_trace import private_materials
from app.agent_specs.release_runtime import configured_call
from app.api.deps import Principal, current_guardian
from app.api.reply_events import GUIDE_STAGES, TOOL_STAGES, stream_reply
from app.api.schemas import UploadUrlRequest
from app.api.v1.conversations import thread_for
from app.application.agent_entry.adult_turn import (
    adult_reply,
    prepare_adult_document,
    run_adult_composite_turn,
)
from app.application.agent_entry.handoff_context import build_adult_thread_context
from app.application.agent_entry.role_policy import normalize_role
from app.application.services.workspace.guardian_experience import (
    ExperienceMode,
    experience_turn,
    media_prefix,
    owns_image,
    pinned_images,
)
from app.application.services.workspace.guardian_mentor import (
    MENTOR_PURPOSE,
    MentorRateLimitExceeded,
)
from app.application.ports.materials import MaterialRefs
from app.application.queries.materials import resolve
from app.application.queries.problem_dossier import GetProblemDossierQuery
from app.application.queries.pronunciation_speech import canonical_rate
from app.application.queries.run_transcript import MAX_UTTERANCES
from app.application.queries.stage_observation import resolve_observation
from app.bootstrap.settings import settings
from app.infrastructure.ai.aliyun_tts import (
    AliyunSpeechSynthesizer,
    SpeechSynthesisError,
)
from app.infrastructure.ai.errors import ModelGatewayError, ModelTimeBudgetExceeded
from app.infrastructure.persistence.models import GuardianConversationTurn
from app.infrastructure.security.experience_tokens import unseal
from app.infrastructure.storage.object_storage import storage

router = APIRouter(prefix="/guardian/experience", tags=["guardian-experience"])


class ActiveArtifactContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_id: UUID
    artifact_type: str = Field(min_length=1, max_length=64)
    base_version_no: int | None = Field(default=None, ge=1)
    expected_state_revision: int | None = Field(default=None, ge=1)
    target_anchor_id: str | None = Field(default=None, max_length=64)


class ExperienceTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(default="", max_length=2400)
    thread_id: UUID | None = None
    command_id: str | None = Field(default=None, min_length=1, max_length=128)
    state_token: str | None = Field(default=None, max_length=64000)
    attachment_keys: list[str] = Field(default_factory=list, max_length=8)
    mode: ExperienceMode = "student_guide"
    active_artifact: ActiveArtifactContext | None = None
    material_refs: MaterialRefs = Field(default_factory=list)

    @model_validator(mode="after")
    def nonempty(self):
        self.content = self.content.strip()
        if not self.content and not self.attachment_keys:
            raise ValueError("a question or image is required")
        if self.thread_id and not self.command_id:
            raise ValueError("a threaded turn requires command_id")
        return self


def _state(token: str, principal: Principal, purpose: str) -> dict:
    try:
        return unseal(token, principal.user_id, purpose)
    except ValueError as error:
        raise HTTPException(409, {"code": "experience_expired"}) from error


_MENTOR_STAGES = {
    **TOOL_STAGES,
    "tutoring-blueprint.extract": "read",
    "tutoring-blueprint.reread": "read",
    "tutoring-blueprint.primary": "solve",
    "tutoring-blueprint.ordinary": "solve",
    "tutoring-blueprint.backup": "solve",
    "guardian-mentor.explain": "explain",
    "edu.worksheet-page": "read",
    "edu.verify-grading": "verify_grading",
    "edu.lesson-author": "author_lesson",
    "edu.verify-variants": "verify_variants",
    "edu.creative-author": "author_creative",
}


def execute_turn(
    body, request, response, principal, db, *, plan=False, skill_hint=None, requested_skills=()
):
    from app.application.services.workspace import education_workspace
    from app.application.commands import workspace_documents

    purpose = MENTOR_PURPOSE if body.mode == "guardian_explain" else "conversation"
    state = _state(body.state_token, principal, purpose) if body.state_token else {}

    # Keep request identity in the private continuation, never in model input or public replies.
    excluded = {"command_id"}
    stage_observation = getattr(body, "stage_observation", None)
    if stage_observation is None:
        excluded.add("stage_observation")
    elif (not plan or not body.thread_id or body.mode != "guardian_explain"
          or body.material_refs or (body.active_artifact and (
              body.active_artifact.artifact_id != stage_observation.artifact_id
              or body.active_artifact.base_version_no != stage_observation.version
              or body.active_artifact.artifact_type != "interactive_courseware"))):
        raise HTTPException(422, "画面与当前对话不匹配")
    if not body.material_refs:
        excluded.add("material_refs")  # Preserve pre-reference receipts byte for byte.
    elif not body.thread_id or not plan:
        raise HTTPException(422, "引用材料需要对话")
    elif body.active_artifact:
        raise HTTPException(409, "请选择另做一份或修订原作")
    request_digest = hashlib.sha256(body.model_dump_json(exclude=excluded).encode()).hexdigest()
    materials = resolve(db, principal.user_id, principal.role, body.material_refs)
    input_keys = list(dict.fromkeys([*body.attachment_keys, *materials.keys])) if body.material_refs else body.attachment_keys
    if len(input_keys) > 8:
        raise HTTPException(422, "每次最多引用或上传八张图片")
    instruction = materials.include(body.content)

    def replay(session, thread):
        past = (
            session.query(GuardianConversationTurn)
            .filter_by(thread_id=thread.id, command_id=body.command_id)
            .one_or_none()
        )
        if past is None:
            return None
        if (
            past.continuation.get("_request_digest", request_digest) != request_digest
            or ("_request_digest" not in past.continuation and (body.active_artifact is not None or body.material_refs or stage_observation))
            or past.content != body.content
            or past.attachments != body.attachment_keys
            or past.mode != body.mode
            or past.reply.get("skill_hint") != skill_hint
            or tuple(past.reply.get("requested_skills", ())) != requested_skills
            or past.generation != thread.history_generation
        ):
            raise HTTPException(409, "turn no longer matches request")
        return past.reply

    previous_context = None
    authorized_history_images: dict[str, str] = {}
    if body.thread_id:
        thread = thread_for(db, principal, body.thread_id)
        version = thread.version
        # The courseware repository scopes commands to the owner, while turn
        # commands are scoped to the thread. Keep long client IDs within 128 chars.
        command_scope = hashlib.sha256(
            f"{thread.id}:{thread.history_generation}:{body.command_id}".encode()
        ).hexdigest()
        existing = replay(db, thread)
        if existing is None:
            recent = (
                db.query(GuardianConversationTurn)
                .filter_by(
                    thread_id=thread.id,
                    generation=thread.history_generation,
                    mode=body.mode,
                )
                .order_by(GuardianConversationTurn.position.desc())
                .limit(MAX_UTTERANCES)
                .all()
            )
            if recent:
                previous = recent[0]

                def _load_artifact_summary(artifact_id: str) -> dict | None:
                    try:
                        prev_row = workspace_documents.owned(
                            db, principal.user_id, artifact_id
                        )
                        prev_view = workspace_documents.view(db, prev_row)
                        prev_doc = education_workspace.Document(
                            kind=prev_row.artifact_type,
                            title=str(prev_view.get("title") or prev_row.title or ""),
                            blocks=list(prev_view.get("blocks") or []),
                        )
                        return education_workspace.summarize_document(prev_doc)
                    except HTTPException:
                        return None

                previous_context, window, authorized_history_images = (
                    build_adult_thread_context(
                        recent, artifact_summary_loader=None if body.material_refs else _load_artifact_summary
                    )
                )
                if not state.get("handoff"):
                    state = {**previous.continuation, "window": window}
                    state.pop("_request_digest", None)
            elif not state.get("handoff"):
                state = {}

    observation = None
    if stage_observation and existing is None:
        observation = resolve_observation(db, principal.user_id, principal.role, body.thread_id, stage_observation)
        previous_context = {**(previous_context or {}), "stage_observation": observation}
    if (not body.thread_id or existing is None) and any(
        not owns_image(principal.user_id, key) or not storage.exists(key)
        for key in body.attachment_keys
    ):
        raise HTTPException(400, "invalid experience attachment")
    default_prompt = (
        "请看这张图片，给出完整破题思路、核验结论与常见易错点解析。"
        if body.mode == "guardian_explain"
        else "请看这张图片，带我一步步理解。"
    )
    # The authenticated principal is a value object. Release its read transaction
    # before model I/O, including when the optional bank lookup is never used.
    from app.application.queries.subject_context import curriculum_evidence, teaching_context

    curriculum = {}
    ward_id = None
    if not body.thread_id or existing is None:
        from app.infrastructure.persistence.models import GuardianWard
        ward_id = thread.context_ward_id if body.thread_id else None
        if ward_id and not db.query(GuardianWard).filter_by(guardian_id=principal.user_id, ward_id=ward_id).first():
            ward_id = None
        curriculum = curriculum_evidence(db, instruction, ward_id=ward_id)
    bind = db.get_bind()
    db.close()

    def lookup(*, stem):
        with Session(bind) as reader:
            return GetProblemDossierQuery(reader).find_bank_ready(stem=stem)

    @private_materials(body.material_refs)
    @pinned_images(principal.user_id, materials.images)
    @configured_call
    @teaching_context(curriculum, bind=bind, ward_id=ward_id)
    def invoke():
        try:
            if body.thread_id and existing is not None:
                return existing
            role = normalize_role(principal.role)
            thread_id = str(body.thread_id) if body.thread_id else None
            previous = previous_context
            documents = ()
            composite = None
            answer = None

            def domain_reply():
                return experience_turn(
                    guardian_id=principal.user_id,
                    content=instruction or default_prompt,
                    attachment_keys=input_keys,
                    state=state,
                    mode=body.mode,
                    bank_lookup=lookup,
                    **({"stage_observation": observation} if observation else {}),
                )

            def create_courseware(*, prompt_text: str, attachment_keys: list[str]) -> str:
                from app.api.v1.guardian_courseware import start_courseware_from_turn

                return start_courseware_from_turn(
                    guardian_id=UUID(principal.user_id),
                    command_id=f"turn-{command_scope}",
                    prompt_text=prompt_text,
                    material_refs=body.material_refs,
                    attachment_keys=attachment_keys,
                    thread_id=thread_id,
                )

            def revise_courseware(
                *,
                courseware_id: str,
                instruction: str,
                base_version_no: int,
                expected_state_revision: int,
                target_step_id: str | None = None,
            ) -> dict:
                from app.api.v1.guardian_courseware import revise_courseware_from_turn

                return revise_courseware_from_turn(
                    guardian_id=UUID(principal.user_id),
                    courseware_id=UUID(courseware_id),
                    command_id=f"turn-rev-{command_scope}",
                    instruction=instruction,
                    base_version_no=base_version_no,
                    expected_state_revision=expected_state_revision,
                    target_step_id=target_step_id,
                    thread_id=thread_id,
                )

            active_artifact_ctx = (
                body.active_artifact.model_dump(mode="json")
                if getattr(body, "active_artifact", None) is not None
                else None
            )

            if plan and thread_id and (requested_skills or not state.get("handoff")):
                def propose_task():
                    from app.application.services.task_planning import plan_request
                    if input_keys or body.material_refs or body.active_artifact:
                        return {"content": "任务暂时仅支持文字委托，请在任务入口提交。"}
                    return plan_request(principal.user_id, body.content, None, thread.context_ward_id, thread.id)

                composite = run_adult_composite_turn(
                    propose_task=propose_task,
                    role=role,
                    owner=principal.user_id,
                    thread_id=thread_id,
                    message=body.content,
                    materials=materials,
                    attachments=input_keys,
                    previous=previous,
                    authorized_history_images=authorized_history_images,
                    invoke_domain=domain_reply,
                    create_courseware=create_courseware,
                    revise_courseware=revise_courseware,
                    active_artifact=active_artifact_ctx,
                    skill_hint=skill_hint,
                    requested_skills=requested_skills,
                    command_scope=command_scope,
                    allow_batch_grading=not body.material_refs and not active_artifact_ctx,
                )
                documents = composite.documents
                if not documents:
                    if composite.reply is not None:
                        answer = dict(composite.reply)
                    else:
                        answer = {
                            "content": composite.summary_content or "",
                            "mode": body.mode,
                        }
                    if composite.courseware_id:
                        answer["courseware_id"] = composite.courseware_id
                        answer["artifact_id"] = composite.courseware_id
                        answer["artifact_type"] = "interactive_courseware"
                        if composite.courseware_revision_id:
                            answer["revision_id"] = composite.courseware_revision_id
                        if composite.courseware_prompt:
                            answer["courseware_prompt"] = composite.courseware_prompt
                    elif composite.recommend_courseware:
                        answer["recommend_courseware"] = True
                        if composite.courseware_prompt:
                            answer["courseware_prompt"] = composite.courseware_prompt
                    if composite.partial_failure_note:
                        answer["partial_failure"] = True
            else:
                skill = skill_hint or "edu.homework_tutoring"
                if skill in {"edu.worksheet_review", "edu.lesson_pack", "edu.creative_studio"}:
                    from app.application.services.creative.creative_photos import (
                        PhotoUnavailable,
                    )

                    try:
                        doc = prepare_adult_document(
                            owner=principal.user_id,
                            content=instruction,
                            keys=input_keys,
                            skill=skill,
                            thread_id=thread_id,
                            previous=previous,
                            role=role,
                        )
                        documents = (doc,) if doc is not None else ()
                    except PhotoUnavailable as error:
                        answer = error.reply()
                else:
                    answer = (
                        adult_reply(
                            role=role, owner=principal.user_id, thread_id=thread_id,
                            skill=skill, invoke=domain_reply,
                        )
                        if plan
                        else domain_reply()
                    )
            if body.thread_id:
                with Session(bind) as writer:
                    row = thread_for(writer, principal, body.thread_id, lock=True)
                    if body.material_refs:
                        resolve(writer, principal.user_id, principal.role, body.material_refs, pinned=materials)
                    cached = replay(writer, row)
                    if cached is not None:
                        return cached
                    if row.version != version:
                        raise HTTPException(
                            409, "conversation changed during generation"
                        )
                    if documents:
                        # The workbench opens the first artifact returned in a turn.
                        # Give a completed original-image annotation priority over its report.
                        doc_targets = (
                            list(composite.document_targets)
                            if composite is not None and len(composite.document_targets) == len(documents)
                            else [None] * len(documents)
                        )
                        ordered_pairs = sorted(
                            zip(documents, doc_targets, strict=True),
                            key=lambda pair: not (
                                len(pair[0].blocks) == 1
                                and pair[0].blocks[0].get("source_op") == "image_annotate"
                                and pair[0].blocks[0].get("direct_image_export") is True
                            ),
                        )
                        refs_wire = [ref.wire() for ref in body.material_refs]
                        created = []
                        for doc, target_id in ordered_pairs:
                            if target_id:
                                try:
                                    created.append(
                                        workspace_documents.revise_from_document(
                                            writer,
                                            doc,
                                            principal.user_id,
                                            target_id,
                                            material_refs=refs_wire,
                                        )
                                    )
                                    continue
                                except HTTPException:
                                    pass
                            created.append(
                                workspace_documents.create(
                                    writer,
                                    doc,
                                    principal.user_id,
                                    row,
                                    input_keys,
                                    role=role,
                                    material_refs=refs_wire,
                                )
                            )
                        artifacts = [
                            {
                                "artifact_id": item["artifact_id"],
                                "artifact_type": item["artifact_type"],
                                "title": item["title"],
                                "version": item["version"],
                                "verification_status": item["verification_status"],
                            }
                            for item in created
                        ]
                        answer = {**created[0], "artifacts": artifacts}
                        media = [item for artifact in created for item in artifact.get("media", [])]
                        if media:
                            answer["media"] = media
                        if composite is not None:
                            if (
                                len(created) > 1
                                or composite.courseware_id
                                or composite.recommend_courseware
                                or composite.partial_failure_note
                                or (
                                    composite.summary_content
                                    and composite.summary_content != created[0]["content"]
                                )
                            ):
                                answer["content"] = composite.summary_content or created[0]["content"]
                            if composite.courseware_id:
                                answer["courseware_id"] = composite.courseware_id
                                answer["artifacts"] = [
                                    *answer["artifacts"],
                                    {
                                        "artifact_id": composite.courseware_id,
                                        "artifact_type": "interactive_courseware",
                                        "title": "互动课件",
                                    },
                                ]
                                if composite.courseware_prompt:
                                    answer["courseware_prompt"] = composite.courseware_prompt
                            elif composite.recommend_courseware:
                                answer["recommend_courseware"] = True
                                if composite.courseware_prompt:
                                    answer["courseware_prompt"] = composite.courseware_prompt
                            if composite.partial_failure_note:
                                answer["partial_failure"] = True
                            if any((doc.context or {}).get("audio_delivery_failed") for doc, _ in ordered_pairs):
                                from app.application.tools.atomic.audio_tools import (
                                    AUDIO_UNAVAILABLE,
                                )

                                if AUDIO_UNAVAILABLE not in answer["content"]:
                                    answer["content"] += " " + AUDIO_UNAVAILABLE
                    if requested_skills:
                        answer = {**answer, "requested_skills": list(requested_skills)}
                    if skill_hint:
                        answer = {**answer, "skill_hint": skill_hint}
                    row.version += 1
                    message_id = str(uuid4())
                    answer = {**answer, "message_id": message_id}
                    continuation = (
                        _state(answer["state_token"], principal, purpose)
                        if answer.get("state_token")
                        else state
                    )
                    writer.add(
                        GuardianConversationTurn(
                            id=message_id,
                            thread_id=row.id,
                            generation=row.history_generation,
                            position=row.version,
                            command_id=body.command_id,
                            mode=body.mode,
                            content=body.content,
                            attachments=body.attachment_keys,
                            reply=answer,
                            continuation={**continuation, "_request_digest": request_digest},
                        )
                    )
                    if composite and principal.role == "guardian":
                        from app.application.commands.agent_tasks import track_delivery

                        track_delivery(writer, row, message_id, body.content, answer)
                    if composite and composite.grading_request:
                        from app.application.commands.grading_jobs import enqueue

                        enqueue(writer, row, message_id, composite.grading_request, role)
                    if row.title == "新对话" and body.content:
                        row.title = body.content[:40]
                    writer.commit()
            return answer
        except ModelTimeBudgetExceeded as error:
            raise HTTPException(503, {"code": "mentor_timeout"}) from error
        except ModelGatewayError as error:
            raise HTTPException(503, {"code": "model_unavailable"}) from error
        except MentorRateLimitExceeded as error:
            raise HTTPException(429, {"code": "mentor_rate_limited"}) from error

    if "text/event-stream" in request.headers.get("accept", ""):
        mentor = body.mode == "guardian_explain"
        return stream_reply(
            invoke,
            response,
            stages=_MENTOR_STAGES if mentor else GUIDE_STAGES,
            error_code="mentor_error" if mentor else "experience_error",
        )
    return invoke()


@router.post("/attachments/upload-url")
def upload_url(
    body: UploadUrlRequest,
    request: Request,
    principal: Annotated[Principal, Depends(current_guardian)],
):
    extension = body.extension.lower().lstrip(".")
    mime = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
    }
    if mime.get(extension) != body.content_type:
        raise HTTPException(400, "unsupported experience attachment")
    key = f"{media_prefix(principal.user_id)}{secrets.token_hex(16)}.{extension}"
    base_url = (
        str(request.base_url)
        if settings.storage_backend == "local"
        else settings.public_base_url
    )
    url, expires, headers = storage.upload_url(key, base_url, body.content_type)
    return {
        "upload_url": url,
        "oss_key": key,
        "expires_at": datetime.fromtimestamp(expires, timezone.utc),
        "headers": headers,
    }


class SpeechRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speech_ref: str = Field(max_length=64000)
    rate: float = 1.0


@router.post("/speech")
def speech(
    body: SpeechRequest, principal: Annotated[Principal, Depends(current_guardian)]
):
    lesson = _state(body.speech_ref, principal, "speech")
    rate = canonical_rate(body.rate)
    if rate is None:
        raise HTTPException(400, "unsupported speech rate")
    try:
        audio = AliyunSpeechSynthesizer().synthesize(
            text=lesson["source_text"], locale=lesson["locale"], rate=rate
        )
    except SpeechSynthesisError as error:
        raise HTTPException(503, {"code": "tts_error", "reason": error.code}) from error
    return Response(
        content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"}
    )


class InlineSpeakRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=200)
    locale: str = Field(default="en-US", min_length=2, max_length=16)
    rate: float = 1.0


@router.post("/speech/speak")
def speak_inline(
    body: InlineSpeakRequest,
    _principal: Annotated[Principal, Depends(current_guardian)],
):
    rate = canonical_rate(body.rate)
    if rate is None:
        raise HTTPException(400, "unsupported speech rate")
    try:
        audio = AliyunSpeechSynthesizer().synthesize(
            text=body.text, locale=body.locale, rate=rate
        )
    except SpeechSynthesisError as error:
        raise HTTPException(503, {"code": "tts_error", "reason": error.code}) from error
    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )
