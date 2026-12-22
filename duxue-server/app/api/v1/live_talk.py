import hmac
import os
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import Principal, current_guardian_or_ward, get_db
from app.application.capabilities.live_talk import service
from app.application.commands import live_talk as cmd
from app.application.ports.live_talk import TalkProvider
from app.bootstrap.live_talk import (
    allowed_agent_ids,
    configured,
    get_provider,
    get_recording_storage,
    recording_configured,
)

router = APIRouter(prefix="/v1/conversations/{tid}/live-talk", tags=["live-talk"])
Actor = Annotated[Principal, Depends(current_guardian_or_ward)]
DB = Annotated[Session, Depends(get_db)]
Provider = Annotated[TalkProvider, Depends(get_provider)]


class Prepare(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    request_id: UUID
    objective: str = Field(min_length=1, max_length=4000)
    review: bool = False
    recording: bool = False
    minutes: int = Field(default=15, ge=1, le=15, strict=True)
    background: str = Field(default="", max_length=8000)
    include_context: bool = False
    speech_rate: float = Field(default=1.0, ge=0.5, le=2.0)


class Confirmation(BaseModel):
    revision: int = Field(ge=0, strict=True)


class Answer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    revision: int = Field(ge=0, strict=True)
    answer: str = Field(min_length=1, max_length=2000)


class Message(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message_id: UUID
    content: str = Field(min_length=1, max_length=1500)


def view(row):
    brief = cmd.aggregate(row).brief
    return {
        "ai_first": bool(brief.greeting),
        "session_id": row.id,
        "status": row.status,
        "revision": brief.revision,
        "minutes": brief.minutes,
        "speech_rate": brief.speech_rate,
        "goal": brief.goal,
        "method": brief.method,
        "material": brief.material,
        "language": brief.language,
        "role": brief.role,
        "preview": row.preview,
        "review_instructions": (
            brief.review_instructions
            if row.review_status != "skipped" and row.status != "clarify"
            else None
        ),
        "review_status": row.review_status,
        "review": row.review,
        "recording": row.recording_scope == "full",
        "recording_available": recording_configured(),
        "audio_ready": bool(row.recording_scope == "full" and row.audio_object_key),
        "audio_duration_sec": row.audio_duration_sec,
        "voice_available": configured(),
    }


@router.post("")
def prepare(tid: UUID, body: Prepare, actor: Actor, db: DB):
    if body.recording and not recording_configured():
        raise HTTPException(409, "当前未开启录音能力，请关闭录音后再试")
    return view(service.prepare(db, actor, tid, body))


@router.post("/{sid}/answers")
def answer(tid: UUID, sid: UUID, body: Answer, actor: Actor, db: DB):
    return view(service.answer(db, actor, tid, sid, body))


@router.get("/reports")
def reports(tid: UUID, actor: Actor, db: DB):
    return cmd.reports(db, actor, tid)


@router.post("/{sid}/report/save")
def save_report(tid: UUID, sid: UUID, actor: Actor, db: DB):
    return cmd.save_report(db, actor, tid, sid)


@router.get("/{sid}")
def status(tid: UUID, sid: UUID, actor: Actor, db: DB):
    return view(cmd.owned(db, actor, tid, sid))


@router.get("/{sid}/audio")
def audio(
    tid: UUID,
    sid: UUID,
    actor: Actor,
    db: DB,
    response: Response,
    recording_storage=Depends(get_recording_storage),
):
    row = cmd.owned(db, actor, tid, sid)
    if row.recording_scope != "full" or not row.audio_object_key or not row.audio_bucket:
        raise HTTPException(404, "原声录音不可用")
    expected_bucket = os.getenv("LIVE_TALK_OSS_BUCKET", "").strip()
    if expected_bucket and row.audio_bucket != expected_bucket:
        raise HTTPException(404, "原声录音不可用")
    url, expires_at = recording_storage.download_url(row.audio_object_key, expires_in=300)
    response.headers["Cache-Control"] = "no-store"
    return {
        "url": url,
        "expires_at": expires_at,
        "duration_sec": row.audio_duration_sec,
    }


@router.post("/{sid}/join")
def join(
    tid: UUID,
    sid: UUID,
    actor: Actor,
    db: DB,
    provider: Provider,
    response: Response,
    confirmation: Confirmation | None = None,
):
    response.headers["Cache-Control"] = "no-store"
    return service.join(
        db, actor, tid, sid, provider, confirmation.revision if confirmation else 0
    )


@router.post("/{sid}/messages")
def message(
    tid: UUID, sid: UUID, body: Message, actor: Actor, db: DB, provider: Provider
):
    return service.send(db, actor, tid, sid, body, provider)


@router.post("/{sid}/end")
def end(tid: UUID, sid: UUID, actor: Actor, db: DB, provider: Provider):
    return view(service.close(db, cmd.owned(db, actor, tid, sid, True), provider))


@router.post("/{sid}/review/retry")
def retry_review(tid: UUID, sid: UUID, actor: Actor, db: DB):
    return view(cmd.retry_review(db, cmd.owned(db, actor, tid, sid, True)))


callbacks = APIRouter(prefix="/v1/live-talk", tags=["live-talk"])


class Callback(BaseModel):
    instanceId: str = Field(min_length=1, max_length=128)
    aiAgentId: str
    event: str
    data: dict | None = None


@callbacks.post("/ims")
def callback(body: Callback, db: DB, authorization: Annotated[str, Header()] = ""):
    token = os.getenv("LIVE_TALK_CALLBACK_TOKEN", "")
    if (
        not token
        or not (
            hmac.compare_digest(authorization.encode(), token.encode())
            or hmac.compare_digest(authorization.encode(), ("Bearer " + token).encode())
        )
        or not body.aiAgentId
        or body.aiAgentId not in allowed_agent_ids()
    ):
        raise HTTPException(401, "回调鉴权失败")
    cmd.receive(db, body.instanceId, body.event, body.data or {})
    return {"ok": True}


class ToolMessage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    instance_id: str = Field(min_length=1, max_length=128)
    call_id: str = Field(min_length=1, max_length=256)
    content: str = Field(min_length=1, max_length=1200)


@callbacks.post("/tools/send-to-board")
def board(
    body: ToolMessage,
    db: DB,
    provider: Provider,
    authorization: Annotated[str, Header()] = "",
):
    token = os.getenv("LIVE_TALK_TOOL_TOKEN", "")
    if not token or not hmac.compare_digest(
        authorization.encode(), ("Bearer " + token).encode()
    ):
        raise HTTPException(401, "工具鉴权失败")
    return service.push_board(db, provider, body)
