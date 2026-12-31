"""Authenticated task proposals, confirmed schedules and executions."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, current_guardian_or_ward
from app.application.commands import agent_tasks as commands
from app.contexts.agent_tasks.domain.plan import Contract, Plan, Schedule
from app.infrastructure.persistence.database import get_db
from app.infrastructure.persistence.models import AgentTask, AgentTaskRun, now

router = APIRouter(prefix="/v1", tags=["tasks"])


def adult(actor: Annotated[Principal, Depends(current_guardian_or_ward)]):
    if actor.role != "guardian":
        raise HTTPException(403, "仅成人工作台可用")
    return actor.user_id


Owner = Annotated[str, Depends(adult)]
Database = Annotated[Session, Depends(get_db)]


class Request(Contract):
    instruction: str = Field(min_length=1, max_length=1800)
    schedule: Schedule | None = None
    thread_id: UUID | None = None


class Confirmation(Contract):
    command_id: UUID
    proposal: str = Field(max_length=50000)


class Change(Contract):
    action: Literal["pause", "resume", "archive", "edit"]
    revision: int
    proposal: str | None = Field(default=None, max_length=50000)


def owned(db, model, owner, key):
    row = db.scalar(
        select(model).filter_by(owner_id=owner, id=str(key)).with_for_update()
    )
    if not row:
        raise HTTPException(404, "记录不存在")
    return row


def task_view(task):
    return {
        "id": task.id,
        "status": task.status,
        "plan": task.plan,
        "revision": task.state_revision,
        "next_run_at": task.next_run_at,
    }


def run_view(run):
    return {
        "id": run.id,
        "task_id": run.task_id,
        "status": run.status,
        "trigger": run.trigger,
        "plan": run.snapshot["plan"],
        "result": run.result,
        "created_at": run.created_at,
        "read_at": run.read_at,
        "finished_at": run.finished_at,
    }


@router.post("/tasks/preview")
def preview(body: Request, owner: Owner, db: Database):
    from app.application.services.task_planning import propose

    return propose(db, owner, body.instruction, body.schedule, body.thread_id)


@router.post("/tasks")
def create(body: Confirmation, owner: Owner, db: Database):
    from app.application.services.task_planning import confirmed

    plan = confirmed(body.proposal, owner)
    row = commands.submit(db, owner, str(body.command_id), plan)
    db.commit()
    return task_view(row) if plan.schedule else run_view(row)


@router.get("/tasks")
def dashboard(owner: Owner, db: Database):
    tasks = db.scalars(
        select(AgentTask)
        .filter_by(owner_id=owner)
        .where(AgentTask.status != "archived")
        .order_by(AgentTask.created_at.desc())
    ).all()
    runs = db.scalars(
        select(AgentTaskRun)
        .filter_by(owner_id=owner)
        .order_by(AgentTaskRun.created_at.desc())
        .limit(50)
    ).all()
    return {"tasks": [task_view(t) for t in tasks], "runs": [run_view(r) for r in runs]}


@router.patch("/tasks/{key}")
def change(key: UUID, body: Change, owner: Owner, db: Database):
    from app.application.services.task_planning import confirmed

    commands.owner_lock(db, owner)
    task = owned(db, AgentTask, owner, key)
    if task.state_revision != body.revision or task.status == "archived":
        raise HTTPException(409, "任务已变化，请刷新")
    if body.action == "edit":
        plan = confirmed(body.proposal or "", owner)
        if not plan.schedule or not commands.authorized(db, owner, plan):
            raise HTTPException(422, "请重新确认定时委托")
        if (
            task.plan["instruction"] != plan.instruction
            or task.plan.get("ward_id") != plan.model_dump(mode="json")["ward_id"]
        ):
            task.state_checkpoint_json = {}
        task.plan = plan.model_dump(mode="json")
    elif body.action == "resume":
        if task.status not in ("paused", "auto_paused"):
            raise HTTPException(409, "任务当前无法恢复")
        if (
            len(
                db.scalars(
                    select(AgentTask.id).filter_by(owner_id=owner, status="active")
                ).all()
            )
            >= 10
        ):
            raise HTTPException(409, "已达到活跃任务上限")
        task.status = "active"
        task.failures = 0
    elif body.action == "pause":
        if task.status != "active":
            raise HTTPException(409, "任务未启用")
        task.status = "paused"
    else:
        task.status = "archived"
    task.next_run_at = None
    if task.status == "active":
        plan = Plan.model_validate(task.plan)
        if not commands.authorized(db, owner, plan):
            raise HTTPException(403, "授权不可用")
        task.next_run_at = plan.schedule.next_after(now())
        if task.next_run_at is None:
            raise HTTPException(422, "请指定未来的有效时间")
    task.state_revision += 1
    db.commit()
    return task_view(task)


@router.post("/tasks/{key}/run-now")
def trial(key: UUID, command_id: UUID, owner: Owner, db: Database):
    commands.owner_lock(db, owner)
    task = owned(db, AgentTask, owner, key)
    plan = Plan.model_validate(task.plan)
    if task.status == "archived" or not commands.authorized(db, owner, plan):
        raise HTTPException(403, "任务不可试跑")
    run = commands.enqueue(db, owner, "trial:" + str(command_id), plan, "trial", task)
    db.commit()
    return run_view(run)


@router.post("/task-runs/{key}/{action}")
def update_run(
    key: UUID,
    action: Literal["read", "cancel"],
    owner: Owner,
    db: Database,
):
    run = owned(db, AgentTaskRun, owner, key)
    if action == "cancel" and run.status in commands.ACTIVE:
        if run.trigger in ("grading", "courseware"):
            commands.reconcile_delivery(db, run, now(), cancel=True)
        else:
            commands.settle(db, run, "cancelled", {}, now())
    if action == "read" and run.finished_at:
        run.read_at = now()
    db.commit()
    return run_view(run)
