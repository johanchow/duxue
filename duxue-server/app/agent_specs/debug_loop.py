"""Run one real, detached planning loop. Only reviewed student output may leave it."""

from base64 import b64encode
from pathlib import Path
from time import perf_counter, time_ns
from typing import Literal

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from app.application.agent_entry.role_policy import ALL_ROLES
from app.application.agent_entry.turn_runner import TurnRunner
from app.application.gates.delivery import UNVERIFIED
from app.infrastructure.ai.native_tools import ReadBatch
from app.infrastructure.observability.telemetry import local_agent_tracer


class Expectations(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    delivery: (
        Literal["worksheet", "recall", "direct", "stopped_before_write", "blocked"]
        | None
    ) = None
    coverage: Literal["partial", "full"] | None = None
    skill: str | None = None
    teaching_policy: str | None = None
    required_gates: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    min_checked_rows: int = Field(default=0, ge=0)
    min_batch_size: int = Field(default=0, ge=0)
    max_duration_seconds: float | None = Field(default=None, gt=0)
    max_model_calls: int | None = Field(default=None, gt=0)
    allow_fallback: bool = False


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message: str = Field(min_length=1)
    images: list[str] = Field(default_factory=list, max_length=8)
    previous: dict = Field(default_factory=dict)
    protected_problem: bool = False
    expect: Expectations = Field(default_factory=Expectations)


def _image(root: Path, name: str) -> str:
    path = (root / name).resolve()
    if (
        not path.is_relative_to(root.resolve())
        or not path.is_file()
        or path.stat().st_size > 10_000_000
    ):
        raise ValueError("expected a local image below the case directory, up to 10 MB")
    with Image.open(path) as image:
        mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[
            image.format
        ]
        image.verify()
    return f"data:{mime};base64," + b64encode(path.read_bytes()).decode("ascii")


class Boundary(Exception):
    """Stop before handing control to a domain service or a disallowed tool."""


class ProbeRunner(TurnRunner):
    def __init__(self, ctx, images, report, allow_search):
        super().__init__(ctx)
        # Strip domain command callbacks and storage keys supplied by the adult composer.
        ctx.extras.clear()
        ctx.extras["source_images"] = images
        self.report = report
        self.allowed = {"image.inspect_crop", "math.compute"}
        if allow_search:
            self.allowed.add("web.search")

    def main_step(self, state, **kwargs):
        from app.application.services.workspace.education_workspace import (
            WorksheetSubmissionUnavailable,
        )

        try:
            result = super().main_step(state, **kwargs)
        except WorksheetSubmissionUnavailable:
            self.report["reason_code"] = "worksheet_submission_unavailable"
            raise
        if isinstance(result, ReadBatch):
            self.report["native_batches"].append(
                [call.tool_id for call in result.calls]
            )
        else:
            self.report["teaching_policy"] = result.teaching_policy
            self.report["skill"] = result.skill
        return result

    def run(self, *, planner, **kwargs):
        def guarded(state):
            if state["active_skill"]:
                self.report["skill"] = state["active_skill"]["id"]
                self.report["loaded_skills"] = state["loaded_skills"]
                raise Boundary("stopped_before_write")
            if state["force_respond"]:
                self.report["fallback"] = True
            step = planner(state)
            if step.action == "call_tool":
                calls = (
                    [(call.tool_id, call.arguments) for call in step.calls]
                    if step.calls
                    else [(step.tool_id, step.tool_args)]
                )
                for name, args in calls:
                    spec = self.tools.get_spec(name)
                    if name not in self.allowed or not spec or spec.access != "read":
                        self.report["blocked_tool"] = name
                        raise Boundary("tool_blocked")
                    if name == "image.inspect_crop":
                        ref = str(args.get("image_ref", 0))
                        count = len(self.ctx.extras["source_images"])
                        if ref not in {str(i) for i in range(count)}:
                            raise Boundary("invalid_image_ref")
            return step

        outcome = super().run(planner=guarded, **kwargs)
        if any(tool.status != "ok" for tool in outcome.tool_results):
            self.report["fallback"] = True
        if outcome.degraded:
            self.report["fallback"] = True
        if outcome.status != "completed":
            raise Boundary("loop_failed")
        return outcome


def _turn(role, case, images, report, allow_search):
    from app.application.agent_entry.adult_turn import run_adult_composite_turn
    from app.application.agent_entry.ward_delivery import (
        direct_context_allowed,
        reviewed_direct_answer,
    )
    from app.application.agent_entry.ward_turn import WardReadResults, plan_ward_turn
    from app.application.services.workspace.education_workspace import has_main_agent

    if not has_main_agent():
        raise ValueError("edu.main-agent required")

    def runner(ctx):
        return ProbeRunner(ctx, images, report, allow_search)

    def stop():
        raise Boundary("stopped_before_write")

    keys = [f"local-{i}" for i in range(len(images))]
    common = {
        "owner": "local-debug",
        "previous": case.previous,
        "runner_factory": runner,
    }
    if role != "ward":
        outcome = run_adult_composite_turn(
            **common,
            role=role,
            thread_id="debug",
            message=case.message,
            attachments=keys,
            invoke_domain=stop,
        )
        return "direct", outcome.summary_content

    reads = WardReadResults()
    step = plan_ward_turn(
        **common,
        content=case.message,
        keys=keys,
        preloaded_images=images,
        reads=reads,
    )
    report.update(skill=step.skill, teaching_policy=step.teaching_policy)
    if case.protected_problem or step.action != "respond":
        stop()
    if reads.reviewed_page and step.answer == reads.reviewed_page:
        report["receipt"] = reads.worksheet_counts
        return ("worksheet" if keys else "recall"), reads.reviewed_page
    window = case.previous.get("window", [])
    history = (
        "needed"
        if step.source_image_refs
        or any(row.get("image_refs") or row.get("had_images") for row in window)
        else "none"
    )
    if (
        step.teaching_policy != "standard"
        or not step.answer
        or not direct_context_allowed(
            step, reads, case.message, images, keys, bool(window), history
        )
    ):
        stop()
    return "direct", reviewed_direct_answer(step, reads, case.message, window, keys)


def _check(report, expect, models):
    errors = []
    for key in ("delivery", "skill", "teaching_policy", "coverage"):
        target = getattr(expect, key)
        if target is not None and report.get(key) != target:
            errors.append(key)
    delivery = report["delivery"]
    if (
        delivery not in {"direct", "worksheet", "recall"}
        and delivery != expect.delivery
    ):
        errors.append("unexpected_stop")
    if delivery == "blocked" and not any(
        g["verdict"] == "deny" for g in report["gates"]
    ):
        errors.append("unverified_block")
    if report["fallback"] and not expect.allow_fallback:
        errors.append("fallback")
    if expect.max_model_calls and len(models) > expect.max_model_calls:
        errors.append("max_model_calls")
    if (
        expect.max_duration_seconds
        and report["duration_ms"] > expect.max_duration_seconds * 1000
    ):
        errors.append("max_duration_seconds")
    if any(m.get("finish_reason") == "length" for m in models):
        errors.append("length")
    gates = {g["id"] for g in report["gates"] if g["verdict"] == "allow"}
    tools = {t["id"] for t in report["tools"] if t["status"] == "ok"}
    errors.extend(f"gate:{g}" for g in expect.required_gates if g not in gates)
    errors.extend(f"tool:{t}" for t in expect.required_tools if t not in tools)
    if max(map(len, report["native_batches"]), default=0) < expect.min_batch_size:
        errors.append("min_batch_size")
    if sum((report.get("receipt") or [None, 0, 0])[1:]) < expect.min_checked_rows:
        errors.append("min_checked_rows")
    return errors


def run_loop(role, raw, *, root, trace, allow_search=False):
    if role not in ALL_ROLES:
        raise ValueError("unknown role")
    case = Case.model_validate(raw)
    images = [_image(root, path) for path in case.images]
    report = {
        "role": role,
        "native_batches": [],
        "gates": [],
        "tools": [],
        "fallback": False,
    }
    exporter = InMemorySpanExporter()
    provider = TracerProvider(shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    start_ns = time_ns()
    started = perf_counter()
    first_event = len(trace.events)
    try:
        with local_agent_tracer(provider.get_tracer("duxue.agent")):
            delivery, text = _turn(role, case, images, report, allow_search)
            if not text or text == UNVERIFIED:
                report.update(delivery="blocked", fallback=True)
            else:
                report.update(delivery=delivery, answer=text)
    except Boundary as exc:
        report["delivery"] = str(exc)
    except Exception as exc:  # noqa: BLE001 - redact provider payloads, fail the CLI
        report.update(delivery="error", error=type(exc).__name__)
    finally:
        provider.shutdown()
    report["duration_ms"] = round((perf_counter() - started) * 1000)
    for span in sorted(exporter.get_finished_spans(), key=lambda s: s.start_time):
        attrs = span.attributes
        timing = {
            "start_ms": round((span.start_time - start_ns) / 1e6, 2),
            "duration_ms": round((span.end_time - span.start_time) / 1e6, 2),
        }
        if "agent.gate.verdict" in attrs:
            gate = {
                key: attrs.get("agent.gate." + key)
                for key in ("id", "verdict", "reason_code", "coverage", "checked")
            }
            report["gates"].append({**gate, **timing})
            if gate["coverage"]:
                report["coverage"] = gate["coverage"]
        elif span.name == "agent.tool":
            report["tools"].append(
                {
                    "id": attrs["agent.step"],
                    "status": attrs.get("agent.status"),
                    **timing,
                }
            )
    models = [event for event in trace.events[first_event:] if event["kind"] == "model"]
    if not exporter.get_finished_spans():
        report["error"] = "missing_local_trace"
        report["delivery"] = "error"
    report["model_calls"] = len(models)
    for key in ("tokens_in", "tokens_out", "tokens_reasoning"):
        values = [event.get(key) for event in models]
        report[key] = sum(values) if values and None not in values else None
    report["failures"] = _check(report, case.expect, models)
    report["passed"] = not report["failures"]
    return report
