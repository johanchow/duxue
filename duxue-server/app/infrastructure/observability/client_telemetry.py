"""Authenticated relay from mobile-safe telemetry envelopes to OTLP.

The mobile app must not contain Grafana credentials.  This module creates a
separate provider whose resource is ``service.name=duxue-app`` so relayed data
remains distinguishable from the relay's own ``duxue-server`` request trace.
"""
from __future__ import annotations

import os
import threading
from collections import defaultdict, deque
from time import monotonic
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags, TraceState

from app.api.schemas import ClientTelemetryEvent
from app.infrastructure.observability import conversation_latency

_ALLOWED_NAMES = {
    "app.http", "app.auth.refresh", "app.report.load", "app.device.bind",
    "app.companion.turn", "app.asr.session", "app.screen.load", "app.startup",
    "app.unhandled_error", "app.route.view", "app.asr.final_latency", "app.tts.playback_latency", "app.search_photo.visible_latency",
}
_ALLOWED_ATTRIBUTES = {
    "result", "route", "method", "status_class", "screen", "error_kind",
    "platform", "app_version", "network_type", "report_status", "role",
}
_DURATION_METRICS = {"app.screen.load", "app.asr.final_latency", "app.tts.playback_latency", "app.search_photo.visible_latency"}
_lock = threading.Lock()
_tracer = None
_meter = None
_counters: dict[str, Any] = {}
_histograms: dict[str, Any] = {}
_rate_windows: dict[str, deque[float]] = defaultdict(deque)


def _sdk_disabled() -> bool:
    return os.getenv("OTEL_SDK_DISABLED", "false").lower() in {"1", "true", "yes"}


def _signal_enabled(signal_env: str) -> bool:
    return (not _sdk_disabled()) and bool(
        os.getenv(signal_env) or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    )


def _enabled() -> bool:
    return (
        _signal_enabled("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
        or _signal_enabled("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")
        or _signal_enabled("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT")
    )


def _providers():
    global _tracer, _meter
    traces_on = _signal_enabled("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    metrics_on = _signal_enabled("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")
    if not (traces_on or metrics_on):
        return None, None
    with _lock:
        if (not traces_on or _tracer is not None) and (not metrics_on or _meter is not None):
            return (_tracer if traces_on else None), (_meter if metrics_on else None)
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
            OTLPMetricExporter,
        )
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import SERVICE_NAME, Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({
            SERVICE_NAME: "duxue-app", "service.component": "mobile-client",
            "telemetry.relay": "duxue-server", "deployment.environment.name": os.getenv("APP_ENV", "development"),
        })
        if traces_on and _tracer is None:
            tracer_provider = TracerProvider(resource=resource)
            tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
            _tracer = tracer_provider.get_tracer("duxue.app.relay")
        if metrics_on and _meter is None:
            meter_provider = MeterProvider(
                metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())],
                resource=resource,
            )
            _meter = meter_provider.get_meter("duxue.app.relay")
        return (_tracer if traces_on else None), (_meter if metrics_on else None)


def _attributes(event: ClientTelemetryEvent) -> dict[str, Any]:
    if event.name not in _ALLOWED_NAMES:
        raise ValueError("unsupported telemetry name")
    if set(event.attributes) - _ALLOWED_ATTRIBUTES:
        raise ValueError("unsupported telemetry attribute")
    attrs = {f"app.{key}": value for key, value in event.attributes.items()}
    # Route values must be pre-normalized templates, not identifiers/query data.
    route = event.attributes.get("route")
    if route is not None and (not isinstance(route, str) or "?" in route or len(route) > 80 or any(part and not part.startswith(":") and len(part) > 24 for part in route.split("/"))):
        raise ValueError("unsafe telemetry route")
    return attrs


def _parent_context(event: ClientTelemetryEvent):
    if not event.trace_id or not event.span_id:
        return None
    parent = SpanContext(
        trace_id=int(event.trace_id, 16), span_id=int(event.span_id, 16),
        is_remote=True, trace_flags=TraceFlags(TraceFlags.SAMPLED), trace_state=TraceState(),
    )
    return trace.set_span_in_context(NonRecordingSpan(parent))


def relay(events: list[ClientTelemetryEvent]) -> int:
    # Validate before checking exporter availability. A disabled exporter must
    # not accidentally turn the authenticated relay into an arbitrary payload
    # sink that accepts private content.
    completions = [conversation_latency.completion_record(event) for event in events
                   if event.name == conversation_latency.EVENT]
    validated = [(event, _attributes(event)) for event in events if event.name != conversation_latency.EVENT]
    if completions:
        logs_ready = _signal_enabled("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT") or (
            _enabled()
            and not _signal_enabled("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
            and not _signal_enabled("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")
        )
        if not logs_ready or not conversation_latency.export_completions(completions):
            return 0
        if not validated:
            return len(completions)
    tracer, meter = _providers()
    if tracer is None and meter is None:
        return len(completions)
    accepted = len(completions)
    for event, attrs in validated:
        if event.signal == "metric":
            if event.value is None:
                raise ValueError("metric value is required")
            if meter is None:
                continue
            if event.name in _DURATION_METRICS:
                instrument = _histograms.setdefault(event.name, meter.create_histogram(event.name, unit="ms"))
                instrument.record(event.value, attributes=attrs)
            else:
                instrument = _counters.setdefault(event.name, meter.create_counter(event.name, unit="1"))
                instrument.add(event.value, attributes=attrs)
        else:
            if meter is not None:
                counter = _counters.setdefault(event.name, meter.create_counter(event.name, unit="1"))
                counter.add(1, attributes=attrs)
            if tracer is not None:
                with tracer.start_as_current_span(event.name, context=_parent_context(event), attributes=attrs) as span:
                    if event.duration_ms is not None:
                        span.set_attribute("app.duration_ms", event.duration_ms)
                        if meter is not None:
                            histogram = _histograms.setdefault(f"{event.name}.duration", meter.create_histogram(f"{event.name}.duration", unit="ms"))
                            histogram.record(event.duration_ms, attributes=attrs)
                    span.add_event("app.telemetry.relayed", {"app.signal": event.signal})
            elif event.duration_ms is not None and meter is not None:
                histogram = _histograms.setdefault(f"{event.name}.duration", meter.create_histogram(f"{event.name}.duration", unit="ms"))
                histogram.record(event.duration_ms, attributes=attrs)
        accepted += 1
    return accepted


def allow_batch(principal_id: str, event_count: int, *, per_minute: int = 120) -> bool:
    """Bound relay cost per authenticated principal without exporting its ID."""
    now = monotonic()
    with _lock:
        window = _rate_windows[principal_id]
        while window and window[0] <= now - 60:
            window.popleft()
        if len(window) + event_count > per_minute:
            return False
        window.extend([now] * event_count)
        return True
