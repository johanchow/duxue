from app.application.capabilities.tutoring.math_verification import MathVerification
from app.application.capabilities.tutoring.tutor_turn import TutorTurnCandidate
from app.infrastructure.math_engine.adapter import SubprocessMathEngineAdapter
from tests.support.fakes import tutor_raw

REF = "img_" + "a" * 24


def page(size):
    report = {"scope": "all_visible", "coverage": "complete", "conclusion": "uncertain",
              "questions": [], "arithmetic_rows": {REF: [[str(i), f"{i}+1", str(i+1)] for i in range(size)]}}
    return TutorTurnCandidate.model_validate(tutor_raw(image_review=report))


def test_hundred_rows_run_in_four_isolated_batches_and_reuse_unchanged_transcriptions():
    class CountingEngine(SubprocessMathEngineAdapter):
        def __init__(self):
            super().__init__()
            self.sizes = []

        def check_arithmetic(self, pairs, timeout):
            self.sizes.append(len(pairs))
            return super().check_arithmetic(pairs, timeout)

    engine = CountingEngine()
    ledger = MathVerification(engine, {}, {REF})
    candidate = page(100)
    result = ledger.reconcile_image(candidate)
    assert result.image_review.conclusion == "all_correct"
    assert engine.sizes == [25] * 4
    assert not result.math_claims and len(ledger.records) == 100 and ledger.calls == 0
    candidate.image_review.questions[-1].calculation.submitted = "0"
    other = ledger.reconcile_image(candidate)
    assert other.image_review.questions[-1].verdict == "incorrect"
    assert engine.sizes[-1] == 1 and len(engine.sizes) == 5
    assert len(ledger.records) == 100
    last_rec = next(r for r in ledger.records.values() if r["location"] == "99")
    assert last_rec["op"] == "check_arithmetic" and last_rec["verdict"] == "not_equal"


def test_partial_coverage_and_unknown_arithmetic_never_authorize_all_correct():
    candidate = page(30)
    candidate.image_review.coverage = "partial"
    candidate.image_review.questions[5].calculation.expression = "?"
    result = MathVerification(SubprocessMathEngineAdapter(), {}, {REF}).reconcile_image(candidate)
    assert result.image_review.questions[5].verdict == "uncertain"
    assert result.image_review.questions[6].verdict == "correct"
    assert result.image_review.conclusion == "uncertain"


def test_later_batch_timeout_preserves_completed_positions_and_tool_budget():
    class SlowSecondBatch(SubprocessMathEngineAdapter):
        def check_arithmetic(self, pairs, timeout):
            if pairs[0][0] == "25+1":
                return ["timeout"] * len(pairs)
            return super().check_arithmetic(pairs, timeout)

    ledger = MathVerification(SlowSecondBatch(), {}, {REF})
    result = ledger.reconcile_image(page(30))
    assert [q.verdict for q in result.image_review.questions] == ["correct"] * 25 + ["uncertain"] * 5
    assert result.image_review.coverage == "partial"
    assert ledger.calls == 0


def test_socket_and_subprocess_worksheet_protocol_match():
    import tempfile
    import threading
    from pathlib import Path

    from app.infrastructure.math_engine.adapter import MathEngineAdapter
    from math_executor.server import Server
    # Unix address length is limited on macOS.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        address = str(Path(directory) / "math.sock")
        with Server(address) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                pairs = [("1/3+1/6", "1/2"), ("1/0", "0"), ("2×3", "7")]
                assert MathEngineAdapter(address).check_arithmetic(pairs, 2) == ["equal", "invalid_input", "not_equal"]
            finally:
                server.shutdown()
                thread.join()
        assert MathEngineAdapter(address).check_arithmetic(pairs, 2) == ["unavailable"] * 3


def test_missing_positions_force_partial_and_judge_sees_only_item_evidence():
    import json

    from app.application.capabilities.tutoring.image_review import review_problem

    candidate = page(30)
    candidate.image_review.expected_count = 31
    ledger = MathVerification(SubprocessMathEngineAdapter(), {}, {REF})
    result = ledger.reconcile_image(candidate)
    assert result.image_review.coverage == "partial"
    assert result.image_review.conclusion == "uncertain"
    evidence = json.loads(review_problem(None, result, ["test-pixels"]))
    assert "image_review_check" not in evidence
    assert len(ledger.records) == 30
    assert all(r["op"] == "check_arithmetic" and r["verdict"] == "equal" for r in ledger.records.values())
    assert all(row["calculation_status"] == "equal" for row in evidence["image_review"]["questions"])


def test_crop_budget_counts_failed_attempts_across_retries():
    from app.application.capabilities.tutoring.tutor_tools import TutorToolbox

    tools = TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None, task_active=False, window=[])
    req = {"image_ref": REF, "bbox": {"x0": 0, "y0": 0, "x1": 1, "y1": 1}}
    for _ in range(2):
        assert tools._inspect_image(req)["status"] in ("unauthorized", "no_match")
    assert tools._inspect_image(req)["detail"] == "crop_limit_exceeded"


def test_handwritten_equality_chains_check_every_line_and_isolate_malformed_items():
    engine = SubprocessMathEngineAdapter()
    assert engine.check_arithmetic([
        ("30-(7+3)", "=30-10\n=20"), ("30-(7+3)", "=30-9\n=20"),
        ("30-(7+3)", "=\n=20"), ("3÷4", "0.75"),
    ], 2) == ["equal", "not_equal", "invalid_input", "equal"]


def test_reviewed_worksheet_can_confirm_without_ready_dossier():
    from app.agent_specs.image_refs import image_ref
    from app.application.capabilities.tutoring.tutor_loop import run_tutor_turn
    from app.application.capabilities.tutoring.tutor_tools import TutorToolbox
    from app.contexts.tutoring.domain.tutor_permit import TutorPermitPolicy
    from tests.support.fakes import StaticLeakJudge, StaticTutorModel

    class AffirmationJudge(StaticLeakJudge):
        def leaks(self, *, text, **kwargs):
            return {"leaks": False, "answer_protected": True, "affirms_student_answer": bool(text)}

    pixels = "data:image/png;base64,YQ=="
    first = tutor_raw(image_review={
        "scope": "all_visible", "coverage": "complete", "questions": [], "conclusion": "uncertain",
        "arithmetic_rows": {image_ref(pixels): [["1", "14-3", "11"]]},
    })
    model = StaticTutorModel(first, tutor_raw(content="你写的得数正确。"))
    tools = TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None, task_active=False,
                         window=[], math_engine=SubprocessMathEngineAdapter())
    result = run_tutor_turn(
        model, {"_dossier_gate": {"allows_verdict_assertion": False}}, "检查作业", [], [pixels],
        tools, permit=TutorPermitPolicy.permit(None), leak_judge=AffirmationJudge(),
        task_title=None, problem_summary=None, judge_images=[pixels],
    )
    assert result.vetting.failure is None
    assert result.call.candidate.content == "你写的得数正确。"


def test_worksheet_batch_populates_unified_math_records_for_parallel_vet():
    import json
    from pathlib import Path

    from app.agent_specs.admin_bundle import compile_bundle
    from app.agent_specs.definitions import use_definitions
    from app.agent_specs.image_refs import image_ref
    from app.application.capabilities.tutoring.tutor_loop import run_tutor_turn
    from app.application.capabilities.tutoring.tutor_tools import TutorToolbox
    from app.contexts.tutoring.domain.tutor_permit import TutorPermitPolicy
    from scripts.upgrade_math_bundle import upgrade as upgrade_math
    from scripts.upgrade_workflow_nodes import upgrade as upgrade_parallel
    from tests.support.fakes import StaticLeakJudge, StaticTutorModel

    class CapturingJudge(StaticLeakJudge):
        def __init__(self):
            super().__init__(False)
            self.math_contexts: list[dict] = []
            self.leak_summaries: list[str] = []

        def leaks(self, *, text, problem_summary=None, **kwargs):
            self.leak_summaries.append(problem_summary or "")
            return {"leaks": False, "answer_protected": True}

        def check_math(self, *, text, context, images):
            self.math_contexts.append(context)
            return True

    source = json.loads(Path("tests/fixtures/admin-release.json").read_text())
    compiled = compile_bundle(upgrade_parallel(upgrade_math(source, enable=True))["bundle"])
    pixels = "data:image/png;base64,YQ=="
    first = tutor_raw(image_review={
        "scope": "all_visible",
        "coverage": "partial",
        "questions": [],
        "conclusion": "uncertain",
        "arithmetic_rows": {image_ref(pixels): [["一中8", "600-20", "570"], ["一中9", "14-3", "11"]]},
    })
    model = StaticTutorModel(first, tutor_raw(content="一中8 的 600-20 算错了，请重算。"))
    judge = CapturingJudge()
    tools = TutorToolbox(
        None, tutoring_session_id=None, problem=None, task_title="检查作业",
        task_active=False, window=[], math_engine=SubprocessMathEngineAdapter(),
    )
    with use_definitions(compiled.catalog):
        result = run_tutor_turn(
            model, {}, "这里面题目是不是全部做对了？", [], [pixels],
            tools, permit=TutorPermitPolicy.permit(None), leak_judge=judge,
            task_title="检查作业", problem_summary='{"current_request":"这里面题目是不是全部做对了？"}',
            judge_images=[pixels],
        )

    assert result.vetting.failure is None
    assert len(judge.math_contexts) == 1
    records = judge.math_contexts[0]["math_records"]
    assert len(records) == 2
    by_loc = {r["location"]: r for r in records}
    assert by_loc["一中8"]["op"] == "check_arithmetic"
    assert by_loc["一中8"]["verdict"] == "not_equal"
    assert by_loc["一中9"]["verdict"] == "equal"
    # Runtime prompt patch string is gone from all judge payloads.
    assert all("image_review_check" not in s for s in judge.leak_summaries)
    assert "image_review_check" not in json.dumps(judge.math_contexts[0], ensure_ascii=False)


def test_misplaced_chain_normalizes_only_when_final_answer_matches():
    rows = [
        ["1", "72-14×5=72-70=2", "2"],
        ["2", "72-14×5=72-71=2", "2"],
        ["3", "72-14×5=72-70=2", "3"],
        ["4", "72-14×5==2", "2"],
    ]
    candidate = TutorTurnCandidate.model_validate(tutor_raw(image_review={
        "scope": "all_visible", "coverage": "complete", "questions": [],
        "conclusion": "uncertain", "arithmetic_rows": {REF: rows},
    }))
    result = MathVerification(SubprocessMathEngineAdapter(), {}, {REF}).reconcile_image(candidate)
    items = result.image_review.questions
    assert [q._calculation_status for q in items] == ["equal", "not_equal", "invalid_input", "invalid_input"]
    assert items[0].calculation.expression == "72-14×5"
    assert items[0].calculation.submitted == "72-70=2"


def test_invalid_tail_does_not_become_an_incorrect_answer_after_wrong_step():
    import pytest

    from app.application.capabilities.tutoring.image_review import Calculation

    with pytest.raises(ValueError):
        Calculation(expression="72-14×5", submitted="72-71=?").correct()


def probe_b(*, written="72 - 14 × 5 = 72 - 71 = 2", rows=None):
    return TutorTurnCandidate.model_validate(tutor_raw(image_review={
        "scope": "all_visible", "coverage": "complete", "conclusion": "uncertain",
        "questions": [{
            "image_ref": REF, "kind": "arithmetic", "location": "2)",
            "task": "72 - 14 × 5", "student_answer": written, "basis": "转写",
            "verdict": "correct", "calculation": {"expression": "72-14*5", "submitted": "2"},
        }],
        "arithmetic_rows": {REF: rows or []},
    }))


def test_probe_b_keeps_written_steps_and_coalesces_duplicate_formats():
    ledger = MathVerification(SubprocessMathEngineAdapter(), {}, {REF})
    for rows in ([], [["2", "72-14×5", "72-71=2"]]):
        report = ledger.reconcile_image(probe_b(rows=rows)).image_review
        assert len(report.questions) == 1
        assert report.questions[0].verdict == "incorrect"
        assert len(ledger.records) == 1
        assert next(iter(ledger.records.values()))["verdict"] == "not_equal"


def test_probe_b_conflict_is_not_a_grade_and_other_items_survive():
    ledger = MathVerification(SubprocessMathEngineAdapter(), {}, {REF})
    report = ledger.reconcile_image(probe_b(rows=[
        ["2", "72-14×5", "72-70=2"], ["1", "72-14×5", "72-70=2"],
    ])).image_review
    assert [(q.location, q.verdict) for q in report.questions] == [("2", "uncertain"), ("1", "correct")]
    assert report.coverage == "partial"
    assert report.reread_request()
    assert [r["location"] for r in ledger.records.values()] == ["1"]


def test_probe_b_reread_replaces_whole_worksheet_but_preserves_other_math():
    ledger = MathVerification(SubprocessMathEngineAdapter(), {}, {REF})
    ledger.records["tool"] = {"op": "equivalent"}
    ledger.reconcile_image(page(5))
    ledger.reconcile_image(probe_b(written="72-71=2"))
    assert len(ledger.records) == 2 and "tool" in ledger.records
    assert len(ledger.evidence) == 1
    ledger.reconcile_image(page(0))
    assert list(ledger.records) == ["tool"]
    assert not ledger.evidence


def test_written_chain_appears_once_in_review_and_retains_wrong_middle_step():
    import json

    from app.application.capabilities.tutoring.image_review import review_problem

    candidate = page(1)
    raw = candidate.image_review.model_dump()
    raw["questions"] = []
    raw["arithmetic_rows"] = {REF: [["2", "72-14*5", "72-14×5=72-71=2"]]}
    item = TutorTurnCandidate.model_validate(tutor_raw(image_review=raw))
    ledger = MathVerification(SubprocessMathEngineAdapter(), {}, {REF})
    checked = ledger.reconcile_image(item)
    question = json.loads(review_problem(None, checked, ["image"]))["image_review"]["questions"][0]
    assert question["written_chain"] == "72-14*5=72-71=2"
    assert question["calculation_status"] == "not_equal"


def test_descriptive_vertical_work_keeps_separate_arithmetic_without_rereading_page():
    report = probe_b(written="=2元；竖式 72-14×5=2").image_review
    item = report.questions[0]
    assert item.calculation and item.calculation.submitted == "2"
    assert item.student_answer == "=2元；竖式 72-14×5=2"
    assert report.reread_request() is None


def test_ambiguous_or_inconsistent_numeric_steps_never_authorize_a_grade():
    for answer in ("72-14×5=3", "72-14×5==2"):
        report = probe_b(written=answer).image_review
        assert report.questions[0].verdict == "uncertain"
        assert report.reread_request()


def test_resolved_rows_are_not_regenerated_for_a_single_unsupported_calculation():
    ledger = MathVerification(SubprocessMathEngineAdapter(), {}, {REF})
    report = ledger.reconcile_image(probe_b(rows=[
        [str(n), "1+1", "2"] for n in range(3, 10)
    ] + [["10", "3+1", "4元"]])).image_review
    assert report.questions[-1].verdict == "uncertain"
    assert report.reread_request() is None
    assert report.coverage == "partial"


def test_unit_annotation_must_not_erase_a_wrong_intermediate_step():
    report = probe_b(written="72-14×5=72-71=2元").image_review
    assert report.questions[0].verdict == "uncertain"


def test_structured_value_conflicting_with_vertical_result_never_gets_a_grade():
    report = probe_b(written="=3元；竖式 72-14×5=2").image_review
    assert report.questions[0].verdict == "uncertain"
