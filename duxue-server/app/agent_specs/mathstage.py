"""MathStage wire contracts, allowed handlers and mandatory publication gates.

Editable prompts, model settings, topology and retry edges belong to Admin.
"""

from copy import deepcopy
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.agent_specs.configuration import code_contract

FLOW = "interactive-courseware"
PLAN = "courseware.plan"
AUTHOR = "courseware.author"
AUTHOR_FAST = "courseware.author-fast"
REVISE = "courseware.revise"
REVIEW = "courseware.review"
SANDBOX = "media.script_sandbox_prerun"
# Author + two sandbox repairs + review + teaching repair + final review.
MAX_MODEL_CALLS = 6


class CoursewarePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommended_primitives: list[
        Literal["arith", "geom", "physics", "chem", "katex", "three"]
    ] = Field(default_factory=list)
    complexity: Literal["standard", "complex"] = "complex"


class HtmlDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_summary: str = Field(min_length=1, max_length=500)
    methodology_key: str | None = None
    runtime_libs: list[
        Literal["katex", "three", "arith", "geom", "physics", "chem"]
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


class ReviewResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passed: StrictBool
    critique: str = ""
    issues: list[str] = Field(default_factory=list)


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
FILES = {
    f"agents/{PLAN}.json",
    f"agents/{AUTHOR}.json",
    f"agents/{AUTHOR_FAST}.json",
    f"agents/{REVISE}.json",
    f"gates/{REVIEW}.json",
    f"gates/{SANDBOX}.json",
    f"workflows/{FLOW}.json",
}


def _uses_legacy_primitives(files: dict | None) -> bool:
    if files is None:
        return False
    author = files.get(f"agents/{AUTHOR}.json")
    if not isinstance(author, dict):
        return False
    props = (author.get("output_schema") or {}).get("properties") or {}
    enum = ((props.get("runtime_libs") or {}).get("items") or {}).get("enum")
    return isinstance(enum, list) and "geom" not in enum


def contracts(files=None):
    base = code_contract()["files"]
    legacy_primitives = _uses_legacy_primitives(files)
    result = {}
    for name, schema in MODELS.items():
        gate = name == REVIEW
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
            output_contract=name + ".output.v1",
            context_builder_id=name.replace("-", "_") + ".context",
            accepts_images=gate and screenshot_review,
            prompt={"id": name + ".prompt"},
            models=(
                [{"component_id": name}]
                if gate or name == PLAN
                else [{"component_id": name}, {"component_id": f"{name}-backup"}]
            ),
        )
        schema_json = schema.model_json_schema()
        if legacy_primitives and not gate:
            props = schema_json.get("properties") or {}
            if "recommended_primitives" in props:
                props["recommended_primitives"]["items"]["enum"] = ["arith", "katex", "three"]
            if "runtime_libs" in props:
                props["runtime_libs"]["items"]["enum"] = ["katex", "three", "arith"]
        doc["provider_output_schema" if gate else "output_schema"] = schema_json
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
            raise ValueError("Interactive courseware publication bypasses a mandatory gate")
        frontier.extend(
            (e["to"], gates) for e in document["edges"] if e["from"] == node
        )
