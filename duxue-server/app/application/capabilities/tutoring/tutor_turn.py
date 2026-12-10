"""tutor-turn.v4：模型候选契约与出口检查。

候选是不可信的提议。每轮必经三道检查：结构、越权与一致性、泄露。
任一不通过，调用方回退固定话术，不写事实，不推进题目记录。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Annotated, Literal, Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.application.capabilities.tutoring.pronunciation_guidance import (
    LessonBody,
    forbidden_text,
    normalized,
)
from app.application.capabilities.tutoring.tutor_visual import (
    VISUAL_ACTS,
    VISUAL_ADAPTER,
    DeliveredVisual,
    drop_reason,
)
from app.contexts.tutoring.domain.tutor_permit import TutorPermit

CONTRACT_ID = "tutor-turn.v4"

Act = Literal["answer", "guide", "chat", "clarify", "redirect", "pronounce", "safety"]
Relation = Literal["none", "same", "new", "subproblem"]
WorkRelation = Literal["same", "new", "subproblem"]
Topic = Literal["atomic_lookup", "spontaneous_curiosity"]
# How much of the Ward's own reasoning the ask carries.  atomic: a one-off lookup (a word's meaning,
# a character's reading, what is in the picture).  recall: something to remember (a spelling, a
# formula, a fact).  reasoning: needs derivation steps.  Unknown or missing is the most protective.
Depth = Literal["atomic", "recall", "reasoning"]
StudentMove = Literal["attempt", "request_hint", "request_answer", "other"]
Progress = Literal["none", "some", "submitted"]

# `answer` and `guide` are the acts that can reach the Ward's work product, so the
# model must say whether the turn touches it (``turn``).  Every other act has no ``turn``.
_WORK_ACTS = frozenset({"answer", "guide"})
_LESSON_KEYS = ("source_text", "locale", "introduction", "reading_guide", "notes")

SAFE_TEXT = (
    "听起来你现在很难受，先停下来照顾好自己，暂时不用继续学习。"
    "请先远离危险、确保自己和他人的人身安全，不要伤害自己或别人，"
    "马上把这件事告诉身边信任的大人（如父母或老师）寻求帮助。"
)
FALLBACK_TEXT = "这次暂时没能完成回答，请稍后再试。"
REMINDER = "先回到正在进行的任务，这个问题可以稍后再问。"


def fallback_text(failure: str | None, leak_reason: str | None = None) -> str:
    """Project trusted failure codes only; never reuse a rejected draft or infer intent.

    A judge outage must use the technical fallback even if an earlier attempt
    carried a teaching-boundary reason.
    """
    if failure == "model_time_budget_exhausted":
        return "这次检查花的时间有点长、超时了。如果图片里题目比较多，可以每次拍 3～5 道题发给我，我马上帮你逐题检查！"
    if failure == "image_review_protocol_error":
        return "这次整页题目的逐题核对没能通过完整性检查，为了避免看漏或误判，暂时没法直接给你结论。你可以告诉我最想先看哪几道题，或者把这一页分两部分拍给我，我帮你仔细核对！"
    if failure == "worksheet_unavailable":
        return "这次没能完成算式复核，暂时无法判断这些题是否做对。请稍后再试。"
    if failure == "photo_unavailable":
        return "这次没找到可以核实并展示的合适照片。"
    if failure == "visual_unavailable":
        return "这次没能生成可用的示意图，暂时无法用图帮你说明。请稍后再试。"
    if failure == "leak_detected":
        return {
            "choice_verdict": "这次没能直接给出检查结果，是因为回答中涉及选择题或判断题的选项对错。这部分我可以陪你检查判断依据，你可以选一道题，说说你为什么这样选。",
            "final_answer": "这次回答会直接给出题目的最终答案，这一步需要留给你完成。我可以换成提示，你可以告诉我卡在哪一步。",
            "complete_solution": "这次回答会把整道题的解法直接写完，没有给你留下自己推理的步骤。我可以改为一步提示，你可以告诉我想从哪一步继续。",
            "incorrect_confirmation": "这次回答还没有充分依据确认你的答案是否正确，所以暂时不能给出对错结论。你可以选一道题，我们一起核对解题过程。",
            "premature_conclusion": "这次回答跳过了必要的计算或检查，还不能把结论当作已经验证。你可以说说已经做到哪一步，我们一起补上验证。",
        }.get(leak_reason, FALLBACK_TEXT)
    if failure == "math_inconsistent":
        return "这次回答中的计算核验未通过，暂时不能直接给出结论。你可以说说你列出的算式或做到哪一步，我们一起逐步核对。"
    if failure in {"pronounce_without_lesson", "lesson_markup", "segment_not_in_source"}:
        return "这次没能生成可用的发音内容。你可以指定要读的单词或句子，再试一次。"
    return FALLBACK_TEXT


def _blank_is_absent(value):
    """Models often emit "" for unused optional fields. That is unset, not a value."""
    if isinstance(value, str) and not value.strip():
        return None
    return value


class WorkTurn(BaseModel):
    """The turn is about the Ward's own work product (homework, exercise, composition).

    ``act`` is the business type, so ``guide`` ⇔ this branch.  Only ``relation`` is required:
    it says whether the turn continues the current problem or starts a new one.  The rest only
    feeds ``TutorPermitPolicy.advance()``: an unknown value is "not reported", never a reason
    to replace a safe reply.  Protection never depends on this branch (it is owned by the permit).
    """

    model_config = ConfigDict(extra="ignore")
    type: Literal["work"] = "work"
    relation: WorkRelation
    depth: Depth = "reasoning"
    student_move: StudentMove = "other"
    progress: Progress | None = None
    evidence: str | None = None
    next_subgoal: str | None = None
    completed_milestone_id: str | None = None
    adopted_approach_id: str | None = None
    subproblem_label: str | None = None
    verified_prior_conclusion: str | None = None

    @field_validator("depth", mode="before")
    @classmethod
    def _depth(cls, value):
        return value if value in Depth.__args__ else "reasoning"

    @field_validator("student_move", mode="before")
    @classmethod
    def _student_move(cls, value):
        return value if value in StudentMove.__args__ else "other"

    @field_validator("progress", mode="before")
    @classmethod
    def _progress(cls, value):
        return value if value in Progress.__args__ else None

    @field_validator("evidence", "next_subgoal", "verified_prior_conclusion", mode="before")
    @classmethod
    def _text(cls, value):
        value = _blank_is_absent(value)
        return value[:500] if isinstance(value, str) else None

    @field_validator("completed_milestone_id", "adopted_approach_id", "subproblem_label", mode="before")
    @classmethod
    def _short_id(cls, value):
        value = _blank_is_absent(value)
        return value[:32] if isinstance(value, str) else None

    @model_validator(mode="after")
    def _attempt_owns_progress(self):
        # progress and evidence describe the Ward's own attempt; on any other move they are noise
        # that would otherwise suppress the hint count or look like a submission.
        if self.student_move != "attempt":
            self.progress = None
            self.evidence = None
        return self


class NonWorkTurn(BaseModel):
    """Not the Ward's work product.  ``topic`` separates a one-off lookup (a word, a translation,
    what is in the picture: no fact is written) from curiosity the Ward raised on their own
    (a ``curiosity_observed`` fact).  An unknown topic is a lookup: it must never invent a fact."""

    model_config = ConfigDict(extra="ignore")
    type: Literal["non_work"] = "non_work"
    topic: Topic = "atomic_lookup"

    @field_validator("topic", mode="before")
    @classmethod
    def _topic(cls, value):
        return value if value in Topic.__args__ else "atomic_lookup"


Turn = Annotated[WorkTurn | NonWorkTurn, Field(discriminator="type")]


class ClarifyPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    candidates: list[str] = Field(default_factory=list)

    @field_validator("candidates", mode="before")
    @classmethod
    def _candidates(cls, value):
        if not isinstance(value, list):
            return []
        # Models copy the {"ref", "text"} shape of history_candidates.  Show the
        # text, never the repr of a dict; anything else unusable is dropped.
        items = [item.get("text") if isinstance(item, dict) else item for item in value]
        return [item.strip()[:300] for item in items if isinstance(item, str) and item.strip()][:8]


class PronouncePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    lessons: list[LessonBody] = Field(min_length=1, max_length=8)

    @model_validator(mode="before")
    @classmethod
    def _normalize_lessons(cls, value):
        if not isinstance(value, dict):
            return value
        value = dict(value)
        raw_lessons = value.get("lessons")
        raw_lesson = value.get("lesson")
        if isinstance(raw_lessons, list) and raw_lessons:
            items = list(raw_lessons)
        elif isinstance(raw_lesson, dict):
            items = [raw_lesson]
        else:
            flat = {key: value[key] for key in _LESSON_KEYS if key in value}
            items = [flat] if flat.get("source_text") else []
        value["lessons"] = items
        return value

    @property
    def lesson(self) -> LessonBody:
        return self.lessons[0]


from app.application.capabilities.tutoring.image_review import ImageReview
from app.application.capabilities.tutoring.math_verification import MathClaim


class TutorTurnCandidate(BaseModel):
    """tutor-turn.v4.  Required: ``act`` and ``content``.  Everything else is optional
    and lives in the sub-object that belongs to one act, so no field can contradict
    another.  ``turn`` is a discriminated union (``work`` | ``non_work``) required for
    ``answer`` and ``guide``.  A sub-object that does not belong to the act is dropped before
    validation (see ``shape_by_act``).  ``content`` is the whole child-facing text: there is
    no separate follow-up field to disagree with it."""

    # Provider-only fields must not make a safe child-facing reply fail. Unknown
    # fields are discarded and never reach domain state or persistence.
    model_config = ConfigDict(extra="ignore")
    act: Act
    content: str = Field(min_length=1, max_length=1200)
    turn: Turn | None = None
    clarify: ClarifyPayload | None = None
    pronounce: PronouncePayload | None = None
    # 配图是可选的展示增强：非法或不适用时整张丢弃并记下原因，绝不让候选整体失败。
    image_review: ImageReview | None = None
    math_claims: list[MathClaim] = Field(default_factory=list, max_length=16)
    visual: DeliveredVisual | None = None
    visual_dropped: str | None = Field(default=None, exclude=True)
    rejected_svg: bool = Field(default=False, exclude=True)
    visual_error: str | None = Field(default=None, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def shape_by_act(cls, value):
        """Keep only what the act can use.

        Dropping is safe because a dropped field is never projected: ``lesson`` is
        shown only for ``pronounce`` and ``candidates`` only for ``clarify``.  The
        one repair is the exact misplacement models make for a lesson: its fields
        at the top level, or ``lesson`` outside ``pronounce``; likewise ``candidates``
        for ``clarify``.  A missing ``work.relation`` on an act that can reveal an
        answer is deliberately *not* repaired.
        """
        if not isinstance(value, dict):
            return value
        value = dict(value)
        act = value.get("act")
        if act == "pronounce":
            payload = value.get("pronounce")
            has_nested = isinstance(payload, dict) and (
                isinstance(payload.get("lesson"), dict)
                or (isinstance(payload.get("lessons"), list) and bool(payload.get("lessons")))
                or bool(payload.get("source_text"))
            )
            if not has_nested:
                top_lessons = value.get("lessons")
                if isinstance(top_lessons, list) and top_lessons:
                    value["pronounce"] = {"lessons": top_lessons}
                else:
                    lesson = value.get("lesson")
                    if not isinstance(lesson, dict):
                        lesson = {key: value[key] for key in _LESSON_KEYS if key in value}
                    if lesson.get("source_text"):
                        value["pronounce"] = {"lesson": lesson}
        else:
            value.pop("pronounce", None)
        if act == "clarify":
            if not isinstance(value.get("clarify"), dict) and isinstance(value.get("candidates"), list):
                value["clarify"] = {"candidates": value["candidates"]}
        else:
            value.pop("clarify", None)
        turn = value.get("turn")
        if act in _WORK_ACTS and isinstance(turn, dict):
            if "type" not in turn:
                # The branch is unambiguous from its own fields; anything else is left to fail.
                if "relation" in turn:
                    value["turn"] = {**turn, "type": "work"}
                elif "topic" in turn:
                    value["turn"] = {**turn, "type": "non_work"}
        else:
            value.pop("turn", None)
        value.pop("visual_dropped", None)  # 只由这里写，模型自报的无效
        value.pop("rejected_svg", None)
        value.pop("visual_error", None)
        raw_visual = value.pop("visual", None)
        if raw_visual not in (None, "", {}, []):
            if act not in VISUAL_ACTS:
                value["visual_dropped"] = "visual_not_applicable"
            else:
                try:
                    value["visual"] = VISUAL_ADAPTER.validate_python(raw_visual)
                except ValidationError as error:
                    value["visual_dropped"] = drop_reason(error)
                    value["visual_error"] = format_schema_error(error)
                    value["rejected_svg"] = isinstance(raw_visual, dict) and raw_visual.get("kind") == "svg"
        for key in ("lesson", "lessons", *_LESSON_KEYS, "candidates"):
            value.pop(key, None)
        return value

    @model_validator(mode="after")
    def turn_matches_act(self):
        if self.act in _WORK_ACTS and self.turn is None:
            raise ValueError("turn is required for act=answer|guide")
        if self.act == "guide" and not isinstance(self.turn, WorkTurn):
            raise ValueError("act=guide needs turn.type=work (guide is help with the Ward's own work)")
        return self

    # ---- derived views: one place that knows the nested layout -------------
    @property
    def work(self) -> WorkTurn | None:
        return self.turn if isinstance(self.turn, WorkTurn) else None

    @property
    def relation(self) -> Relation:
        return self.turn.relation if isinstance(self.turn, WorkTurn) else "none"

    @property
    def depth(self) -> Depth | None:
        return self.turn.depth if isinstance(self.turn, WorkTurn) else None

    @property
    def topic(self) -> Topic | Literal["chat"] | None:
        if isinstance(self.turn, NonWorkTurn):
            return self.turn.topic
        return "chat" if self.act == "chat" else None

    @property
    def student_move(self) -> StudentMove:
        return self.work.student_move if self.work else "other"

    @property
    def progress(self) -> Progress | None:
        return self.work.progress if self.work else None

    @property
    def subgoal_evidence(self) -> str | None:
        return self.work.evidence if self.work else None

    @property
    def next_subgoal(self) -> str | None:
        return self.work.next_subgoal[:300] if self.work and self.work.next_subgoal else None

    @property
    def lesson(self) -> LessonBody | None:
        return self.pronounce.lesson if self.pronounce else None

    @property
    def lessons(self) -> list[LessonBody]:
        return list(self.pronounce.lessons) if self.pronounce else []

    @property
    def candidates(self) -> list[str]:
        return self.clarify.candidates if self.clarify else []

    @property
    def shown_text(self) -> str:
        """Every word of the reply the Ward will read (the lesson card is checked on its own)."""
        return "\n".join([self.content, *self.candidates])


class TutorModelPort(Protocol):
    def complete(
        self, *, envelope: dict, instruction: str, recent_utterances: list[dict] | None = None,
        current_images: list[str | None] | None = None, repair_error: str | None = None,
        observations: list[dict] | None = None,
    ) -> dict:
        """返回候选，或 {"tool": 名称, "args": {...}} 请求一次只读工具。"""


class LeakJudgePort(Protocol):
    def leaks(
        self, *, text: str, task_title: str | None, problem_summary: str | None,
        images: list[str] | None = None,
    ) -> bool | dict | None:
        """布尔（测试替身）或带 ``leaks``/``reason``/``answer_protected`` 的独立判定；None 按审核失败处理。

        ``images`` 是本轮及同线程窗口内已授权的原图，仅在既有受保护正文审核
        中按需提供，不能由候选声明或图片内容关闭审核。布尔返回兼容既有端口适配器和测试桩。"""


def format_schema_error(error: Exception) -> str:
    if isinstance(error, ValidationError):
        parts = []
        for item in error.errors()[:8]:
            loc = ".".join(str(piece) for piece in item.get("loc", ()))
            parts.append(f"{loc}: {item.get('msg')}")
        return "；".join(parts)[:800]
    return str(error)[:800]


def schema_error_diagnostic(error: Exception) -> tuple[str, str]:
    """Return bounded attributes suitable for traces, never the candidate text."""
    if isinstance(error, ValidationError) and error.errors():
        first = error.errors()[0]
        location = first.get("loc", ())
        field = str(location[0]) if location else "root"
        return str(first.get("type", "validation_error")), field[:64]
    return "validation_error", "root"


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""
    effective_work_product: bool = False
    answer_protected: bool = False
    needs_leak_check: bool = False


def build_tutor_instruction(
    *, content: str, permit: TutorPermit, history_candidates: list[dict] | None = None,
    tutoring_intent: str | None,
) -> str:
    """The per-turn instruction JSON. Shared by the workflow and the offline evaluation."""
    from app.infrastructure.ai.prompts import render_fragment

    _ = history_candidates  # Kept for signature compatibility; recent_utterances carries the verbatim window.
    return json.dumps({
        "student_said": content,
        "permit": permit.as_context(),
        "expected_act": "pronounce" if tutoring_intent == "pronunciation" else None,
    }, ensure_ascii=False)


def check_authority(candidate: TutorTurnCandidate, permit: TutorPermit) -> Verdict:
    """检查 2：越权与一致性。只收紧，不放松。

    只有会让孩子看到不该看的内容的情形才拒绝（答案保护、发音卡不可用）。
    与展示无关的字段不一致已经在候选解析时丢弃或降级，不会走到这里。
    """
    act = candidate.act
    if act == "safety":
        return Verdict(True)
    if act == "pronounce":
        if permit.homework_request:
            return Verdict(False, "unexpected_pronunciation")
        if not candidate.lessons:
            return Verdict(False, "pronounce_without_lesson")
        for lesson in candidate.lessons:
            lesson_text = [lesson.source_text, lesson.introduction, lesson.reading_guide]
            for note in lesson.notes:
                lesson_text.extend([note.explanation, note.segment or ""])
            if any(forbidden_text(chunk) for chunk in lesson_text):
                return Verdict(False, "lesson_markup")
            source = normalized(lesson.source_text)
            if any(note.segment and normalized(note.segment) not in source for note in lesson.notes):
                return Verdict(False, "segment_not_in_source")
        return Verdict(True)
    if act == "clarify":
        # The candidates are shown to the Ward as well, so on a protected problem they are
        # held to the same content check as any other reply.
        if not permit.answer_protected:
            return Verdict(True)
        return Verdict(True, answer_protected=True, needs_leak_check=True)

    # Protection is owned by the permit (code policy), not by the model.  While a problem is
    # protected, every answer/guide is checked on its content (leak judge,
    # fail-closed) whatever `relation` says; `relation=none` can only keep a turn from advancing
    # the problem record, never switch the check off.  A turn that claims work on a problem with
    # no protection yet (same/new) starts out protected.  The Ward is never handed the finished
    # homework; labels that merely look contradictory are not a reason to replace a safe reply.
    relation = candidate.relation
    claims_work = relation in {"same", "new", "subproblem"}
    answer_protected = permit.answer_protected or claims_work
    # An `answer` is a direct reply to a question, not the child's attempt at a problem, so it
    # never opens, abandons or advances a problem record (a mislabelled knowledge question must
    # not lock the next turn).  It is still leak-checked when it claims to touch the work.
    work_product = claims_work and act != "answer"
    return Verdict(
        True, effective_work_product=work_product, answer_protected=answer_protected,
        needs_leak_check=answer_protected,
    )
