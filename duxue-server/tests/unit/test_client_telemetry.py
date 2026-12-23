from __future__ import annotations

import pytest

from app.infrastructure.observability.client_telemetry import _attributes
from app.api.schemas import ClientTelemetryEvent


def event(**overrides) -> ClientTelemetryEvent:
    payload = {
        "signal": "span",
        "name": "app.http",
        "duration_ms": 12,
        "attributes": {"result": "success", "route": "/wards/:id/report"},
        "trace_id": "a" * 32,
        "span_id": "b" * 16,
    }
    payload.update(overrides)
    return ClientTelemetryEvent(**payload)


def test_client_telemetry_preserves_only_allowlisted_low_cardinality_attributes():
    attrs = _attributes(event())
    assert attrs == {"app.result": "success", "app.route": "/wards/:id/report"}


def test_client_telemetry_accepts_anonymized_asr_outcome():
    # Must match Flutter AppTelemetry / VoiceTranscriptionService name.
    assert _attributes(event(
        name="app.asr.session",
        attributes={"result": "error", "error_kind": "auth", "route": "/ws/asr/transcribe"},
    )) == {
        "app.result": "error",
        "app.error_kind": "auth",
        "app.route": "/ws/asr/transcribe",
    }


@pytest.mark.parametrize("attributes", [
    {"content": "child private text"},
    {"ward_id": "ward-secret"},
    {"route": "/wards/a-very-long-identifier-that-must-not-be-exported"},
    {"route": "/reports?ward_id=ward-secret"},
])
def test_client_telemetry_rejects_sensitive_or_untemplated_attributes(attributes):
    with pytest.raises(ValueError):
        _attributes(event(attributes=attributes))


def test_client_telemetry_contract_rejects_non_w3c_trace_ids():
    with pytest.raises(ValueError):
        event(trace_id="not-a-trace")


def test_client_telemetry_logs_only_endpoint_exports_completions_without_metrics_or_traces(monkeypatch):
    from unittest.mock import MagicMock, patch
    from app.infrastructure.observability import client_telemetry

    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", raising=False)
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", "http://127.0.0.1:9/v1/logs")

    completion = ClientTelemetryEvent(
        signal="event",
        name="app.conversation.completed",
        turn_id="a" * 32,
        duration_ms=420,
        completed_ms=1766480000000,
        attributes={"role": "ward", "result": "success"},
    )
    export_mock = MagicMock(return_value=True)
    with patch.object(client_telemetry.conversation_latency, "export_completions", export_mock):
        assert client_telemetry.relay([completion]) == 1
        assert export_mock.call_count == 1
        assert client_telemetry._providers() == (None, None)
