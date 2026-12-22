"""Saved educational artifacts owned by the signed-in account."""

import asyncio
import base64
import binascii
import json
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import Principal, current_guardian, current_guardian_or_ward, get_db
from app.application.commands import ward_artifacts, workspace_documents
from app.application.ports.materials import MaterialRef, MaterialRefs
from app.application.queries.artifact_delivery import Audience, Mode, get_delivery
from app.application.queries.artifact_library import saved_artifacts
from app.presentation.artifact import present_document, render_stage, resolve_svg

router = APIRouter(prefix="/v1/artifacts", tags=["artifacts"])


@router.get("")
def library(
    artifact_type: Literal[
        "creative_work", "interactive_courseware", "grading_report", "lesson_pack"
    ]
    | None = None,
    container_kind: Literal["block_doc", "interactive_stage"] | None = None,
    cursor: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    actor: Principal = Depends(current_guardian_or_ward),
    db: Session = Depends(get_db),
):
    return saved_artifacts(
        db,
        owner_id=actor.user_id,
        role=actor.role,
        artifact_type=artifact_type,
        container_kind=container_kind,
        cursor=cursor,
        q=q,
    )


class DeliveryTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    version: int = Field(strict=True, ge=1, le=2147483647)


class DeliveryOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[DeliveryTarget] = Field(min_length=2, max_length=12)
    instruction: str = Field(min_length=1, max_length=400)


@router.post("/delivery-order")
def delivery_order(
    body: DeliveryOrder,
    actor: Annotated[Principal, Depends(current_guardian)],
    db: Annotated[Session, Depends(get_db)],
):
    from app.application.queries.delivery_order import suggest_order

    items = [item.model_dump(mode="json") for item in body.items]
    return {"items": suggest_order(db, actor, items, body.instruction)}


class IssueWorksheetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_no: int = Field(strict=True, ge=1)
    audience: Literal["student", "teacher"] = "student"


@router.get("/issues/{issue_id}")
def get_issue_record(
    issue_id: UUID,
    actor: Annotated[Principal, Depends(current_guardian)],
    db: Annotated[Session, Depends(get_db)],
):
    from app.application.commands.edu_issues import resolve_issue_record

    return resolve_issue_record(db, owner_id=actor.user_id, issue_id=str(issue_id))


@router.post("/{artifact_id}/issues", status_code=201)
def create_issue_record(
    artifact_id: UUID,
    body: IssueWorksheetBody,
    actor: Annotated[Principal, Depends(current_guardian)],
    db: Annotated[Session, Depends(get_db)],
):
    from app.application.commands.edu_issues import issue_worksheet

    record = issue_worksheet(
        db,
        owner_id=actor.user_id,
        artifact_id=str(artifact_id),
        version_no=body.version_no,
        audience=body.audience,
    )
    db.commit()
    return record


class DocumentCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: MaterialRef | None = None
    material_refs: MaterialRefs = Field(default_factory=list)
    action: Literal["save", "revise", "undo", "redo", "rename"]
    command_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1)
    instruction: str = Field(default="", max_length=2400)

    @model_validator(mode="after")
    def validate_instruction(self):
        if self.target and (
            self.action != "revise"
            or self.target.ref_type != "artifact"
            or not self.target.anchor_id
        ):
            raise ValueError("局部修订需要指定产物版本与片段")
        if self.material_refs and not self.target:
            raise ValueError("请先选择要修改的片段")
        if self.action == "revise" and not self.instruction.strip():
            raise ValueError("修订需要说明修改要求")
        return self


@router.get("/{artifact_id}")
def document(
    artifact_id: UUID,
    actor: Principal = Depends(current_guardian_or_ward),
    db: Session = Depends(get_db),
    version: int | None = None,
):
    if actor.role == "ward":
        return ward_artifacts.detail(db,actor.user_id,artifact_id,version)
    doc = workspace_documents.view(
        db, workspace_documents.owned(db, actor.user_id, artifact_id), version_no=version
    )
    return present_document(doc)


@router.get("/{artifact_id}/media-events")
def media_events(
    artifact_id: UUID,
    actor: Principal = Depends(current_guardian),
    db: Session = Depends(get_db),
):
    def snapshot(row):
        job = row.payload.get("media_job") or {}
        version = row.branch[row.cursor]
        status = job.get("status") if job.get("version") == version else None
        return {"version": version, "status": status or "refresh"}

    initial = snapshot(workspace_documents.owned(db, actor.user_id, artifact_id))
    bind = db.get_bind()
    db.rollback()

    def refresh():
        with Session(bind) as reader:
            try:
                return snapshot(
                    workspace_documents.owned(reader, actor.user_id, artifact_id)
                )
            except HTTPException as error:
                if error.status_code == 404:
                    return {"status": "unavailable"}
                raise

    async def events():
        state = initial
        for _ in range(40):
            yield "data: " + json.dumps(state) + "\n\n"
            if state["status"] not in {"queued", "running"}:
                return
            await asyncio.sleep(1.5)
            state = await run_in_threadpool(refresh)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
    )


@router.get("/{artifact_id}/images/{index}")
def source_page(
    artifact_id: UUID,
    index: int,
    actor: Principal = Depends(current_guardian),
    db: Session = Depends(get_db),
):
    row = workspace_documents.owned(db, actor.user_id, artifact_id)
    photos = row.photos or []
    if not 0 <= index < len(photos) or not photos[index]:
        raise HTTPException(404, "原页不可用")
    header, _, encoded = photos[index].partition(",")
    media_types = {
        f"data:image/{kind};base64": f"image/{kind}" for kind in ("jpeg", "png", "webp")
    }
    if header not in media_types:
        raise HTTPException(404, "原页不可用")
    try:
        image = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(404, "原页不可用") from None
    return Response(
        image,
        media_type=media_types[header],
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/{artifact_id}/audio/{block_id}")
def audio_asset(
    artifact_id: UUID,
    block_id: UUID,
    version: Annotated[int, Query(ge=1)],
    actor: Principal = Depends(current_guardian),
    db: Session = Depends(get_db),
    byte_range: Annotated[str | None, Header(alias="Range")] = None,
    download: bool = False,
):
    from urllib.parse import quote

    from app.application.capabilities.creative.audio_tools import AUDIO_MIME

    row = workspace_documents.owned(db, actor.user_id, artifact_id)
    audio, title = workspace_documents.read_audio(db, row, block_id, version)
    headers = {"Cache-Control": "private, no-store", "Accept-Ranges": "bytes"}
    if download:
        filename = quote(f"{title}.mp3", safe="")
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{filename}"
    if byte_range and not download:
        match = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", byte_range)
        if match and any(match.groups()):
            first, last = match.groups()
            start = int(first) if first else max(0, len(audio) - int(last))
            end = min(int(last), len(audio) - 1) if first and last else len(audio) - 1
            if start <= end:
                headers["Content-Range"] = f"bytes {start}-{end}/{len(audio)}"
                return Response(audio[start:end + 1], status_code=206, media_type=AUDIO_MIME, headers=headers)
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{len(audio)}"})
    return Response(audio, media_type=AUDIO_MIME, headers=headers)


@router.get("/{artifact_id}/versions/{version}/delivery")
def delivery(
    artifact_id: UUID,
    version: int,
    audience: Audience,
    mode: Mode,
    response: Response,
    actor: Annotated[Principal, Depends(current_guardian_or_ward)],
    db: Annotated[Session, Depends(get_db)],
    approved: Annotated[str, Query(max_length=6000)] = "",
    reveal: Annotated[int, Query(ge=0)] = 0,
    stage: Annotated[str, Query(max_length=64)] = "",
):
    response.headers["Cache-Control"] = "private, no-store"
    return get_delivery(
        db, actor, artifact_id, version, audience, mode, approved, reveal, stage,
        render_stage=render_stage, resolve_svg=resolve_svg,
    )


@router.get("/{artifact_id}/versions/{version}/delivery/export")
def export_delivery(
    artifact_id: UUID,
    version: int,
    audience: Audience,
    mode: Literal["print"],
    actor: Annotated[Principal, Depends(current_guardian_or_ward)],
    db: Annotated[Session, Depends(get_db)],
    format: Literal["pdf", "png"] = "pdf",
    approved: Annotated[str, Query(max_length=6000)] = "",
):
    doc = get_delivery(
        db, actor, artifact_id, version, audience, mode, approved,
        render_stage=render_stage, resolve_svg=resolve_svg,
    )
    if "export_" + format not in doc["allowed_actions"]:
        raise HTTPException(422, "关键材料未通过复核，无法导出")
    db.close()
    scope = [
        doc["policy"],
        actor.user_id,
        actor.role,
        str(artifact_id),
        version,
        audience,
        mode,
        sorted(set(approved.split(","))),
    ]
    return _export(doc, format, scope)


@router.get("/{artifact_id}/export")
def export_document(
    artifact_id: UUID,
    format: Literal["pdf", "png", "svg", "pptx", "docx"] = "pdf",
    version: Annotated[int | None, Query(ge=1, le=2147483647)] = None,
    audience: Literal["teacher"] = "teacher",
    mode: Literal["prepare"] = "prepare",
    actor: Principal = Depends(current_guardian),
    db: Session = Depends(get_db),
):
    row = workspace_documents.owned(db, actor.user_id, artifact_id)
    doc = workspace_documents.view(db, row, version_no=version)
    if doc.get("media_status") in {"queued", "running", "failed", "incomplete"}:
        raise HTTPException(409, doc.get("media_message") or "插画尚未完成，暂不能导出")
    db.close()
    return _export(
        doc,
        format,
        ["editor", actor.user_id, str(artifact_id), doc["version"], audience, mode],
    )


def _export(doc, format, scope):
    from urllib.parse import quote

    from playwright.sync_api import Error as RenderError

    from app.application.capabilities.creative.creative_tools import (
        compile_artifact_bytes,
        compute_export_cache_key,
    )

    cache_key = compute_export_cache_key(
        title=doc["title"], blocks=doc["blocks"], fmt=format, scope=scope
    )
    try:
        raw, media_type = compile_artifact_bytes(
            title=doc["title"], blocks=doc["blocks"], fmt=format
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except RenderError as error:
        raise HTTPException(503, "导出渲染暂不可用，请稍后重试") from error
    filename = quote(f"{doc['title'][:40] or 'artifact'}.{format}")
    return Response(
        raw,
        media_type=media_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "X-Export-Cache-Key": cache_key,
        },
    )


@router.post("/{artifact_id}/commands")
def change(
    artifact_id: UUID,
    body: DocumentCommand,
    actor: Principal = Depends(current_guardian_or_ward),
    db: Session = Depends(get_db),
    x_duxue_thread_id: Annotated[UUID | None, Header()] = None,
):
    if actor.role == "ward":
        return ward_artifacts.change(db,actor.user_id,artifact_id,body)
    doc = workspace_documents.change(db, actor.user_id, artifact_id, body, origin_thread=x_duxue_thread_id)
    return present_document(doc)


class LibraryCommand(BaseModel):
    command_id: str = Field(min_length=1, max_length=128)
    expected_state_revision: int = Field(ge=1)
    title: str = Field(default="", max_length=80)


@router.patch("/{artifact_id}")
def rename_document(
    artifact_id: UUID,
    body: LibraryCommand,
    actor: Principal = Depends(current_guardian_or_ward),
    db: Session = Depends(get_db),
):
    command = DocumentCommand(
        action="rename",
        instruction=body.title,
        command_id=body.command_id,
        expected_revision=body.expected_state_revision,
    )
    if actor.role == "ward":
        return ward_artifacts.change(db,actor.user_id,artifact_id,command)
    return present_document(workspace_documents.change(db, actor.user_id, artifact_id, command))


@router.delete("/{artifact_id}", status_code=204)
def delete_document(
    artifact_id: UUID,
    body: LibraryCommand,
    actor: Principal = Depends(current_guardian_or_ward),
    db: Session = Depends(get_db),
):
    if actor.role == "ward":
        ward_artifacts.delete(db,actor.user_id,artifact_id,body.expected_state_revision)
        return Response(status_code=204)
    workspace_documents.delete_saved(
        db, actor.user_id, artifact_id, body.expected_state_revision
    )
    return Response(status_code=204)
