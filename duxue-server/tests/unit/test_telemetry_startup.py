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


def test_split_signal_endpoints_only_initialize_configured_exporters():
    script = textwrap.dedent('''
        import logging
        import os
        from unittest.mock import MagicMock, patch

        for key in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
        ):
            os.environ.pop(key, None)
        os.environ.update(
            OTEL_SDK_DISABLED="false",
            OTEL_EXPORTER_OTLP_LOGS_ENDPOINT="http://127.0.0.1:9/v1/logs",
            OTEL_EXPORTER_OTLP_TRACES_ENDPOINT="http://127.0.0.1:9/v1/traces",
            LANGFUSE_ENABLED="false",
        )
        from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        from app.infrastructure.observability import telemetry

        log_sink = InMemoryLogRecordExporter()
        metric_ctor = MagicMock(side_effect=AssertionError("metrics exporter should not be initialized"))
        with (
            patch("opentelemetry.exporter.otlp.proto.http._log_exporter.OTLPLogExporter", return_value=log_sink),
            patch("opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter", return_value=InMemorySpanExporter()),
            patch("opentelemetry.exporter.otlp.proto.http.metric_exporter.OTLPMetricExporter", metric_ctor),
            patch.object(telemetry, "_instrument"),
        ):
            assert telemetry.configure_observability(component="api")
            assert metric_ctor.call_count == 0
            logging.getLogger("split-smoke").warning("split-log-probe")
            from opentelemetry import _logs
            _logs.get_logger_provider().force_flush()
            assert any(item.log_record.body == "split-log-probe" for item in log_sink.get_finished_logs())
            print("split signal OTLP startup passed")
    ''')
    result = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "ENV_FILE": "/dev/null"},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "split signal OTLP startup passed" in result.stdout
