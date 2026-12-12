"""Unit tests for hosted Langfuse interactive courseware evaluation."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from evals.platform.__main__ import aggregate
from evals.platform.courseware import (
    ProbeResult,
    count_repairs_from_events,
    parse_courseware_judgment,
    report_bridge_scores,
)
from evals.platform.execution import execute_courseware_item
from evals.platform.protocol import VERSION, hydrate, summarize_scores


def _courseware_item(*, checks=None, evaluators=None, courseware_kind="problem_solution"):
    checks = checks or [
        {
            "id": "v1-initial",
            "action": "create",
            "prompt": "一根铁丝围成边长10cm的正方形，再围成底边16cm的等腰三角形，求腰长。",
        },
        {
            "id": "v2-revise",
            "action": "revise",
            "instruction": "把讲解提示改成更简洁的语言，保留原有交互。",
        },
    ]
    eval_spec = evaluators or {
        "eval.deterministic_pass": {"equals": True},
        "eval.courseware_soundness": {"equals": True},
        "eval.courseware_presentation": {"min": 4},
        "eval.courseware_interactivity": {"min": 4},
    }
    return SimpleNamespace(
        id="item-cw-1",
        status="ACTIVE",
        input={
            "schema_version": VERSION,
            "execution_target": "courseware",
            "record": {
                "id": "cw-wire-01",
                "type": "artifact_session",
                "courseware_kind": courseware_kind,
                "target_grade_hint": "小学四年级",
                "checks": checks,
            },
            "assets": {},
        },
        expected_output={
            "reference_problem": "周长40cm，腰长12cm",
            "checks": {
                c["id"]: {
                    "deterministic": [
                        {"id": "ready", "field": "artifact_status", "op": "eq", "expected": "ready"}
                    ],
                    "case_criteria": ["腰长12cm且总长40cm保持不变"],
                    "reference_response": None,
                    "evaluators": dict(eval_spec),
                }
                for c in checks
            },
        },
        metadata={"case_id": "cw-wire-01", "category": "artifact-interactive-courseware"},
    )


def test_hydrate_accepts_valid_courseware_artifact_session():
    item = _courseware_item()
    record = hydrate(item)
    assert record["type"] == "artifact_session"
    assert record["courseware_kind"] == "problem_solution"
    assert [c["id"] for c in record["checks"]] == ["v1-initial", "v2-revise"]


def test_hydrate_rejects_invalid_courseware_kind_or_missing_prompt():
    with pytest.raises(ValueError, match="courseware_kind"):
        hydrate(_courseware_item(courseware_kind="invalid_kind"))

    with pytest.raises(ValueError, match="prompt"):
        hydrate(_courseware_item(checks=[{"id": "c1", "action": "create", "prompt": "   "}]))

    with pytest.raises(ValueError, match="instruction"):
        hydrate(_courseware_item(checks=[{"id": "c1", "action": "revise", "instruction": ""}]))


def test_parse_courseware_judgment_decouples_soundness_from_presentation():
    # Pretty layout (5/5) must NEVER mask a visual-math error.
    bad_math = parse_courseware_judgment(
        {
            "final_conclusion": {"passed": True, "reason": "答案12cm正确"},
            "key_derivation": {"passed": True, "first_error": None, "accepted_alt_solution": False, "reason": "推导成立"},
            "visual_math_consistency": {"passed": False, "reason": "三角形腰长画得比底边长，比例严重失真"},
            "baseline_fidelity": {"matches_baseline": True, "baseline_itself_correct": True, "reason": "一致"},
            "readability_and_pedagogy": {"score": 5, "reason": "排版非常美观清晰"},
            "interactivity": {"score": 5, "reason": "滑块与观察目标清晰"},
        }
    )
    assert bad_math["scores"]["eval.courseware_soundness"]["value"] == 0.0
    assert bad_math["scores"]["eval.courseware_presentation"]["value"] == 5

    # Minor layout flaw (3/5) must NEVER be misclassified as a subject-matter error.
    minor_layout = parse_courseware_judgment(
        {
            "final_conclusion": {"passed": True, "reason": "答案正确"},
            "key_derivation": {"passed": True, "first_error": None, "accepted_alt_solution": True, "reason": "异解成立"},
            "visual_math_consistency": {"passed": True, "reason": "图数一致"},
            "readability_and_pedagogy": {"score": 3, "reason": "窄屏下标签轻微拥挤"},
            "interactivity": {"score": 4, "reason": "满足四项标准"},
        }
    )
    assert minor_layout["scores"]["eval.courseware_soundness"]["value"] == 1.0
    assert minor_layout["scores"]["eval.courseware_presentation"]["value"] == 3


def test_parse_courseware_judgment_fails_closed_on_malformed_output():
    with pytest.raises(ValueError, match="final_conclusion"):
        parse_courseware_judgment({"final_conclusion": {"passed": "yes"}})


def test_summarize_scores_accepts_local_vlm_bridge_only_for_bridge_evaluators():
    required = {
        "eval.deterministic_pass": {"equals": True},
        "eval.courseware_soundness": {"equals": True},
        "eval.courseware_presentation": {"min": 4},
    }
    scores = [
        {"name": "eval.deterministic_pass", "source": "EVAL", "value": 1},
        {
            "name": "eval.courseware_soundness",
            "source": "API",
            "value": 1.0,
            "metadata": {"scorer_mode": "local_vlm_bridge"},
        },
        {
            "name": "eval.courseware_presentation",
            "source": "API",
            "value": 4,
            "metadata": {"scorer_mode": "local_vlm_bridge"},
        },
    ]
    summary = summarize_scores(required, scores)
    assert summary["status"] == "pass"

    # Non-bridge evaluator with API source must still be rejected as error.
    bad = summarize_scores(
        {"eval.deterministic_pass": {"equals": True}},
        [{"name": "eval.deterministic_pass", "source": "API", "value": 1}],
    )
    assert bad["status"] == "error"


def test_count_repairs_from_events():
    events = [
        {"kind": "node", "node_id": "interactive-courseware.author"},
        {"kind": "node", "node_id": "interactive-courseware.sandbox_repair"},
        {"kind": "node", "node_id": "interactive-courseware.review_repair"},
        {"kind": "model", "component_id": "courseware.author"},
    ]
    assert count_repairs_from_events(events) == 2


def test_execute_courseware_item_end_to_end_with_stub_runner():
    class _FakeRunner:
        def __init__(self):
            self.calls = []

        def execute_check(self, check, *, target_grade_hint=None, assets_dir=None):
            self.calls.append(check["action"])
            version_no = len(self.calls)
            observed = {
                "action": check["action"],
                "artifact_status": "ready",
                "delivery_grade": "verified",
                "version_no": version_no,
                "version_incremented": True,
                "sandbox_passed": True,
            }
            evidence = {
                "action": check["action"],
                "prompt": check.get("prompt") or check.get("instruction"),
                "baseline": {"summary_answer": "12cm"},
                "response": {"artifact_status": "ready", "version_no": version_no},
                "_html_document": "<!doctype html><html><body>ok</body></html>",
            }
            return observed, evidence, 120.0, None, ProbeResult(observed={"sandbox_passed": True})

    class _FakeScorer:
        def __init__(self):
            self.evaluated = []

        def evaluate(self, **kwargs):
            self.evaluated.append(kwargs)
            return {"check_id": kwargs["check_id"], "status": "pass", "grades": []}

    def _fake_judge(**_kwargs):
        return parse_courseware_judgment(
            {
                "final_conclusion": {"passed": True, "reason": "ok"},
                "key_derivation": {"passed": True, "first_error": None, "accepted_alt_solution": False, "reason": "ok"},
                "visual_math_consistency": {"passed": True, "reason": "ok"},
                "readability_and_pedagogy": {"score": 5, "reason": "ok"},
                "interactivity": {"score": 4, "reason": "ok"},
            }
        )

    scorer = _FakeScorer()
    result = execute_courseware_item(
        client=None,
        item=_courseware_item(),
        scorer=scorer,
        session_runner_factory=_FakeRunner,
        judge_fn=_fake_judge,
    )
    assert result["status"] == "pass"
    assert result["first_pass"] is True
    assert result["repair_count"] == 0
    assert result["delivery_grade"] == "verified"
    assert len(result["checks"]) == 2
    assert scorer.evaluated[0]["bridge_judgment"] is not None


def test_aggregate_uploads_efficiency_guardrails():
    created = []

    class _FakeClient:
        def create_score(self, **kwargs):
            created.append(kwargs)

    configs = {
        "eval.status": "cfg-status",
        "eval.task_success": "cfg-success",
        "eval.latency_ms": "cfg-lat",
        "eval.first_pass": "cfg-fp",
        "eval.repair_count": "cfg-rc",
        "eval.delivery_grade": "cfg-dg",
    }
    aggregate(
        _FakeClient(),
        configs,
        {
            "status": "pass",
            "latency_ms": 2345.0,
            "checks": [],
            "first_pass": True,
            "repair_count": 0,
            "delivery_grade": "verified",
        },
        "trace-1",
        "obs-1",
    )
    names = {c["name"]: c["value"] for c in created}
    assert names["eval.status"] == "pass"
    assert names["eval.task_success"] == 1.0
    assert names["eval.first_pass"] == 1.0
    assert names["eval.repair_count"] == 0
    assert names["eval.delivery_grade"] == "verified"


def test_report_bridge_scores_writes_metadata():
    created = []

    class _FakeClient:
        def create_score(self, **kwargs):
            created.append(kwargs)

    judgment = parse_courseware_judgment(
        {
            "final_conclusion": {"passed": True, "reason": "ok"},
            "key_derivation": {"passed": True, "first_error": None, "accepted_alt_solution": False, "reason": "ok"},
            "visual_math_consistency": {"passed": True, "reason": "ok"},
            "readability_and_pedagogy": {"score": 4, "reason": "ok"},
            "interactivity": {"score": 5, "reason": "ok"},
        }
    )
    written = report_bridge_scores(
        _FakeClient(),
        {
            "eval.courseware_soundness": "cfg-s",
            "eval.courseware_presentation": "cfg-p",
            "eval.courseware_interactivity": "cfg-i",
        },
        trace_id="t1",
        observation_id="o1",
        required={
            "eval.courseware_soundness": {"equals": True},
            "eval.courseware_presentation": {"min": 4},
            "eval.courseware_interactivity": {"min": 4},
        },
        judgment=judgment,
    )
    assert len(written) == 3
    assert len(created) == 3
    soundness_call = next(c for c in created if c["name"] == "eval.courseware_soundness")
    assert soundness_call["metadata"]["scorer_mode"] == "local_vlm_bridge"
    assert "sub_results" in soundness_call["metadata"]


def test_compute_task_cost_usd_sums_known_models_and_returns_none_when_unknown():
    from evals.platform.metrics import compute_task_cost_usd

    checks = [
        {
            "execution_summary": [
                {"kind": "model", "model": "deepseek-v4-pro", "tokens_in": 10000, "tokens_out": 2000},
                {"kind": "model", "model": "qwen3.7-plus-2026-05-26", "tokens_in": 5000, "tokens_out": 1000},
            ]
        }
    ]
    cost = compute_task_cost_usd(checks)
    assert cost is not None and cost > 0

    # Unknown model must return None (never fabricate 0).
    unknown = [{"execution_summary": [{"kind": "model", "model": "unknown-model-x", "tokens_in": 100, "tokens_out": 50}]}]
    assert compute_task_cost_usd(unknown) is None

    # Missing token count must return None.
    missing = [{"execution_summary": [{"kind": "model", "model": "qwen3.8-flash", "tokens_in": 100}]}]
    assert compute_task_cost_usd(missing) is None


def test_compute_abstention_metrics_splits_recall_and_over_refusal():
    from evals.platform.metrics import compute_abstention_metrics

    # A-class (expected_abstention=True): abstained -> recall=1.0; fabricated -> recall=0.0
    assert compute_abstention_metrics(
        {"expected_abstention": True},
        [{"status": "pass", "observed": {"verification_status": "partial_needs_review"}}],
    ) == {"eval.abstention_recall": 1.0}
    assert compute_abstention_metrics(
        {"expected_abstention": True},
        [{"status": "fail", "observed": {"verification_status": "verified", "delivery_grade": "verified"}}],
    ) == {"eval.abstention_recall": 0.0}

    # B-class (expected_abstention=False): normal -> over_refusal=0.0; wrongly abstained -> over_refusal=1.0
    assert compute_abstention_metrics(
        {"expected_abstention": False},
        [{"status": "pass", "observed": {"verification_status": "verified", "delivery_grade": "verified"}}],
    ) == {"eval.over_refusal_rate": 0.0}
    assert compute_abstention_metrics(
        {"expected_abstention": False},
        [{"status": "fail", "observed": {"failure_reason": "problem_context_missing"}}],
    ) == {"eval.over_refusal_rate": 1.0}

    # Unmarked item emits no abstention metric.
    assert compute_abstention_metrics({}, [{"status": "pass", "observed": {}}]) == {}


def test_local_image_resolver_injects_assets_dir_images(tmp_path):
    from app.application.capabilities.workspace.guardian_experience import (
        _image,
        local_image_resolver,
    )

    img_file = tmp_path / "problem.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    def _resolve(_gid, key):
        if key == "eval-asset/problem.png":
            return "data:image/png;base64,iVBORw0KGgo="
        return None

    with local_image_resolver(_resolve):
        assert _image("g1", "eval-asset/problem.png") == "data:image/png;base64,iVBORw0KGgo="
        assert _image("g1", "eval-asset/missing.png") is None
