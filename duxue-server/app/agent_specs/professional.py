"""Executable graphs. Admin publishes policy limits and a read-only projection."""

from app.agent_specs import blueprint_steps
from app.agent_specs.mathstage import (
    AUTHOR,
    AUTHOR_FAST,
    FLOW,
    MAX_MODEL_CALLS,
    PLAN,
    REVIEW,
    REVISE,
    SANDBOX,
)


def workflow_document():
    def node(key, kind, **kwargs):
        return {"id": FLOW + "." + key, "kind": kind, **kwargs}

    def edge(source, target, condition=None):
        result = {
            "from": source if source == "START" else FLOW + "." + source,
            "to": target if target == "END" else FLOW + "." + target,
        }
        if condition:
            result["condition_id"] = condition
        return result

    return {
        "id": FLOW,
        "kind": "workflow",
        "handler": FLOW,
        "entry": FLOW + ".prepare",
        "nodes": [
            node("prepare", "action", handler_id="courseware.prepare"),
            node("plan", "agent", ref=PLAN),
            node("author_fast", "agent", ref=AUTHOR_FAST),
            node("author", "agent", ref=AUTHOR),
            node("author_compact", "agent", ref=AUTHOR),
            node("revise", "agent", ref=REVISE),
            node("sandbox", "gate", ref=SANDBOX),
            node("sandbox_repair", "agent", ref=REVISE),
            node("reverify", "action", handler_id="courseware.reverify"),
            node("review", "gate", ref=REVIEW),
            node("review_repair", "agent", ref=REVISE),
            node("publish", "action", handler_id="courseware.publish"),
            node("fail", "action", handler_id="courseware.fail"),
        ],
        "edges": [
            edge("START", "prepare"),
            edge("prepare", "plan", "initial"),
            edge("prepare", "revise", "revision"),
            edge("plan", "author_fast", "initial_fast"),
            edge("plan", "author", "initial_complex"),
            edge("author_fast", "sandbox", "author_succeeded"),
            edge("author_fast", "author_compact", "author_compact_retry"),
            edge("author_fast", "fail", "author_failed"),
            edge("author", "sandbox", "author_succeeded"),
            edge("author", "author_compact", "author_compact_retry"),
            edge("author", "fail", "author_failed"),
            edge("author_compact", "sandbox", "author_succeeded"),
            edge("author_compact", "fail", "author_failed"),
            edge("revise", "sandbox"),
            edge("sandbox", "reverify", "sandbox_passed"),
            edge("sandbox", "sandbox_repair", "sandbox_retry"),
            edge("sandbox", "fail", "sandbox_failed"),
            edge("sandbox_repair", "sandbox"),
            edge("reverify", "review"),
            edge("review", "publish", "review_passed"),
            edge("review", "review_repair", "review_retry"),
            edge("review", "fail", "review_failed"),
            edge("review_repair", "sandbox"),
            edge("publish", "END"),
            edge("fail", "END"),
        ],
        "required_gates": [
            {"ref": SANDBOX, "when": "publishing"},
            {"ref": REVIEW, "when": "publishing"},
        ],
        "limits": {"model_calls": MAX_MODEL_CALLS, "tool_calls": 3},
    }


def courseware_workflow():
    doc = workflow_document()
    doc["nodes"].insert(
        2,
        {
            "id": f"{FLOW}.grounding",
            "kind": "action",
            "handler_id": "courseware.grounding",
            "display_name": "条件求解核验 (ProblemSolving)",
        },
    )
    branches = [
        ("plan", "grounding", "needs_grounding"),
        ("grounding", "author_fast", "initial_fast"),
        ("grounding", "author", "initial_complex"),
        ("plan", "author_fast", "principle_demo_fast"),
        ("plan", "author", "principle_demo_complex"),
    ]
    doc["edges"][3:5] = [
        {"from": f"{FLOW}.{src}", "to": f"{FLOW}.{dst}", "condition_id": condition}
        for src, dst, condition in branches
    ]
    return doc


def code_workflows(files):
    graphs = {}
    if f"agents/{blueprint_steps.EXTRACT}.json" in files:
        extractor = files[f"agents/{blueprint_steps.EXTRACT}.json"]
        graphs[blueprint_steps.WORKFLOW_ID] = blueprint_steps.workflow(
            mentor_language=extractor.get("output_contract")
            == blueprint_steps.EXTRACT + ".output.guardian.v2",
        )
    plan = files.get(f"agents/{PLAN}.json", {})
    if plan.get("output_contract") in {f"{PLAN}.output.v{i}" for i in (5, 6, 7)}:
        graphs[FLOW] = courseware_workflow()
    return {f"workflows/{name}.json": graph for name, graph in graphs.items()}


def bind_topology(snapshot, graph):
    """Do not silently display a snapshot with a different executable graph."""
    from copy import deepcopy

    result = deepcopy(snapshot)
    for key in ("kind", "id", "handler", "entry", "nodes", "edges", "required_gates"):
        if snapshot.get(key) != graph.get(key):
            raise ValueError(
                f"{graph['id']}: read-only workflow topology mismatch ({key})"
            )
        if key in graph:
            result[key] = deepcopy(graph[key])
    return result


def require_education_contracts(files: dict) -> None:
    """Check the selected release after full bundle compilation."""
    from app.agent_specs.mathstage import detect_contract_drift

    for skill, tool in (
        ("edu.worksheet_review", "problem.solve_and_verify"),
        ("edu.interactive_courseware", "courseware.create_or_revise"),
    ):
        if tool not in files.get(f"skills/{skill}.json", {}).get("tools", []):
            raise ValueError(f"{skill}: missing execution tool {tool}")
    drift = detect_contract_drift(files)
    if drift:
        raise ValueError("contract_drift: " + ", ".join(item["unit_id"] for item in drift))
