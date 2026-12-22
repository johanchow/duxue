"""Conversation aggregate. The thread is referenced by identity only."""

from dataclasses import dataclass, replace


class TalkConflict(ValueError):
    pass


@dataclass(frozen=True)
class TalkBrief:
    objective: str
    minutes: int = 15
    background: str = ""
    context: tuple[str, ...] = ()
    exchanges: tuple[tuple[str, str], ...] = ()
    agreement: str = ""
    include_context: bool = False
    greeting: str | None = None
    review_instructions: str | None = None
    goal: str | None = None
    method: str | None = None
    material: str | None = None
    language: str | None = None
    role: str | None = None
    speech_rate: float = 1.0
    recording: bool = False

    def __post_init__(self):
        if (
            not 1 <= self.minutes <= 15
            or not self.objective.strip()
            or not 0.5 <= self.speech_rate <= 2.0
        ):
            raise ValueError("无效的对谈约定")

    @property
    def revision(self):
        return len(self.exchanges)


@dataclass(frozen=True)
class LiveTalkSession:
    id: str
    thread_id: str
    status: str
    review_status: str
    brief: TalkBrief

    def answer(self, revision: int, question: str, answer: str):
        if self.status not in ("clarify", "ready") or self.brief.revision != revision:
            raise TalkConflict("对谈安排已变化，请刷新")
        if revision >= 10:
            raise TalkConflict("请整理需求后重新发起对谈")
        return replace(
            self.brief,
            exchanges=(*self.brief.exchanges, (question, answer)),
            agreement="",
            greeting=None,
            review_instructions=None,
            goal=None,
            method=None,
            material=None,
            language=None,
            role=None,
        )

    def planned(
        self,
        brief: TalkBrief,
        preview: str,
        clarify: bool,
        greeting: str | None,
        review_instructions: str | None = None,
        goal: str | None = None,
        method: str | None = None,
        material: str | None = None,
        language: str | None = None,
        role: str | None = None,
    ):
        if self.status not in ("preparing", "clarify", "ready"):
            raise TalkConflict("对谈安排已确认")
        return replace(
            self,
            status="clarify" if clarify else "ready",
            brief=replace(
                brief,
                agreement="" if clarify else preview,
                greeting=None if clarify else greeting,
                review_instructions=None if clarify else review_instructions,
                goal=None if clarify else goal,
                method=None if clarify else method,
                material=None if clarify else material,
                language=None if clarify else language,
                role=None if clarify else role,
            ),
        )

    def start(self, occupied: bool, revision: int):
        if self.brief.revision != revision:
            raise TalkConflict("请先确认最新的对谈安排")
        if self.status != "ready" or occupied or not self.brief.agreement:
            raise TalkConflict("已有对谈或当前对谈不可加入")
        return replace(self, status="connecting")

    def fail_start(self):
        if self.status not in ("preparing", "connecting"):
            raise TalkConflict("对谈状态已变化")
        return replace(self, status="failed")

    def connected(self):
        if self.status != "connecting":
            raise TalkConflict("对谈已取消")
        return replace(self, status="active")

    def close(self):
        return self if self.status == "ended" else replace(self, status="closing")

    def end(self):
        return replace(self, status="ended")

    def evidence_arrived(self):
        if self.status == "ended" and self.review_status not in ("complete", "skipped"):
            return replace(self, review_status="pending")
        return self

    def without_review(self, reason: str):
        if (
            self.status != "ended"
            or self.review_status not in ("pending", "processing")
            or reason not in ("skipped", "insufficient")
        ):
            raise TalkConflict("复盘状态已变化")
        return replace(self, review_status=reason)

    def retry_review(self):
        if self.status != "ended" or self.review_status not in (
            "failed",
            "pending",
            "processing",
        ):
            raise TalkConflict("当前对谈不可重试复盘")
        return (
            replace(self, review_status="pending")
            if self.review_status == "failed"
            else self
        )

    def begin_review(self):
        if self.status != "ended" or self.review_status not in (
            "pending",
            "processing",
        ):
            raise TalkConflict("当前对谈不可复盘")
        return replace(self, review_status="processing")

    def finish_review(self, status: str):
        if self.review_status != "processing" or status not in (
            "complete",
            "skipped",
            "failed",
        ):
            raise TalkConflict("复盘状态已变化")
        return replace(self, review_status=status)
