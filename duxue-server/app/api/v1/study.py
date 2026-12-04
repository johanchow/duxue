from fastapi.responses import Response

from app.application.commands.start_cue import StartCueService
from app.application.queries.pronunciation_speech import PronunciationLessonQuery
from app.contexts.study.domain.start_cue import StartCueError

from .common import *

router = APIRouter(tags=["study"])


def _cue_error(error: StartCueError) -> HTTPException:
    status = 404 if error.code == "not_found" else 409
    return HTTPException(status, error.code)


# LEGACY / DO NOT EXTEND — 仅维持 App 存量 StartCueCard 兼容，待 App 下线后删除。
@router.get("/start-cues/current")
def current_start_cue(principal: Principal = Depends(current_ward), db: Session = Depends(get_db)):
    try:
        view = StartCueService(db).sync(principal.user_id)
    except StartCueError as error:
        raise _cue_error(error) from error
    db.commit()
    return view


@router.get("/pronunciation-lessons/{lesson_ref}")
def get_pronunciation_lesson(lesson_ref: str, principal: Principal = Depends(current_ward), db: Session = Depends(get_db)):
    return PronunciationLessonQuery(db).get(ward_id=principal.user_id, lesson_ref=lesson_ref)


@router.get("/pronunciation-lessons/{lesson_ref}/speech")
def speak_pronunciation_lesson(
    lesson_ref: str, rate: float, principal: Principal = Depends(current_ward), db: Session = Depends(get_db),
):
    audio = PronunciationLessonQuery(db).speak(ward_id=principal.user_id, lesson_ref=lesson_ref, rate=rate)
    return Response(content=audio, media_type="audio/mpeg")


# LEGACY / DO NOT EXTEND — 仅维持 App 存量 StartCueCard 兼容，待 App 下线后删除。
@router.post("/start-cues/{cue_id}/commands")
def act_on_start_cue(cue_id: str, body: StartCueCommand, principal: Principal = Depends(current_ward), db: Session = Depends(get_db)):
    try:
        view = StartCueService(db).act(principal.user_id, cue_id, body.command, body.expected_version)
    except StartCueError as error:
        raise _cue_error(error) from error
    db.commit()
    return view



# Explicit Ward actions; a plan confirmation never invokes these commands.
from typing import Literal
from uuid import uuid4
from pydantic import BaseModel, Field
from app.application.commands.sprint import SprintService


class SprintCreate(BaseModel):
    command_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100)
    topic: str = Field(min_length=1, max_length=300)
    target_minutes: int = Field(ge=1, le=180, strict=True)
    task_id: str | None = None
    study_session_id: str | None = None
    planned_start_at: datetime | None = None
    action: Literal["create", "prepare"]


class SprintAction(BaseModel):
    command_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100)
    action: Literal["start", "pause", "resume", "end", "cancel", "claim_notice"]
    expected_version: int = Field(ge=1)


@router.get("/sprints/current")
def current_sprint(principal: Principal = Depends(current_ward), db: Session = Depends(get_db)):
    view = SprintService(db).current(principal.user_id)
    db.commit()
    return view


@router.post("/sprints", status_code=201)
def create_sprint(body: SprintCreate, principal: Principal = Depends(current_ward), db: Session = Depends(get_db)):
    try:
        result = SprintService(db).execute(principal.user_id, **body.model_dump())
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/sprints/{sprint_id}/commands")
def sprint_action(sprint_id: str, body: SprintAction, principal: Principal = Depends(current_ward), db: Session = Depends(get_db)):
    try:
        result = SprintService(db).execute(principal.user_id, sprint_id=sprint_id, **body.model_dump())
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


from app.application.queries.sprint_preview import SprintPreviewRequest, preview_spoken_sprint
from app.application.queries.sprint_preview import SprintPreviewError


@router.post("/sprints/preview")
def sprint_preview(body: SprintPreviewRequest, principal: Principal = Depends(current_ward)):
    try:
        return preview_spoken_sprint(body)
    except SprintPreviewError as error:
        raise HTTPException(502, str(error)) from error
