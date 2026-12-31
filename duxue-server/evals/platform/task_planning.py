"""Replay a routing decision, a preview or a fixed review. Never confirm or dispatch."""

from datetime import datetime
from time import monotonic
from uuid import uuid4

from evals.platform.protocol import hydrate


def validate(record):
    if len(record["checks"]) != 1:
        raise ValueError("one task checkpoint required")
    component = record["checks"][0]["component"]
    role = record["parameters"]["role"]
    if role not in {"guardian", "ward"} or (
        role == "ward" and component != "edu.main-agent"
    ):
        raise ValueError("tasks require adult role")
    if component == "task.review":
        candidate = record["candidate"]
        if record["type"] != "judge" or ("plan" in candidate) == (
            "result" in candidate
        ):
            raise ValueError("one fixed plan or delivery required")
    elif (
        component not in {"edu.main-agent", "task.plan_proposal"}
        or record["type"] != "single_turn"
    ):
        raise ValueError("unsupported task checkpoint")
    if (
        component == "task.plan_proposal"
        and not datetime.fromisoformat(record["parameters"]["now"]).tzinfo
    ):
        raise ValueError("task preview requires zoned clock")
    if len(record["messages"]) != 1 or not record["messages"][0]["content"].strip():
        raise ValueError("one instruction required")


def observe(component, parameters, message, candidate):
    from app.application.services import task_planning as planner
    from app.infrastructure.ai.native_tools import ReadBatch

    owner = str(uuid4())
    if component == "edu.main-agent":
        step = planner.workspace.run_main_step(
            role=parameters["role"],
            owner=owner,
            content=message,
            keys=[],
            tool_results=[],
        )
        if isinstance(step, ReadBatch):
            return "call_read_tool", {"tools": [call.tool_id for call in step.calls]}
        return step.action, step.model_dump(mode="json", exclude_none=True)
    if component == "task.review":
        payload = (
            {"instruction": message, "plan": candidate["plan"]}
            if "plan" in candidate
            else {
                k: candidate[k]
                for k in ("requirements", "result", "sources", "documents")
            }
        )
        review = planner.evaluate(component, payload)
        return (
            "complete" if review.complete and not review.missing else "incomplete"
        ), review.model_dump()
    preview = planner.plan_request(
        owner, message, None, None, as_of=datetime.fromisoformat(parameters["now"])
    )
    confirmable = bool(preview.pop("proposal", None))
    preview.pop("command_id", None)
    if confirmable:
        reason = "partial" if preview["excluded"] else "confirmable"
    else:
        reason = "unsupported" if preview.get("excluded") else "clarification"
    return reason, preview


def execute(item, scorer):
    record = hydrate(item)
    check = record["checks"][0]
    component = check["component"]
    message = record["messages"][0]["content"]
    candidate = record.get("candidate")
    started = monotonic()
    with scorer.capture_execution(case_id=record["id"], check_id=check["id"]):
        reason, response = observe(component, record["parameters"], message, candidate)
    latency = round((monotonic() - started) * 1000)
    observed = {"reason": reason, "latency_ms": latency}
    evaluated = scorer.evaluate(
        case_id=record["id"],
        check_id=check["id"],
        spec=item.expected_output["checks"][check["id"]],
        evidence={
            "component": component,
            "parameters": record["parameters"],
            "instruction": message,
            "candidate": candidate,
            "response": response,
        },
        observed=observed,
        latency_ms=latency,
    )
    evaluated["observed"] = observed
    return {
        "case_id": record["id"],
        "status": evaluated["status"],
        "checks": [evaluated],
        "latency_ms": latency,
    }
