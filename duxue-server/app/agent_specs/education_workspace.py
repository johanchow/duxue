"""Wire contracts for model proposals. Verification status is assigned by the application."""

from copy import deepcopy
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agent_specs.configuration import code_contract

LEGACY_ADULT_PLANNER_SKILLS: tuple[str, ...] = (
    "edu.homework_tutoring",
    "edu.worksheet_grading",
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
        "edu.worksheet_grading",
        "edu.lesson_pack",
        "edu.interactive_courseware",
        "edu.creative_studio",
    ]


class SearchStep(Proposal):
    query: str = Field(min_length=1, max_length=200)
    learning_purpose: str = Field(min_length=1, max_length=180)


class SkillChoiceLegacy(SkillSelection):
    search: SearchStep | None = None
    answer: str | None = Field(default=None, min_length=1, max_length=4000)


class SkillChoice(SkillChoiceLegacy):
    action: Literal["run_skill", "call_read_tool", "finish"] | None = None
    intermediate_only: bool = Field(
        default=False, description="本步仅为后续交付准备核验依据或素材，不单独展示"
    )
    sub_goal: str | None = Field(default=None, min_length=1, max_length=1000)
    finish_reason: (
        Literal["all_done", "precondition_unmet", "needs_clarification"] | None
    ) = None


class Question(Proposal):
    label: str = Field(max_length=80)
    stem: str = Field(max_length=4000)
    student_answer: str = Field(max_length=2000)
    legible: bool


class Page(Proposal):
    complete: bool
    questions: list[Question] = Field(max_length=60)


class Lesson(Proposal):
    title: str = Field(min_length=1, max_length=80)
    teaching_notes: str = Field(min_length=1, max_length=6000)
    variants: list[str] = Field(min_length=1, max_length=16)


class Comparison(Proposal):
    verdict: Literal["correct", "incorrect", "uncertain"]
    explanation: str = Field(min_length=1, max_length=700)


class CreativeBlock(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str = Field(min_length=1, max_length=40)


class CreativeDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field(min_length=1, max_length=80)
    summary: str = Field(default="", max_length=600)
    remove_ids: list[str] = Field(default_factory=list, max_length=20)
    blocks: list[CreativeBlock] = Field(max_length=20)


class Calculation(Proposal):
    expression: str = Field(min_length=1, max_length=500)
    displayed_answer: str = Field(min_length=1, max_length=200)


class DeliveryReview(Proposal):
    passed: bool
    reason: str = Field(max_length=600)
    calculations: list[Calculation] = Field(max_length=30)


CREATIVE_UNITS = {
    "edu.creative-author": CreativeDraft,
    "edu.creative-review": DeliveryReview,
}
UNITS = {
    "edu.skill-planner": SkillChoice,
    "edu.worksheet-page": Page,
    "edu.lesson-author": Lesson,
    "edu.answer-compare": Comparison,
    **CREATIVE_UNITS,
}
FILES = {f"agents/{name}.json" for name in UNITS if name not in CREATIVE_UNITS}


def contracts(files=None):
    base = code_contract()["files"]["agents/companion.intent.json"]
    result = {}
    for name, model in UNITS.items():
        if files and name in CREATIVE_UNITS and f"agents/{name}.json" not in files:
            continue
        doc = deepcopy(base)
        doc.update(
            id=name,
            operation=name,
            agent_label="tutoring",
            input_contract=name + ".input.v1",
            output_contract=name + ".output.v1",
            context_builder_id=name.replace("-", "_") + ".context",
            prompt={"id": name + ".prompt"},
            models=[{"component_id": name}],
            output_schema=model.model_json_schema(),
            accepts_images=name
            in {
                "edu.worksheet-page",
                "edu.skill-planner",
                "edu.lesson-author",
                *CREATIVE_UNITS,
            },
        )
        result[f"agents/{name}.json"] = doc
    lesson = "agents/edu.lesson-author.json"
    if files and files[lesson].get("accepts_images") is False:
        # Preserve compilation of the first immutable, text-only snapshot.
        result[lesson]["accepts_images"] = False
    planner = "agents/edu.skill-planner.json"
    if files:
        planner_props = files[planner]["output_schema"]["properties"]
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
    return FILES <= set(files) and not RETIRED_FILES.intersection(files)
