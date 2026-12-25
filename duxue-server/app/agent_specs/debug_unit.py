"""Run a single education component, read-only tool or student gate on test data."""

import argparse
import json
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

from app.agent_specs.definitions import use_definitions
from app.agent_specs.execution_trace import Recorder

_MODEL_FIELDS = (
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
    if kind == "gate" and target == "delivery.student_text":
        from app.application.gates.delivery import approved_text

        return {
            "allowed": approved_text(
                case["answer"], case["question"], case.get("window", [])
            )
        }
    if kind == "gate" and target == "delivery.worksheet":
        from app.agent_specs.worksheet_review import ArithmeticPage, MixedPage
        from app.application.services.tutoring.worksheet_delivery import review_page
        from app.bootstrap.math_engine import math_engine
        from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

        schema = MixedPage if "responses" in case["page"] else ArithmeticPage
        receipt = []
        text = review_page(
            schema.model_validate(case["page"]),
            image=case["image"],
            question=case["question"],
            previous={},
            engine=math_engine(),
            judge=QwenLeakJudge(bounded_review=True),
            receipt=receipt,
        )
        return {"allowed": bool(text), "receipt": receipt, "text": text}
    raise ValueError("unknown debug target")


def main():
    from app.agent_specs.release_runtime import WorkingDraftRuntime, configured_runtime

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("component", "tool", "gate"))
    parser.add_argument("target")
    parser.add_argument("case", type=Path)
    parser.add_argument(
        "--snapshot",
        type=Path,
        help="Use a verified local export, without contacting Admin",
    )
    args = parser.parse_args()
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
