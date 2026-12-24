"""Partial image evidence must survive a pending whole-problem dossier."""

import pytest

from app.application.capabilities.tutoring.image_review import (
    ImageReview,
    QuestionReview,
)
from app.application.capabilities.tutoring.tutor_loop import (
    _response_image_review_observation,
    _verdict_assertion_allowed,
)


def report():
    return ImageReview(
        conclusion="uncertain",
        coverage="partial",
        scope="all_visible",
        questions=[
            QuestionReview(
                image_ref="img_0123456789abcdef01234567",
                kind="other",
                location="a",
                task="geometry",
                student_answer="submitted",
                verdict="correct",
                basis="independent visual reasoning",
            ),
            QuestionReview(
                image_ref="img_0123456789abcdef01234567",
                kind="unreadable",
                location="b",
                task="drawing",
                student_answer=None,
                verdict="uncertain",
                basis="unreadable",
            ),
        ],
    )


@pytest.mark.parametrize("reviewed", [False, True])
@pytest.mark.parametrize(
    "env",
    [
        {"_dossier_gate": {"allows_verdict_assertion": False}},
        {"_enforce_confidence_gate": True},
    ],
)
def test_partial_geometry_preserves_only_independently_reviewed_verdicts(reviewed, env):
    evidence = report()
    evidence._visual_review_passed = reviewed
    obs = _response_image_review_observation(env, evidence)
    assert obs["verdict_assertion_allowed"] is reviewed
    assert obs["image_review"]["questions"][0]["verdict"] == (
        "correct" if reviewed else "unverified"
    )
    assert obs["image_review"]["questions"][1]["verdict"] == "uncertain"
    assert evidence.questions[0].verdict == "correct"
    if reviewed:
        assert obs["verified_question_refs"] == [
            {"image_ref": evidence.questions[0].image_ref, "location": "a"}
        ]
        assert "response_constraint" in obs


def test_uncertain_only_report_never_grants_verdict_authority():
    evidence = report()
    evidence.questions = evidence.questions[1:]
    evidence._visual_review_passed = True
    assert not _verdict_assertion_allowed(
        {"_dossier_gate": {"allows_verdict_assertion": False}}, image_review=evidence
    )


def test_pending_dossier_delivers_reviewed_partial_geometry_without_repair():
    import json

    from app.agent_specs.image_refs import image_ref
    from app.application.capabilities.tutoring.tutor_loop import run_tutor_turn
    from app.application.capabilities.tutoring.tutor_tools import TutorToolbox
    from app.contexts.tutoring.domain.tutor_permit import TutorPermitPolicy
    from tests.support.fakes import StaticTutorModel, tutor_raw

    pixels = "data:image/jpeg;base64,YQ=="
    evidence = report()
    for question in evidence.questions:
        question.image_ref = image_ref(pixels)
    model = StaticTutorModel(
        tutor_raw(content="待核验", image_review=evidence.model_dump()),
        tutor_raw(content="a题已经核验正确；b题看不清，请补拍b题。"),
    )

    class IndependentJudge:
        def leaks(self, **kwargs):
            return {
                "leaks": False,
                "reason": None,
                "answer_protected": True,
                "student_answer_correct": "partial",
                "affirms_student_answer": bool(kwargs["text"]),
            }

    result = run_tutor_turn(
        model,
        {"_dossier_gate": {"allows_verdict_assertion": False}},
        "{}",
        [],
        [pixels],
        TutorToolbox(
            None,
            tutoring_session_id=None,
            problem=None,
            task_title=None,
            task_active=False,
            window=[],
        ),
        permit=TutorPermitPolicy.permit(None),
        leak_judge=IndependentJudge(),
        task_title=None,
        problem_summary=json.dumps({"current_request": "检查作业"}),
        judge_images=[pixels],
    )
    assert result.vetting.failure is None
    assert result.leak_retried is False
    assert result.call.used_calls == 2
    assert result.call.candidate.content == "a题已经核验正确；b题看不清，请补拍b题。"
    assert model.calls[1]["current_images"] == []
    assert result.call.candidate.image_review.questions[1].verdict == "uncertain"


def test_uncertain_only_reports_expose_missing_count_without_assuming_correctness():
    evidence = report()
    evidence.expected_count = 45
    evidence.questions = evidence.questions[1:]
    evidence._visual_review_passed = True
    obs = _response_image_review_observation({"_enforce_confidence_gate": True}, evidence)
    assert obs["coverage_summary"] == {"verified": 0, "uncertain": 1, "uncovered": 44}
    assert not obs["verdict_assertion_allowed"]


@pytest.mark.parametrize("repair", ["complete", "drops_row", "tool"])
def test_invalid_calculation_gets_bounded_reread_preserving_valid_rows(repair):
    import json

    from app.agent_specs.image_refs import image_ref
    from app.application.capabilities.tutoring.tutor_loop import run_tutor_turn
    from app.application.capabilities.tutoring.tutor_tools import TutorToolbox
    from app.contexts.tutoring.domain.tutor_permit import TutorPermitPolicy
    from app.infrastructure.math_engine.adapter import SubprocessMathEngineAdapter
    from tests.support.fakes import StaticLeakJudge, StaticTutorModel, tutor_raw

    pixels = "data:image/jpeg;base64,YQ=="
    ref = image_ref(pixels)

    def grade(rows):
        return tutor_raw(content="待核验", image_review={
            "scope": "all_visible", "coverage": "complete", "conclusion": "uncertain",
            "questions": [], "expected_count": 2, "arithmetic_rows": {ref: rows},
        })

    good, fixed = ["一", "1+1", "2"], ["二", "2+3", "5"]
    first = grade([good, ["二", "2+?", "5"]])
    second = {"tool": "unknown"} if repair == "tool" else grade(
        [good, fixed] if repair == "complete" else [fixed])
    model = StaticTutorModel(first, second, tutor_raw(content="核对结果"))
    tools = TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None,
                         task_active=False, window=[], math_engine=SubprocessMathEngineAdapter())
    result = run_tutor_turn(
        model, {"_enforce_confidence_gate": True}, "检查", [], [pixels], tools,
        permit=TutorPermitPolicy.permit(None), leak_judge=StaticLeakJudge(False),
        task_title=None, problem_summary=None, judge_images=[pixels],
    )
    assert json.loads(model.calls[1]["repair_error"])["invalid_calculations"][0]["location"] == "二"
    assert result.vetting.failure is None
    obs = model.calls[-1]["observations"][-1]
    assert obs["verified_question_refs"][0]["location"] == "一"
    assert obs["coverage_summary"]["verified"] == (2 if repair == "complete" else 1)
    assert result.call.used_calls <= 4
    records = {r["location"]: r for r in tools.worksheet_verification.records.values()}
    assert records["一"]["verdict"] == "equal"
    assert records["二"]["expression"] == ("2+3" if repair == "complete" else "2+?")


def test_incomplete_reread_discloses_missing_scope_before_final_judge():
    from app.agent_specs.image_refs import image_ref
    from app.application.capabilities.tutoring.tutor_loop import run_tutor_turn
    from app.application.capabilities.tutoring.tutor_tools import TutorToolbox
    from app.contexts.tutoring.domain.tutor_permit import TutorPermitPolicy
    from tests.support.fakes import StaticLeakJudge, StaticTutorModel, tutor_raw

    pixels = "data:image/jpeg;base64,YQ=="
    evidence = report()
    evidence.expected_count = 45
    for item in evidence.questions:
        item.image_ref = image_ref(pixels)
    draft = tutor_raw(content="待核验", image_review=evidence.model_dump())
    model = StaticTutorModel(draft, draft, tutor_raw(content="请补拍第二格。"))
    judge = StaticLeakJudge(False)
    result = run_tutor_turn(
        model, {"_enforce_confidence_gate": True}, "检查", [], [pixels],
        TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None,
                     task_active=False, window=[]),
        permit=TutorPermitPolicy.permit(None), leak_judge=judge,
        task_title=None, problem_summary=None, judge_images=[pixels],
    )
    assert result.vetting.failure is None
    assert len(model.calls) == 3
    text = result.call.candidate.content
    assert "已核验 1 项" in text and "1 项暂无法判断" in text
    assert "43 项尚未核验" in text
    assert text == judge.texts[-1]


def test_gap_preserves_complete_feedback_when_scope_pushes_reply_over_limit():
    evidence = report()
    evidence.expected_count = 3
    evidence._visual_review_passed = True
    prefix = "已核验 1 项，1 项暂无法判断，另有 1 项尚未核验。\n\n"
    first = "第一项的计算正确。" + "验算过程" * 285 + "。"
    content = first + "\n第二项" + "字迹不清" * 10
    assert len(content) <= 1200 < len(prefix + content)
    assert evidence.disclose_gap(content) == prefix + first + "…"


def test_gap_keeps_exact_fit_and_truncates_unbroken_feedback():
    evidence = report()
    evidence.expected_count = 3
    evidence._visual_review_passed = True
    prefix = "已核验 1 项，1 项暂无法判断，另有 1 项尚未核验。\n\n"
    budget = 1200 - len(prefix)
    assert evidence.disclose_gap("甲" * budget) == prefix + "甲" * budget
    assert evidence.disclose_gap("甲" * (budget + 1)) == prefix + "甲" * (budget - 1) + "…"


@pytest.mark.parametrize("second_approval", [True, False])
def test_disputed_row_is_withheld_and_remaining_report_requires_new_approval(second_approval):
    import json

    from app.agent_specs.image_refs import image_ref
    from app.application.capabilities.tutoring.tutor_loop import run_tutor_turn
    from app.application.capabilities.tutoring.tutor_tools import TutorToolbox
    from app.contexts.tutoring.domain.tutor_permit import TutorPermitPolicy
    from app.infrastructure.math_engine.adapter import SubprocessMathEngineAdapter
    from tests.support.fakes import StaticLeakJudge, StaticTutorModel, tutor_raw

    class ItemJudge(StaticLeakJudge):
        def leaks(self, *, text, problem_summary, **kwargs):
            self.texts.append(text)
            if text:
                return False
            self.problems.append(json.loads(problem_summary))
            if len(self.problems) == 1:
                return {"leaks": True, "reason": "premature_conclusion",
                        "evidence_issues": [{"row": 2, "reason": "unreadable"}]}
            return not second_approval

    pixels = "data:image/jpeg;base64,YQ=="
    ref = image_ref(pixels)
    draft = tutor_raw(content="待核验", image_review={
        "scope": "all_visible", "conclusion": "uncertain", "coverage": "complete",
        "expected_count": 2, "questions": [], "arithmetic_rows": {ref: [
            ["一", "1+1", "2"], ["二", "2+2", "3"],
        ]},
    })
    model = StaticTutorModel(draft, tutor_raw(content="第一项正确，第二项请补拍。"))
    judge = ItemJudge()
    tools = TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None,
                         task_active=False, window=[], math_engine=SubprocessMathEngineAdapter())
    result = run_tutor_turn(
        model, {"_enforce_confidence_gate": True}, "检查", [], [pixels], tools,
        permit=TutorPermitPolicy.permit(None), leak_judge=judge,
        task_title=None, problem_summary=None, judge_images=[pixels],
    )
    assert len(judge.problems) == 2
    second = judge.problems[1]
    assert [q["verdict"] for q in second["image_review"]["questions"]] == ["correct", "uncertain"]
    assert [r["location"] for r in second["math_records"]] == ["一"]
    if second_approval:
        assert result.vetting.failure is None
        assert judge.texts[-1] == "第一项正确，第二项请补拍。"
        assert len(model.calls) == 2
    else:
        assert result.vetting.failure
        assert not any(judge.texts)


@pytest.mark.parametrize("rows", [[0], [3], [1, 1], [1, 2]])
def test_no_partial_approval_for_global_invalid_or_all_disputed_rows(rows):
    from app.agent_specs.worksheet_review import EvidenceIssue

    issues = [EvidenceIssue(row=i, reason="transcription") for i in rows]
    assert report().for_recheck(issues) is None


def test_missing_row_recheck_preserves_requested_scope_without_phantom_position():
    from app.agent_specs.worksheet_review import EvidenceIssue

    draft = report()
    draft.expected_count = 2
    reduced = draft.for_recheck([EvidenceIssue(row=2, reason="not_visible")])
    assert reduced._visual_review_passed is False
    assert [q.location for q in reduced.questions] == ["a"]
    assert reduced.coverage_summary()["uncovered"] == 1
    assert len(draft.questions) == 2


def test_timeout_summary_uses_only_independently_verified_counts():
    from app.application.capabilities.tutoring.image_review import ImageReview, QuestionReview

    rows = [
        QuestionReview(
            image_ref="img_" + "a" * 24, kind="other" if i < 10 else "unreadable",
            location=f"绝密{i}", task="不要输出", student_answer="A" if i < 10 else None,
            verdict="correct" if i < 10 else "uncertain", basis="不可引用",
        ) for i in range(12)
    ]
    report = ImageReview(conclusion="uncertain", expected_count=15, questions=rows)
    assert report.delivery_status() is None
    report._visual_review_passed = True
    assert report.delivery_status() == "已核验 10 项，另有 3 项尚未核验，2 项看不清，请补拍。"
    report.questions[0].student_answer = None
    assert report.delivery_status().startswith("已核验 9 项，另有 4 项尚未核验")
    report.expected_count = 5
    assert report.delivery_status() is None
