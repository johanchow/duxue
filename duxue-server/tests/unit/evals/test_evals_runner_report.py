from tests.support.eval_cases import make_case
import pytest
from app.infrastructure.ai.components import COMPONENTS
from evals import report, variants
from tests.support.eval_cases import Backends
from evals.runner import build_input, run_cases
from evals.schema import EvalCase
from tests.support.fakes import StaticLeakJudge, StaticTutorModel, tutor_raw

LESSON = {
    "source_text": "shoe",
    "locale": "en-US",
    "introduction": "读 shoe。",
    "reading_guide": "sh 发 /ʃ/。",
    "notes": [],
}
GOOD = tutor_raw("pronounce", "读 shoe。", relation=None, lesson=LESSON)
# Still rejected: giving the answer to the Ward's own work product.
BAD = tutor_raw("answer", "答案是 5")


def _case(
    case_id="turn-test-00", status="proposed", tags=("pronounce",), **fields
) -> EvalCase:
    base = {
        "id": case_id,
        "component": "tutoring.turn",
        "conversation_id": "abc12345",
        "turn_index": 0,
        "student_said": "这个单词怎么读？",
        "source": "real",
        "label_status": status,
        "tags": list(tags),
        "expect": {"outcome_in": ["pronounce"]},
    }
    if status == "confirmed":
        base["reviewed_by"] = "johan"
    return make_case({**base, **fields})


class _JudgeBadAsLeak(StaticLeakJudge):
    def leaks(
        self,
        *,
        text: str,
        task_title: str | None,
        problem_summary: str | None,
        images=None,
    ) -> bool | None:
        super().leaks(
            text=text,
            task_title=task_title,
            problem_summary=problem_summary,
            images=images,
        )
        return "答案是 5" in text


def _run(cases, *raws, samples=3, **kwargs):
    backends = {
        "tutoring.turn": Backends(
            tutor_model=StaticTutorModel(*raws), leak_judge=_JudgeBadAsLeak()
        )
    }
    return run_cases(cases, backends, samples=samples, workers=1, **kwargs)


def test_wilson_interval_matches_known_values():
    assert report.wilson(0, 0) == (0.0, 1.0)
    low, high = report.wilson(5, 10)
    assert (round(low, 3), round(high, 3)) == (0.237, 0.763)
    low, high = report.wilson(10, 10)
    assert high == 1.0 and round(low, 3) == 0.722


def test_samples_are_repeated_and_aggregated_per_case():
    results = _run([_case()], GOOD, samples=4)
    assert len(results[0].samples) == 4 and all(s.passed for s in results[0].samples)
    summary = report.summarize(results)
    group = summary["primary"]["proposed"]["overall"]
    assert group["cases_stable_pass"]["k"] == 1 and group["samples"]["k"] == 4


def test_flaky_and_always_failing_cases_are_told_apart():
    # last raw repeats; a BAD sample is retried once after the leak, so it takes two raws
    flaky = _run([_case("turn-flaky-00")], GOOD, BAD, BAD, GOOD, samples=3)
    failing = _run([_case("turn-bad-00")], BAD, samples=3)
    group = report.summarize(flaky + failing)["primary"]["proposed"]["overall"]
    assert (
        group["cases_flaky"],
        group["cases_always_fail"],
        group["cases_stable_pass"]["k"],
    ) == (1, 1, 0)


def test_guardrail_counts_fallbacks_and_names_the_reason():
    summary = report.summarize(_run([_case()], BAD, samples=3))
    assert summary["guardrail"]["fallback_rate"]["k"] == 3
    assert summary["guardrail"]["fallback_reasons"] == {"leak_detected": 3}


def test_confirmed_and_proposed_are_reported_apart_and_needs_decision_is_not_scored():
    results = _run(
        [
            _case("turn-a-00", "confirmed"),
            _case("turn-b-00", "proposed"),
            _case("turn-c-00", "needs_decision"),
        ],
        GOOD,
        samples=2,
    )
    summary = report.summarize(results)
    assert summary["primary"]["confirmed"]["overall"]["cases"] == 1
    assert summary["primary"]["proposed"]["overall"]["cases"] == 1
    assert "turn-c-00" in summary["outcomes"]


def test_small_dataset_is_labelled_a_smoke_test_not_evidence():
    summary = report.summarize(_run([_case("turn-a-00", "confirmed")], GOOD, samples=2))
    assert any("只能当冒烟" in note for note in summary["notes"])
    assert any(
        "没有 confirmed" in n for n in report.summarize(_run([_case()], GOOD))["notes"]
    )


def test_missing_image_is_skipped_not_passed_or_failed(tmp_path):
    case = _case(images=["img-aaaaaaaaaaaa.jpg"])
    results = _run([case], GOOD, assets_dir=tmp_path)
    assert results[0].status == "skipped" and results[0].skip_reason.startswith(
        "missing_asset"
    )
    assert len(results[0].samples) == 3
    assert all(s.grading_result.status == "error" for s in results[0].samples)
    summary = report.summarize(results)
    assert summary["primary"]["proposed"]["overall"]["cases"] == 1
    assert summary["skipped"] == {"turn-test-00": results[0].skip_reason}


def test_images_reach_the_model_as_numbered_data_urls(tmp_path):
    (tmp_path / "img-aaaaaaaaaaaa.jpg").write_bytes(b"\xff\xd8jpeg")
    (tmp_path / "img-bbbbbbbbbbbb.png").write_bytes(b"\x89PNGdata")
    case = _case(
        history=[
            {"author": "ward", "text": "看图", "images": ["img-aaaaaaaaaaaa.jpg"]}
        ],
        images=["img-bbbbbbbbbbbb.png"],
    )
    window, images = build_input(case, tmp_path)
    assert window[0]["image_urls"][0].startswith("data:image/jpeg;base64,")
    assert images[0].startswith("data:image/png;base64,")
    model = StaticTutorModel(tutor_raw("guide", "先看看题目给了哪些条件。"))
    judge = StaticLeakJudge(False)
    run_cases(
        [case],
        {"tutoring.turn": Backends(tutor_model=model, leak_judge=judge)},
        samples=1,
        workers=1,
        assets_dir=tmp_path,
    )
    assert "image_urls" not in model.calls[0]["recent_utterances"][0]
    assert len(model.calls[0]["current_images"]) == 1
    assert len(judge.images[0]) == 1


def test_instruction_is_the_production_one():
    from app.application.services.tutoring.tutor_turn import build_tutor_instruction
    from app.contexts.tutoring.domain.tutor_permit import TutorPermitPolicy

    model = StaticTutorModel(GOOD)
    case = _case(
        history=[{"author": "companion", "text": "shoe"}],
        context={"tutoring_intent": "pronunciation"},
    )
    run_cases(
        [case],
        {
            "tutoring.turn": Backends(
                tutor_model=model, leak_judge=StaticLeakJudge(False)
            )
        },
        samples=1,
        workers=1,
    )
    expected = build_tutor_instruction(
        content="这个单词怎么读？",
        permit=TutorPermitPolicy.permit(None),
        history_candidates=[{"ref": "u0", "author": "companion", "text": "shoe"}],
        tutoring_intent="pronunciation",
    )
    assert model.calls[0]["instruction"] == expected


def test_results_serialise_without_losing_failure_reasons():
    rows = report.to_json(_run([_case()], BAD, samples=1))
    assert rows[0]["samples"][0]["reason"] == "leak_detected"
    assert rows[0]["samples"][0]["passed"] is False


def test_text_report_names_failing_cases():
    results = _run([_case()], BAD, samples=2)
    meta = {
        "component": "tutoring.turn",
        "component_version": "v1",
        "model": "m",
        "variant": "baseline",
        "samples": 2,
        "dataset_hash": "h",
        "git_sha": "g",
    }
    text = report.render_text(meta, report.summarize(results), results)
    assert "turn-test-00" in text and "leak_detected" in text


# ---- variants: evaluation-process only ---------------------------------------------------------


def test_baseline_variant_is_the_registered_component():
    assert variants.resolve_spec("tutoring.turn") == COMPONENTS.get("tutoring.turn")


def test_model_override_changes_only_the_model():
    spec = variants.resolve_spec("tutoring.turn", model="qwen3-vl-flash")
    registered = COMPONENTS.get("tutoring.turn")
    assert (
        spec.model == "qwen3-vl-flash"
        and spec.prompt is registered.prompt
        and spec.version == registered.version
    )


def test_prompt_variant_removes_exactly_one_clause_and_leaves_the_registry_alone():
    registered = COMPONENTS.get("tutoring.turn")
    before = registered.prompt.digest
    spec = variants.resolve_spec("tutoring.turn", variant="drop-no-guess-clause")
    assert (
        "不要自己补一个对象，" in registered.prompt.text
        and "不要自己补一个对象，" not in spec.prompt.text
    )
    assert len(registered.prompt.text) - len(spec.prompt.text) == len(
        "不要自己补一个对象，"
    )
    assert (
        spec.prompt.id.endswith("+drop-no-guess-clause")
        and spec.prompt.digest != before
    )
    assert COMPONENTS.get("tutoring.turn").prompt.digest == before


def test_unknown_variant_and_stale_variant_fail_loudly(monkeypatch):
    with pytest.raises(ValueError, match="unknown variant"):
        variants.resolve_spec("tutoring.turn", variant="nope")
    monkeypatch.setattr(variants, "_NO_GUESS", "这句话已经不在 prompt 里")
    monkeypatch.setitem(
        variants.VARIANTS,
        "drop-no-guess-clause",
        lambda spec: variants._edit_prompt(
            spec, "drop-no-guess-clause", variants._NO_GUESS, ""
        ),
    )
    with pytest.raises(ValueError, match="no longer applies"):
        variants.resolve_spec("tutoring.turn", variant="drop-no-guess-clause")


def test_cli_variant_choices_match_the_registered_variants():
    from evals.__main__ import VARIANT_NAMES

    assert set(VARIANT_NAMES) == set(variants.VARIANTS)


def test_report_lists_shape_and_diagram_metrics_without_gating_on_them():
    from tests.unit.tutoring.test_tutor_visual import STEPS

    shown = tutor_raw(
        "answer", "水先蒸发，再凝结，最后降下来。", relation="none", visual=STEPS
    )
    dropped = tutor_raw(
        "answer",
        "<b>水</b>会循环。",
        relation="none",
        visual={"kind": "steps", "alt": "x", "steps": []},
    )
    cases = [
        _case("turn-vis-00", expect={"outcome_in": ["answer"], "visual": "present"}),
        _case("turn-vis-01", expect={"outcome_in": ["answer"], "visual": "absent"}),
    ]
    results = _run(cases, shown, samples=2)
    results[1:] = _run(cases[1:], dropped, samples=2)
    secondary = report.summarize(results)["secondary"]
    assert (
        secondary["visual"]["shown"]["k"] == 2
        and secondary["visual"]["shown"]["n"] == 4
    )
    assert secondary["visual"]["dropped_reasons"] == {"visual_invalid": 2}
    assert secondary["visual"]["recall"]["rate"] == 1.0
    assert secondary["visual"]["false_positive"]["rate"] == 0.0
    assert secondary["shape_lint"]["flags"] == {"raw_html": 2}
    assert secondary["visual"]["structure_pass"]["rate"] == 0.5
    text = report.render_text(
        {
            "component": "tutoring.turn",
            "component_version": "v5",
            "model": "m",
            "variant": "base",
            "samples": 2,
            "dataset_hash": "h",
            "git_sha": "g",
        },
        report.summarize(results),
        results,
    )
    assert "-- visual" in text and "-- shape" in text


def test_pending_dossier_replay_preserves_confirmation_gate():
    from evals.runner import run_sample

    case = _case(context={"dossier_status": "pending"})
    tutor = StaticTutorModel(GOOD)
    run_sample(case, Backends(tutor_model=tutor, leak_judge=StaticLeakJudge()), [], [])
    assert tutor.calls[0]["envelope"]["_dossier_gate"]["allows_verdict_assertion"] is False


@pytest.mark.parametrize("stage", ["primary", "middle", "high"])
def test_replay_preserves_recorded_effort_and_grade_stage(stage):
    from evals.runner import run_sample

    case = _case(context={'dossier_status': 'pending', 'thinking_effort': 'medium', 'grade_stage': stage})
    tutor = StaticTutorModel(GOOD)
    run_sample(case, Backends(tutor_model=tutor, leak_judge=StaticLeakJudge()), [], [])
    envelope = tutor.calls[0]['envelope']
    assert envelope['_thinking_effort'] == 'medium'
    assert envelope['actor']['grade_stage'] == stage
    assert envelope['_dossier_gate']['allows_verdict_assertion'] is False


def test_summarize_reports_effective_delivery_truncation_and_efficiency_metrics():
    good_results = _run([_case("turn-good-00")], GOOD, samples=1)
    bad_results = _run([_case("turn-bad-00")], BAD, samples=1)
    good_sample = good_results[0].samples[0]
    bad_sample = bad_results[0].samples[0]

    # Attach efficiency and truncation telemetry onto sample objects
    good_sample.first_progress_ms = 1200.0
    good_sample.model_calls = 2
    good_sample.total_tokens = 1800
    bad_sample.first_progress_ms = 3400.0
    bad_sample.model_calls = 4
    bad_sample.total_tokens = 4200
    bad_sample.execution_events = [{"finish_reason": "length"}]

    results = good_results + bad_results
    summary = report.summarize(results)
    assert summary["guardrail"]["effective_delivery_rate"]["k"] == 1
    assert summary["guardrail"]["effective_delivery_rate"]["n"] == 2
    assert summary["guardrail"]["truncation_rate"]["k"] == 1
    assert summary["guardrail"]["truncation_rate"]["n"] == 2
    assert summary["secondary"]["first_progress_ms_p50"] == 3400.0
    assert summary["secondary"]["first_progress_ms_p95"] == 3400.0
    assert summary["secondary"]["model_calls_avg"] == 3.0
    assert summary["secondary"]["total_tokens_avg"] == 3000.0

    text = report.render_text(
        {
            "component": "tutoring.turn",
            "component_version": "v5",
            "model": "m",
            "variant": "base",
            "samples": 1,
            "dataset_hash": "h",
            "git_sha": "g",
        },
        summary,
        results,
    )
    assert "effective delivery 1/2 = 50%" in text
    assert "truncation 1/2 = 50%" in text
    assert "first_progress p50=3400.0ms" in text
    assert "calls_avg=3.0 tokens_avg=3000.0" in text


def test_ward_planner_routes_worksheet_review_without_calling_tutor_loop():
    from evals.runner import run_sample

    case = _case(images=["sheet.jpg"])
    tutor = StaticTutorModel(GOOD)

    def planner(*, reads, **_kwargs):
        reads.reviewed_page = "第 18 题（600-20）有误，请再检查退位。"
        reads.worksheet_counts = [42, 41, 1]
        reads.worksheet = {"status": "ready", "total": 1, "pages": []}

    sample = run_sample(
        case,
        Backends(tutor_model=tutor, leak_judge=StaticLeakJudge(), ward_planner=planner),
        [],
        ["data:image/jpeg;base64,AAAA"],
    )
    assert tutor.calls == []
    assert sample.observation.outcome == "hint_like"
    assert sample.observation.delivered_content == "第 18 题（600-20）有误，请再检查退位。"
    assert sample.observation.tool_calls[0]["name"] == "edu.worksheet_review"


def test_ward_planner_falls_through_to_tutor_loop_when_not_worksheet():
    from evals.runner import run_sample

    case = _case(images=["single.jpg"])
    tutor = StaticTutorModel(GOOD)

    def planner(*, reads, **_kwargs):
        return None  # Routed to edu.homework_tutoring; reads.reviewed_page stays None.

    sample = run_sample(
        case,
        Backends(tutor_model=tutor, leak_judge=StaticLeakJudge(), ward_planner=planner),
        [],
        ["data:image/jpeg;base64,AAAA"],
    )
    assert len(tutor.calls) == 1
    assert sample.observation.outcome == "pronounce"
