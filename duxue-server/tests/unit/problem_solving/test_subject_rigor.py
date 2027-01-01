import json
from dataclasses import replace

import pytest

from app.application.commands.reviewed_bank import ReviewedQuestion, publish_question
from app.application.ports.problem_solving import SqlProblemDossierRepository
from app.application.services.creative.creative_studio import _validate_blocks
from app.application.tools.atomic.creative_tools import handle_diagram_render_and_verify


def test_reviewed_bank_revisions_and_precision(db):
    raw = {
        "source_type": "authored",
        "source": "fixture",
        "reviewed_by": "editor",
        "revision": 1,
        "subject": "math",
        "text": "3+4=?",
        "teaching_steps": ["相加"],
        "final_answers": {"main": "7"},
    }
    with pytest.raises(ValueError):
        ReviewedQuestion(**raw, ward_id="private")
    item = ReviewedQuestion(**raw)
    with pytest.raises(ValueError, match="coverage"):
        publish_question(db, item.model_copy(update={"subproblems": ["a", "b"]}))
    saved = publish_question(db, item)
    assert saved.owner_ward_id is None
    assert publish_question(db, item).dossier_id == saved.dossier_id
    lookup = SqlProblemDossierRepository(db).find_bank_ready
    assert (
        lookup(stem=replace(saved.stem, subject="general")).dossier_id
        == saved.dossier_id
    )
    publish_question(db, item.model_copy(update={"subject": "physics"}))
    assert lookup(stem=replace(saved.stem, subject="general")) is None
    assert lookup(stem=saved.stem).confidence == "high"
    assert lookup(stem=replace(saved.stem, diagram_summary="附加图")) is None
    assert lookup(stem=replace(saved.stem, needs_student_confirmation=True)) is None
    assert lookup(stem=replace(saved.stem, raw_text="3-4=?")) is None
    publish_question(db, item.model_copy(update={"revision": 2}))
    with pytest.raises(ValueError, match="revision"):
        publish_question(db, item)


@pytest.mark.parametrize(
    "params,expected",
    [
        (
            {"kind": "quadratic", "a": 1, "b": 0, "c": 0, "xmin": -2, "xmax": 2},
            "Q240.00000,430.00000",
        ),
        ({"kind": "quadratic", "a": 0, "b": 1, "c": 0, "xmin": -2, "xmax": 2}, None),
        ({"kind": "triangle", "a": 3, "b": 4, "c": 5}, "AB = 5"),
        (
            {"kind": "projectile", "speed": 10, "angle": 45, "gravity": 10},
            "射程 10 m，最大高度 2.5 m",
        ),
        ({"kind": "solution", "solute": 10, "solvent": 90}, 'width="40.0000"'),
        ({"kind": "triangle", "a": 1, "b": 2, "c": 3}, None),
        ({"kind": "solution", "solute": 1, "solvent": -1}, None),
        ({"kind": "projectile", "speed": 10, "angle": 90}, None),
        ({"kind": "solution", "solute": 1, "solvent": 10, "html": "<script>"}, None),
    ],
)
def test_diagram_delivery_recomputes_params(params, expected):
    block = {"kind": "diagram", "format": "parametric", "source": json.dumps(params)}
    response = handle_diagram_render_and_verify(block, None)
    valid, errors = _validate_blocks([block])
    if expected:
        assert response["ok"] and not errors
        assert valid[0]["format"] == "svg"
        assert expected in valid[0]["source"] == response["source"]
    else:
        assert not response["ok"] and not valid and errors


def test_baseline_is_owner_and_version_scoped_and_report_invalidates(monkeypatch):
    from app.agent_specs import solver_version
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.persistence import mentor_baseline_cache as cache

    monkeypatch.setattr(cache, "_get_redis", lambda: None)
    monkeypatch.setattr(cache, "_memory_cache", {})
    version = ["one"]
    monkeypatch.setattr(solver_version, "current_solver_version", lambda: version[0])
    args = {"owner": "a", "prompt_text": "原题", "images": ["img"]}
    baseline = VerificationBaseline.create(
        confidence="high",
        summary_answer="2",
        stem_text="原题",
        subject="数学",
        final_answers=["2"],
    )
    cache.put_cached_baseline(**args, baseline=baseline)
    assert cache.get_cached_baseline(**args)
    assert not cache.get_cached_baseline(**{**args, "owner": "b"})
    version[0] = "two"
    assert not cache.get_cached_baseline(**args)
    version[0] = "one"
    cache.invalidate_prompt("a", "原题")
    assert not cache.get_cached_baseline(**args)


def test_lesson_diagram_uses_same_renderer():
    from app.agent_specs.education_workspace import LessonVisual
    from app.application.services.workspace.education_workspace import (
        _materialize_lesson_visuals,
    )

    source = '{"kind":"triangle","a":3,"b":4,"c":5}'
    blocks = _materialize_lesson_visuals(
        [LessonVisual(kind="diagram", source=source)], []
    )
    assert "AB = 5" in blocks[0]["source"] and blocks[0]["format"] == "svg"
