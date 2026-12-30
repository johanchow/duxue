"""Run adult delegations outside transactions, publish once under a fenced lease."""

import logging
from datetime import datetime
from hashlib import sha256

from sqlalchemy import select

from app.agent_runtime.registry import ToolContext
from app.agent_specs.release_runtime import configured_call
from app.application.agent_entry.adult_turn import run_adult_composite_turn
from app.application.agent_entry.turn_runner import TurnRunner
from app.application.commands import agent_tasks as commands
from app.application.commands import workspace_documents
from app.application.services.task_planning import available, evaluate
from app.application.services.workspace.guardian_experience import experience_turn
from app.application.tools.atomic.operations import handle_ward_context_read_summary
from app.contexts.agent_tasks.domain.plan import Plan
from app.infrastructure.ai.learning_search import LearningSearch
from app.infrastructure.persistence.models import (
    AgentTaskRun,
    ConversationThread,
    GuardianConversationTurn,
    LearningEvent,
    now,
    uid,
)

log = logging.getLogger(__name__)


class NoNewData(Exception):
    pass


class TaskRunner(TurnRunner):
    """Restrict the existing loop to the skills in the confirmed delegation."""

    def executable_ids(self):
        return super().executable_ids() & self.ctx.extras["approved_skills"]

    def main_step(self, *args, **kwargs):
        self.ctx.extras["check_execution"]()
        return super().main_step(*args, **kwargs)


class FreshSearch(LearningSearch):
    def __init__(self, seen, enabled=True):
        super().__init__()
        self.enabled = enabled
        self.seen = set(seen)
        self.duplicates = False
        self.sources = {}

    def search(self, args):
        if not self.enabled:
            return {"status": "unavailable"}
        response = super().search(args)
        if response["status"] != "found":
            return response
        fresh = []
        for item in response["results"]:
            key = sha256(item["source"].encode()).hexdigest()
            if key in self.seen:
                self.duplicates = True
            elif key not in self.sources:
                self.sources[key] = {"source": item["source"], "title": item["title"]}
                fresh.append(item)
        return {
            **response,
            "results": fresh,
            "status": "found" if fresh else "no_match",
        }


@configured_call
def generate(factory, run, plan):
    if len(plan.accepted(available(run.owner_id, plan.ward_id))) != len(
        plan.requirements
    ):
        raise PermissionError("capability unavailable")
    requested = {
        cap for requirement in plan.requirements for cap in requirement.capabilities
    }
    instruction = "\n".join(item.goal for item in plan.requirements)
    checkpoint = run.snapshot["checkpoint"]
    previous = {
        "task_execution": {
            "confirmed": True,
            "scope": "current_run_only",
            "allowed_capabilities": sorted(requested),
        },
        "execution_time": now().isoformat(),
        "cursors": checkpoint.get("cursors", {}),
    }
    if plan.ward_id:
        with factory() as db:
            if not commands.authorized(db, run.owner_id, plan):
                raise PermissionError
            thread = db.get(ConversationThread, str(plan.thread_id))
            if (
                not thread
                or thread.deleted
                or thread.context_ward_id != str(plan.ward_id)
            ):
                raise PermissionError
            ctx = ToolContext(
                actor_role="guardian",
                actor_id=run.owner_id,
                db=db,
                thread_id=thread.id,
                context_ward_id=str(plan.ward_id),
            )
            summary = handle_ward_context_read_summary({}, ctx)
            cursor = checkpoint.get("cursors", {}).get("learning_events")
            events = (
                select(LearningEvent)
                .filter_by(ward_id=str(plan.ward_id), visibility="guardian")
                .where(LearningEvent.created_at < run.created_at)
            )
            if cursor:
                events = events.where(
                    LearningEvent.created_at >= datetime.fromisoformat(cursor)
                )
            rows = db.scalars(
                events.order_by(
                    LearningEvent.created_at.desc(), LearningEvent.id.desc()
                ).limit(51 if cursor else 50)
            ).all()
            if cursor and not rows and requested == {"ward_context.read_summary"}:
                raise NoNewData
            if len(rows) > 50:
                raise ValueError("too many learning events for one delivery")
            summary["recent_learning_events"] = [
                {
                    "event_type": r.event_type,
                    "occurred_at": r.occurred_at.isoformat(),
                    "summary": r.payload.get("title") or r.payload.get("summary") or "",
                }
                for r in rows
            ]
            previous["ward_summary"] = summary
    search = FreshSearch(
        checkpoint.get("recent_fingerprints", []), "web.search" in requested
    )

    def check_execution():
        with factory() as db:
            current = db.get(AgentTaskRun, run.id)
            if (
                current.status != "running"
                or current.lease_token != run.lease_token
                or commands.as_utc(current.lease_until) <= now()
                or not commands.authorized(db, run.owner_id, plan)
            ):
                raise PermissionError

    def runner(ctx):
        ctx.extras["web_search"] = search
        ctx.extras["check_execution"] = check_execution
        ctx.extras["approved_skills"] = requested
        return TaskRunner(ctx)

    def explain():
        return experience_turn(
            guardian_id=run.owner_id,
            content=instruction,
            attachment_keys=[],
            state={},
            mode="guardian_explain",
        )

    outcome = run_adult_composite_turn(
        role="guardian",
        owner=run.owner_id,
        thread_id=run.id,
        message=instruction,
        attachments=[],
        previous=previous,
        invoke_domain=explain,
        runner_factory=runner,
        command_scope=run.id,
    )
    content = outcome.summary_content or (outcome.reply or {}).get("content")
    if not content:
        raise ValueError("empty delivery")
    check_execution()
    if search.duplicates and not search.sources and requested == {"web.search"}:
        raise NoNewData
    review = evaluate(
        "task.review",
        {
            "requirements": run.snapshot["plan"]["requirements"],
            "result": content,
            "sources": list(search.sources.values()),
            "documents": [doc.title for doc in outcome.documents],
        },
    )
    missing = list(review.missing)
    if (
        any("web.search" in item.capabilities for item in plan.requirements)
        and not search.sources
    ):
        missing.append("未取得可核对的新来源")
    complete = review.complete and not missing and not outcome.partial_failure_note
    return (
        outcome,
        {
            "content": content,
            "sources": list(search.sources.values()),
            "missing": missing,
            "delivery_grade": "draft_needs_review",
            "completion": "succeeded" if complete else "partial",
        },
        list(search.sources),
    )


def publish(db, run, outcome, result, keys, instant):
    thread = ConversationThread(
        id=run.id,
        guardian_id=run.owner_id,
        title=run.snapshot["plan"]["instruction"][:40],
        version=1,
    )
    db.add(thread)
    db.flush()
    documents = [
        workspace_documents.create(db, doc, run.owner_id, thread, [])
        for doc in outcome.documents
    ]
    reply = {
        **(outcome.reply or {}),
        "content": result["content"],
        "mode": "guardian_explain",
        "sources": result.get("sources", []),
    }
    if documents:
        reply.update(documents[0])
        reply["artifacts"] = [
            {
                k: d[k]
                for k in (
                    "artifact_id",
                    "artifact_type",
                    "title",
                    "version",
                    "verification_status",
                )
            }
            for d in documents
        ]
        result["artifacts"] = reply["artifacts"]
    if result["completion"] == "partial":
        notes = result.get("missing") or ["部分要求尚未完成，请核对后再使用。"]
        reply["partial_failure"] = True
        reply["content"] = (
            "**部分完成，以下内容待复核**\n\n"
            + "\n".join(f"- {note}" for note in notes)
            + "\n\n"
            + reply["content"]
        )
    if reply["sources"]:
        reply["content"] += "\n\n参考来源\n" + "\n".join(
            item["source"] for item in reply["sources"]
        )
    message_id = uid()
    reply["message_id"] = message_id
    db.add(
        GuardianConversationTurn(
            id=message_id,
            thread_id=thread.id,
            position=1,
            generation=0,
            command_id=run.id,
            mode="guardian_explain",
            content=run.snapshot["plan"]["instruction"],
            attachments=[],
            reply=reply,
            continuation={},
        )
    )
    result["thread_id"] = thread.id
    previous = run.snapshot["checkpoint"]
    checkpoint = {
        **previous,
        "recent_fingerprints": (previous.get("recent_fingerprints", []) + keys)[-200:],
    }
    if result["completion"] == "succeeded":
        checkpoint.update(
            last_successful_run_id=run.id,
            last_delivery_summary=result["content"][:300],
        )
        if run.snapshot["plan"].get("ward_id"):
            checkpoint["cursors"] = {
                "learning_events": commands.as_utc(run.created_at).isoformat()
            }
    commands.settle(db, run, result["completion"], result, instant, checkpoint)


def execute_next(factory):
    with factory.begin() as db:
        run = commands.claim(db, now())
        if not run:
            return False
        plan = Plan.model_validate(run.snapshot["plan"])
        if not commands.authorized(db, run.owner_id, plan):
            commands.settle(db, run, "failed", {"error": "auth_revoked"}, now())
            return True
        db.flush()
        db.expunge(run)
    error = None
    try:
        outcome, result, keys = generate(factory, run, plan)
    except NoNewData:
        error = "no_new_data"
    except PermissionError:
        error = "auth_revoked"
    except Exception:
        log.exception("Task execution failed run=%s", run.id)
        error = "execution_failed"
    with factory.begin() as db:
        current = db.get(AgentTaskRun, run.id, with_for_update=True)
        instant = now()
        if current.status != "running" or current.lease_token != run.lease_token:
            return False
        if commands.as_utc(current.lease_until) <= instant:
            error = "worker_lost"
        if not commands.authorized(db, current.owner_id, plan):
            error = "auth_revoked"
        if error == "no_new_data":
            commands.settle(db, current, "skipped", {}, instant)
        elif error:
            commands.settle(db, current, "failed", {"error": error}, instant)
        else:
            publish(db, current, outcome, result, keys, instant)
    return True
