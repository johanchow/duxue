"""MathStage wire contracts, allowed handlers and mandatory publication gates.

Admin owns prompts and model settings. Professional topology lives in professional.py.
"""

from copy import deepcopy
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.agent_specs.configuration import code_contract
from app.infrastructure.media.scene_spec import BoardSceneSpec

FLOW = "interactive-courseware"
PLAN = "courseware.plan"
AUTHOR = "courseware.author"
AUTHOR_FAST = "courseware.author-fast"
REVISE = "courseware.revise"
REVIEW = "courseware.review"
SANDBOX = "media.script_sandbox_prerun"
# Author + up to two sandbox repairs + up to two review repairs + reviews (bounded by 120s window).
MAX_MODEL_CALLS = 8

LATEST_CONTRACTS: dict[str, str] = {
    PLAN: f"{PLAN}.output.v7",
    AUTHOR: f"{AUTHOR}.output.v4",
    AUTHOR_FAST: f"{AUTHOR_FAST}.output.v4",
    REVISE: f"{REVISE}.output.v4",
    REVIEW: f"{REVIEW}.output.v3",
}


def detect_contract_drift(files_or_units: dict | None) -> list[dict[str, str]]:
    """Detect when active Admin bundle contracts lag behind the latest code-supported MathStage contracts."""
    if not isinstance(files_or_units, dict):
        return []
    drifts: list[dict[str, str]] = []
    for unit_id, latest in LATEST_CONTRACTS.items():
        prefix = "gates" if unit_id == REVIEW else "agents"
        doc = files_or_units.get(f"{prefix}/{unit_id}.json") or files_or_units.get(unit_id)
        if doc is None:
            continue
        active = doc.get("output_contract") if isinstance(doc, dict) else getattr(doc, "output_contract", None)
        if active and active != latest:
            drifts.append(
                {
                    "unit_id": unit_id,
                    "active": str(active),
                    "latest": latest,
                    "message": f"{unit_id} 当前生效 {active}，落后于代码最新 {latest}（新架构能力未启用）",
                }
            )
    return drifts


class CoursewarePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommended_primitives: list[
        Literal[
            "arith", "geom", "board-v1", "reactive", "physics", "chem", "katex", "three"
        ]
    ] = Field(default_factory=list)
    complexity: Literal["standard", "complex"] = "complex"


class StageIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["guided_derivation", "direct_action", "sandbox_lab", "hotspot_explorer",
                  "construction", "challenge_feedback"]
    goal: str = Field(min_length=1, max_length=48)


class InteractionPlan(CoursewarePlan):
    composition: Literal["single_stage", "continuous_scene", "guided_sequence", "parallel_modes"]
    stages: list[StageIntent] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def consistent_composition(self):
        if (self.composition == "single_stage") != (len(self.stages) == 1):
            raise ValueError("单一舞台须有一个阶段，复合课件须有多个阶段")
        return self


class GroundingInteractionPlan(CoursewarePlan):
    grounding_mode: Literal["problem_solving", "principle_demo"] = "problem_solving"
    composition: Literal["single_stage", "continuous_scene", "guided_sequence", "parallel_modes"] | None = None
    stages: list[StageIntent] | None = Field(default=None, min_length=1, max_length=12)

    @model_validator(mode="after")
    def consistent_optional_composition(self):
        if self.composition is None and self.stages is None:
            return self
        if self.composition is None or self.stages is None:
            raise ValueError("composition 与 stages 须同时提供或同时省略")
        if (self.composition == "single_stage") != (len(self.stages) == 1):
            raise ValueError("单一舞台须有一个阶段，复合课件须有多个阶段")
        return self


class ExtensionIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = False
    mode: Literal["sandbox_lab", "direct_action", "hotspot_explorer"] = "sandbox_lab"


class DualModeInteractionPlan(GroundingInteractionPlan):
    teaching_mode: Literal["problem_walkthrough", "concept_exploration"] = "concept_exploration"
    extension: ExtensionIntent | None = None


class TemplateDualModeInteractionPlan(DualModeInteractionPlan):
    template_id: Literal["buoyancy_caochong"] | None = None


class LearningAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    control_id: str = Field(min_length=1, max_length=80)
    kind: Literal[
        "drag_point",
        "drag_on_path",
        "drag_handle",
        "slider",
        "toggle",
        "stepper",
        "playback",
        "preset_state",
        "hotspot_select",
        "predict_verify",
    ]
    output_id: str = Field(
        min_length=1, max_length=80, description="独立、可见的教学读数或说明的 DOM id"
    )
    unchanged_ids: list[str] = Field(default_factory=list, max_length=4)
    destination_id: str | None = Field(
        default=None, description="拖动终点在可见画布上的标记 DOM id"
    )
    expected_text: str | None = Field(
        default=None, description="动作完成后的预期可见读数"
    )


class ActionCoursewarePlan(CoursewarePlan):
    learning_actions: list[LearningAction] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def distinct_control_ids(self):
        ids = [a.control_id for a in self.learning_actions]
        if len(set(ids)) != len(ids):
            raise ValueError("每个规划动作须使用唯一 control_id")
        return self


class HtmlDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_summary: str = Field(min_length=1, max_length=500)
    methodology_key: str | None = None
    runtime_libs: list[
        Literal[
            "katex", "three", "arith", "geom", "board-v1", "reactive", "physics", "chem"
        ]
    ] = Field(default_factory=list)
    fallback_summary: str = Field(min_length=1, max_length=4000)
    html_document: str = Field(min_length=1, max_length=320000)


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search: str = Field(min_length=1)
    replace: str


class HtmlRevision(HtmlDraft):
    html_document: str = Field(default="", max_length=320000)
    patches: list[Patch] = Field(default_factory=list, max_length=30)
    requires_reverify: StrictBool = False
    is_visual_only: StrictBool = False


class SceneHtmlDraft(HtmlDraft):
    html_document: str = Field(default="", max_length=320000)
    scene_spec: BoardSceneSpec | None = None

    @model_validator(mode="after")
    def require_html_or_scene_spec(self):
        if not self.html_document.strip() and not self.scene_spec:
            raise ValueError("html_document 或 scene_spec 至少须提供一个")
        return self


class SceneHtmlRevision(HtmlRevision):
    scene_spec: BoardSceneSpec | None = None


class ShellHtmlDraft(HtmlDraft):
    runtime_libs: list[
        Literal[
            "kit", "shell", "katex", "three", "arith", "geom", "board-v1", "reactive", "physics", "chem"
        ]
    ] = Field(default_factory=list)


class ShellHtmlRevision(HtmlRevision):
    runtime_libs: list[
        Literal[
            "kit", "shell", "katex", "three", "arith", "geom", "board-v1", "reactive", "physics", "chem"
        ]
    ] = Field(default_factory=list)


class ReviewResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passed: StrictBool
    critique: str = ""
    issues: list[str] = Field(default_factory=list)


RepairScope = Literal["local_patch", "rewrite_logic", "regenerate"]


class ScientificReviewResult(ReviewResult):
    scientific_status: Literal["passed", "failed", "insufficient_evidence", "not_applicable"] = "passed"


class ScientificReviewResultV3(ScientificReviewResult):
    repair_scope: RepairScope | None = None


MODELS = {
    PLAN: CoursewarePlan,
    AUTHOR: HtmlDraft,
    AUTHOR_FAST: HtmlDraft,
    REVISE: HtmlRevision,
    REVIEW: ReviewResult,
}
HANDLERS = {
    "courseware.prepare",
    "courseware.reverify",
    "courseware.publish",
    "courseware.fail",
}
CONDITIONS = {
    "initial",
    "initial_fast",
    "initial_complex",
    "revision",
    "author_succeeded",
    "author_compact_retry",
    "author_failed",
    "sandbox_passed",
    "sandbox_retry",
    "sandbox_failed",
    "review_passed",
    "review_retry",
    "review_failed",
    "publishing",
}
BINDINGS = {"handlers": HANDLERS, "conditions": CONDITIONS}
GROUNDING_HANDLERS = HANDLERS | {"courseware.grounding"}
GROUNDING_CONDITIONS = CONDITIONS | {
    "needs_grounding",
    "principle_demo_fast",
    "principle_demo_complex",
}
GROUNDING_BINDINGS = {"handlers": GROUNDING_HANDLERS, "conditions": GROUNDING_CONDITIONS}


def bindings_for(files) -> dict[str, set[str]]:
    if isinstance(files, dict):
        wf = files.get(f"workflows/{FLOW}.json") or {}
        nodes = wf.get("nodes") or []
        plan = files.get(f"agents/{PLAN}.json") or {}
        if plan.get("output_contract") in {PLAN + ".output.v5", PLAN + ".output.v6", PLAN + ".output.v7"} or any(
            isinstance(n, dict) and n.get("id") == f"{FLOW}.grounding" for n in nodes
        ):
            return GROUNDING_BINDINGS
    return BINDINGS
FILES = {
    f"agents/{PLAN}.json",
    f"agents/{AUTHOR}.json",
    f"agents/{AUTHOR_FAST}.json",
    f"agents/{REVISE}.json",
    f"gates/{REVIEW}.json",
    f"gates/{SANDBOX}.json",
    f"workflows/{FLOW}.json",
}


def contracts(files=None, *, include_legacy_v3: bool = False):
    base = code_contract()["files"]
    result = {}
    for name, schema in MODELS.items():
        gate = name == REVIEW
        template_dual_plan = name == PLAN and files is not None and (
            files.get(f"agents/{PLAN}.json", {}).get("output_contract") == PLAN + ".output.v7"
        )
        dual_mode_plan = name == PLAN and files is not None and (
            files.get(f"agents/{PLAN}.json", {}).get("output_contract") == PLAN + ".output.v6"
        )
        grounding_plan = name == PLAN and files is not None and (
            files.get(f"agents/{PLAN}.json", {}).get("output_contract") == PLAN + ".output.v5"
        )
        lightweight = name == PLAN and files is not None and (
            files.get(f"agents/{PLAN}.json", {}).get("output_contract") == PLAN + ".output.v4"
        )
        action_plan = name == PLAN and (
            (files is None and include_legacy_v3)
            or (
                files is not None
                and files.get(f"agents/{PLAN}.json", {}).get("output_contract")
                == PLAN + ".output.v3"
            )
        )
        shell_contract = name in {AUTHOR, AUTHOR_FAST, REVISE} and (
            files is not None
            and files.get(f"agents/{name}.json", {}).get("output_contract")
            == name + ".output.v4"
        )
        scene_contract = name in {AUTHOR, AUTHOR_FAST, REVISE} and (
            (files is None and include_legacy_v3)
            or (
                files is not None
                and files.get(f"agents/{name}.json", {}).get("output_contract")
                == name + ".output.v3"
            )
        )
        versioned_libs = shell_contract or action_plan or scene_contract or (
            not gate
            and files is not None
            and files.get(f"agents/{name}.json", {}).get("output_contract")
            == name + ".output.v2"
        )
        scientific_review_v3 = gate and files is not None and (
            files.get(f"gates/{REVIEW}.json", {}).get("output_contract") == REVIEW + ".output.v3"
        )
        scientific_review = gate and files is not None and (
            files.get(f"gates/{REVIEW}.json", {}).get("output_contract") == REVIEW + ".output.v2"
        )
        screenshot_review = (
            files is None
            or files.get(f"gates/{REVIEW}.json", {}).get("input_contract")
            == REVIEW + ".input.v2"
        )
        doc = deepcopy(
            base[
                "gates/companion.scene-switch.json"
                if gate
                else "agents/companion.intent.json"
            ]
        )
        doc.update(
            id=name,
            operation=name,
            agent_label="tutoring",
            risk_tier="protected" if gate else "standard",
            input_contract=name
            + (".input.v2" if gate and screenshot_review else ".input.v1"),
            output_contract=name
            + (
                ".output.v3"
                if scientific_review_v3
                else ".output.v2"
                if scientific_review
                else ".output.v7"
                if template_dual_plan
                else ".output.v6"
                if dual_mode_plan
                else ".output.v5"
                if grounding_plan
                else ".output.v4"
                if lightweight or shell_contract
                else ".output.v3"
                if action_plan or scene_contract
                else ".output.v2"
                if versioned_libs
                else ".output.v1"
            ),
            context_builder_id=name.replace("-", "_") + ".context",
            accepts_images=gate and screenshot_review,
            prompt={"id": name + ".prompt"},
            models=(
                [{"component_id": name}]
                if gate or name == PLAN
                else [{"component_id": name}, {"component_id": f"{name}-backup"}]
            ),
        )
        output_model = (
            ScientificReviewResultV3
            if scientific_review_v3
            else ScientificReviewResult
            if scientific_review
            else TemplateDualModeInteractionPlan
            if template_dual_plan
            else DualModeInteractionPlan
            if dual_mode_plan
            else GroundingInteractionPlan
            if grounding_plan
            else InteractionPlan
            if lightweight
            else ShellHtmlRevision
            if shell_contract and name == REVISE
            else ShellHtmlDraft
            if shell_contract
            else ActionCoursewarePlan
            if action_plan
            else SceneHtmlRevision
            if scene_contract and name == REVISE
            else SceneHtmlDraft
            if scene_contract
            else schema
        )
        output = output_model.model_json_schema()
        if not gate and not versioned_libs:
            # Published v1 Admin bundles retain their exact original fingerprint.
            field = "recommended_primitives" if name == PLAN else "runtime_libs"
            items = output["properties"][field]["items"]
            items["enum"] = [
                value
                for value in items["enum"]
                if value not in {"reactive", "board-v1"}
            ]
        doc["provider_output_schema" if gate else "output_schema"] = output
        if gate:
            doc.update(on_error="deny", safety_class="protected")
        result[f"{'gates' if gate else 'agents'}/{name}.json"] = doc
    sandbox = deepcopy(base["gates/tutoring.authority.json"])
    sandbox.update(
        id=SANDBOX, handler_id="courseware.check_html", input_schema={"type": "object"}
    )
    result[f"gates/{SANDBOX}.json"] = sandbox
    return result


def validate_safety(document):
    """Every route to publish must pass both gates after its last draft mutation."""
    nodes = {n["id"]: n for n in document["nodes"]}
    required = {FLOW + ".sandbox": SANDBOX, FLOW + ".review": REVIEW}
    for node, ref in required.items():
        if (
            node not in nodes
            or nodes[node].get("kind") != "gate"
            or nodes[node].get("ref") != ref
        ):
            raise ValueError("MathStage mandatory gate missing")
    declared = {
        (g.get("ref"), g.get("when")) for g in document.get("required_gates", [])
    }
    if declared != {(SANDBOX, "publishing"), (REVIEW, "publishing")}:
        raise ValueError("MathStage mandatory gate declarations changed")
    seen = set()
    frontier = [("START", 0)]
    while frontier:
        node, gates = frontier.pop()
        if (node, gates) in seen:
            continue
        seen.add((node, gates))
        definition = nodes.get(node, {})
        if definition.get("ref") in {AUTHOR, AUTHOR_FAST, REVISE}:
            gates = 0
        if node == FLOW + ".sandbox":
            gates |= 1
        if node == FLOW + ".review":
            gates |= 2
        if definition.get("handler_id") == "courseware.publish" and gates != 3:
            raise ValueError(
                "Interactive courseware publication bypasses a mandatory gate"
            )
        frontier.extend(
            (e["to"], gates) for e in document["edges"] if e["from"] == node
        )
