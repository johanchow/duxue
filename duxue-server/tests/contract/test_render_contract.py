import json
from pathlib import Path
from typing import get_args, get_type_hints
import re

from pydantic import TypeAdapter
from app.api.reply_events import GUIDE_STAGES
from app.api.v1.artifacts import library
from app.api.v1.guardian_experience import _MENTOR_STAGES
from app.application.capabilities.tutoring.tutor_visual import DeliveredVisual
from app.contexts.artifact_workspace.domain.delivery import PRODUCTION_FAILURE_REASONS
from app.contexts.artifact_workspace.domain.v2_contract import (
    CONTAINER_KINDS,
    DOC_LAYOUT_MODES,
)
from app.infrastructure.media.html_sandbox import _MATHSTAGE_BRIDGE_SCRIPT

from app.agent_specs.education_workspace import CreativeBlock
from app.application.capabilities.courseware.mentor_courseware_orchestrator import (
    _INITIAL_FAILURE_MESSAGES,
)


def test_display_contract_covers_courseware_failures_and_creative_outputs():
    contract = json.loads(
        (Path(__file__).resolve().parents[3] / "contracts/render/contract.json").read_text()
    )
    assert set(contract["courseware_failure_reasons"]) == set(_INITIAL_FAILURE_MESSAGES)
    assert set(contract["courseware_failure_reasons"]) == PRODUCTION_FAILURE_REASONS
    assert not PRODUCTION_FAILURE_REASONS.intersection(contract["legacy_courseware_failure_reasons"])
    operations = {"image_crop", "image_edit", "image_annotate"}
    creative_outputs = set(get_args(CreativeBlock.model_fields["kind"].annotation)) - operations
    assert creative_outputs | {"teaching_notes", "grading_item", "variant_question"} == set(
        contract["artifact_blocks"]
    )

    assert set(contract["sse_stages"]) == set(GUIDE_STAGES.values()) | set(_MENTOR_STAGES.values())
    artifact_filter = get_args(get_type_hints(library)["artifact_type"])[0]
    assert set(contract["artifact_types"]) == set(get_args(artifact_filter))
    container_filter = get_args(get_type_hints(library)["container_kind"])[0]
    assert tuple(contract["container_kinds"]) == CONTAINER_KINDS
    assert set(contract["container_kinds"]) == set(get_args(container_filter))
    assert tuple(contract["doc_layout_modes"]) == DOC_LAYOUT_MODES
    models = TypeAdapter(DeliveredVisual).json_schema()["$defs"].values()
    assert set(contract["visual_kinds"]) == {
        model["properties"]["kind"]["const"]
        for model in models if "kind" in model.get("properties", {})
    }
    assert set(contract["mathstage_bridge_events"]) == set(
        re.findall(r"type: '(mathstage:[a-z]+)'", _MATHSTAGE_BRIDGE_SCRIPT)
    )


def test_serialized_question_statuses_match_contract(monkeypatch):
    from app.agent_specs.education_workspace import Comparison
    from app.application.capabilities.workspace import education_workspace as documents

    contract = json.loads(
        (Path(__file__).resolve().parents[3] / "contracts/render/contract.json").read_text()
    )
    item = {"kind": "grading_item", "stem": "2 + 2", "legible": True}
    monkeypatch.setattr(documents, "verify", lambda *args, **kwargs: {"x": "4"})
    statuses = set()
    for verdict in get_args(Comparison.model_fields["verdict"].annotation):
        result = Comparison(verdict=verdict, explanation="判定依据", score_earned=0, score_possible=2)
        monkeypatch.setattr(documents, "proposal", lambda *args: result)
        block = documents.assess(item)
        statuses.add(block["status"])
        assert block["score_earned"] == 0
    variant = {**item, "kind": "variant_question"}
    statuses.add(documents.assess(variant)["status"])
    monkeypatch.setattr(documents.VerificationRoutingPolicy, "decide_route", lambda profile: "skip_open")
    statuses.add(documents.assess(variant)["status"])
    assert statuses == set(contract["grading_statuses"])
