"""Code-owned trace identities for component lookup and offline debugging.

These projections are never selected by the professional workflow runner.
"""

from app.agent_specs import (
    creative_work,
    education_workspace,
    guardian_contracts,
    observation_contracts,
    subworkflows,
)


def _single(name, ref):
    key = name + ".run"
    return {
        "id": name,
        "kind": "workflow",
        "handler": name,
        "entry": key,
        "nodes": [{"id": key, "kind": "agent", "ref": ref}],
        "edges": [{"from": "START", "to": key}, {"from": key, "to": "END"}],
    }


def documents():
    review = subworkflows.parallel_vet_workflow("tutoring.review_candidate")
    review.pop("version", None)
    groups = [
        *education_workspace.multi_node_workflows().values(),
        *(
            v
            for v in observation_contracts.workflow_documents().values()
            if v["kind"] == "workflow"
        ),
        *guardian_contracts.workflow_documents(linked_blueprint=True).values(),
        creative_work.workflow(),
        subworkflows.compact_model_loop_workflow(),
        review,
        education_workspace.workflow("edu.talk-plan"),
        education_workspace.workflow("edu.talk-review"),
        _single("eval-grading", "evals.semantic-judge"),
        _single("sprint-intake", "study.sprint-intake"),
        _single("tutoring-learning-assessor", "tutoring.learning-assessor"),
        _tutor(),
        _companion(),
    ]
    return {"workflows/" + doc["id"] + ".json": doc for doc in groups}


def _companion():
    return {
        "id": "companion",
        "kind": "workflow",
        "edges": [
            {"to": "companion.intent_route", "from": "START"},
            {"to": "companion.final_route", "from": "companion.intent_route"},
            {"to": "END", "from": "companion.final_route"},
        ],
        "entry": "companion.intent_route",
        "nodes": [
            {
                "id": "companion.intent_route",
                "ref": "companion.intent",
                "kind": "agent",
                "trace": "intent_route",
                "trace_kind": "route",
            },
            {
                "id": "companion.final_route",
                "kind": "action",
                "trace": "final_route",
                "handler_id": "decide",
                "trace_kind": "route",
            },
        ],
        "handler": "coordinator",
        "targets": ["tutoring", "clarify", "safety"],
    }


def _tutor():
    def key(name):
        return name if name in ("START", "END") else "tutoring." + name

    nodes = []

    def bind(name, kind="action", **extras):
        field = "handler_id" if kind == "action" else "ref"
        node = {"id": key(name), "kind": kind, field: key(name)}
        if "trace_kind" in extras or name == "attempt":
            node["trace"] = key(name)
        nodes.append({**node, **extras})

    bind("turn", trace_kind="node")
    bind(
        "image_target",
        "agent",
        ref="tutoring.image-target",
        parent="tutoring.turn",
        trace_kind="check",
    )
    bind(
        "model_loop",
        "workflow",
        parent="tutoring.turn",
        trace_kind="node",
        display_name="答复生成与重试",
    )
    bind("attempt", "agent", ref="tutoring.turn", parent="tutoring.model_loop")
    bind("tool_budget", "gate", parent="tutoring.attempt", trace_kind="check")
    bind(
        "candidate_schema",
        "gate",
        parent="tutoring.attempt",
        required=True,
        trace_kind="check",
    )
    bind("visual_schema", "gate", parent="tutoring.attempt", trace_kind="check")
    bind("exit_gate", parent="tutoring.attempt", required=True, trace_kind="check")
    bind(
        "candidate_exit",
        "gate",
        parent="tutoring.exit_gate",
        required=True,
        trace_kind="check",
    )
    bind(
        "visual", "gate", parent="tutoring.exit_gate", required=True, trace_kind="check"
    )
    bind(
        "output_safety",
        "gate",
        parent="tutoring.turn",
        required=True,
        trace_kind="check",
    )
    bind("apply_problem", parent="tutoring.turn", trace_kind="node")
    bind("result", parent="tutoring.turn", trace_kind="node")
    bind(
        "review_candidate",
        "workflow",
        parent="tutoring.exit_gate",
        trace_kind="check",
        display_name="候选回复审核",
    )
    bind("intake")
    bind("media_access")
    bind("close")
    bind("blocked_input")
    bind("understood")
    bind("reject_media")
    bind("clarify_image")
    bind("answer")
    bind("fallback")
    bind("blocked_output")
    bind("pronounce")
    bind("clarify")
    edges = []

    def link(a, b, condition=None):
        edges.append(
            {
                "from": key(a),
                "to": key(b),
                **({"condition_id": condition} if condition else {}),
            }
        )

    link("START", "turn")
    link("turn", "close", "closing")
    link("turn", "intake", "open")
    link("intake", "blocked_input", "unsafe_input")
    link("intake", "understood", "confirmed")
    link("intake", "media_access", "question")
    link("media_access", "reject_media", "foreign_media")
    link("media_access", "image_target", "authorized")
    link("image_target", "clarify_image", "ambiguous")
    link("image_target", "model_loop", "resolved")
    link("model_loop", "output_safety")
    link("output_safety", "apply_problem", "work")
    link("output_safety", "answer", "conversation")
    link("output_safety", "fallback", "failed")
    link("output_safety", "blocked_output", "unsafe_output")
    link("output_safety", "pronounce", "pronounce")
    link("output_safety", "clarify", "clarify")
    link("apply_problem", "answer")
    link("result", "END")
    link("close", "result")
    link("blocked_input", "result")
    link("understood", "result")
    link("reject_media", "result")
    link("clarify_image", "result")
    link("answer", "result")
    link("fallback", "result")
    link("blocked_output", "result")
    link("pronounce", "result")
    link("clarify", "result")
    return {
        "nodes": nodes,
        "edges": edges,
        "id": "tutoring",
        "kind": "workflow",
        "entry": "tutoring.turn",
        "limits": {"tool_calls": 3, "model_calls": 4},
        "handler": "tutoring",
        "execution": "turn_graph",
        "required_checks": [
            "tutoring.candidate_schema",
            "tutoring.exit_gate",
            "tutoring.output_safety",
            "tutoring.candidate_exit",
            "tutoring.visual",
        ],
        "rollout_percent": 100,
        "invocation_agent": "tutoring.session-turn",
    }
