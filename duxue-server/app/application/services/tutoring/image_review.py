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


def _notation(text: str) -> str:
    # Compare transcriptions only. Never evaluate a whitespace-stripped expression.
    return "".join(text.split()).replace("×", "*").replace("÷", "/")


def _position(label: str) -> str:
    label = label.strip()
    # Only standalone numbered labels. Preserve composite identifiers such as 2(1).
    number = label[:-1].rstrip() if label.endswith((")", "）")) else label
    return number if number.isdecimal() else label


class Calculation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expression: str = Field(min_length=1, max_length=120)
    submitted: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def separate_written_steps(self):
        # A duplicated final term makes the misplaced chain unambiguous.
        original, separator, chain = self.expression.partition("=")
        if (
            separator and original.strip() and all(step.strip() for step in chain.split("="))
            and _notation(self.submitted) in {_notation(chain), _notation(chain.rsplit("=", 1)[-1])}
        ):
            self.expression = original.strip()
            self.submitted = chain.strip()
        # A full written equality can also arrive in the answer column.
        first, separator, tail = self.submitted.partition("=")
        if (separator and _notation(first) == _notation(self.expression)
                and all(step.strip() for step in tail.split("="))):
            self.submitted = tail.strip()
        return self

    def correct(self) -> bool:
        from math_executor.arithmetic import check_arithmetic_batch

        status = check_arithmetic_batch([[self.expression, self.submitted]])["results"][0]
        if status == "invalid_input":
            raise ValueError("invalid_calculation")
        return status == "equal"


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
    _needs_reread: bool = PrivateAttr(default=False)

    def uncertain_copy(self, reason):
        result = self.model_copy(update={
            "kind": "unreadable", "verdict": "uncertain", "calculation": None,
            "basis": reason, "student_answer": None, "task": "待核对原图",
        })

        result._needs_reread = True
        result._calculation_status = None
        return result

    def with_written_steps(self):
        calc = self.calculation
        answer = self.student_answer
        if not calc or not answer or "=" not in answer or "=" in calc.expression:
            return self
        written = answer.strip().removeprefix("=")
        first, sep, rest = written.partition("=")
        if sep and _notation(first) == _notation(calc.expression):
            written = rest
        # Only a chain in the executor's arithmetic alphabet can extend the
        # structured calculation. Preserve annotations verbatim for visual review.
        submitted = calc.submitted.strip().removeprefix("=")
        if any(not c.isspace() and c not in "0123456789.+-*/×÷()=" for c in written):
            # A standalone result with a unit followed by a repeated vertical
            # equality is display evidence. Check both copies against the
            # structured result; never strip a unit from an intermediate step.
            head, _, note = written.replace("；", ";").partition(";")
            value = _notation(submitted)
            raw = _notation(head)
            unit = raw.removeprefix(value)
            if (value and raw.startswith(value) and (not unit or unit.isalpha())
                    and ("=" not in note or (note.count("=") == 1
                         and _notation(note.partition("=")[2]) == value))):
                return self
            return self.uncertain_copy("转写步骤无法对齐")
        if _notation(written) == _notation(submitted):
            return self
        # Only combine consistent suffixes. A conflict requires rereading the pixels.
        if not written.strip() or not all(step.strip() for step in written.split("=")):
            return self.uncertain_copy("转写步骤缺失")
        if _notation(submitted).endswith("=" + _notation(written)):
            return self
        if not _notation(written).endswith("=" + _notation(submitted)):
            return self.uncertain_copy("转写步骤冲突")
        return self.model_copy(update={"calculation": calc.model_copy(update={"submitted": written})})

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
    _duplicate_position: str | None = PrivateAttr(default=None)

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
        by_position = {}
        for item in self.questions:
            item = item.with_written_steps()
            item = item.model_copy(update={"location": _position(item.location) or item.location})
            # A section label may cover multiple distinct expressions. Only
            # coalesce equivalent arithmetic transcriptions at the same position.
            original = _notation(item.calculation.expression) if item.calculation else item.task.strip()
            key = (item.image_ref, item.location, original)
            previous = by_position.get(key)
            if previous is not None:
                if previous == item or not (previous.calculation and item.calculation):
                    self._duplicate_position = item.location
                    continue
                a, b = previous.calculation, item.calculation
                if (a and b and previous.verdict != "uncertain" and item.verdict != "uncertain"
                        and _notation(a.expression) == _notation(b.expression)
                        and _notation(a.submitted) == _notation(b.submitted)):
                    continue
                item = item.uncertain_copy("同一位置的转写冲突")
            by_position[key] = item
        self.questions = list(by_position.values())
        return self

    def for_recheck(self, issues):
        """Redact disputed items for an independent second inspection, never approve here."""
        if not issues:
            return None
        rows = {issue.row for issue in issues}
        if len(rows) != len(issues) or not rows <= set(range(1, len(self.questions) + 1)):
            return None
        if any(issue.reason in {"coverage", "other"} for issue in issues):
            return None
        removed = {issue.row for issue in issues if issue.reason == "not_visible"}
        remaining = [
            q.uncertain_copy("该位置需补充清晰图片") if i in rows else q
            for i, q in enumerate(self.questions, 1) if i not in removed
        ]
        if not any(q.verdict != "uncertain" for q in remaining):
            return None
        result = self.model_copy(update={
            "questions": remaining, "coverage": "partial",
            "conclusion": "some_incorrect" if any(q.verdict == "incorrect" for q in remaining) else "uncertain",
        })
        result._visual_review_passed = False
        return result

    def coverage_summary(self):
        verified = sum(
            q.verdict in {"correct", "incorrect"} for q in self.questions
        ) if self._visual_review_passed else 0
        count = len(self.questions)
        return {
            "verified": verified,
            "uncertain": count - verified,
            "uncovered": self.expected_count - count
            if self.expected_count is not None and self.expected_count >= count else None,
        }

    def delivery_status(self) -> str | None:
        """Status only. Never interpolate a model-generated location, answer or basis."""
        if not self._visual_review_passed or self._duplicate_position:
            return None
        total = self.expected_count if self.expected_count is not None else len(self.questions)
        if total < len(self.questions):
            return None
        checked = sum(
            q.kind != "unreadable" and q.verdict != "uncertain" and bool((q.student_answer or "").strip())
            for q in self.questions
        )
        if not checked:
            return None
        unreadable = sum(q.kind == "unreadable" for q in self.questions)
        pending = total - checked - unreadable
        parts = [f"已核验 {checked} 项"]
        if pending:
            parts.append(f"另有 {pending} 项尚未核验")
        if unreadable:
            parts.append(f"{unreadable} 项看不清，请补拍")
        return "，".join(parts) + "。"

    def disclose_gap(self, content: str) -> str:
        counts = self.coverage_summary()
        if not self._visual_review_passed or not counts["uncovered"]:
            return content
        scope = (
            f"已核验 {counts['verified']} 项，{counts['uncertain']} 项暂无法判断，"
            f"另有 {counts['uncovered']} 项尚未核验。"
        )
        prefix = f"{scope}\n\n"
        budget = 1200 - len(prefix)
        if len(content) <= budget:
            return prefix + content

        # Prefer a nearby complete item without discarding a long single line.
        excerpt = content[: budget - 1]
        end = max(excerpt.rfind(mark) for mark in "\n。！？!?") + 1
        if end and len(excerpt) - end <= len(prefix):
            excerpt = excerpt[:end]
        return prefix + excerpt.rstrip() + "…"

    def reread_request(self):
        invalid = [
            {"image_ref": q.image_ref, "location": q.location}
            for q in self.questions if q._calculation_status == "invalid_input"
            or q._needs_reread
        ]
        missing = self.expected_count is not None and len(self.questions) != self.expected_count
        if not missing:
            if not invalid:
                return None
            # A whole-page regeneration for a minority of unsupported rows is
            # expensive and may change unrelated answers. Keep them uncertain.
            checked = sum(q.verdict != "uncertain" for q in self.questions)
            if checked > len(invalid):
                return None
        return json.dumps({
            "kind": "image_coverage_gap" if missing else "invalid_calculation",
            "transcribed": len(self.questions),
            "expected": self.expected_count,
            "invalid_calculations": invalid,
            "instruction": (
                "重新核对缺项和格式异常位置。expression 只填原式，submitted 保留作答的每个等号步骤。"
                "返回完整累计记录，保留已读项，读不清标 uncertain，未覆盖标 partial，不推算字迹。"
            ),
        }, ensure_ascii=False)

    def preserves_review(self, previous):
        if self.conclusion == "not_checking" or self.scope != previous.scope:
            return False
        if previous.expected_count is not None and self.expected_count != previous.expected_count:
            return False
        def resolved(report):
            return {(q.image_ref, q.location, q.task, q.student_answer, q.verdict)
                    for q in report.questions if q.verdict != "uncertain"}
        return resolved(previous) <= resolved(self) and len(self.questions) >= len(previous.questions)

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
        if self._duplicate_position:
            raise ImageReviewProtocolError("duplicate_image_review_question", self._duplicate_position)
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
            # Never endorse a model's diagnosis beyond the transcribed equalities.
            question = question.model_copy(update={
                'verdict': verdict,
                'basis': (
                    "仅复算已转写的各步等式，未核验解题方法"
                    if "=" in question.calculation.submitted.strip().removeprefix("=")
                    else "仅复算转写原式与最终作答，未核验中间步骤"
                ),
            })
        questions.append(question)
    conclusion = report.conclusion
    if verdict_changed and any(question.verdict == 'incorrect' for question in questions):
        conclusion = 'some_incorrect'
    elif verdict_changed and report.coverage == 'complete' and all(question.verdict == 'correct' for question in questions):
        conclusion = 'all_correct'
    elif verdict_changed:
        conclusion = 'uncertain'
    return report.model_copy(update={'questions': questions, 'conclusion': conclusion})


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
        rows = body['image_review']['questions']
        for index, (row, question) in enumerate(zip(rows, report.questions, strict=True), 1):
            if body.get("image_review_phase") == "evidence_only":
                row["row"] = index
            if question._calculation_status:
                row["calculation_status"] = question._calculation_status
                if question._calculation_status in {"equal", "not_equal"}:
                    calc = question.calculation
                    row["written_chain"] = calc.expression + "=" + calc.submitted.strip().removeprefix("=")
                row.pop("basis", None)
                if (row["calculation"]["expression"] == row["task"]
                        and row["calculation"]["submitted"] == row["student_answer"]):
                    row.pop("calculation")
    return json.dumps(body, ensure_ascii=False)


def require_configuration(bundle: dict) -> None:
    """Deployment capability handshake; the marker is a protocol ID, not semantics."""
    if "agents/edu.main-agent.json" in bundle["files"]:
        from app.agent_specs.professional import require_education_contracts

        require_education_contracts(bundle["files"])
    for filename in ('agents/tutoring.turn.json', 'agents/tutoring.image-target.json',
                     'gates/tutoring.leak-judge.json'):
        prompt_obj = bundle['files'][filename]['prompt']
        full_prompt = '\n'.join(
            [prompt_obj['template'], *(f['template'] for f in prompt_obj.get('fragments', {}).values())]
        )
        if '[image-review.v1]' not in full_prompt:
            raise ValueError(f'{filename}: Admin发布尚未声明image-review.v1，先发布已验证的配置再部署，保留当前服务')
