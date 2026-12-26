"""Privacy-safe OpenTelemetry bootstrap and Duxue business telemetry.

Grafana is for operational health and debugging, never the system of record for
children's conversations.  Explicit Companion/LLM/tool spans also carry their
input and output for Langfuse Session replay and product diagnostics.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from functools import wraps
from pathlib import Path
from time import perf_counter
from typing import Any

from opentelemetry import metrics, trace
from pydantic import BaseModel

from app.agent_specs.execution_trace import materials_private

_configured = False
_lock = threading.Lock()
_audit_logger = logging.getLogger("duxue.agent.audit")
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<!\d)1\d{10}(?!\d)")
_thread_id: ContextVar[str | None] = ContextVar("duxue_thread_id", default=None)
_run_id: ContextVar[str | None] = ContextVar("duxue_run_id", default=None)
_agent_parent_span: ContextVar[Any] = ContextVar("duxue_agent_parent_span", default=None)
_agent_turn_span: ContextVar[trace.Span | None] = ContextVar("duxue_agent_turn_span", default=None)
_pending_subgoal: ContextVar[dict[str, Any] | None] = ContextVar("duxue_pending_subgoal", default=None)
_MODEL_PHASE_NAMES = {
    "tutor_feedback": "tutoring.feedback.generate",
    "tutor_worksheet_rows": "tutoring.worksheet.verify_rows",
    "tutor_evidence_review": "tutoring.image_review.verify",
}
_LANGFUSE_SPANS = frozenset({
    "agent.turn", "agent.route", "agent.workflow", "agent.node", "agent.skill",
    "agent.tool", "agent.check", "agent.policy", "llm.request", "agent.execution",
    *_MODEL_PHASE_NAMES.values(),
})
# These attributes are generated from code-owned enums/counters. Never export
# arbitrary event payloads from an application span to Langfuse.
_LANGFUSE_EVENT_KEYS = frozenset({
    "agent.type", "agent.run_id", "agent.thread_id", "agent.target", "agent.mode",
    "agent.skill_id", "agent.tool_id", "agent.role",
    "agent.route_reason", "agent.status", "agent.duration_ms", "agent.fallback",
    "input.length", "llm.operation", "llm.model", "ai.component_id",
    "ai.component_version", "output.length", "tutor.act", "tutor.relation",
    "tutor.topic", "tutor.depth", "tutor.student_move", "tutor.leak_retried",
    "tutor.outcome", "tutor.visual.kind", "tutor.visual.dropped",
    "tutor.visual.reason", "tutor.shape.flags", "tutor.candidate.error_type",
    "tutor.candidate.field", "tutor.candidate.retrying", "tutor.fact_gate.outcome",
    "tutor.leak.reason", "http.status_code",
})


def _sdk_disabled() -> bool:
    return os.getenv("OTEL_SDK_DISABLED", "false").lower() in {"1", "true", "yes"}


def _otlp_signal_enabled(signal_env: str) -> bool:
    return (not _sdk_disabled()) and bool(
        os.getenv(signal_env) or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    )


def _grafana_enabled() -> bool:
    return (
        _otlp_signal_enabled("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
        or _otlp_signal_enabled("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")
        or _otlp_signal_enabled("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT")
    )


def _langfuse_enabled() -> bool:
    """Whether the optional, in-process Langfuse exporter is configured."""
    return (
        os.getenv("LANGFUSE_ENABLED", "false").lower() in {"1", "true", "yes"}
        and bool(os.getenv("LANGFUSE_PUBLIC_KEY"))
        and bool(os.getenv("LANGFUSE_SECRET_KEY"))
        and not _sdk_disabled()
    )


def _should_export_to_langfuse(span: Any) -> bool:
    """Export only application spans whose payloads are controlled here."""
    scope = getattr(getattr(span, "instrumentation_scope", None), "name", None)
    return (span.name in {"llm.request", *_MODEL_PHASE_NAMES.values()} and scope == "duxue.model") or (
        span.name in _LANGFUSE_SPANS - {"llm.request"} and scope == "duxue.agent"
    )


def _component_resource(component: str):
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource

    return Resource.create({
        SERVICE_NAME: os.getenv("OTEL_SERVICE_NAME", "duxue-server"),
        "service.component": component,
        "deployment.environment.name": os.getenv("APP_ENV", "development"),
    })


class _TraceContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        span_context = trace.get_current_span().get_span_context()
        record.trace_id = format(span_context.trace_id, "032x") if span_context.is_valid else ""
        record.span_id = format(span_context.span_id, "016x") if span_context.is_valid else ""
        return True


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": getattr(record, "trace_id", ""),
            "span_id": getattr(record, "span_id", ""),
        }
        if hasattr(record, "telemetry"):
            payload["telemetry"] = record.telemetry
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_observability(*, component: str, app=None, engine=None) -> bool:
    """Configure OTLP once per process; return false when export is disabled.

    Reads standard ``OTEL_EXPORTER_OTLP_*`` variables, including per-signal
    endpoints (e.g. Aliyun SLS logs + ARMS traces) as well as a single unified
    gateway endpoint (e.g. Grafana Cloud). Langfuse is an optional second span
    processor and never receives OTLP logs or metrics.
    """
    global _configured
    traces_enabled = _otlp_signal_enabled("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    metrics_enabled = _otlp_signal_enabled("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")
    logs_enabled = _otlp_signal_enabled("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT")
    langfuse_enabled = _langfuse_enabled()
    if not (traces_enabled or metrics_enabled or logs_enabled or langfuse_enabled):
        return False
    with _lock:
        if _configured:
            return True
        resource = _component_resource(component)
        from opentelemetry import _logs
        from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
            OTLPMetricExporter,
        )
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.instrumentation.logging.handler import LoggingHandler
        from opentelemetry.sdk._logs import LoggerProvider
        from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        tracer_provider = TracerProvider(resource=resource)
        if traces_enabled:
            tracer_provider.add_span_processor(BatchSpanProcessor(_GrafanaSpanExporter(OTLPSpanExporter())))
        trace.set_tracer_provider(tracer_provider)
        if langfuse_enabled:
            # Langfuse registers on the already-configured global provider.
            # Its callback is a strict allow-list; see _should_export_to_langfuse.
            from langfuse import Langfuse
            Langfuse(
                public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
                secret_key=os.environ["LANGFUSE_SECRET_KEY"],
                base_url=os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"),
                should_export_span=_should_export_to_langfuse,
            )
        if metrics_enabled:
            metrics.set_meter_provider(MeterProvider(
                metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())], resource=resource,
            ))
        _register_runtime_gauges(component)

        logger_provider = None
        if logs_enabled:
            logger_provider = LoggerProvider(resource=resource)
            logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
            _logs.set_logger_provider(logger_provider)

        # OTEL logs are still evolving in Python.  Keep stdout JSON as the
        # dependable container log path, with trace/span IDs for Loki derived
        # fields; OTLP traces and metrics use the configured exporter above.
        root = logging.getLogger()
        if not any(getattr(handler, "_duxue_otel", False) for handler in root.handlers):
            handler = logging.StreamHandler()
            handler._duxue_otel = True  # type: ignore[attr-defined]
            handler.addFilter(_TraceContextFilter())
            handler.setFormatter(_JsonFormatter())
            root.addHandler(handler)
            if logger_provider is not None:
                otel_handler = LoggingHandler(level=logging.NOTSET, logger_provider=logger_provider)
                otel_handler._duxue_otel_logs = True  # type: ignore[attr-defined]
                root.addHandler(otel_handler)
            root.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())

        _instrument(component=component, app=app, engine=engine)
        _configured = True
    return True


def _register_runtime_gauges(component: str) -> None:
    """Poll the two durable health sources at export time, not per request."""
    meter = metrics.get_meter("duxue.runtime")
    if component == "api":
        meter.create_observable_gauge(
            "duxue.device.online",
            callbacks=[_observe_online_devices],
            unit="1",
            description="Devices whose last heartbeat is currently online in the database.",
        )
        # Measure from the API so a stalled or missing consumer cannot hide a backlog.
        meter.create_observable_gauge(
            "duxue.celery.queue.depth",
            callbacks=[_observe_celery_queue],
            unit="1",
            description="Pending Redis messages by queue, excluding reserved and active tasks.",
        )


def _observe_online_devices(_options):
    from sqlalchemy import func
    from sqlalchemy.exc import SQLAlchemyError

    from app.infrastructure.persistence.database import SessionLocal
    from app.infrastructure.persistence.models import Device

    try:
        with SessionLocal() as db:
            count = db.query(func.count(Device.id)).filter(Device.status == "online").scalar() or 0
        return [metrics.Observation(count)]
    except SQLAlchemyError:
        return []


def _observe_celery_queue(_options):
    import redis
    from kombu.transport.redis import Channel
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    from app.bootstrap.settings import settings

    try:
        queues = ("celery", "solving")
        with redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=1, socket_timeout=1,
            retry=Retry(NoBackoff(), 0),
        ) as client:
            pipe = client.pipeline(transaction=False)
            for queue in queues:
                for priority in Channel.priority_steps:
                    suffix = f"{Channel.sep}{priority}" if priority else ""
                    pipe.llen(settings.redis_key_prefix + queue + suffix)
            depths = pipe.execute()
            size = len(Channel.priority_steps)
            return [
                metrics.Observation(sum(depths[i * size:(i + 1) * size]), _queue_attrs(queue))
                for i, queue in enumerate(queues)
            ]
    except (redis.RedisError, OSError):
        return []


def _instrument(*, component: str, app=None, engine=None) -> None:
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        FastAPIInstrumentor.instrument_app(app, excluded_urls="health")
    if engine is not None:
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        SQLAlchemyInstrumentor().instrument(engine=engine)
    if component in {"worker", "solving-worker", "beat"}:
        from opentelemetry.instrumentation.celery import CeleryInstrumentor
        CeleryInstrumentor().instrument()
    try:
        from opentelemetry.instrumentation.redis import RedisInstrumentor
        RedisInstrumentor().instrument()
    except Exception:  # noqa: BLE001 - optional instrumentation must not prevent startup
        logging.getLogger(__name__).warning("Redis instrumentation unavailable")
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        HTTPXClientInstrumentor().instrument()
    except ImportError:
        # The package is a production requirement.  This keeps an older local
        # virtualenv usable until dependencies are refreshed.
        pass


def _meter():
    return metrics.get_meter("duxue.observability")


_agent_turns = _meter().create_counter("duxue.agent.turns", unit="1")
_agent_routes = _meter().create_counter("duxue.agent.routes", unit="1")
_agent_duration = _meter().create_histogram("duxue.agent.run.duration", unit="ms")
_llm_requests = _meter().create_counter("duxue.llm.requests", unit="1")
_llm_outcomes = _meter().create_counter("duxue.llm.outcomes", unit="1")
_llm_duration = _meter().create_histogram("duxue.llm.duration", unit="ms")
_llm_tokens = _meter().create_counter("duxue.llm.tokens", unit="1")
_llm_fallbacks = _meter().create_counter("duxue.llm.fallbacks", unit="1")
_vlm_frames = _meter().create_counter("duxue.vlm.frames.analyzed", unit="1")
_batch_fallbacks = _meter().create_counter("duxue.batch.fallbacks", unit="1")
_batch_total = _meter().create_counter("duxue.batch.total", unit="1")
_frames = _meter().create_counter("duxue.capture.frames", unit="1")
_celery_tasks = _meter().create_counter("duxue.celery.tasks", unit="1")
_celery_duration = _meter().create_histogram("duxue.celery.task.duration", unit="ms")
_celery_wait = _meter().create_histogram("duxue.celery.queue.wait", unit="ms")
_asr_sessions = _meter().create_counter("duxue.asr.sessions", unit="1")


def _summary(value: str | None) -> dict[str, Any]:
    text = value or ""
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "length": len(text)}


def _attrs(**attrs: Any) -> dict[str, Any]:
    return {key: value for key, value in attrs.items() if value is not None}


def _langfuse_payload(value: Any) -> str:
    """Serialize the model payload; Langfuse uploads image data URIs as Media."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _grafana_span_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """Keep image bytes out of the shared Grafana OTLP exporter."""
    def without_image_bytes(item: Any) -> Any:
        if isinstance(item, dict):
            return {
                key: "[image omitted]" if key == "image_url" and (
                    isinstance(child, str) and child.startswith("data:image/")
                    or isinstance(child, dict) and str(child.get("url", "")).startswith("data:image/")
                ) else without_image_bytes(child)
                for key, child in item.items()
            }
        if isinstance(item, list):
            return [without_image_bytes(child) for child in item]
        return item

    cleaned = dict(attributes)
    for key in ("langfuse.observation.input", "langfuse.observation.output"):
        value = cleaned.get(key)
        if not isinstance(value, str) or "data:image/" not in value:
            continue
        try:
            parsed = json.loads(value)
        except ValueError:
            continue
        cleaned[key] = json.dumps(without_image_bytes(parsed), ensure_ascii=False, default=str)
    return cleaned


class _GrafanaSpanExporter:
    """Forward spans to OTLP after removing embedded image bytes."""

    def __init__(self, exporter: Any) -> None:
        self._exporter = exporter

    def export(self, spans: Any) -> Any:
        from opentelemetry.sdk.trace import ReadableSpan

        cleaned = []
        for span in spans:
            attributes = _grafana_span_attributes(dict(span.attributes or {}))
            if attributes == span.attributes:
                cleaned.append(span)
                continue
            cleaned.append(ReadableSpan(
                name=span.name, context=span.context, parent=span.parent,
                resource=span.resource, attributes=attributes, events=span.events,
                links=span.links, kind=span.kind,
                instrumentation_scope=span.instrumentation_scope,
                status=span.status, start_time=span.start_time, end_time=span.end_time,
            ))
        return self._exporter.export(cleaned)

    def shutdown(self) -> None:
        self._exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)


def set_observation_payload(span: Any, *, input: Any = None, output: Any = None) -> None:
    """Set Langfuse's input/output on an explicitly created business span."""
    if materials_private():
        return
    from app.agent_specs.execution_trace import observe_payload
    observe_payload(span, input=input, output=output)
    if input is not None:
        span.set_attribute("langfuse.observation.input", _langfuse_payload(input))
    if output is not None:
        span.set_attribute("langfuse.observation.output", _langfuse_payload(output))


def _node_payload(value: Any, depth: int = 0) -> Any:
    """Project node arguments without serializing services, sessions or model clients."""
    if depth > 8:
        return {"type": type(value).__name__}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, BaseModel):
        return _node_payload(value.model_dump(mode="json"), depth + 1)
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _node_payload(getattr(value, field.name), depth + 1)
                for field in fields(value)}
    if isinstance(value, dict):
        return {str(key): _node_payload(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_node_payload(item, depth + 1) for item in value]
    return {"type": type(value).__name__}


def _span_event(name: str, attributes: dict[str, Any]) -> None:
    span = trace.get_current_span()
    if span.is_recording():
        if getattr(span, "name", None) in _LANGFUSE_SPANS:
            attributes = {key: value for key, value in attributes.items() if key in _LANGFUSE_EVENT_KEYS}
        span.add_event(name, attributes=attributes)


def _unit_attrs(*, kind: str, kind_id: str, kind_version: str | None = None,
                workflow_id: str | None = None, workflow_version: str | None = None,
                node_id: str | None = None, component_id: str | None = None) -> dict[str, str]:
    """Identity a Langfuse observation can be filtered by.

    ``kind`` / ``kind_id`` name the configured object. ``workflow_id`` / ``node_id``
    name where that object ran. A Gate node id is not the Gate's definition id.
    """
    return _attrs(**{
        "agent.unit.kind": kind,
        "agent.unit.id": kind_id,
        "agent.unit.version": kind_version,
        "agent.workflow.id": workflow_id,
        "agent.workflow.version": workflow_version,
        "agent.node_id": node_id,
        "ai.component_id": component_id,
        "langfuse.observation.metadata.kind": kind,
        "langfuse.observation.metadata.kind_id": kind_id,
        "langfuse.observation.metadata.kind_version": kind_version,
        "langfuse.observation.metadata.workflow_id": workflow_id,
        "langfuse.observation.metadata.node_id": node_id,
        "langfuse.observation.metadata.component_id": component_id,
    })


def _step_unit_attrs(identity: Any) -> dict[str, str]:
    return _unit_attrs(
        kind=identity.unit_kind, kind_id=identity.unit_id, kind_version=identity.unit_version,
        workflow_id=identity.owner, workflow_version=identity.version, node_id=identity.node_id,
    )


def _workflow_unit_attrs(workflow: Any) -> dict[str, str]:
    return _unit_attrs(
        kind="workflow", kind_id=workflow.id, kind_version=workflow.version,
        workflow_id=workflow.id, workflow_version=workflow.version, node_id=workflow.entry,
    )


def _agent_context_attrs() -> dict[str, str]:
    thread_id, run_id = _thread_id.get(), _run_id.get()
    return _attrs(**{
        "langfuse.session.id": thread_id,
        "langfuse.trace.metadata.thread_id": thread_id,
        "langfuse.trace.metadata.run_id": run_id,
        "langfuse.observation.metadata.run_id": run_id,
        "agent.thread_id": thread_id,
        "agent.run_id": run_id,
    })


def set_agent_context(*, thread_id: str | None = None, run_id: str | None = None) -> None:
    """Bind IDs after routing; the current turn span stays open across the turn."""
    if thread_id is not None:
        _thread_id.set(thread_id)
    if run_id is not None:
        _run_id.set(run_id)
    span = trace.get_current_span()
    if span.is_recording():
        for key, value in _agent_context_attrs().items():
            span.set_attribute(key, value)


@contextmanager
def bind_agent_context(*, thread_id: str | None = None, run_id: str | None = None) -> Iterator[None]:
    """Bind thread_id/run_id for the duration of a span and restore previous values on exit."""
    thread_token = _thread_id.set(thread_id) if thread_id is not None else None
    run_token = _run_id.set(run_id) if run_id is not None else None
    try:
        yield
    finally:
        if run_token is not None:
            _run_id.reset(run_token)
        if thread_token is not None:
            _thread_id.reset(thread_token)


@contextmanager
def child_workflow_span(name: str, *, thread_id: str | None = None, **attributes: Any) -> Iterator[Any]:
    """Child workflow span inside an existing turn/skill trace (never creates a second root turn)."""
    with bind_agent_context(thread_id=thread_id), trace.get_tracer("duxue.agent").start_as_current_span(
        "agent.workflow",
        attributes={
            **_agent_context_attrs(),
            "agent.step": name,
            "agent.unit.kind": "workflow",
            "agent.unit.id": name,
            "langfuse.observation.metadata.step": name,
            "langfuse.observation.metadata.kind": "workflow",
            "langfuse.observation.metadata.kind_id": name,
            "langfuse.observation.type": "chain",
            **_attrs(**attributes),
        },
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        from app.agent_specs.execution_trace import Recorder, recorder
        current = recorder()
        recording = Recorder() if current is None and span.is_recording() and _langfuse_enabled() else None
        from contextlib import nullcontext
        with recording.capture() if recording else nullcontext():
            try:
                yield span
            finally:
                if recording and recording.events:
                    with trace.get_tracer("duxue.agent").start_as_current_span(
                        "agent.execution",
                        attributes={"langfuse.observation.type": "span", **_agent_context_attrs()},
                        record_exception=False,
                        set_status_on_exception=False,
                    ) as evidence_span:
                        set_observation_payload(evidence_span, output=recording.document())


@contextmanager
def agent_turn_span() -> Iterator[None]:
    from app.agent_specs.catalog import load_catalog
    companion = load_catalog().spec("companion")
    thread_token, run_token = _thread_id.set(None), _run_id.set(None)
    subgoal_token = _pending_subgoal.set(None)
    parent_token = _agent_parent_span.set(trace.get_current_span())
    try:
        with trace.get_tracer("duxue.agent").start_as_current_span(
            "agent.turn", attributes={"langfuse.observation.type": "agent", "langfuse.trace.name": "companion.turn",
                                      **_workflow_unit_attrs(companion)},
            record_exception=False, set_status_on_exception=False,
        ) as turn_span:
            from app.agent_specs.execution_trace import Recorder, recorder
            current = recorder()
            recording = Recorder() if current is None and turn_span.is_recording() and _langfuse_enabled() else None
            from contextlib import nullcontext
            with recording.capture() if recording else nullcontext():
                turn_token = _agent_turn_span.set(turn_span)
                try:
                    yield
                finally:
                    _agent_turn_span.reset(turn_token)
                    if recording and recording.events:
                        with trace.get_tracer("duxue.agent").start_as_current_span(
                            "agent.execution", attributes={"langfuse.observation.type": "span", **_agent_context_attrs()},
                            record_exception=False, set_status_on_exception=False,
                        ) as evidence_span:
                            set_observation_payload(evidence_span, output=recording.document())
    finally:
        _agent_parent_span.reset(parent_token)
        _pending_subgoal.reset(subgoal_token)
        _run_id.reset(run_token)
        _thread_id.reset(thread_token)


def trace_agent_turn(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with agent_turn_span():
            return function(*args, **kwargs)
    return wrapped


@contextmanager
def agent_infra_span(name: str, **attributes: Any) -> Iterator[Any]:
    """Infrastructure/persistence timing span inside an agent turn without requiring catalog registration."""
    with trace.get_tracer("duxue.agent").start_as_current_span(
        name,
        attributes={
            **_agent_context_attrs(),
            "langfuse.observation.type": "span",
            **_attrs(**attributes),
        },
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        yield span


@contextmanager
def workflow_node_span(
    *,
    workflow_id: str,
    workflow_version: str | None = None,
    node_id: str,
    node_kind: str,
    unit_id: str,
    **attributes: Any,
) -> Iterator[Any]:
    """Emit a Langfuse-visible node or guardrail span for declarative workflow steps."""
    is_gate = node_kind == "gate"
    span_name = "agent.check" if is_gate else "agent.node"
    obs_type = "guardrail" if is_gate else ("chain" if node_kind == "agent" else "span")
    with trace.get_tracer("duxue.agent").start_as_current_span(
        span_name,
        attributes={
            **_agent_context_attrs(),
            "agent.step": node_id,
            **_unit_attrs(
                kind=node_kind,
                kind_id=unit_id,
                workflow_id=workflow_id,
                workflow_version=workflow_version,
                node_id=node_id,
            ),
            "langfuse.observation.metadata.step": node_id,
            "langfuse.observation.type": obs_type,
            **_attrs(**attributes),
        },
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        yield span


def mark_check_denied(span: Any, *, reason_code: str, output: Any = None) -> None:
    """Highlight a denied guardrail span as ERROR in Langfuse without failing the root span."""
    if span is None or not span.is_recording():
        return
    span.set_attribute("agent.check.result", "denied")
    span.set_attribute("langfuse.observation.level", "ERROR")
    span.set_attribute("langfuse.observation.status_message", reason_code)
    span.set_status(trace.Status(trace.StatusCode.ERROR, reason_code))
    if output is not None:
        set_observation_payload(span, output=output)


@contextmanager
def agent_step_span(kind: str, name: str, **attributes: Any) -> Iterator[Any]:
    """A named Agent step; callers attach reviewed input/output payloads."""
    if kind not in {"route", "node", "skill", "tool", "check"}:
        raise ValueError("unknown agent step kind")
    from app.agent_specs.catalog import load_catalog

    identity = load_catalog().step(kind, name)
    with trace.get_tracer("duxue.agent").start_as_current_span(
        f"agent.{kind}",
        attributes={**_agent_context_attrs(), "agent.step": name,
                    **_step_unit_attrs(identity),
                    "langfuse.observation.metadata.step": name,
                    "langfuse.observation.type": {"route": "span", "node": "chain", "tool": "tool", "check": "guardrail"}[kind],
                    **_attrs(**attributes)},
        record_exception=False, set_status_on_exception=False,
    ) as span:
        from app.agent_specs.execution_trace import observe_span
        with observe_span(identity, span):
            try:
                yield span
            except Exception as error:
                if "langfuse.observation.output" not in (getattr(span, "attributes", None) or {}):
                    set_observation_payload(span, output={"error_type": type(error).__name__})
                raise
            finally:
                if kind == "check" and "agent.gate.verdict" not in (getattr(span, "attributes", None) or {}):
                    attrs = getattr(span, "attributes", None) or {}
                    result = attrs.get("agent.check.result", "unknown")
                    span.set_attribute("langfuse.observation.metadata.verdict", result)
                    reason = attrs.get("tutor.failure") or attrs.get("tutor.leak.reason")
                    if reason:
                        span.set_attribute("langfuse.observation.metadata.reason_code", reason)


_local_agent_tracer: ContextVar[trace.Tracer | None] = ContextVar("local_agent_tracer", default=None)


@contextmanager
def local_agent_tracer(tracer: trace.Tracer):
    """Scope CLI span collection to this invocation and its copied read contexts."""
    token = _local_agent_tracer.set(tracer)
    try:
        yield
    finally:
        _local_agent_tracer.reset(token)


@contextmanager
def edu_agent_span(kind: str, name: str, **attributes: Any) -> Iterator[Any]:
    """Structured span for EduAgentOrchestrator (turn/skill/tool/check) exported to Langfuse."""
    obs_types = {"policy": "span", "turn": "chain", "node": "chain", "skill": "chain", "tool": "tool", "check": "guardrail"}
    if kind not in obs_types:
        raise ValueError("unknown edu agent span kind")
    tracer = _local_agent_tracer.get() or trace.get_tracer("duxue.agent")
    with tracer.start_as_current_span(
        f"agent.{kind}",
        attributes={
            **_agent_context_attrs(),
            "agent.step": name,
            "agent.unit.kind": kind,
            "agent.unit.id": name,
            "langfuse.observation.metadata.step": name,
            "langfuse.observation.metadata.kind": kind,
            "langfuse.observation.metadata.kind_id": name,
            "langfuse.observation.type": obs_types[kind],
            **_attrs(**attributes),
        },
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as error:
            if "langfuse.observation.output" not in (getattr(span, "attributes", None) or {}):
                set_observation_payload(span, output={"error_type": type(error).__name__})
            raise
        finally:
            if kind == "tool":
                attrs = getattr(span, "attributes", None) or {}
                for key in ("status", "error_code"):
                    if value := attrs.get(f"agent.{key}"):
                        span.set_attribute(f"langfuse.observation.metadata.{key}", value)


def traced_agent_node(name: str):
    """Trace a code-owned graph node, including its interrupt/resume passes."""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with agent_step_span("node", name) as span:
                bound = inspect.signature(function).bind(*args, **kwargs)
                set_observation_payload(span, input={
                    key: _node_payload(value) for key, value in bound.arguments.items()
                    if key != "self"
                })
                try:
                    result = function(*args, **kwargs)
                except Exception as error:
                    set_observation_payload(span, output={"error_type": type(error).__name__})
                    raise
                if "langfuse.observation.output" not in (getattr(span, "attributes", None) or {}):
                    set_observation_payload(span, output=_node_payload(result) if result is not None else {"result": None})
                return result
        return wrapped
    return decorate


_INPUT_TEXT_LIMIT = 2000


def _scrub(value: str) -> str:
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", value))


def record_agent_input(*, agent_type: str, run_id: str | None, thread_id: str | None,
                       content: str, images: list[str | None] | None = None) -> None:
    """Record the Ward's sentence.

    The text itself goes to Grafana (span event and the stdout JSON log that Loki ingests) and to the
    local audit file, so a trace can be read as a question and an answer.  Emails and mainland phone
    numbers are masked first; the text is capped. Langfuse receives attached
    images through its Media extraction path.
    """
    if materials_private():
        content, images = "[private materials]", None
    summary = _summary(content)
    span = trace.get_current_span()
    if span.is_recording() and getattr(span, "name", None) == "agent.turn":
        payload: Any = content
        if images:
            payload = {"role": "user", "content": [
                {"type": "text", "text": content},
                *({"type": "image_url", "image_url": {"url": url}} for url in images if url),
            ]}
        set_observation_payload(span, input=payload)
    attrs = _attrs(**{"agent.type": agent_type, "agent.run_id": run_id, "agent.thread_id": thread_id, "input.length": summary["length"]})
    shown = {**attrs, "input.text": _scrub(content)[:_INPUT_TEXT_LIMIT]}
    _span_event("agent.turn.received", shown)
    # Keep the existing rich Grafana trace on the HTTP parent, which the
    # Langfuse processor excludes. The exported Agent turn sees safe fields.
    parent = _agent_parent_span.get()
    if parent is not None and parent.is_recording() and getattr(parent, "name", None) not in _LANGFUSE_SPANS:
        parent.add_event("agent.turn.received", attributes=shown)
    _audit_logger.info("agent.turn.received", extra={"telemetry": {**shown, "input.sha256": summary["sha256"]}})
    _write_debug_audit("input", {**attrs, "input": summary}, content)


def record_agent_output(content: str) -> None:
    """Attach the shown reply to the Companion turn even inside a child span."""
    if materials_private():
        content = "[private materials]"
    span = _agent_turn_span.get()
    if span is not None and span.is_recording():
        set_observation_payload(span, output=content)
    _audit_logger.info("agent.turn.output", extra={"telemetry": {
        **_attrs(**{"agent.thread_id": _thread_id.get(), "agent.run_id": _run_id.get()}),
        "shown": content,
    }})


def stage_tutor_subgoal_transition(*, problem_id: str, turn_id: str,
                                   previous: str | None, candidate: str | None,
                                   applied: str | None) -> None:
    """Capture the candidate and policy result; log it only after the transaction commits."""
    transition = {
        "tutor.problem_id": problem_id, "tutor.turn_id": turn_id,
        "previous_subgoal": previous, "candidate_next_subgoal": candidate,
        "active_subgoal": applied, "subgoal_changed": previous != applied,
    }
    _pending_subgoal.set(transition)
    span = trace.get_current_span()
    if span.is_recording() and getattr(span, "name", None) == "agent.node":
        set_observation_payload(span,
            input={"previous_subgoal": previous, "candidate_next_subgoal": candidate},
            output={"active_subgoal": applied, "subgoal_changed": previous != applied})


def record_tutor_subgoal_committed() -> None:
    """Emit the staged tutoring state only after the owning database commit succeeds."""
    transition = _pending_subgoal.get()
    if transition is None:
        return
    _pending_subgoal.set(None)
    _audit_logger.info("tutor.subgoal.committed", extra={"telemetry": {
        **_attrs(**{"agent.thread_id": _thread_id.get(), "agent.run_id": _run_id.get()}),
        **transition,
    }})


def record_tutor_turn_result(
    *, act: str | None, relation: str | None, topic: str | None = None, depth: str | None = None,
    student_move: str | None = None, leak_retried: bool = False, outcome: str, reason: str | None, shown: str,
    visual_kind: str | None = None, visual_dropped: str | None = None, shape_flags: list[str] | None = None,
) -> None:
    """What the Ward actually saw and why: the join between the question and the model's labels.

    ``outcome`` is ``shown`` | ``fallback`` | ``blocked``; ``reason`` is the failed exit check, if any.
    The shown text goes only to the local audit file; Grafana gets the categories.
    """
    attrs = _attrs(**{
        "tutor.act": act, "tutor.relation": relation, "tutor.topic": topic, "tutor.depth": depth,
        "tutor.student_move": student_move, "tutor.leak_retried": leak_retried or None,
        "tutor.outcome": outcome, "tutor.reason": reason,
        "tutor.visual.kind": visual_kind, "tutor.visual.dropped": visual_dropped,
        "tutor.shape.flags": ",".join(shape_flags or []) or None,
    })
    with agent_step_span("node", "tutoring.result") as result_span:
        set_observation_payload(result_span, input={
            "act": act, "relation": relation, "topic": topic, "depth": depth,
            "student_move": student_move, "leak_retried": leak_retried,
            "visual_kind": visual_kind, "shape_flags": shape_flags or [],
        }, output={"outcome": outcome, "reason": reason, "shown": shown,
                   "visual_dropped": visual_dropped})
        result_span.set_attribute("tutor.outcome", outcome)
        if visual_kind:
            result_span.set_attribute("tutor.visual.kind", visual_kind)
        if visual_dropped:
            result_span.set_attribute("tutor.visual.dropped", visual_dropped)
    from app.agent_specs.execution_trace import transition
    transition("tutoring", "tutoring.result", "END")
    _span_event("tutor.turn.result", attrs)
    _audit_logger.info("tutor.turn.result", extra={"telemetry": attrs})
    _write_debug_audit("turn_result", attrs, shown)


def record_agent_route(*, target: str, mode: str, reason: str) -> None:
    attrs = {"agent.target": target, "agent.mode": mode, "agent.route_reason": reason}
    _agent_routes.add(1, attributes={"agent.target": target, "agent.mode": mode})
    _span_event("agent.route.decided", attrs)


def record_agent_outcome(*, agent_type: str, status: str, duration_ms: int, fallback: bool = False) -> None:
    attrs = {"agent.type": agent_type, "agent.status": status}
    _agent_turns.add(1, attributes=attrs)
    _agent_duration.record(duration_ms, attributes=attrs)
    _span_event("agent.workflow.completed", {**attrs, "agent.duration_ms": duration_ms, "agent.fallback": fallback})


def record_companion_rejection(*, code: str, status_code: int, has_thread: bool,
                               has_structured_command: bool) -> None:
    """Audit a rejected companion turn without recording Ward text or IDs."""
    attrs = {
        "companion.rejection_code": code,
        "http.status_code": status_code,
        "companion.has_thread": has_thread,
        "companion.has_structured_command": has_structured_command,
    }
    _span_event("companion.turn.rejected", attrs)
    _audit_logger.warning("companion.turn.rejected", extra={"telemetry": attrs})


_CLOCK_VALUE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?$")










@contextmanager
def agent_workflow_span(*, agent_type: str, run_id: str, thread_id: str) -> Iterator[Any]:
    from app.agent_specs.catalog import load_catalog
    workflow = load_catalog().spec(agent_type)
    with trace.get_tracer("duxue.agent").start_as_current_span(
        "agent.workflow",
        attributes={**_agent_context_attrs(), "agent.type": agent_type, "agent.run_id": run_id,
                    **_workflow_unit_attrs(workflow),
                    "agent.thread_id": thread_id, "langfuse.session.id": thread_id,
                    "langfuse.observation.type": "agent"},
        record_exception=False, set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as error:
            span.set_attribute("agent.run_status", "failed")
            span.set_attribute("error.type", type(error).__name__)
            if "langfuse.observation.output" not in (getattr(span, "attributes", None) or {}):
                set_observation_payload(span, output={"error_type": type(error).__name__})
            span.set_status(trace.Status(trace.StatusCode.ERROR, type(error).__name__))
            raise


@contextmanager
def model_call_span(*, operation: str, model: str, agent_type: str | None = None,
                    component_id: str | None = None, component_version: str | None = None,
                    prompt_id: str | None = None, model_source: str | None = None,
                    definition_digest: str | None = None,
                    enable_thinking: bool | None = None,
                    thinking_budget: int | None = None,
                    reasoning_effort: str | None = None,
                    thinking_effort: str | None = None,
                    provider: str | None = None, timeout_seconds: float | None = None,
                    max_tokens: int | None = None, temperature: float | None = None,
                    input_payload: Any = None) -> Iterator[dict[str, Any]]:
    started = perf_counter()
    if component_id is not None:
        from app.agent_specs.catalog import load_catalog

        identity = load_catalog().component_identity(component_id)
        workflow_attrs = _unit_attrs(
            kind=identity.unit_kind, kind_id=identity.unit_id, kind_version=identity.unit_version,
            workflow_id=identity.owner, workflow_version=identity.version, node_id=identity.node_id,
            component_id=component_id,
        )
    else:
        workflow_attrs = _unit_attrs(kind="external", kind_id=operation)
    attrs = {**_agent_context_attrs(), **_attrs(**{
        "llm.operation": operation, "llm.model": model, "agent.type": agent_type,
        "ai.component_id": component_id, "ai.component_version": component_version,
        "ai.prompt_id": prompt_id,
        "ai.definition_digest": definition_digest,
        "langfuse.observation.metadata.definition_digest": definition_digest,
        "ai.model_source": model_source,
        "llm.enable_thinking": enable_thinking,
        "llm.thinking_budget": thinking_budget,
        "llm.reasoning_effort": reasoning_effort,
        "llm.thinking_effort": thinking_effort,
        "langfuse.observation.metadata.component": component_id,
        "langfuse.observation.metadata.model_source": model_source,
        "langfuse.observation.metadata.provider": provider,
        "langfuse.observation.metadata.timeout_seconds": timeout_seconds,
        "langfuse.observation.metadata.max_tokens": max_tokens,
        "langfuse.observation.metadata.temperature": temperature,
        "langfuse.observation.metadata.thinking_effort": thinking_effort,
        "langfuse.observation.metadata.enable_thinking": enable_thinking,
        "langfuse.observation.metadata.thinking_budget": thinking_budget,
        "langfuse.observation.metadata.reasoning_effort": reasoning_effort,
        # These are mapping keys, not prompt/completion payloads. Langfuse
        # also exports the controlled Agent spans enclosing this generation.
        "langfuse.observation.type": "generation",
        "langfuse.observation.model.name": model,
    }), **workflow_attrs}
    from app.agent_specs.execution_trace import observe_model
    with trace.get_tracer("duxue.model").start_as_current_span(
        _MODEL_PHASE_NAMES.get(operation, "llm.request"), attributes=attrs,
        record_exception=False, set_status_on_exception=False,
    ) as span, observe_model(component_id, span, input=input_payload, model=model) as model_event:
        if input_payload is not None:
            set_observation_payload(span, input=input_payload)
        result: dict[str, Any] = {
            "result": "success",
            "outcome": "ok",
            "finish_reason": None,
            "stream_completed": None,
            "abrupt_detail": None,
            "tokens_in": None,
            "tokens_out": None,
            "tokens_answer": None,
            "tokens_reasoning": None,
            "provider_request_id": None,
        }
        try:
            yield result
        except Exception as error:
            result["result"] = "error"
            if result["outcome"] == "ok":
                result["outcome"] = "api_error"
            # Exception payloads can include a prompt or provider response.
            span.set_attribute("error.type", type(error).__name__)
            span.set_status(trace.Status(trace.StatusCode.ERROR, type(error).__name__))
            raise
        finally:
            duration_ms = round((perf_counter() - started) * 1000)
            finish_label = result["finish_reason"] if result["finish_reason"] is not None else "none"
            if model_event is not None:
                model_event.update(
                    provider_request_id=result["provider_request_id"],
                    finish_reason=result["finish_reason"],
                    stream_completed=result["stream_completed"],
                    outcome=result["outcome"],
                    abrupt_detail=result["abrupt_detail"],
                    tokens_in=result["tokens_in"],
                    tokens_out=result["tokens_out"],
                    tokens_answer=result["tokens_answer"],
                    tokens_reasoning=result["tokens_reasoning"],
                    enable_thinking=enable_thinking,
                    thinking_budget=thinking_budget,
                    reasoning_effort=reasoning_effort,
                    definition_digest=definition_digest,
                    provider=provider, model_source=model_source,
                    timeout_seconds=timeout_seconds, max_tokens=max_tokens,
                    temperature=temperature, thinking_effort=thinking_effort,
                    component_version=component_version,
                )
            for key in ("first_token_ms", "first_content_ms", "http_attempts", "response_headers_ms",
                        "remaining_budget_ms", "read_timeout_seconds"):
                if result.get(key) is not None:
                    span.set_attribute(f"llm.{key}", result[key])
                    if model_event is not None:
                        model_event[key] = result[key]
            attrs_with_result = {**attrs, "llm.result": result["result"]}
            _llm_requests.add(1, attributes=attrs_with_result)
            _llm_outcomes.add(
                1,
                attributes={
                    **attrs,
                    "llm.outcome": result["outcome"],
                    "llm.finish_reason": finish_label,
                    "llm.stream_completed": bool(result["stream_completed"]),
                },
            )
            _llm_duration.record(duration_ms, attributes=attrs_with_result)
            if result["tokens_in"] is not None:
                _llm_tokens.add(result["tokens_in"], attributes={**attrs, "llm.direction": "input"})
            if result["tokens_out"] is not None:
                _llm_tokens.add(result["tokens_out"], attributes={**attrs, "llm.direction": "output"})
            if result["tokens_answer"] is not None:
                _llm_tokens.add(result["tokens_answer"], attributes={**attrs, "llm.direction": "answer"})
            if result["tokens_reasoning"] is not None:
                _llm_tokens.add(result["tokens_reasoning"], attributes={**attrs, "llm.direction": "reasoning"})
            for key in (
                "provider_request_id",
                "finish_reason",
                "stream_completed",
                "outcome",
                "abrupt_detail",
                "tokens_in",
                "tokens_out",
                "tokens_answer",
                "tokens_reasoning",
            ):
                if result[key] is not None:
                    span.set_attribute(f"llm.{key}", result[key])
            if result["finish_reason"] is None and result["stream_completed"] is not None:
                span.set_attribute("llm.finish_reason", "none")
            if (
                result["tokens_in"] is not None
                or result["tokens_out"] is not None
                or result["tokens_reasoning"] is not None
            ):
                usage_details: dict[str, int] = {
                    "input": result["tokens_in"] or 0,
                    "output": result["tokens_out"] or 0,
                }
                if result["tokens_answer"] is not None:
                    usage_details["answer"] = result["tokens_answer"]
                if result["tokens_reasoning"] is not None:
                    usage_details["reasoning"] = result["tokens_reasoning"]
                span.set_attribute(
                    "langfuse.observation.usage_details",
                    json.dumps(usage_details),
                )
            span.set_attribute("llm.duration_ms", duration_ms)






def record_model_response(
    *,
    agent_type: str,
    model: str,
    content: str,
    operation: str | None = None,
    component_id: str | None = None,
    component_version: str | None = None,
    provider_request_id: str | None = None,
    finish_reason: str | None = None,
    stream_completed: bool | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    tokens_answer: int | None = None,
    tokens_reasoning: int | None = None,
    outcome: str | None = None,
    abrupt_detail: str | None = None,
    duration_ms: int | None = None,
    first_token_ms: int | None = None,
    first_content_ms: int | None = None,
) -> None:
    """Record one model completion on the active generation and audit sink."""
    summary = _summary(content)
    span = trace.get_current_span()
    from app.agent_specs.execution_trace import recorder
    if span.is_recording() and getattr(span, "name", None) == "llm.request" or recorder() is not None:
        set_observation_payload(span, output=content)
    completion_meta = _attrs(**{
        "llm.provider_request_id": provider_request_id,
        "llm.finish_reason": finish_reason,
        "llm.stream_completed": stream_completed,
        "llm.tokens_in": tokens_in,
        "llm.tokens_out": tokens_out,
        "llm.tokens_answer": tokens_answer,
        "llm.tokens_reasoning": tokens_reasoning,
        "llm.duration_ms": duration_ms,
        "llm.first_token_ms": first_token_ms,
        "llm.first_content_ms": first_content_ms,
        "llm.outcome": outcome,
        "llm.abrupt_detail": abrupt_detail,
    })
    attrs = _attrs(**{
        "agent.type": agent_type,
        "llm.model": model,
        "llm.operation": operation,
        "ai.component_id": component_id,
        "ai.component_version": component_version,
        "output.length": summary["length"],
        "output.sha256": summary["sha256"],
        **completion_meta,
    })
    _span_event("llm.response.validated", attrs)
    _audit_logger.info("llm.response.validated", extra={"telemetry": attrs})
    audit_meta = {
        "agent.type": agent_type,
        "llm.model": model,
        "llm.operation": operation,
        "output": summary,
        **completion_meta,
    }
    _write_debug_audit("output", audit_meta, content)


def record_model_rejection(
    *,
    agent_type: str,
    model: str,
    raw_content: str,
    operation: str | None = None,
    component_id: str | None = None,
    component_version: str | None = None,
    provider_request_id: str | None = None,
    finish_reason: str | None = None,
    stream_completed: bool | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    tokens_answer: int | None = None,
    tokens_reasoning: int | None = None,
    outcome: str | None = None,
    duration_ms: int | None = None,
    first_token_ms: int | None = None,
    first_content_ms: int | None = None,
) -> None:
    """Record a rejected model completion to the audit log and local debug sink."""
    summary = _summary(raw_content)
    meta = _attrs(**{
        "agent.type": agent_type,
        "llm.model": model,
        "llm.operation": operation,
        "ai.component_id": component_id,
        "ai.component_version": component_version,
        "output.length": summary["length"],
        "output.sha256": summary["sha256"],
        "llm.provider_request_id": provider_request_id,
        "llm.finish_reason": finish_reason,
        "llm.stream_completed": stream_completed,
        "llm.tokens_in": tokens_in,
        "llm.tokens_out": tokens_out,
        "llm.tokens_answer": tokens_answer,
        "llm.tokens_reasoning": tokens_reasoning,
        "llm.duration_ms": duration_ms,
        "llm.first_token_ms": first_token_ms,
        "llm.first_content_ms": first_content_ms,
        "llm.outcome": outcome,
    })
    _audit_logger.warning("llm.completion.rejected", extra={"telemetry": meta})
    _write_debug_audit("output_rejected", {**meta, "output": summary}, raw_content)


def record_llm_fallback(*, operation: str, reason: str) -> None:
    _llm_fallbacks.add(1, attributes={"llm.operation": operation, "fallback.reason": reason})
    _span_event("llm.fallback", {"llm.operation": operation, "fallback.reason": reason})


def record_tutor_candidate_rejection(*, error_type: str, field: str, retrying: bool) -> None:
    """Expose schema drift without sending a child's or model's text to Grafana."""
    attrs = {
        "tutor.candidate.error_type": error_type,
        "tutor.candidate.field": field,
        "tutor.candidate.retrying": retrying,
    }
    with agent_step_span("check", "tutoring.candidate_exit") as span:
        set_observation_payload(span, input={"error_type": error_type, "field": field, "retrying": retrying})
        span.set_attribute("agent.check.result", "rejected")
        span.set_attribute("tutor.candidate.error_type", error_type)
        span.set_attribute("tutor.candidate.retrying", retrying)
        set_observation_payload(span, output={"result": "rejected"})
    _span_event("tutor.candidate.rejected", attrs)
    _audit_logger.warning("tutor.candidate.rejected", extra={"telemetry": attrs})


def record_tutor_visual_dropped(*, reason: str) -> None:
    """A dropped `visual` is not a failure: the words are shown. Only the category is recorded."""
    with agent_step_span("check", "tutoring.visual") as span:
        set_observation_payload(span, input={"reason": reason})
        span.set_attribute("agent.check.result", "dropped")
        span.set_attribute("tutor.visual.reason", reason)
        set_observation_payload(span, output={"result": "dropped"})
    _span_event("tutor.visual.dropped", {"tutor.visual.reason": reason})


def record_tutor_shape_lint(*, act: str, flags: list[str]) -> None:
    """Shape lint only observes; it never changes what the Ward sees."""
    _span_event("tutor.shape.lint", {"tutor.act": act, "tutor.shape.flags": ",".join(flags)})


def record_tutor_fact_gate(*, outcome: str) -> None:
    """Short-fact classification; protected text always reaches independent review."""
    _span_event("tutor.fact_gate", {"tutor.fact_gate.outcome": outcome})


def record_tutor_leak_retry(*, reason: str) -> None:
    """The first reply crossed the answer boundary and the model was asked for a hint."""
    _span_event("tutor.leak.retry", {"tutor.leak.reason": reason})


def record_vlm_frames(*, count: int, mode: str) -> None:
    _vlm_frames.add(count, attributes={"vlm.mode": mode})


def record_batch(*, submitted: bool = False, fallback: bool = False) -> None:
    if submitted:
        _batch_total.add(1)
    if fallback:
        _batch_fallbacks.add(1)


def record_frame(*, result: str) -> None:
    _frames.add(1, attributes={"capture.result": result})


def _queue_attrs(queue: str) -> dict[str, str]:
    return {"celery.queue": queue, "celery.environment": os.getenv("APP_ENV", "development")}


def record_celery_wait(*, queue: str, duration_ms: int) -> None:
    _celery_wait.record(duration_ms, attributes=_queue_attrs(queue))


def record_celery_task(*, task: str, result: str, duration_ms: int) -> None:
    attrs = {"celery.task": task, "celery.result": result, "celery.environment": os.getenv("APP_ENV", "development")}
    _celery_tasks.add(1, attributes=attrs)
    _celery_duration.record(duration_ms, attributes=attrs)


def record_asr_session(*, result: str, stage: str, role: str | None = None) -> None:
    """Record only low-cardinality ASR lifecycle data, never audio or tokens."""
    attrs = _attrs(**{"asr.result": result, "asr.stage": stage, "principal.role": role})
    _asr_sessions.add(1, attributes=attrs)
    _span_event("asr.session.completed", attrs)


def _llm_original_sink() -> Path | None:
    """Return the file that keeps full model text outside Grafana.

    Non-production writes by default so a trace_id in the stdout summary can be
    joined to the original completion. Production stays off unless the explicit
    audit switch and path are both set. ``AGENT_DEBUG_AUDIT_ENABLED=false``
    disables the file in every environment.
    """
    flag = os.getenv("AGENT_DEBUG_AUDIT_ENABLED", "").strip().lower()
    if flag in {"0", "false", "no"}:
        return None
    app_env = os.getenv("APP_ENV", "development").lower()
    explicit = flag in {"1", "true", "yes"}
    if app_env == "production" and not explicit:
        return None
    configured = os.getenv("AGENT_DEBUG_AUDIT_PATH", "").strip()
    if configured:
        return Path(configured)
    if app_env == "production":
        _audit_logger.warning("agent.debug_audit.not_configured", extra={"telemetry": {"audit.kind": "output"}})
        return None
    return Path(__file__).resolve().parents[3] / "var" / "agent-llm-audit.jsonl"


def _write_debug_audit(kind: str, metadata: dict[str, Any], value: str) -> None:
    """Append the original model text to the local audit file, correlated by trace id."""
    if materials_private():
        return
    target = _llm_original_sink()
    if target is None:
        return
    span_context = trace.get_current_span().get_span_context()
    record = {
        "kind": kind,
        "trace_id": format(span_context.trace_id, "032x") if span_context.is_valid else "",
        "span_id": format(span_context.span_id, "016x") if span_context.is_valid else "",
        "metadata": metadata,
        "content": _PHONE.sub("[phone]", _EMAIL.sub("[email]", value)),
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        _audit_logger.exception("agent.debug_audit.write_failed", extra={"telemetry": {"audit.kind": kind}})


def record_llm_failure_audit(
    *,
    operation: str,
    outcome: str,
    error: str,
    duration_ms: int | None = None,
    attempt: int | None = None,
) -> None:
    """Record model invocation failures (e.g. timeouts/transport errors) in the local debug audit log."""
    metadata: dict[str, Any] = {
        "llm.operation": operation,
        "llm.outcome": outcome,
    }
    if duration_ms is not None:
        metadata["llm.duration_ms"] = duration_ms
    if attempt is not None:
        metadata["llm.attempt"] = attempt
    _write_debug_audit("invoke_failed", metadata, error)
