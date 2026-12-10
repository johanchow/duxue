"""Typed, image-bound verification evidence, separate from the visible reply."""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from app.agent_specs.image_refs import image_ref


_PROTOCOL_HINTS: dict[str, str] = {
    'unreadable_requires_uncertainty': 'kind=unreadable 的条目必须将 verdict 设为 uncertain。',
    'arithmetic_requires_transcribed_calculation': 'kind=arithmetic 的条目必须附带完整转写的 calculation（expression 与 submitted）。',
    'calculation_verdict_mismatch': 'verdict 必须与 calculation 复算结果一致，无法确认时设为 uncertain。',
    'not_checking_cannot_include_grading_claims': 'conclusion=not_checking 时 questions 必须为空列表。',
    'image_review_questions_required': 'conclusion 不是 not_checking 时 questions 至少包含一条题目记录。',
    'duplicate_image_review_question': '同一 (image_ref, location, task) 不得重复出现，请去重或区分各小题。',
    'all_correct_requires_complete_correct_evidence': 'conclusion=all_correct 要求 coverage=complete 且所有条目 verdict 均为 correct。',
    'incorrect_claim_requires_question_evidence': 'conclusion=some_incorrect 至少需要一条 verdict=incorrect 的题目记录。',
    'image_review_required_for_image_work': '含图片的作业回复必须提供结构化 image_review。',
    'image_review_references_unselected_image': '每条记录的 image_ref 必须来自本轮已授权的图片引用列表。',
    'all_correct_requires_every_selected_image': 'conclusion=all_correct 必须覆盖本轮所有已选图片。',
}


class ImageReviewProtocolError(ValueError):
    def __init__(self, code: str, location: str | None = None, *, hint: str | None = None):
        self.code, self.location = code, location
        self.hint = hint if hint is not None else _PROTOCOL_HINTS.get(code)
        super().__init__(code + (':' + location if location else ''))

    def feedback(self) -> str:
        payload = {
            'kind': 'image_review_protocol_error',
            'error_code': self.code,
            'location': self.location,
        }
        if self.hint:
            payload['hint'] = self.hint
        return json.dumps(payload, ensure_ascii=False)


class Calculation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expression: str = Field(min_length=1, max_length=120)
    submitted: str = Field(min_length=1, max_length=300)

    def correct(self) -> bool:
        from math_executor.arithmetic import arithmetic_equal
        return arithmetic_equal(self.expression, self.submitted)


class QuestionReview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    image_ref: str = Field(pattern=r'^img_[a-f0-9]{24}$')
    kind: Literal['arithmetic', 'other', 'unreadable']
    location: str = Field(min_length=1, max_length=100)
    task: str = Field(min_length=1, max_length=300)
    student_answer: str | None = Field(max_length=300)
    verdict: Literal['correct', 'incorrect', 'uncertain']
    basis: str = Field(min_length=1, max_length=300)
    calculation: Calculation | None = None

    _calculation_status: str | None = PrivateAttr(default=None)

    def validate_calculation(self, *, externally_verified: bool = False):
        if self.kind == 'unreadable' and self.verdict != 'uncertain':
            raise ImageReviewProtocolError('unreadable_requires_uncertainty', self.location)
        if self.kind == 'arithmetic' and self.calculation is None:
            raise ImageReviewProtocolError('arithmetic_requires_transcribed_calculation', self.location)
        if self.calculation is not None and not externally_verified:
            correct = self.calculation.correct()
            expected = 'correct' if correct else 'incorrect'
            if self.verdict not in (expected, 'uncertain'):
                raise ImageReviewProtocolError('calculation_verdict_mismatch', self.location)


class ImageReview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    conclusion: Literal['all_correct', 'some_incorrect', 'uncertain', 'not_checking']
    scope: Literal['all_visible', 'specified'] = 'specified'
    coverage: Literal['complete', 'partial'] = 'partial'
    questions: list[QuestionReview]
    expected_count: int | None = Field(default=None, gt=0)
    arithmetic_rows: dict[str, list[tuple[str, str, str]]] = Field(default_factory=dict, exclude=True)

    _visual_review_passed: bool = PrivateAttr(default=False)

    @model_validator(mode="after")
    def expand_transcriptions(self):
        for ref, rows in self.arithmetic_rows.items():
            for location, expression, submitted in rows:
                self.questions.append(QuestionReview(
                    image_ref=ref, location=location, kind="arithmetic", task=expression,
                    student_answer=submitted, calculation=Calculation(expression=expression, submitted=submitted),
                    verdict="correct", basis="待复算",
                ))
        self.arithmetic_rows.clear()
        return self

    def complete_coverage(self, image_refs):
        return (
            self.coverage == "complete"
            and (self.expected_count is None or len(self.questions) == self.expected_count)
            and (self.scope != "all_visible" or {q.image_ref for q in self.questions} == image_refs)
            and all(q.kind != "unreadable" for q in self.questions)
        )

    def supported_conclusion(self):
        if self.conclusion == 'not_checking' and self.questions:
            raise ImageReviewProtocolError('not_checking_cannot_include_grading_claims')
        if self.conclusion != 'not_checking' and not self.questions:
            raise ImageReviewProtocolError('image_review_questions_required')
        seen: set[tuple[str, str, str]] = set()
        for q in self.questions:
            key = (q.image_ref, q.location, q.task.strip())
            if key in seen:
                raise ImageReviewProtocolError('duplicate_image_review_question', q.location)
            seen.add(key)
        if self.conclusion == 'all_correct' and (
            self.coverage != 'complete' or any(q.verdict != 'correct' for q in self.questions)
        ):
            raise ImageReviewProtocolError('all_correct_requires_complete_correct_evidence')
        if self.conclusion == 'some_incorrect' and not any(q.verdict == 'incorrect' for q in self.questions):
            raise ImageReviewProtocolError('incorrect_claim_requires_question_evidence')
        return self


def reconcile_calculations(report: ImageReview) -> ImageReview:
    """Recompute only explicitly transcribed arithmetic; never infer image text.

    Pixel transcription and coverage still require the independent visual judge.
    Uncertain readings remain uncertain, even if their possible numbers agree.
    """
    questions = []
    verdict_changed = False
    for question in report.questions:
        if question.calculation is not None and question.verdict != 'uncertain':
            verdict = 'correct' if question.calculation.correct() else 'incorrect'
            if verdict != question.verdict:
                verdict_changed = True
            # The calculator establishes final-value correctness only. A model's
            # unverified diagnosis of an intermediate step is not calculator evidence.
            question = question.model_copy(update={
                'verdict': verdict,
                'basis': '仅复算转写原式与最终作答，未核验中间步骤',
            })
        questions.append(question)
    conclusion = report.conclusion
    if verdict_changed and any(question.verdict == 'incorrect' for question in questions):
        conclusion = 'some_incorrect'
    elif verdict_changed and report.coverage == 'complete' and all(question.verdict == 'correct' for question in questions):
        conclusion = 'all_correct'
    elif verdict_changed:
        conclusion = 'uncertain'
    return ImageReview.model_validate({**report.model_dump(), 'questions': questions, 'conclusion': conclusion})


def validate_image_review(candidate, images: list[str | None], *, external_calculations: bool = False) -> None:
    refs = {image_ref(value) for value in images if value}
    if not refs:
        return
    if candidate.work is not None and candidate.image_review is None:
        raise ImageReviewProtocolError('image_review_required_for_image_work')
    report = candidate.image_review
    if report is None:
        return
    report.supported_conclusion()
    for question in report.questions:
        question.validate_calculation(externally_verified=external_calculations)
    if any(q.image_ref not in refs for q in report.questions):
        raise ImageReviewProtocolError('image_review_references_unselected_image')
    if report.conclusion == 'all_correct' and {q.image_ref for q in report.questions} != refs:
        raise ImageReviewProtocolError('all_correct_requires_every_selected_image')


def review_problem(summary: str | None, candidate, images: list[str]) -> str | None:
    if not images:
        return summary
    try:
        body = json.loads(summary or '{}')
    except ValueError:
        body = {'protected_problem_context': summary}
    if not isinstance(body, dict):
        body = {'protected_problem_context': body}
    body['selected_image_refs'] = list(dict.fromkeys(image_ref(value) for value in images))
    report = candidate.image_review
    body['image_review'] = report.model_dump(mode='json') if report else None
    if report:
        for row, question in zip(body['image_review']['questions'], report.questions, strict=True):
            if question._calculation_status:
                row["calculation_status"] = question._calculation_status
                row.pop("basis", None)
                if (row["calculation"]["expression"] == row["task"]
                        and row["calculation"]["submitted"] == row["student_answer"]):
                    row.pop("calculation")
    return json.dumps(body, ensure_ascii=False)


def require_configuration(bundle: dict) -> None:
    """Deployment capability handshake; the marker is a protocol ID, not semantics."""
    for filename in ('agents/tutoring.turn.json', 'agents/tutoring.image-target.json',
                     'gates/tutoring.leak-judge.json'):
        prompt_obj = bundle['files'][filename]['prompt']
        full_prompt = '\n'.join(
            [prompt_obj['template'], *(f['template'] for f in prompt_obj.get('fragments', {}).values())]
        )
        if '[image-review.v1]' not in full_prompt:
            raise ValueError(f'{filename}: Admin发布尚未声明image-review.v1，先发布已验证的配置再部署，保留当前服务')
