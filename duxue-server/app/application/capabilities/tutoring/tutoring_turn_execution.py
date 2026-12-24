"""Student use case. Only verified work can reach the problem write command."""

from app.agent_specs.execution_trace import record_edge, recorder, record_workflow_execution
from app.agent_specs.runtime import run_operation
from app.agent_specs.tutoring_paths import PORTS
from app.application.ports.companion import WorkflowOutcome


@record_workflow_execution
def execute_turn(spec, turn):
    previous = "START"
    outcome = None

    def visit(name, operation):
        nonlocal outcome, previous
        node = spec.node(f"tutoring.{name}")
        if recorder():
            for edge in spec.edges:
                if edge.source == previous:
                    record_edge(spec, edge, selected=edge.target == node.id)
        previous = node.id

        def call():
            nonlocal outcome
            result = operation()
            if isinstance(result, WorkflowOutcome):
                outcome = result
                result = "completed"
            if result not in PORTS[name][1]:
                raise ValueError(f"unexpected result from {node.id}")
            return result

        return run_operation("tutoring", name, call, kind=node.kind)

    def deliver(name):
        visit(name, getattr(turn, name))
        if outcome is None:
            raise ValueError("turn has no deliverable outcome")
        if recorder():
            # Some snapshots group the projection under its own trace node.
            if any(e.source == previous and e.target == "tutoring.result" for e in spec.edges):
                visit("result", lambda: "completed")
            for edge in spec.edges:
                if edge.source == previous and edge.target == "END":
                    record_edge(spec, edge, selected=True)
        return outcome

    if visit("turn", turn.load) == "closing":
        return deliver("close")
    intent = visit("intake", turn.intake)
    if intent == "unsafe_input":
        return deliver("blocked_input")
    if intent == "confirmed":
        return deliver("understood")
    if visit("media_access", turn.media_access) == "foreign_media":
        return deliver("reject_media")
    if visit("image_target", turn.select_images) == "ambiguous":
        return deliver("clarify_image")
    if recorder() and any(e.source == previous and e.target == "tutoring.self_review" for e in spec.edges):
        visit("self_review", lambda: "context_ready")
    visit("model_loop", turn.generate)
    decision = visit("output_safety", turn.screen)
    if decision == "work":
        visit("apply_problem", turn.apply_work)
        return deliver("answer")
    return deliver({
        "failed": "fallback", "unsafe_output": "blocked_output",
        "pronounce": "pronounce", "clarify": "clarify", "conversation": "answer",
    }[decision])
