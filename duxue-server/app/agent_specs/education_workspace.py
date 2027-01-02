"""Wire contracts for model proposals. Verification status is assigned by the application."""

from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agent_specs.configuration import code_contract
from app.agent_specs.learning_assessment import ASSESSOR, Assessment
from app.application.tools.atomic.search import LearningPurpose, SearchMode, SearchQuery
from app.contexts.agent_tasks.domain.plan import Proposal as TaskProposal, Review as TaskReview

LEGACY_ADULT_PLANNER_SKILLS: tuple[str, ...] = (
    "edu.homework_tutoring",
    "edu.worksheet_review",
    "edu.lesson_pack",
    "edu.interactive_courseware",
)

ADULT_PLANNER_SKILLS: tuple[str, ...] = (
    *LEGACY_ADULT_PLANNER_SKILLS,
    "edu.creative_studio",
)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SkillSelection(Proposal):
    skill: Literal[
        "general",
        "edu.homework_tutoring",
        "edu.worksheet_review",
        "edu.lesson_pack",
        "edu.interactive_courseware",
        "edu.creative_studio",
    ]


class SearchStep(Proposal):
    mode: SearchMode = "web"
    query: SearchQuery
    learning_purpose: LearningPurpose


class InspectCropStep(Proposal):
    image_ref: str | int = 0
    box: list[float] = Field(min_length=4, max_length=4)
    zoom: float = Field(default=2.0, ge=1.0, le=4.0)
    reason: str = Field(default="", max_length=200)


class SkillChoiceLegacy(SkillSelection):
    search: SearchStep | None = None
    inspect_crop: InspectCropStep | None = None
    answer: str | None = Field(default=None, max_length=4000)

    @field_validator("answer", mode="before")
    @classmethod
    def normalize_empty_answer(cls, value):
        return None if isinstance(value, str) and not value.strip() else value


class SkillChoice(SkillChoiceLegacy):
    action: Literal["run_skill", "call_read_tool", "finish"] | None = None
    intermediate_only: bool = Field(
        default=False, description="本步仅为后续交付准备核验依据或素材，不单独展示"
    )
    sub_goal: str | None = Field(default=None, max_length=2400)
    artifact_operation: Literal["create", "revise"] | None = None
    target_artifact_id: str | None = Field(default=None, max_length=64)
    source_image_refs: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="按需从 previous.window 引用的历史图片脱敏编号（如 hist_img_1）",
    )
    finish_reason: (
        Literal["all_done", "precondition_unmet", "needs_clarification"] | None
    ) = None

    @field_validator("sub_goal", mode="before")
    @classmethod
    def normalize_sub_goal(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("source_image_refs", mode="before")
    @classmethod
    def normalize_source_image_refs(cls, value):
        if value is None:
            return []
        if isinstance(value, list):
            return [item.strip() for item in value if isinstance(item, str) and item.strip()]
        return value


class Question(Proposal):
    label: str = Field(max_length=80)
    stem: str = Field(max_length=4000)
    student_answer: str = Field(max_length=2000)
    legible: bool
    points: float | None = Field(default=None, ge=0, le=1000)
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    mark_anchor: list[float] | None = Field(default=None, min_length=2, max_length=2)


class Page(Proposal):
    complete: bool
    questions: list[Question] = Field(max_length=60)


class LessonVisual(Proposal):
    kind: Literal["diagram", "illustration"]
    caption: str = Field(default="", max_length=160)
    source: str = Field(default="", max_length=24000)
    prompt: str = Field(default="", max_length=800)

    @model_validator(mode="before")
    @classmethod
    def _normalize_kind(cls, data):
        if isinstance(data, dict) and "kind" not in data and "type" in data:
            copied = dict(data)
            copied["kind"] = copied.pop("type")
            return copied
        return data


class Lesson(Proposal):
    title: str = Field(min_length=1, max_length=80)
    teaching_notes: str = Field(min_length=1, max_length=6000)
    variants: list[str] = Field(default_factory=list, max_length=16)
    visuals: list[LessonVisual] = Field(default_factory=list, max_length=4)


class Comparison(Proposal):
    verdict: Literal["correct", "partial", "incorrect", "uncertain"]
    explanation: str = Field(min_length=1, max_length=700)
    score_earned: float | None = Field(default=None, ge=0, le=1000)
    score_possible: float | None = Field(default=None, ge=0, le=1000)


class CreativeBlock(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: Literal[
        "diagram",
        "markdown",
        "photo",
        "video_ref",
        "illustration",
        "image_crop",
        "image_annotate",
        "image_edit",
        "image_asset",
        "audio_asset",
    ]


class CreativeToolCall(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tool_id: Literal[
        "media.generate_image",
        "media.generate_audio",
        "media.edit_image",
        "web.search",
        "diagram.render_and_verify",
        "image.crop_region",
        "image.annotate_overlay",
    ]
    args: dict[str, Any] = Field(default_factory=dict)


class CreativeDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: Literal["call_tool", "respond"] = "respond"
    tool_call: CreativeToolCall | None = None
    title: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=600)
    remove_ids: list[str] = Field(default_factory=list, max_length=20)
    blocks: list[CreativeBlock] = Field(default_factory=list, max_length=20)


class Calculation(Proposal):
    expression: str = Field(min_length=1, max_length=500)
    displayed_answer: str = Field(min_length=1, max_length=200)


class PhotoRepair(Proposal):
    action: Literal["next_photo", "new_source", "caption", "target", "clarify"]
    value: str = Field(default="", max_length=200)


class DeliveryReview(Proposal):
    photo_repair: PhotoRepair | None = None
    passed: bool
    reason: str = Field(max_length=600)
    calculations: list[Calculation] = Field(max_length=30)


class GeneralTurnReply(Proposal):
    """Single-step output of the dedicated edu.general-agent (read-only tools + reply)."""

    action: Literal["call_read_tool", "respond"] = "respond"
    search: SearchStep | None = None
    inspect_crop: InspectCropStep | None = None
    answer: str | None = Field(default=None, max_length=4000)


class MainAgentStep(Proposal):
    """Unified entry Agent output replacing edu.skill-planner + edu.general-agent."""

    action: Literal["run_skill", "call_read_tool", "respond", "propose_task"] = "respond"
    skill: (
        Literal[
            "edu.homework_tutoring",
            "edu.worksheet_review",
            "edu.lesson_pack",
            "edu.interactive_courseware",
            "edu.creative_studio",
        ]
        | None
    ) = None
    intermediate_only: bool = Field(
        default=False, description="本步仅为后续交付准备核验依据或素材，不单独展示"
    )
    sub_goal: str | None = Field(default=None, max_length=2400)
    artifact_operation: Literal["create", "revise"] | None = None
    target_artifact_id: str | None = Field(default=None, max_length=64)
    source_image_refs: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="按需从 previous.window 引用的历史图片脱敏编号（如 hist_img_1）",
    )
    search: SearchStep | None = None
    inspect_crop: InspectCropStep | None = None
    finish_reason: (
        Literal["all_done", "precondition_unmet", "needs_clarification"] | None
    ) = None
    problem_complexity: Literal["direct", "standard", "complex"] | None = Field(
        default=None, description="仅针对单题估计推理复杂度。直接事实或算术 direct，常规推导 standard，需多路核验的综合难题 complex。不授予工具权限。",
    )
    off_sprint_topic: bool = Field(default=False, strict=True, description="有专注主题时，判断当前请求是否偏离主题")
    teaching_policy: Literal["homework", "pronunciation", "standard"] | None = Field(
        default=None,
        description="仅 Ward 角色生效：homework（具体习题/作业/待交创作启发引导）、pronunciation（单词/句子发音）、standard（独立科普/概念/自由探索）",
    )
    answer: str | None = Field(default=None, max_length=4000)

    @field_validator("off_sprint_topic", mode="before")
    @classmethod
    def _coerce_null_off_sprint(cls, value):
        return False if value is None else value

    @field_validator("sub_goal", "answer", mode="before")
    @classmethod
    def _normalize_empty_text(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("source_image_refs", mode="before")
    @classmethod
    def _normalize_refs(cls, value):
        if value is None:
            return []
        if isinstance(value, list):
            return [item.strip() for item in value if isinstance(item, str) and item.strip()]
        return value


GENERAL_AGENT_ALLOWED_TOOLS: tuple[str, ...] = (
    "tutoring.web_search",
    "tutoring.inspect_image",
    "tutoring.math",
)

CREATIVE_UNITS = {
    "edu.creative-author": CreativeDraft,
    "edu.creative-review": DeliveryReview,
}


class TalkPlan(BaseModel):
    greeting: str | None = Field(default=None, min_length=1, max_length=100)
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    goal: str | None = Field(default=None, max_length=200)
    method: str | None = Field(default=None, max_length=64)
    material: str | None = Field(default=None, max_length=200)
    language: str | None = Field(default=None, max_length=64)
    role: str | None = Field(default=None, max_length=120)
    preview: str | None = Field(default=None, max_length=480)
    instructions: str | None = Field(default=None, max_length=6000)
    review_instructions: str | None = Field(default=None, max_length=2000)
    clarification: str | None = Field(default=None, max_length=240)
    search: SearchStep | None = None

    @field_validator(
        "greeting",
        "goal",
        "method",
        "material",
        "language",
        "role",
        "preview",
        "instructions",
        "review_instructions",
        "clarification",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _require_plan_or_clarification(self):
        if not self.search and not self.clarification:
            missing = [
                name
                for name in (
                    "goal",
                    "method",
                    "material",
                    "language",
                    "role",
                    "preview",
                    "instructions",
                    "greeting",
                )
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(f"ready plan requires {', '.join(missing)}")
        return self


class TalkReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    feedback: str = Field(min_length=1, max_length=4000)
    evidence: list[str] = Field(min_length=1, max_length=24)


LIVE_TALK_UNITS = {"edu.talk-plan": TalkPlan, "edu.talk-review": TalkReview}
TASK_UNITS = {"task.plan_proposal": TaskProposal, "task.review": TaskReview}
OPTIONAL_UNITS = {
    **TASK_UNITS,
    **LIVE_TALK_UNITS,
    ASSESSOR: Assessment,
    **CREATIVE_UNITS,
    "edu.main-agent": MainAgentStep,
    "edu.skill-planner": SkillChoice,
    "edu.general-agent": GeneralTurnReply,
}
UNITS = {
    "edu.worksheet-page": Page,
    "edu.lesson-author": Lesson,
    "edu.answer-compare": Comparison,
    **OPTIONAL_UNITS,
}
CORE_FILES = {f"agents/{name}.json" for name in UNITS if name not in OPTIONAL_UNITS}
FILES = CORE_FILES | {"agents/edu.skill-planner.json"}


def has_workspace_files(files) -> bool:
    names = set(files)
    return CORE_FILES <= names and (
        "agents/edu.main-agent.json" in names
        or "agents/edu.skill-planner.json" in names
    )


GATE_SPECS: dict[str, tuple[str, str]] = {
    "creative.render_verify": ("creative.render_verify", "图表与渲染确定性校验"),
    "creative.math_verify": ("creative.math_verify", "算术表达式确定性真值核验"),
    "edu.solve_verify": ("edu.solve_verify", "独立求解与自验基线核验"),
    "artifact.verification_honesty": ("artifact.verification_honesty", "产物核验诚实门禁"),
}

MULTI_NODE_BINDINGS: dict[str, dict[str, set[str]]] = {
    "edu-creative-studio": {
        "handlers": {"creative.prepare", "creative.publish", "creative.fail"},
        "conditions": {
            "render_passed",
            "render_retry",
            "render_failed",
            "review_passed",
            "review_retry",
            "review_failed",
            "math_passed",
            "math_retry",
            "math_failed",
            "publishing",
        },
    },
    "edu-lesson-pack": {
        "handlers": {"lesson.prepare", "lesson.publish", "lesson.fail"},
        "conditions": {
            "solve_passed",
            "solve_failed",
            "honesty_passed",
            "honesty_failed",
            "publishing",
        },
    },
    "edu-skill-runner": {
        "handlers": {"runner.dispatch_skill", "runner.call_read_tool"},
        "conditions": {
            "route_read_tool",
            "route_skill",
            "route_finish",
            "continue_composite",
            "finish_composite",
        },
    },
    "edu-worksheet-grading": {
        "handlers": {"grading.prepare", "grading.publish", "grading.fail"},
        "conditions": {
            "pages_ready",
            "pages_failed",
            "solve_passed",
            "solve_failed",
            "honesty_passed",
            "honesty_failed",
            "publishing",
        },
    },
    "edu-talk-plan": {
        "handlers": {
            "talk_plan.web_search",
            "talk_plan.mark_clarify",
            "talk_plan.freeze_plan",
        },
        "conditions": {"need_search", "clarify", "ready"},
    },
}


_LEGACY_SKILL_RUNNER_BINDINGS: dict[str, set[str]] = {
    "handlers": {"runner.dispatch_skill"},
    "conditions": {
        "route_general",
        "route_skill",
        "route_finish",
        "continue_composite",
        "finish_composite",
    },
}


def multi_node_bindings(files: dict | set) -> dict[str, dict[str, set[str]]]:
    names = set(files)
    use_legacy_runner = "agents/edu.main-agent.json" not in names
    result: dict[str, dict[str, set[str]]] = {}
    for flow_id, bindings in MULTI_NODE_BINDINGS.items():
        flow_path = f"workflows/{flow_id}.json"
        if flow_path not in names:
            continue
        if flow_id == "edu-talk-plan" and isinstance(files, dict):
            node_ids = {
                n.get("id") for n in (files.get(flow_path) or {}).get("nodes", [])
            }
            if len(node_ids) <= 1:
                continue
            if "edu-talk-plan.search" not in node_ids:
                result[flow_id] = {
                    "handlers": {"talk_plan.mark_clarify", "talk_plan.freeze_plan"},
                    "conditions": {"clarify", "ready"},
                }
                continue
        if flow_id == "edu-skill-runner" and use_legacy_runner:
            result[flow_id] = _LEGACY_SKILL_RUNNER_BINDINGS
        else:
            result[flow_id] = bindings
    return result


SUPERSEDED_SINGLE_NODE_WORKFLOWS: frozenset[str] = frozenset(
    {
        "edu-creative-author",
        "edu-creative-review",
        "edu-lesson-author",
        "edu-worksheet-page",
        "edu-answer-compare",
        "edu-main-agent",
        "edu-skill-planner",
        "edu-general-agent",
    }
)

_SUPERSEDED_BY_MULTI_NODE: dict[str, frozenset[str]] = {
    "edu-creative-studio": frozenset({"edu-creative-author", "edu-creative-review"}),
    "edu-lesson-pack": frozenset({"edu-lesson-author"}),
    "edu-worksheet-grading": frozenset({"edu-worksheet-page", "edu-answer-compare"}),
    "edu-skill-runner": frozenset({"edu-main-agent", "edu-skill-planner", "edu-general-agent"}),
}


def superseded_single_node_workflows(mn_bindings: dict | set) -> frozenset[str]:
    out: set[str] = set()
    for flow_id in mn_bindings:
        out |= _SUPERSEDED_BY_MULTI_NODE.get(flow_id, frozenset())
    return frozenset(out)


def multi_node_workflows() -> dict[str, dict]:
    return {
        "workflows/edu-creative-studio.json": {
            "id": "edu-creative-studio",
            "kind": "workflow",
            "handler": "edu-creative-studio",
            "entry": "edu-creative-studio.prepare",
            "limits": {"model_calls": 4, "tool_calls": 3},
            "required_gates": [
                {"ref": "creative.render_verify", "when": "publishing"},
                {"ref": "creative.math_verify", "when": "publishing"},
            ],
            "nodes": [
                {"id": "edu-creative-studio.prepare", "kind": "action", "handler_id": "creative.prepare"},
                {"id": "edu-creative-studio.author", "kind": "agent", "ref": "edu.creative-author"},
                {"id": "edu-creative-studio.render_verify", "kind": "gate", "ref": "creative.render_verify"},
                {"id": "edu-creative-studio.review", "kind": "agent", "ref": "edu.creative-review"},
                {"id": "edu-creative-studio.math_verify", "kind": "gate", "ref": "creative.math_verify"},
                {"id": "edu-creative-studio.publish", "kind": "action", "handler_id": "creative.publish"},
                {"id": "edu-creative-studio.fail", "kind": "action", "handler_id": "creative.fail"},
            ],
            "edges": [
                {"from": "START", "to": "edu-creative-studio.prepare"},
                {"from": "edu-creative-studio.prepare", "to": "edu-creative-studio.author"},
                {"from": "edu-creative-studio.author", "to": "edu-creative-studio.render_verify"},
                {"from": "edu-creative-studio.render_verify", "to": "edu-creative-studio.review", "condition_id": "render_passed"},
                {"from": "edu-creative-studio.render_verify", "to": "edu-creative-studio.author", "condition_id": "render_retry"},
                {"from": "edu-creative-studio.render_verify", "to": "edu-creative-studio.fail", "condition_id": "render_failed"},
                {"from": "edu-creative-studio.review", "to": "edu-creative-studio.math_verify", "condition_id": "review_passed"},
                {"from": "edu-creative-studio.review", "to": "edu-creative-studio.author", "condition_id": "review_retry"},
                {"from": "edu-creative-studio.review", "to": "edu-creative-studio.fail", "condition_id": "review_failed"},
                {"from": "edu-creative-studio.math_verify", "to": "edu-creative-studio.publish", "condition_id": "math_passed"},
                {"from": "edu-creative-studio.math_verify", "to": "edu-creative-studio.author", "condition_id": "math_retry"},
                {"from": "edu-creative-studio.math_verify", "to": "edu-creative-studio.fail", "condition_id": "math_failed"},
                {"from": "edu-creative-studio.publish", "to": "END"},
                {"from": "edu-creative-studio.fail", "to": "END"},
            ],
        },
        "workflows/edu-lesson-pack.json": {
            "id": "edu-lesson-pack",
            "kind": "workflow",
            "handler": "edu-lesson-pack",
            "entry": "edu-lesson-pack.prepare",
            "limits": {"model_calls": 4, "tool_calls": 3},
            "required_gates": [
                {"ref": "edu.solve_verify", "when": "publishing"},
                {"ref": "artifact.verification_honesty", "when": "publishing"},
            ],
            "nodes": [
                {"id": "edu-lesson-pack.prepare", "kind": "action", "handler_id": "lesson.prepare"},
                {"id": "edu-lesson-pack.author", "kind": "agent", "ref": "edu.lesson-author"},
                {"id": "edu-lesson-pack.solve_verify", "kind": "gate", "ref": "edu.solve_verify"},
                {"id": "edu-lesson-pack.honesty_check", "kind": "gate", "ref": "artifact.verification_honesty"},
                {"id": "edu-lesson-pack.publish", "kind": "action", "handler_id": "lesson.publish"},
                {"id": "edu-lesson-pack.fail", "kind": "action", "handler_id": "lesson.fail"},
            ],
            "edges": [
                {"from": "START", "to": "edu-lesson-pack.prepare"},
                {"from": "edu-lesson-pack.prepare", "to": "edu-lesson-pack.author"},
                {"from": "edu-lesson-pack.author", "to": "edu-lesson-pack.solve_verify"},
                {"from": "edu-lesson-pack.solve_verify", "to": "edu-lesson-pack.honesty_check", "condition_id": "solve_passed"},
                {"from": "edu-lesson-pack.solve_verify", "to": "edu-lesson-pack.fail", "condition_id": "solve_failed"},
                {"from": "edu-lesson-pack.honesty_check", "to": "edu-lesson-pack.publish", "condition_id": "honesty_passed"},
                {"from": "edu-lesson-pack.honesty_check", "to": "edu-lesson-pack.fail", "condition_id": "honesty_failed"},
                {"from": "edu-lesson-pack.publish", "to": "END"},
                {"from": "edu-lesson-pack.fail", "to": "END"},
            ],
        },
        "workflows/edu-worksheet-grading.json": {
            "id": "edu-worksheet-grading",
            "kind": "workflow",
            "handler": "edu-worksheet-grading",
            "entry": "edu-worksheet-grading.prepare",
            "limits": {"model_calls": 4, "tool_calls": 3},
            "required_gates": [
                {"ref": "edu.solve_verify", "when": "publishing"},
                {"ref": "artifact.verification_honesty", "when": "publishing"},
            ],
            "nodes": [
                {"id": "edu-worksheet-grading.prepare", "kind": "action", "handler_id": "grading.prepare"},
                {"id": "edu-worksheet-grading.read_pages", "kind": "agent", "ref": "edu.worksheet-page"},
                {"id": "edu-worksheet-grading.solve_verify", "kind": "gate", "ref": "edu.solve_verify"},
                {"id": "edu-worksheet-grading.compare", "kind": "agent", "ref": "edu.answer-compare"},
                {"id": "edu-worksheet-grading.honesty_check", "kind": "gate", "ref": "artifact.verification_honesty"},
                {"id": "edu-worksheet-grading.publish", "kind": "action", "handler_id": "grading.publish"},
                {"id": "edu-worksheet-grading.fail", "kind": "action", "handler_id": "grading.fail"},
            ],
            "edges": [
                {"from": "START", "to": "edu-worksheet-grading.prepare"},
                {"from": "edu-worksheet-grading.prepare", "to": "edu-worksheet-grading.read_pages"},
                {"from": "edu-worksheet-grading.read_pages", "to": "edu-worksheet-grading.solve_verify", "condition_id": "pages_ready"},
                {"from": "edu-worksheet-grading.read_pages", "to": "edu-worksheet-grading.fail", "condition_id": "pages_failed"},
                {"from": "edu-worksheet-grading.solve_verify", "to": "edu-worksheet-grading.compare", "condition_id": "solve_passed"},
                {"from": "edu-worksheet-grading.solve_verify", "to": "edu-worksheet-grading.fail", "condition_id": "solve_failed"},
                {"from": "edu-worksheet-grading.compare", "to": "edu-worksheet-grading.honesty_check"},
                {"from": "edu-worksheet-grading.honesty_check", "to": "edu-worksheet-grading.publish", "condition_id": "honesty_passed"},
                {"from": "edu-worksheet-grading.honesty_check", "to": "edu-worksheet-grading.fail", "condition_id": "honesty_failed"},
                {"from": "edu-worksheet-grading.publish", "to": "END"},
                {"from": "edu-worksheet-grading.fail", "to": "END"},
            ],
        },
        "workflows/edu-skill-runner.json": {
            "id": "edu-skill-runner",
            "kind": "workflow",
            "handler": "edu-skill-runner",
            "entry": "edu-skill-runner.main",
            "nodes": [
                {"id": "edu-skill-runner.main", "kind": "agent", "ref": "edu.main-agent", "trace": "main_agent"},
                {"id": "edu-skill-runner.read_tool", "kind": "action", "handler_id": "runner.call_read_tool", "trace": "call_read_tool"},
                {"id": "edu-skill-runner.dispatch_skill", "kind": "action", "handler_id": "runner.dispatch_skill", "trace": "dispatch_skill"},
            ],
            "edges": [
                {"from": "START", "to": "edu-skill-runner.main"},
                {"from": "edu-skill-runner.main", "to": "edu-skill-runner.read_tool", "condition_id": "route_read_tool"},
                {"from": "edu-skill-runner.main", "to": "edu-skill-runner.dispatch_skill", "condition_id": "route_skill"},
                {"from": "edu-skill-runner.main", "to": "END", "condition_id": "route_finish"},
                {"from": "edu-skill-runner.read_tool", "to": "edu-skill-runner.main"},
                {"from": "edu-skill-runner.dispatch_skill", "to": "edu-skill-runner.main", "condition_id": "continue_composite"},
                {"from": "edu-skill-runner.dispatch_skill", "to": "END", "condition_id": "finish_composite"},
            ],
        },
    }


def contracts(files=None, *, include_audio=True):
    all_base = code_contract()["files"]
    base = all_base["agents/companion.intent.json"]
    gate_base = all_base["gates/tutoring.authority.json"]
    result = {}
    for name, model in UNITS.items():
        path = f"agents/{name}.json"
        if files is None and name in {*TASK_UNITS, *LIVE_TALK_UNITS, "edu.skill-planner", "edu.general-agent", ASSESSOR}:
            continue
        if files and name in OPTIONAL_UNITS and path not in files:
            continue
        existing_models = (
            files[path].get("models", []) if files and path in files else None
        )
        dual_slot = existing_models is None or len(existing_models) >= 2
        doc = deepcopy(base)
        doc.update(
            id=name,
            operation=name,
            agent_label="tutoring",
            input_contract=name + ".input.v1",
            output_contract=name + ".output.v1",
            context_builder_id=name.replace("-", "_") + ".context",
            prompt={"id": name + ".prompt"},
            models=(
                [{"component_id": name}, {"component_id": f"{name}-backup"}]
                if dual_slot
                else [{"component_id": name}]
            ),
            output_schema=model.model_json_schema(),
            accepts_images=name
            in {
                "edu.worksheet-page",
                "edu.main-agent",
                "edu.skill-planner",
                "edu.general-agent",
                "edu.lesson-author",
                *CREATIVE_UNITS,
            },
        )
        if name == "edu.talk-plan" and files:
            existing_props = files[path]["output_schema"]["properties"]
            for optional_prop in ("greeting", "goal", "method", "material", "language", "role"):
                if optional_prop not in existing_props:
                    doc["output_schema"]["properties"].pop(optional_prop, None)
            if "search" not in existing_props:
                doc["output_schema"]["properties"].pop("search", None)
                defs = doc["output_schema"].get("$defs")
                if isinstance(defs, dict):
                    defs.pop("SearchStep", None)
                    if not defs:
                        doc["output_schema"].pop("$defs", None)
            if "review_instructions" not in existing_props:
                # Preserve compilation of snapshots before structured plan/review split.
                doc["output_schema"]["properties"].pop("review_instructions", None)
                doc["output_schema"]["properties"]["preview"] = {
                    "type": "string",
                    "title": "Preview",
                    "maxLength": 480,
                    "minLength": 1,
                }
                doc["output_schema"]["properties"]["instructions"] = {
                    "type": "string",
                    "title": "Instructions",
                    "maxLength": 6000,
                    "minLength": 1,
                }
                doc["output_schema"]["required"] = ["preview", "instructions"]
        if name == "edu.talk-plan" and not (files and files[path].get("requires_agent_switch") is True):
            doc.pop("requires_agent_switch", None)
        if name == "edu.creative-author" and (
            not include_audio or (
                files is not None and "media.generate_audio" not in
                files[path]["output_schema"]["$defs"]["CreativeToolCall"]["properties"]["tool_id"]["enum"]
            )
        ):
            definitions = doc["output_schema"]["$defs"]
            definitions["CreativeBlock"]["properties"]["kind"]["enum"].remove("audio_asset")
            definitions["CreativeToolCall"]["properties"]["tool_id"]["enum"].remove("media.generate_audio")
        if name == "edu.main-agent" and (not files or "agents/task.plan_proposal.json" not in files):
            doc["output_schema"]["properties"]["action"]["enum"].remove("propose_task")
        if name == "edu.main-agent" and files:
            # Reconstruct the schema of immutable releases before optional fields were added.
            existing_props = files[path]["output_schema"]["properties"]
            for field in ("teaching_policy", "artifact_operation", "target_artifact_id"):
                if field not in existing_props:
                    doc["output_schema"]["properties"].pop(field, None)
        if name == "edu.creative-author" and files and "action" not in files[path]["output_schema"]["properties"]:
            # Preserve compilation of historical snapshots before the tool-calling loop upgrade.
            doc["output_schema"]["properties"].pop("action", None)
            doc["output_schema"]["properties"].pop("tool_call", None)
            if "$defs" in doc["output_schema"]:
                doc["output_schema"]["$defs"].pop("CreativeToolCall", None)
            doc["output_schema"]["properties"]["title"]["minLength"] = 1
            doc["output_schema"]["properties"]["title"].pop("default", None)
            doc["output_schema"]["properties"]["blocks"].pop("default", None)
            doc["output_schema"]["required"] = ["title", "blocks"]
        if name == "edu.creative-author" and files and "photo_scope" in files[path]["output_schema"]["properties"]:
            # Reproduce the retired field only when validating an existing snapshot.
            doc["output_schema"]["properties"]["photo_scope"] = {
                "anyOf": [{"enum": ["single_visual", "preserve_other_visuals"], "type": "string"}, {"type": "null"}],
                "default": None, "title": "Photo Scope",
            }
        if name == "edu.creative-review" and files and "photo_repair" not in files[path]["output_schema"]["properties"]:
            doc["output_schema"]["properties"].pop("photo_repair")
            doc["output_schema"]["$defs"].pop("PhotoRepair")
        result[path] = doc
    for gate_id, (handler_id, _label) in GATE_SPECS.items():
        gpath = f"gates/{gate_id}.json"
        if files is not None and gpath not in files:
            continue
        gdoc = deepcopy(gate_base)
        gdoc.update(
            id=gate_id,
            handler_id=handler_id,
            input_schema={"type": "object"},
        )
        result[gpath] = gdoc
    lesson = "agents/edu.lesson-author.json"
    if files and files[lesson].get("accepts_images") is False:
        # Preserve compilation of the first immutable, text-only snapshot.
        result[lesson]["accepts_images"] = False
    if files:
        old_lesson_schema = files[lesson].get("output_schema", {})
        old_lesson_props = old_lesson_schema.get("properties", {})
        new_lesson_schema = result[lesson]["output_schema"]
        if "visuals" not in old_lesson_props:
            new_lesson_schema["properties"].pop("visuals", None)
            defs = new_lesson_schema.get("$defs")
            if isinstance(defs, dict):
                defs.pop("LessonVisual", None)
                if not defs:
                    new_lesson_schema.pop("$defs", None)
        old_variants = old_lesson_props.get("variants", {})
        if old_variants.get("minItems") == 1:
            new_variants = new_lesson_schema["properties"].get("variants")
            if isinstance(new_variants, dict):
                new_variants.pop("default", None)
                new_variants["minItems"] = 1
            req = new_lesson_schema.get("required")
            if isinstance(req, list) and "variants" not in req:
                req.append("variants")
    planner = "agents/edu.skill-planner.json"
    if files and planner in files:
        planner_props = files[planner]["output_schema"]["properties"]
        # Immutable historical snapshots retain their original wire contract.
        if any(
            branch.get("type") == "string" and branch.get("minLength") == 1
            for branch in planner_props.get("sub_goal", {}).get("anyOf", [])
        ):
            result[planner]["output_schema"]["properties"]["sub_goal"]["anyOf"][0][
                "minLength"
            ] = 1
        if any(
            branch.get("type") == "string" and branch.get("maxLength") == 1000
            for branch in planner_props.get("sub_goal", {}).get("anyOf", [])
        ):
            result[planner]["output_schema"]["properties"]["sub_goal"]["anyOf"][0][
                "maxLength"
            ] = 1000
        if "source_image_refs" not in planner_props:
            result[planner]["output_schema"]["properties"].pop(
                "source_image_refs", None
            )
        if "intermediate_only" not in planner_props:
            result[planner]["output_schema"]["properties"].pop(
                "intermediate_only", None
            )
        existing_skill_enum = (planner_props.get("skill") or {}).get("enum")
        if "search" not in planner_props:
            prior = SkillSelection.model_json_schema()
            prior["title"] = "SkillChoice"
            result[planner]["output_schema"] = prior
        elif "action" not in planner_props:
            prior = SkillChoiceLegacy.model_json_schema()
            prior["title"] = "SkillChoice"
            result[planner]["output_schema"] = prior
        for branch in planner_props.get("answer", {}).get("anyOf", []):
            if branch.get("type") == "string" and branch.get("minLength") == 1:
                result[planner]["output_schema"]["properties"]["answer"]["anyOf"][0]["minLength"] = 1
        search_schema = result[planner]["output_schema"].get("$defs", {}).get("SearchStep")
        old_search = files[planner]["output_schema"].get("$defs", {}).get("SearchStep", {})
        if search_schema and "mode" not in old_search.get("properties", {}):
            search_schema["properties"].pop("mode", None)
        if (
            isinstance(existing_skill_enum, list)
            and "edu.creative_studio" not in existing_skill_enum
        ):
            result[planner]["output_schema"]["properties"]["skill"]["enum"] = [
                "general",
                *LEGACY_ADULT_PLANNER_SKILLS,
            ]
    return result


def workflow(unit):
    name = unit.replace(".", "-")
    if name == "edu-talk-plan":
        return {
            "id": name,
            "kind": "workflow",
            "handler": name,
            "entry": name + ".run",
            "nodes": [
                {"id": name + ".run", "kind": "agent", "ref": unit},
                {
                    "id": name + ".search",
                    "kind": "action",
                    "handler_id": "talk_plan.web_search",
                },
                {
                    "id": name + ".clarify",
                    "kind": "action",
                    "handler_id": "talk_plan.mark_clarify",
                },
                {
                    "id": name + ".ready",
                    "kind": "action",
                    "handler_id": "talk_plan.freeze_plan",
                },
            ],
            "edges": [
                {"from": "START", "to": name + ".run"},
                {"from": name + ".run", "to": name + ".search", "condition_id": "need_search"},
                {"from": name + ".search", "to": name + ".run"},
                {"from": name + ".run", "to": name + ".clarify", "condition_id": "clarify"},
                {"from": name + ".run", "to": name + ".ready", "condition_id": "ready"},
                {"from": name + ".clarify", "to": "END"},
                {"from": name + ".ready", "to": "END"},
            ],
        }
    return {
        "id": name,
        "kind": "workflow",
        "handler": name,
        "entry": name + ".run",
        "nodes": [{"id": name + ".run", "kind": "agent", "ref": unit}],
        "edges": [
            {"from": "START", "to": name + ".run"},
            {"from": name + ".run", "to": "END"},
        ],
    }


RETIRED_WORKFLOWS = {"planning", "reflection", "review-aspects", "task-intake"}
RETIRED_FILES = {f"workflows/{name}.json" for name in RETIRED_WORKFLOWS} | {
    "agents/planning.intake.json",
    "agents/planning.session-turn.json",
    "agents/reflection.session-turn.json",
    "gates/planning.confirmation-gate.json",
    "agents/task.intake.json",
    "agents/evaluation.review-aspects.json",
}


def retired_configuration(files):
    return has_workspace_files(files) and not RETIRED_FILES.intersection(files)
