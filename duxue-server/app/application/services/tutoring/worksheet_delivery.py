"""Fixed-format feedback for one numbered worksheet in the main loop."""

import json
from collections import Counter

from pydantic import BaseModel

from app.agent_specs.image_refs import image_ref
from app.agent_specs.runtime import notify_node_started
from app.agent_specs.worksheet_review import ArithmeticPage
from app.application.gates.catalog import WORKSHEET
from app.application.gates.exit_checks import _check_text_leak
from app.application.gates.math_verification import MathVerification
from app.application.gates.observation import WorksheetVerdict, gate
from app.application.ports.math_engine import MathEnginePort
from app.application.services.tutoring.image_review import (
    ImageReview,
    QuestionReview,
    review_problem,
)
from app.application.services.tutoring.tutor_turn import LeakJudgePort
from app.infrastructure.ai.client import model_time_budget, remaining_model_time

VISUAL_REVIEW_SECONDS = 16


CHECK_HINTS = {
    "unit": "检查单位是否统一，结果有没有写单位。",
    "sign": "检查符号和正负号。",
    "carry": "逐位检查进位和退位。",
    "order": "检查括号和运算顺序。",
    "steps": "检查是否漏写了必要步骤。",
    "evidence": "对照材料，检查每个观点有没有依据。",
    "scope": "重新读题，检查有没有漏答设问。",
}


def page_feedback(page, text, marks, receipt):
    total, correct, incorrect = receipt
    checked = correct + incorrect
    summary = f"已核对 {checked} 题，{correct} 题正确。"
    if total is None:
        summary += "未确认整页是否都已覆盖。"
    elif total > checked:
        summary += f"还有 {total - checked} 题未能确认。"
    if page.numbering == "reading_order":
        summary += "按从上到下、同行从左到右编号。"
    return {"text": text, "marks": marks, "summary": summary}


class _Candidate(BaseModel):
    image_review: ImageReview


def recall_counts(counts):
    if (
        not isinstance(counts, list)
        or len(counts) != 3
        or any(type(n) is not int for n in counts[1:])
        or counts[0] is not None
        and type(counts[0]) is not int
    ):
        return None
    total, correct, incorrect = counts
    if min(correct, incorrect) < 0 or not 0 < correct + incorrect <= 100:
        return None
    if total is not None and not correct + incorrect <= total <= 100:
        return None
    if total == correct:
        return f"上一页核对的 {total} 题全部正确。"
    result = f"上一页有 {correct} 题正确"
    if incorrect:
        result += f"，{incorrect} 题有误或需补充"
    if total is None:
        result += "，未确认整页是否都已核对"
    elif total > correct + incorrect:
        result += f"，还有 {total - correct - incorrect} 题未能确认"
    return result + "。"


def review_page(page, *, image, question, previous, engine, judge, receipt=None, marks=None):
    result = review_worksheet(
        page, image=image, question=question, engine=engine, judge=judge
    )
    if result.verdict != "allow" or result.receipt is None:
        return None
    if receipt is not None:
        receipt.extend(result.receipt)
    if marks is not None:
        marks.extend(result.marks)
    return result.text


def review_worksheet(
    page: ArithmeticPage,
    *,
    image: str,
    question: str,
    engine: MathEnginePort,
    judge: LeakJudgePort,
) -> WorksheetVerdict:
    responses = getattr(page, "responses", [])
    numbers = [q.number for q in [*page.written, *responses]] + page.unreadable
    if any(n < 1 or n > page.total for n in numbers):
        return WorksheetVerdict(verdict="unknown", reason_code="invalid_numbering")
    counts = Counter(numbers)
    unreadable = [n for n in page.unreadable if counts[n] == 1]
    written = [r for r in page.written if counts[r.number] == 1]
    responses = [r for r in responses if counts[r.number] == 1]
    ref = image_ref(image)
    total = (
        page.total if page.numbering == "printed" or len(counts) == page.total else None
    )
    report = ImageReview(
        conclusion="uncertain",
        expected_count=total,
        scope="all_visible",
        questions=[
            QuestionReview(
                image_ref=ref,
                location=str(n),
                kind="unreadable",
                task="待核对原图",
                student_answer=None,
                basis="看不清",
                verdict="uncertain",
            )
            for n in unreadable
        ]
        + [
            QuestionReview(
                image_ref=ref,
                location=str(r.number),
                kind="other",
                task=r.task,
                student_answer=r.submitted,
                verdict="incorrect" if r.verdict == "partial" else r.verdict,
                basis=("部分正确，必要步骤不完整。" + r.basis)[:300] if r.verdict == "partial" else r.basis,
            )
            for r in responses
        ],
        arithmetic_rows={
            ref: [(str(r.number), r.expression, r.submitted) for r in written]
        },
    )
    # Native tools separate arithmetic, language and unreadable entries.
    # Present them in page order so the reviewer can locate each submission.
    report.questions.sort(key=lambda q: int(q.location))
    ledger = MathVerification(engine, {}, {ref})
    if written:
        notify_node_started("tool.math.compute")
    candidate = ledger.reconcile_image(_Candidate(image_review=report))
    if not any(q.verdict != "uncertain" for q in candidate.image_review.questions):
        return WorksheetVerdict(verdict="unknown", reason_code="no_evidence")
    notify_node_started("tutoring.exit_gate")
    report = candidate.image_review
    ledger.select_worksheet(report)
    summary = review_problem(
        json.dumps(
            {
                "image_review_phase": "evidence_only",
                "current_request": question,
                "delivery_mode": "fixed_rows",
                "numbering": page.numbering,
                "math_records": list(ledger.records.values()),
                "partial_numbers": [r.number for r in responses if r.verdict == "partial"],
                "locations": [{"number": pos.number, "bbox": pos.bbox, "hint": CHECK_HINTS.get(pos.check)}
                              for pos in page.positions],
                "location_review": "按题号核对位置和自检提示。partial_numbers 是未完全正确的题，其中部分正确且缺必要步骤才可批准。位置与原题不符、提示无依据时不批准该行。",
            },
            ensure_ascii=False,
        ),
        candidate,
        [image],
    )
    return check_rows(
        report, page, total, unreadable, image=image, summary=summary, judge=judge
    )


@gate(WORKSHEET)
def check_rows(
    report: ImageReview,
    page: ArithmeticPage,
    total: int | None,
    unreadable: list[int],
    *,
    image: str,
    summary: str,
    judge: LeakJudgePort,
) -> WorksheetVerdict:
    with model_time_budget(VISUAL_REVIEW_SECONDS):
        remaining_model_time()
        result = _check_text_leak(judge, "", None, summary, [image], phase="evidence")
        remaining_model_time()
    if not isinstance(result, dict):
        return WorksheetVerdict(verdict="unknown", reason_code="invalid_result")
    if (
        result.get("leaks") is True
        or result.get("evidence_issues")
        or result.get("math_consistent") is False
    ):
        return WorksheetVerdict(verdict="deny", reason_code="evidence_rejected")
    if result.get("leaks") is not False:
        return WorksheetVerdict(verdict="unknown", reason_code="invalid_result")
    approved = result.get("approved_rows")
    if (
        not isinstance(approved, list)
        or not approved
        or any(
            type(i) is not int or not 1 <= i <= len(report.questions) for i in approved
        )
        or len(set(approved)) != len(approved)
    ):
        return WorksheetVerdict(verdict="unknown", reason_code="invalid_approved_rows")
    rows = [report.questions[i - 1] for i in sorted(approved)]
    counts = []
    text = _render_checked(rows, page, total, unreadable, counts)
    if not text:
        return WorksheetVerdict(verdict="unknown", reason_code="no_deliverable_rows")
    from app.application.services.workspace.worksheet_regions import positioned, valid_box

    positions = Counter(pos.number for pos in page.positions)
    boxes = {pos.number: pos.bbox for pos in page.positions
             if positions[pos.number] == 1 and valid_box(pos.bbox)}
    hints = {pos.number: CHECK_HINTS[pos.check] for pos in page.positions
             if pos.number in boxes and pos.check in CHECK_HINTS}
    partial = {r.number for r in getattr(page, "responses", []) if r.verdict == "partial"}
    marks = []
    for q in rows:
        number = int(q.location)
        arithmetic = q._calculation_status in ("equal", "not_equal")
        if q.kind == "unreadable":
            status, hint = "unreadable", "请补拍这一题。"
        elif arithmetic or (q.kind == "other" and q.verdict != "uncertain" and q.student_answer):
            status = q.verdict
            hint = "" if status == "correct" else (
                "检查算式、运算顺序和每一步计算。" if arithmetic else "对照题目要求，逐项检查作答。"
            )
        else:
            continue
        if status == "incorrect" and number in partial:
            status, hint = "partial", "部分正确，请补充必要步骤。"
        elif status == "incorrect":
            hint = hints.get(number, hint)
        marks.append({"number": number, "status": status, "hint": hint, "bbox": boxes.get(number)})
    return WorksheetVerdict(
        verdict="allow", reason_code="approved_rows", text=text, receipt=tuple(counts), marks=tuple(positioned(marks))
    )


def _render_checked(rows, page, total, unreadable, receipt):
    """Only fixed labels and validated integers may reach the student."""
    lines = []
    partial = {r.number for r in getattr(page, "responses", []) if r.verdict == "partial"}
    correct = 0
    for q in rows:
        if q.kind == "other" and q.verdict != "uncertain" and q.student_answer:
            label = "正确" if q.verdict == "correct" else "有误，请对照题目要求再检查"
            if int(q.location) in partial:
                label = "部分正确，请补充必要步骤"
            correct += int(q.verdict == "correct")
            lines.append(f"第 {int(q.location)} 题{label}。")
        elif q._calculation_status in ("equal", "not_equal"):
            label = "正确" if q.verdict == "correct" else "有误，请再检查算式和计算步骤"
            correct += int(q.verdict == "correct")
            lines.append(f"第 {int(q.location)} 题{label}。")
    if not lines:
        return None
    checked = len(lines)
    pending = page.total - checked - len(unreadable)
    # A model-estimated total without matching positions is not evidence of
    # additional questions. Do not manufacture a pending count on recall either.
    if total is None:
        lines.append("只核对了以上作答，未确认整页是否都已覆盖。")
    elif pending:
        lines.append(
            f"另有 {pending} 题还没核验。"
            if unreadable
            else f"另有 {pending} 题还没核验，如需继续检查请拉近重拍对应题目发给我。"
        )
    if unreadable:
        lines.append("请补拍第 " + "、".join(map(str, unreadable)) + " 题。")
    text = "\n".join(lines)
    if page.numbering == "reading_order":
        text = "按作答位置从上到下、同行从左到右编号（含空题）：\n" + text
    if receipt is not None:
        receipt.extend([total, correct, checked - correct])
    return text
