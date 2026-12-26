"""Run a single education component, read-only tool, student gate or detached loop on test data."""

import argparse
import json
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

from app.agent_specs.definitions import use_definitions
from app.agent_specs.execution_trace import Recorder

_MODEL_FIELDS = (
    "started_at",
    "component_id",
    "model",
    "provider",
    "model_source",
    "thinking_effort",
    "enable_thinking",
    "thinking_budget",
    "reasoning_effort",
    "timeout_seconds",
    "max_tokens",
    "temperature",
    "duration_ms",
    "finish_reason",
    "tokens_in",
    "tokens_out",
    "tokens_reasoning",
    "tokens_answer",
    "outcome",
)


def _read(tool, case):
    from app.agent_runtime.registry import ToolContext, ToolExecutor
    from app.application.agent_entry.role_policy import evaluate_role_policy
    from app.application.tools.registry import build_default_registries

    if tool not in {"math.compute", "image.inspect_crop"}:
        raise ValueError("only isolated calculation and crop are supported")
    registry, _ = build_default_registries()
    policy = evaluate_role_policy(role=case.get("role", "ward"))
    args = case["args"]
    extras = {}
    if tool == "image.inspect_crop":
        # Never resolve storage keys supplied by a fixture.
        args = {**args, "image_ref": "0"}
        extras["source_images"] = [case["image"]]
    else:
        from app.infrastructure.math_engine.adapter import SubprocessMathEngineAdapter

        extras["math_engine"] = SubprocessMathEngineAdapter()
    if registry.get_spec(tool).access != "read":
        raise ValueError("not a read tool")
    result = ToolExecutor(registry).execute(
        tool_id=tool,
        args=args,
        policy=policy,
        active_tools=policy.all_permitted_tools,
        ctx=ToolContext(actor_role=policy.role, actor_id="local-debug", extras=extras),
    )
    return asdict(result)


def run_unit(kind, target, case):
    if kind == "tool":
        return _read(target, case)
    if kind == "component":
        from app.infrastructure.ai.components import COMPONENTS, invoke_json_component
        from app.infrastructure.ai.prompts import DynamicPrompt

        spec = COMPONENTS.get(target)
        user = case["user"]
        if isinstance(spec.prompt, DynamicPrompt):
            user = spec.prompt.render(user)
        return invoke_json_component(spec=spec, user=user)
    if kind == "gate":
        from app.application.gates.observation import gate_error
        from app.infrastructure.ai.errors import ModelGatewayError

        try:
            return _debug_gate(target, case)
        except (TimeoutError, ModelGatewayError) as exc:
            return {"allowed": False, **gate_error(exc).model_dump()}
    raise ValueError("unknown debug target")


def _debug_gate(target, case):
    from app.application.gates.catalog import STUDENT_TEXT, WORKSHEET

    if target == STUDENT_TEXT.id:
        from app.application.gates.delivery import review_text

        decision = review_text(case["answer"], case["question"], case.get("window", []))
        return {"allowed": decision.verdict == "allow", **decision.model_dump()}
    if target == WORKSHEET.id:
        from app.agent_specs.worksheet_review import ArithmeticPage, MixedPage
        from app.application.services.tutoring.worksheet_delivery import (
            review_worksheet,
        )
        from app.bootstrap.math_engine import math_engine
        from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

        schema = MixedPage if "responses" in case["page"] else ArithmeticPage
        decision = review_worksheet(
            schema.model_validate(case["page"]),
            image=case["image"],
            question=case["question"],
            engine=math_engine(),
            judge=QwenLeakJudge(bounded_review=True),
        )
        return {
            "allowed": decision.verdict == "allow",
            **decision.model_dump(mode="json"),
            "coverage": decision.coverage,
        }
    raise ValueError("unknown debug target")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("component", "tool", "gate", "gates", "loop"))
    parser.add_argument("target", nargs="?")
    parser.add_argument("case", type=Path, nargs="?")
    parser.add_argument(
        "--snapshot",
        type=Path,
        help="Use a verified local export, without contacting Admin",
    )
    parser.add_argument(
        "--allow-search", action="store_true", help="Allow live search in loop mode"
    )
    args = parser.parse_args()
    if args.allow_search and args.kind != "loop":
        parser.error("--allow-search is only available for loop")
    if args.kind == "gates":
        from app.application.gates.catalog import DELIVERY, POLICIES

        if args.case:
            parser.error("gates [id] does not accept a case")
        entries = [
            {**asdict(spec), "layer": layer}
            for layer, specs in (("policy", POLICIES), ("delivery", DELIVERY))
            for spec in specs
            if not args.target or args.target == spec.id
        ]
        if not entries:
            parser.error("unknown gate")
        if args.snapshot:
            from app.agent_specs.configuration import compile_snapshot

            _, compiled = compile_snapshot(args.snapshot)
            for entry in entries:
                if entry["component"]:
                    unit, index = compiled.catalog.component(entry["component"])
                    entry["configured_model"] = unit.models[index].model_dump(
                        include={
                            "name",
                            "thinking_effort",
                            "timeout_ms",
                            "max_output_tokens",
                        }
                    )
                    entry["unit_id"] = unit.id
        print(json.dumps(entries, ensure_ascii=False, indent=2))
        return
    if not args.case:
        parser.error("target and case are required")
    from app.agent_specs.release_runtime import WorkingDraftRuntime, configured_runtime

    case = json.loads(args.case.read_text(encoding="utf-8"))
    trace = Recorder()
    if args.kind != "tool" or args.snapshot:
        from app.bootstrap.settings import (
            settings,  # noqa: F401 - load explicit model environment
        )

    if args.snapshot:
        from app.agent_specs.configuration import compile_snapshot

        record, compiled = compile_snapshot(args.snapshot)
        source = use_definitions(compiled.catalog)
        result = {"source": "snapshot", "id": record["id"], "digest": compiled.digest}
    elif args.kind == "tool":
        source = nullcontext()
        result = {"source": "code"}
    else:
        runtime = configured_runtime()
        if not isinstance(runtime, WorkingDraftRuntime):
            parser.error("use --snapshot or a localhost test Admin working draft")
        runtime.tick(acknowledge=False)
        if not runtime.current or runtime.current[0].get("kind") != "draft":
            parser.error("a compiled working draft is required")
        record, compiled = runtime.current
        source = use_definitions(compiled.catalog)
        result = {
            "source": "draft",
            "draft": record["id"],
            "revision": record["revision"],
            "digest": compiled.digest,
        }
    try:
        with source, trace.capture():
            if args.kind == "loop":
                from app.agent_specs.debug_loop import run_loop

                result["case"] = args.case.name
                result["output"] = run_loop(
                    args.target,
                    case,
                    root=args.case.parent,
                    trace=trace,
                    allow_search=args.allow_search,
                )
                if not result["output"]["passed"]:
                    raise SystemExit(1)
            else:
                result["output"] = run_unit(args.kind, args.target, case)
    finally:
        result["models"] = [
            {k: event[k] for k in _MODEL_FIELDS if event.get(k) is not None}
            for event in trace.events
            if event["kind"] == "model"
        ]
        print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
