"""Exercise enabled OTLP initialization; default unit fixtures disable it."""
import os
import subprocess
import sys
import textwrap


def test_enabled_telemetry_starts_and_exports_standard_logging():
    script = textwrap.dedent('''
        import logging
        import os
        from unittest.mock import patch

        os.environ.update(
            OTEL_SDK_DISABLED="false",
            OTEL_EXPORTER_OTLP_ENDPOINT="http://127.0.0.1:9",
            LANGFUSE_ENABLED="false",
        )
        from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader
        from app.infrastructure.observability import telemetry

        sink = InMemoryLogRecordExporter()
        with (
            patch("opentelemetry.exporter.otlp.proto.http._log_exporter.OTLPLogExporter", return_value=sink),
            patch("opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter", return_value=InMemorySpanExporter()),
            patch("opentelemetry.sdk.metrics.export.PeriodicExportingMetricReader", return_value=InMemoryMetricReader()),
            patch.object(telemetry, "_instrument"),
        ):
            assert telemetry.configure_observability(component="api")
            logging.getLogger("startup-smoke").warning("startup-log-probe")
            from opentelemetry import _logs
            _logs.get_logger_provider().force_flush()
            assert any(item.log_record.body == "startup-log-probe" for item in sink.get_finished_logs())
            print("enabled telemetry startup and log export passed")
    ''')
    result = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "ENV_FILE": "/dev/null"},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "enabled telemetry startup and log export passed" in result.stdout
