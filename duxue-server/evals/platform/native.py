"""Submit evidence; await scores produced by Langfuse's saved evaluators."""

import time
from contextlib import contextmanager

from evals.platform.client import dump
from evals.platform.protocol import summarize_scores


class NativeScorer:
    def __init__(
        self,
        client,
        versions,
        *,
        configs=None,
        timeout=300,
        interval=20,
        journal=None,
    ):
        self.client, self.versions = client, versions
        self.configs = configs or {}
        self.timeout, self.interval = timeout, interval
        self.journal = journal
        if journal:
            journal.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def capture_execution(self, **metadata):
        from app.agent_specs.execution_trace import Recorder
        from evals.platform.reporting import call_offline_task

        recording = Recorder()
        with self.client.start_as_current_observation(name="eval.execution", metadata=metadata) as span:
            call_offline_task(lambda: None)
            with recording.capture():
                try:
                    yield recording
                finally:
                    span.update(output=recording.document())

    def evaluate(
        self,
        *,
        case_id,
        check_id,
        spec,
        evidence,
        observed,
        latency_ms,
        execution_error=None,
        bridge_judgment=None,
    ):
        from evals.platform.courseware import BRIDGE_EVALUATORS, report_bridge_scores

        required = spec["evaluators"]
        native_required = {k: v for k, v in required.items() if k in self.versions}
        bridge_required = {
            k: v
            for k, v in required.items()
            if k not in self.versions and k in BRIDGE_EVALUATORS
        }
        unknown = set(required) - set(native_required) - set(bridge_required)
        if unknown:
            raise ValueError(f"Unknown remote evaluators: {sorted(unknown)}")
        payload = {
            "schema_version": "duxue-eval-observation.v1",
            "execution_status": "error" if execution_error else "completed",
            "grading": {"deterministic": spec["deterministic"]},
            "case_criteria": spec["case_criteria"],
            "reference_response": spec.get("reference_response"),
            "observed": observed,
            "capture_complete": {"tool_calls": "tool_calls" in observed},
        }
        meta = {
            "case_id": case_id,
            "check_id": check_id,
            "execution_latency_ms": latency_ms,
            **{
                name.replace(".", "_"): "yes"
                for name in native_required
                if not execution_error
            },
        }
        response = evidence.get("response", observed)
        with self.client.start_as_current_observation(
            name="eval.checkpoint",
            input={
                k: v
                for k, v in evidence.items()
                if k != "response" and not k.startswith("_")
            },
            output={"response": response, "evaluation": payload},
            metadata=meta,
        ) as span:
            from evals.platform.reporting import call_offline_task

            # SDK experiment propagation stamps every new child with its internal
            # environment; update this observation after that SDK initialization.
            call_offline_task(lambda: None)
            trace_id, observation_id = span.trace_id, span.id
        bridge_written = []
        if bridge_required and not execution_error and bridge_judgment is not None:
            bridge_written = report_bridge_scores(
                self.client,
                self.configs,
                trace_id=trace_id,
                observation_id=observation_id,
                required=bridge_required,
                judgment=bridge_judgment,
            )
        self.client.flush()
        identity = {
            "case_id": case_id,
            "check_id": check_id,
            "trace_id": trace_id,
            "observation_id": observation_id,
            "latency_ms": latency_ms,
            "response": response,
        }
        if self.journal:
            from evals.platform.__main__ import write

            write(
                self.journal / (observation_id + ".json"),
                {**identity, "required": required, "execution_error": execution_error},
            )
        if execution_error:
            return {
                **identity,
                "status": "error",
                "error": execution_error,
                "grades": [],
            }
        collected = (
            self.collect(
                required,
                trace_id,
                observation_id,
                native_required=native_required,
                extra_scores=bridge_written,
            )
            if bridge_required
            else self.collect(required, trace_id, observation_id)
        )
        return {**identity, **collected}

    def collect(
        self,
        required,
        trace_id,
        observation_id,
        *,
        native_required=None,
        extra_scores=(),
    ):
        poll_for = native_required if native_required is not None else required
        deadline = time.monotonic() + self.timeout
        scores = []
        last_error = None
        while poll_for and time.monotonic() < deadline:
            try:
                page = self.client.api.scores.get_many(
                    observation_id=observation_id,
                    trace_id=trace_id,
                    limit=100,
                    fields="core,details,subject",
                    request_options={"timeout_in_seconds": 10, "max_retries": 0},
                )
                scores = [dump(s) for s in page.data]
                # More scores than the bounded page would be an ambiguous execution, not a pass.
                if getattr(page.meta, "cursor", None):
                    return {
                        "status": "error",
                        "grades": [],
                        "error": "ambiguous_score_pagination",
                        "raw_scores": scores,
                    }
                if all(
                    any(s["name"] == name and s.get("source") == "EVAL" for s in scores)
                    for name in poll_for
                ):
                    break
            except Exception as exc:
                last_error = type(exc).__name__
                if getattr(exc, "status_code", None) in (400, 401, 403, 404):
                    return {
                        "status": "error",
                        "grades": [],
                        "error": f"score_api_{exc.status_code}",
                        "raw_scores": scores,
                    }
            time.sleep(self.interval)
        present_bridge = {
            s["name"]
            for s in scores
            if s.get("source") == "API"
            and (s.get("metadata") or {}).get("scorer_mode") == "local_vlm_bridge"
        }
        merged_scores = list(scores) + [
            s for s in extra_scores if s["name"] not in present_bridge
        ]
        wrong_versions = [
            s["name"]
            for s in merged_scores
            if s["name"] in self.versions
            and s["name"] in required
            and s.get("source") == "EVAL"
            and (s.get("metadata") or {}).get("evaluator_version_id")
            != self.versions[s["name"]]["versionId"]
        ]
        result = summarize_scores(required, merged_scores)
        if wrong_versions:
            result.update(
                status="error",
                error="evaluator_version_mismatch",
                wrong_versions=wrong_versions,
            )
        if result["status"] == "error":
            result.setdefault(
                "error", last_error or "native_evaluation_missing_or_ambiguous"
            )
        return {**result, "raw_scores": merged_scores}
