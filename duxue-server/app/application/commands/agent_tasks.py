"""Short transactions for scheduled and immediate adult tasks."""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select

from app.contexts.agent_tasks.domain.plan import Plan
from app.infrastructure.persistence.models import (
    AgentTask,
    AgentTaskRun,
    ConversationThread,
    Guardian,
    GuardianWard,
    OutboxEvent,
    now,
    uid,
)

ACTIVE = ("queued", "running")
EVENT = "agent_task.execute"


def as_utc(value: datetime) -> datetime:
    # SQLite returns naive UTC. PostgreSQL may return the session's local offset.
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def authorized(db, owner, plan):
    guardian = db.get(Guardian, owner, populate_existing=True)
    if not guardian or guardian.role != "guardian":
        return False
    if not plan.ward_id:
        return True
    ward = str(plan.ward_id)
    relation = select(GuardianWard.id).filter_by(guardian_id=owner, ward_id=ward)
    thread = select(ConversationThread.id).filter_by(
        id=str(plan.thread_id), guardian_id=owner, context_ward_id=ward, deleted=False
    )
    return bool(
        db.scalar(relation.with_for_update(read=True))
        and db.scalar(thread.with_for_update(read=True))
    )


def owner_lock(db, owner):
    return db.scalar(select(Guardian).filter_by(id=owner).with_for_update())


def enqueue(db, owner, command, plan, trigger, task=None):
    previous = db.scalar(
        select(AgentTaskRun).filter_by(owner_id=owner, command_id=command)
    )
    if previous:
        if previous.task_id != (task.id if task else None) or previous.snapshot[
            "plan"
        ] != plan.model_dump(mode="json"):
            raise HTTPException(409, "请求编号已使用")
        return previous
    active = db.scalars(
        select(AgentTaskRun)
        .filter_by(owner_id=owner)
        .where(AgentTaskRun.status.in_(ACTIVE))
    ).all()
    if len(active) >= 3 or (task and any(r.task_id == task.id for r in active)):
        raise HTTPException(409, "已有任务执行中，请稍后重试")
    run = AgentTaskRun(
        id=uid(),
        owner_id=owner,
        command_id=command,
        trigger=trigger,
        task_id=task.id if task else None,
        snapshot={
            "plan": plan.model_dump(mode="json"),
            "revision": task.state_revision if task else None,
            "checkpoint": task.state_checkpoint_json if task else {},
        },
    )
    db.add(run)
    db.add(
        OutboxEvent(
            aggregate_type="agent_task_run",
            aggregate_id=run.id,
            event_type=EVENT,
            payload={},
        )
    )
    db.flush()
    return run


def submit(db, owner, command, plan):
    owner_lock(db, owner)
    if not authorized(db, owner, plan):
        raise HTTPException(403, "授权不可用")
    if not plan.schedule:
        return enqueue(db, owner, "now:" + command, plan, "immediate")
    previous = db.scalar(
        select(AgentTask).filter_by(owner_id=owner, command_id=command)
    )
    if previous:
        if previous.plan != plan.model_dump(mode="json"):
            raise HTTPException(409, "请求编号已使用")
        return previous
    due = plan.schedule.next_after(now())
    if due is None:
        raise HTTPException(422, "请指定未来的有效时间")
    if (
        len(
            db.scalars(
                select(AgentTask.id).filter_by(owner_id=owner, status="active")
            ).all()
        )
        >= 10
    ):
        raise HTTPException(409, "已达到活跃任务上限")
    task = AgentTask(
        owner_id=owner,
        command_id=command,
        next_run_at=due,
        plan=plan.model_dump(mode="json"),
    )
    db.add(task)
    db.flush()
    return task


def schedule_due(db, instant):
    # Lock owners first so quota checks serialize with manual launches.
    owners = select(AgentTask.owner_id).where(
        AgentTask.status == "active", AgentTask.next_run_at <= instant
    )
    locked = db.scalars(
        select(Guardian.id)
        .where(Guardian.id.in_(owners))
        .order_by(Guardian.id)
        .limit(50)
        .with_for_update(skip_locked=True)
    ).all()
    tasks = db.scalars(
        select(AgentTask)
        .where(
            AgentTask.owner_id.in_(locked),
            AgentTask.status == "active",
            AgentTask.next_run_at <= instant,
        )
        .order_by(AgentTask.next_run_at)
        .with_for_update(skip_locked=True)
    ).all()
    for task in tasks:
        plan = Plan.model_validate(task.plan)
        due = as_utc(task.next_run_at)
        try:
            run = enqueue(
                db,
                task.owner_id,
                f"due:{task.id}:{due.isoformat()}",
                plan,
                "schedule",
                task,
            )
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            continue
        task.next_run_at = plan.schedule.next_after(instant)
        if task.next_run_at is None:
            task.status = "completed"
            task.state_revision += 1
            # Dispatch closes a one-off schedule. Its sole run may still settle.
            run.snapshot = {**run.snapshot, "revision": task.state_revision}


def claim(db, instant):
    event = db.scalar(
        select(OutboxEvent)
        .filter_by(event_type=EVENT, status="pending")
        .where(OutboxEvent.available_at <= instant)
        .order_by(OutboxEvent.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if not event:
        return None
    run = db.get(AgentTaskRun, event.aggregate_id, with_for_update=True)
    event.status = "published"
    event.published_at = instant
    if not run or run.status != "queued":
        return None
    run.status = "running"
    run.lease_token = uid()
    run.lease_until = instant + timedelta(seconds=330)
    return run


def settle(db, run, status, result, instant, checkpoint=None):
    run.status = status
    run.finished_at = instant
    run.result = result
    run.lease_token = None
    run.lease_until = None
    if not run.task_id:
        return
    task = db.get(AgentTask, run.task_id, with_for_update=True)
    revoked = result.get("error") == "auth_revoked"
    if task.status == "archived" or (run.trigger == "trial" and not revoked):
        return
    if task.state_revision != run.snapshot["revision"] and not revoked:
        return
    if status in ("succeeded", "partial", "skipped"):
        task.failures = 0
        if checkpoint is not None:
            task.state_checkpoint_json = checkpoint
    elif status == "failed":
        task.failures += 1
        if revoked or task.failures >= 3:
            task.status = "auto_paused"
            task.next_run_at = None
            task.state_revision += 1


def recover_expired(db, instant):
    stale = db.scalars(
        select(AgentTaskRun)
        .filter_by(status="running")
        .where(AgentTaskRun.lease_until <= instant)
        .limit(50)
        .with_for_update(skip_locked=True)
    ).all()
    for run in stale:
        settle(db, run, "failed", {"error": "worker_lost"}, instant)


def track_delivery(db, thread, message_id, content, answer):
    """Project a domain job; its original outbox remains the only executor."""
    if answer.get("grading_status") in ("pending", "running"):
        trigger = "grading"
    elif answer.get("courseware_id") and not answer.get("revision_id"):
        trigger = "courseware"
    else:
        return
    db.add(
        AgentTaskRun(
            id=message_id,
            owner_id=thread.guardian_id,
            command_id="delivery:" + message_id,
            trigger=trigger,
            status="running",
            snapshot={
                "plan": {
                    "instruction": content
                    or ("批改作业" if trigger == "grading" else "互动课件")
                },
                "thread_id": thread.id,
                "generation": thread.history_generation,
                "courseware_id": answer.get("courseware_id"),
            },
            result={"thread_id": thread.id},
        )
    )


def reconcile_delivery(db, run, instant, *, cancel=False):
    from app.contexts.tutoring.domain.mentor_courseware import MentorCourseware
    from app.infrastructure.persistence.models import (
        GuardianConversationTurn,
        InteractiveCourseware,
    )

    source = run.snapshot
    thread = db.get(ConversationThread, source["thread_id"])
    if (
        not thread
        or thread.deleted
        or thread.history_generation != source["generation"]
        or thread.guardian_id != run.owner_id
    ):
        settle(db, run, "cancelled", {}, instant)
        return
    result = {"thread_id": thread.id}
    if run.trigger == "grading":
        turn = db.get(GuardianConversationTurn, run.id, with_for_update=True)
        if not turn or turn.thread_id != thread.id:
            settle(db, run, "cancelled", {}, instant)
            return
        status = turn.reply.get("grading_status")
        if cancel and status in ("pending", "running"):
            turn.reply = {
                **turn.reply,
                "grading_status": "cancelled",
                "content": "已取消批改。",
            }
            settle(db, run, "cancelled", {}, instant)
            return
        result["content"] = turn.reply.get("content", "")
        result["artifacts"] = turn.reply.get("artifacts", [])
    else:
        artifact = db.get(
            InteractiveCourseware, source["courseware_id"], with_for_update=True
        )
        if not artifact or str(artifact.owner_id) != run.owner_id:
            settle(db, run, "failed", {"error": "artifact_unavailable"}, instant)
            return
        status = artifact.payload.get("status")
        if cancel and status == "drafting":
            courseware = MentorCourseware.from_dict(artifact.payload)
            courseware.mark_failed(reason_code="cancelled")
            artifact.payload = {
                **artifact.payload,
                "status": courseware.status,
                "failure_reason": courseware.failure_reason,
                "state_revision": courseware.state_revision,
            }
            artifact.state_revision = courseware.state_revision
            settle(db, run, "cancelled", {}, instant)
            return
        result["content"] = artifact.title or "互动课件"
    if status in ("ready", "failed"):
        settle(db, run, "succeeded" if status == "ready" else "failed", result, instant)
    elif as_utc(run.created_at) < instant - timedelta(hours=2):
        settle(db, run, "failed", {"error": "worker_lost"}, instant)
    else:
        run.result = result


def refresh_deliveries(db, instant):
    runs = db.scalars(
        select(AgentTaskRun)
        .where(
            AgentTaskRun.trigger.in_(("grading", "courseware")),
            AgentTaskRun.status == "running",
        )
        .order_by(AgentTaskRun.created_at)
        .limit(50)
        .with_for_update(skip_locked=True)
    ).all()
    for run in runs:
        reconcile_delivery(db, run, instant)
