"""Plan only explicit delegations. A confirmation binds the exact preview to its owner."""

import base64
import hmac
import json
import time
from uuid import uuid4

from fastapi import HTTPException

from app.agent_runtime.registry import ToolContext
from app.agent_specs.contexts import build_context
from app.agent_specs.education_workspace import TASK_UNITS
from app.agent_specs.release_runtime import configured_call
from app.application.agent_entry.role_policy import evaluate_role_policy
from app.application.agent_entry.turn_runner import TurnRunner
from app.application.services.workspace import education_workspace as workspace
from app.bootstrap.settings import settings
from app.contexts.agent_tasks.domain.plan import Plan
from app.infrastructure.ai import components
from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.persistence.models import ConversationThread, now


def evaluate(unit, payload):
    definition = workspace.load_definitions().units.get(unit)
    if definition is None or unit not in TASK_UNITS:
        raise HTTPException(503, "当前环境尚未启用任务规划")
    context = {**payload, "response_schema": TASK_UNITS[unit].model_json_schema()}
    if unit == "task.review":
        if ("plan" in payload) == ("result" in payload):
            raise ValueError("review requires exactly one plan or delivery")
        context["review_stage"] = (
            "plan_coverage_before_execution"
            if "plan" in payload
            else "delivery_after_execution"
        )
    user = build_context(unit, payload=context)
    for index, model in enumerate(definition.models):
        try:
            raw = components.invoke_json_component(
                spec=components.COMPONENTS.get(model.component_id), user=user
            )
            return TASK_UNITS[unit].model_validate(raw)
        except (ValueError, ModelGatewayError) as exc:
            if index + 1 == len(definition.models):
                raise HTTPException(503, "任务规划暂时不可用，请稍后重试") from exc


def available(owner, ward_id):
    runner = TurnRunner(ToolContext(actor_role="guardian", actor_id=owner))
    ids = runner.executable_ids() & {"edu.homework_tutoring", "edu.lesson_pack"}
    unit = workspace.load_definitions().units["edu.main-agent"]
    general, _ = workspace.general_tool_specs_for(
        "guardian", configured_tools=unit.tools
    )
    if "web.search" in general and settings.iqs_api_key:
        ids.add("web.search")
    if ward_id:
        policy = evaluate_role_policy(role="guardian", context_ward_bound=True)
        spec = runner.tools.get_spec("ward_context.read_summary")
        if (
            spec
            and spec.id in policy.base_tools
            and "guardian" in spec.allowed_roles
            and runner.tools.get_handler(spec.handler_id)
        ):
            ids.add(spec.id)
    return ids


def sign(owner, plan):
    data = json.dumps(
        [owner, int(time.time()) + 1800, plan.model_dump(mode="json")],
        ensure_ascii=False,
    ).encode()
    signature = hmac.digest(
        settings.secret_key.encode(), b"task-preview:" + data, "sha256"
    )
    return base64.urlsafe_b64encode(signature + data).decode()


@configured_call
def confirmed(token, owner):
    try:
        raw = base64.urlsafe_b64decode(token)
        signature, data = raw[:32], raw[32:]
        expected = hmac.digest(
            settings.secret_key.encode(), b"task-preview:" + data, "sha256"
        )
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        user, expiry, payload = json.loads(data)
        if user != owner or expiry <= time.time():
            raise ValueError
        plan = Plan.model_validate(payload)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "提案已失效，请重新预览") from exc
    if len(plan.accepted(available(owner, plan.ward_id))) != len(plan.requirements):
        raise HTTPException(409, "能力已变化，请重新预览")
    return plan


@configured_call
def propose(db, owner, instruction, schedule, thread_id):
    ward_id = None
    if thread_id:
        thread = db.get(ConversationThread, str(thread_id))
        if not thread or thread.deleted or thread.guardian_id != owner:
            raise HTTPException(404, "对话不可用")
        ward_id = thread.context_ward_id
    db.commit()
    return plan_request(owner, instruction, schedule, ward_id, thread_id)


def plan_request(owner, instruction, schedule, ward_id, thread_id=None, *, as_of=None):
    if "task.plan_proposal" not in workspace.load_definitions().units:
        raise HTTPException(503, "当前环境尚未启用任务规划")
    capabilities = available(owner, ward_id)
    candidate = evaluate(
        "task.plan_proposal",
        {
            "message": instruction,
            "now": (as_of or now()).isoformat(),
            "timezone": "Asia/Shanghai",
            "schedule": schedule.model_dump(mode="json") if schedule else None,
            "available": sorted(capabilities),
        },
    )
    if candidate.clarification:
        return {"content": candidate.clarification}
    check = evaluate(
        "task.review",
        {"instruction": instruction, "plan": candidate.model_dump(mode="json")},
    )
    if check.missing or not check.complete:
        return {"content": "请补充确认：" + "、".join(check.missing or ["执行范围"])}
    plan = Plan(
        instruction=instruction,
        schedule=schedule or candidate.schedule,
        ward_id=ward_id,
        thread_id=thread_id,
        requirements=candidate.requirements,
    )
    accepted = plan.accepted(capabilities)
    excluded = [
        {"goal": r.goal, "reason": r.limitation or "当前未开放此能力"}
        for r in plan.requirements
        if r not in accepted
    ]
    if not any("ward_context.read_summary" in r.capabilities for r in accepted):
        plan = plan.model_copy(update={"ward_id": None})
    due = plan.schedule.next_after(as_of or now()) if plan.schedule else None
    if plan.schedule and not due:
        return {"content": "请指定未来有效的执行时间。"}
    result = {
        "command_id": str(uuid4()),
        "original": instruction,
        "accepted": [r.goal for r in accepted],
        "excluded": excluded,
        "next_run_at": due.isoformat() if due else None,
        "schedule": plan.schedule.model_dump(mode="json") if plan.schedule else None,
        "content": "请确认任务安排" if accepted else "当前无法执行这项委托",
    }
    if accepted:
        executable = plan.model_copy(
            update={
                "instruction": plan.executable_text(capabilities),
                "requirements": accepted,
            }
        )
        if len(executable.instruction) > 1800:
            raise HTTPException(422, "请精简任务内容")
        result["proposal"] = sign(owner, executable)
    return result
