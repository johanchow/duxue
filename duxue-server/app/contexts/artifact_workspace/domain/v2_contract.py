"""Artifact v2 pure domain contracts: two containers, DocShell layouts, TaskContract, ContentRef."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ContainerKind = Literal["block_doc", "interactive_stage"]
DocLayoutMode = Literal["scroll", "paged", "print"]
OwnerRole = Literal["guardian", "ward"]
ContentKind = Literal[
    "problem",
    "solution",
    "concept",
    "scientific_model",
    "source_material",
    "rubric",
    "media_asset",
    "dataset",
]

CONTAINER_KINDS: tuple[ContainerKind, ...] = ("block_doc", "interactive_stage")
DOC_LAYOUT_MODES: tuple[DocLayoutMode, ...] = ("scroll", "paged", "print")


def container_kind_for(artifact_type: str) -> ContainerKind:
    return (
        "interactive_stage"
        if artifact_type == "interactive_courseware"
        else "block_doc"
    )


class ContentRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: str = Field(min_length=1, max_length=64)
    version: int = Field(strict=True, ge=1)


class StageRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: str = Field(min_length=1, max_length=64)
    version: int = Field(strict=True, ge=1)


class SourceDefect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=400)
    assumed_correction: str | None = Field(default=None, max_length=400)


class TaskContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience: Literal["teacher", "student", "parent"]
    objective: str = Field(min_length=1, max_length=400)
    required_items: list[str] = Field(default_factory=list, max_length=32)
    forbidden_items: list[str] = Field(default_factory=list, max_length=16)
    expected_question_count: int | None = Field(default=None, ge=1, le=100)
    requires_interaction: bool = False
    forbid_direct_answers: bool = False
    source_defects: list[SourceDefect] = Field(default_factory=list, max_length=16)


class ContractCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    hard_blocked: bool = False
    delivery_grade: Literal["verified", "draft_needs_review"] = "verified"
    violations: list[str] = Field(default_factory=list)
    review_warnings: list[str] = Field(default_factory=list)


DocRepairScope = Literal[
    "strip_protected_fields",
    "append_missing_questions",
    "attach_stage_ref",
    "replace_block",
    "regenerate_doc",
]


class DocRepairAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: DocRepairScope
    target_block_ids: list[str] = Field(default_factory=list)
    missing_count: int = 0
    reason: str = ""


def plan_doc_repairs(
    contract: TaskContract,
    blocks: list[dict[str, Any]],
    *,
    has_stage: bool = False,
) -> list[DocRepairAction]:
    """Route each contract violation to the narrowest block-level repair action."""
    actions: list[DocRepairAction] = []

    if not blocks and not has_stage:
        return [DocRepairAction(scope="regenerate_doc", reason="empty_delivery")]

    if contract.forbid_direct_answers:
        leaked_ids = [
            str(b.get("block_id") or f"idx-{i}")
            for i, b in enumerate(blocks)
            if b.get("kind") == "grading_item"
            or (
                b.get("kind") == "variant_question"
                and (b.get("reference_answers") or b.get("answer"))
            )
        ]
        if leaked_ids:
            actions.append(
                DocRepairAction(
                    scope="strip_protected_fields",
                    target_block_ids=leaked_ids,
                    reason="protected_delivery_contains_answers",
                )
            )

    if contract.expected_question_count is not None:
        question_blocks = [
            b
            for b in blocks
            if b.get("kind") in {"variant_question", "grading_item", "quiz_item"}
        ]
        deficit = contract.expected_question_count - len(question_blocks)
        if deficit > 0:
            actions.append(
                DocRepairAction(
                    scope="append_missing_questions",
                    missing_count=deficit,
                    reason=f"need_{deficit}_more_questions",
                )
            )

    if contract.requires_interaction:
        has_embedded_stage = any(b.get("kind") == "stage_ref" for b in blocks)
        if not (has_stage or has_embedded_stage):
            actions.append(
                DocRepairAction(
                    scope="attach_stage_ref",
                    reason="missing_required_interaction",
                )
            )

    return actions


def apply_deterministic_repairs(
    blocks: list[dict[str, Any]],
    actions: list[DocRepairAction],
) -> list[dict[str, Any]]:
    """Apply zero-LLM localized repairs (e.g. stripping leaked answer fields) while keeping untouched blocks intact."""
    strip_targets = {
        bid
        for act in actions
        if act.scope == "strip_protected_fields"
        for bid in act.target_block_ids
    }
    if not strip_targets:
        return list(blocks)

    repaired: list[dict[str, Any]] = []
    for i, block in enumerate(blocks):
        bid = str(block.get("block_id") or f"idx-{i}")
        if bid not in strip_targets:
            repaired.append(block)
            continue
        if block.get("kind") == "grading_item":
            continue
        cleaned = {
            k: v
            for k, v in block.items()
            if k not in {"reference_answers", "answer", "explanation"}
        }
        repaired.append(cleaned)
    return repaired


def validate_blocks_against_contract(
    contract: TaskContract,
    blocks: list[dict[str, Any]],
    *,
    has_stage: bool = False,
) -> ContractCheckResult:
    """Deterministic check separating hard safety/policy blocks from soft completeness gaps."""
    hard_violations: list[str] = []
    soft_warnings: list[str] = []

    if not blocks and not has_stage:
        hard_violations.append("empty_delivery")

    if contract.forbid_direct_answers:
        for block in blocks:
            if block.get("kind") == "grading_item":
                hard_violations.append("forbidden_grading_in_protected_delivery")
                break
            if block.get("kind") == "variant_question" and (
                block.get("reference_answers") or block.get("answer")
            ):
                hard_violations.append("forbidden_answer_exposed")
                break

    if contract.expected_question_count is not None:
        question_blocks = [
            b
            for b in blocks
            if b.get("kind") in {"variant_question", "grading_item", "quiz_item"}
        ]
        if len(question_blocks) < contract.expected_question_count:
            soft_warnings.append(
                f"question_count_mismatch:{len(question_blocks)}<{contract.expected_question_count}"
            )

    if contract.requires_interaction:
        has_embedded_stage = any(b.get("kind") == "stage_ref" for b in blocks)
        if not (has_stage or has_embedded_stage):
            soft_warnings.append("missing_required_interaction")

    violations = [*hard_violations, *soft_warnings]
    return ContractCheckResult(
        passed=not violations,
        hard_blocked=bool(hard_violations),
        delivery_grade="draft_needs_review" if soft_warnings else "verified",
        violations=violations,
        review_warnings=soft_warnings,
    )
