"""Unit tests for unified ProblemProfile taxonomy, semantic comparison fallback,
edu-lesson-pack workflow execution, cross-turn artifact summary handoff, and
lesson_pack revision block preservation.
"""

from __future__ import annotations


from app.agent_specs.education_workspace import Lesson, LessonVisual
from app.application.commands import problem_solving as ps_cmd
from app.application.commands.workspace_documents import honest
from app.application.capabilities.workspace import education_workspace as ws
from app.contexts.problem_solving.domain.dossier import (
    ProblemProfile,
    StructuredStem,
    VerificationRoutingPolicy,
    compute_stem_fingerprint,
)
from app.contexts.problem_solving.domain.taxonomy import normalize_arithmetic_expression


def test_problem_profile_inference_and_routing_policy():
    arith = ProblemProfile.infer_from_text("6 x 7 =")
    assert arith.verifiability == "deterministic"
    assert arith.question_form == "calculation"
    assert VerificationRoutingPolicy.decide_comparison_mode(arith) == "deterministic_only"

    activity = ProblemProfile.infer_from_text(
        "把一张长方形纸条折一折并涂出其中的一份，说给同桌听。"
    )
    assert activity.verifiability == "open_rubric"
    assert activity.question_form == "activity"
    assert VerificationRoutingPolicy.decide_route(activity) == "skip_open"
    assert VerificationRoutingPolicy.decide_comparison_mode(activity) == "rubric_only"

    word_problem = ProblemProfile.infer_from_text(
        "一个长方形花坛，长10厘米，宽5厘米。求它的周长和面积。"
    )
    assert word_problem.verifiability == "objective_semantic"
    assert VerificationRoutingPolicy.decide_route(word_problem) == "dual_route_t2"
    assert (
        VerificationRoutingPolicy.decide_comparison_mode(word_problem)
        == "deterministic_then_semantic"
    )


def test_structured_stem_profile_roundtrip_preserves_fingerprint():
    base = StructuredStem(subject="math", raw_text="3 + 4 =")
    profile = ProblemProfile(
        subject="math",
        tier="T1",
        verifiability="deterministic",
        question_form="calculation",
    )
    with_profile = StructuredStem(subject="math", raw_text="3 + 4 =", profile=profile)
    assert compute_stem_fingerprint(base) == compute_stem_fingerprint(with_profile)
    restored = StructuredStem.from_dict(with_profile.to_dict())
    assert restored.profile == profile


def test_normalize_arithmetic_expression_handles_k12_operators():
    assert normalize_arithmetic_expression("6 x 7 =") == "6 * 7"
    assert normalize_arithmetic_expression("18 ÷ 3 ＝") == "18 / 3"
    assert normalize_arithmetic_expression("3 × (4 + 2) =") == "3 * (4 + 2)"


def test_compare_answers_invokes_semantic_fallback_for_objective_semantic_only():
    called = []

    def fake_semantic(stem, a, b):
        called.append((stem.subject, a, b))
        return "consistent"

    word_stem = StructuredStem(
        subject="math",
        raw_text="一个长方形长10厘米宽5厘米，求周长和面积。",
        profile=ProblemProfile(
            subject="math",
            tier="T2",
            verifiability="objective_semantic",
            question_form="problem_solving",
        ),
    )
    res = ps_cmd._compare_answers(
        None,
        {"main": "周长30厘米，面积50平方厘米"},
        {"周长": "30 cm", "面积": "50 cm²"},
        stem=word_stem,
        semantic_comparator=fake_semantic,
    )
    assert res == "consistent"
    assert len(called) == 1

    # Deterministic profile must NOT invoke semantic fallback
    det_stem = StructuredStem(
        subject="math",
        raw_text="6 x 7 =",
        profile=ProblemProfile(
            subject="math",
            tier="T1",
            verifiability="deterministic",
            question_form="calculation",
        ),
    )
    called.clear()
    res_det = ps_cmd._compare_answers(
        None,
        {"main": "42"},
        {"main": "四十二"},
        stem=det_stem,
        semantic_comparator=fake_semantic,
    )
    assert res_det == "incomparable"
    assert called == []


def test_compare_answers_matches_same_length_multi_subproblem_values_across_different_keys():
    det_stem = StructuredStem(
        subject="math",
        raw_text="一个长方形的周长是24厘米，长是8厘米。它的宽是多少厘米？面积是多少平方厘米？",
        profile=ProblemProfile(
            subject="math",
            tier="T2",
            verifiability="deterministic",
            question_form="problem_solving",
        ),
    )
    assert (
        ps_cmd._compare_answers(
            None,
            {"(1)": "4", "(2)": "32"},
            {"宽": "4", "面积": "32"},
            stem=det_stem,
        )
        == "consistent"
    )
    # Different values or reversed order must not falsely pass as consistent.
    assert (
        ps_cmd._compare_answers(
            None,
            {"(1)": "4", "(2)": "32"},
            {"面积": "32", "宽": "4"},
            stem=det_stem,
        )
        == "incomparable"
    )


def test_assess_open_rubric_variant_skips_solver_and_passes_honesty_gate(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("verify should not be called for open_rubric activity")

    monkeypatch.setattr(ws, "verify", fail_if_called)
    item = {
        "kind": "variant_question",
        "label": "1",
        "stem": "把长方形纸条折一折并涂出其中的一份，说给同桌听。",
        "legible": True,
    }
    blocks, evidence = ws.verified_blocks([item])
    assert blocks[0]["status"] == "not_applicable"
    assert blocks[0]["needs_manual_review"] is False
    assert blocks[0]["profile"]["verifiability"] == "open_rubric"
    doc = ws.Document("lesson_pack", "认识四分之一", blocks, (), evidence)
    assert honest("write", doc) is True


def test_lesson_pack_revision_preserves_unchanged_verified_blocks_verbatim(monkeypatch):
    verify_calls: list[str] = []
    author_payloads: list[dict] = []

    def fake_verify(stem, *, profile=None):
        verify_calls.append(stem)
        return {"main": "6本"}

    def fake_proposal(unit, payload, images=None):
        assert unit == "edu.lesson-author"
        author_payloads.append(payload)
        return Lesson(
            title="平均数教案 v2",
            teaching_notes="导入与探究不变，结束测验改为读书情境",
            variants=[
                "小明四次成绩分别是88、92、90、94分，求平均分。",
                "某班三名同学读了4本、6本、8本书，求平均每人读几本。",
            ],
        )

    monkeypatch.setattr(ws, "verify", fake_verify)
    monkeypatch.setattr(ws, "proposal", fake_proposal)

    unchanged_block = {
        "kind": "variant_question",
        "label": "1",
        "stem": "小明四次成绩分别是88、92、90、94分，求平均分。",
        "legible": True,
        "status": "verified",
        "needs_manual_review": False,
        "reference_answers": {"main": "91分"},
        "profile": ProblemProfile(
            subject="math", tier="T2", verifiability="objective_semantic"
        ).to_dict(),
    }
    replaced_block = {
        "kind": "variant_question",
        "label": "2",
        "stem": "某地五天最高气温分别是18、20、22、19、21℃，求平均气温。",
        "legible": True,
        "status": "verified",
        "needs_manual_review": False,
        "reference_answers": {"main": "20℃"},
    }
    previous = {
        "title": "平均数教案 v1",
        "blocks": [
            {"kind": "teaching_notes", "text": "原教案"},
            unchanged_block,
            replaced_block,
        ],
    }

    doc = ws.build_document(
        owner="u1",
        content="只替换最后一题为读书情境",
        keys=[],
        skill="edu.lesson_pack",
        previous=previous,
    )
    # Only the modified variant should be re-verified; unchanged block preserved verbatim.
    assert verify_calls == ["某班三名同学读了4本、6本、8本书，求平均每人读几本。"]
    variant_blocks = [b for b in doc.blocks if b["kind"] == "variant_question"]
    assert variant_blocks[0] == unchanged_block
    assert variant_blocks[1]["status"] == "verified"
    assert variant_blocks[1]["reference_answers"] == {"main": "6本"}
    assert "previous_variants" in author_payloads[0]
    assert "revision_rules" in author_payloads[0]
    assert honest("write", doc) is True


def test_summarize_document_includes_review_item_stem_and_student_answer():
    doc = ws.Document(
        kind="grading_report",
        title="作业批改诊断",
        blocks=[
            {
                "kind": "grading_item",
                "label": "2",
                "page": 1,
                "stem": "6 x 7 =",
                "student_answer": "40",
                "status": "needs_manual_review",
                "needs_manual_review": True,
                "explanation": "独立求解未形成可靠基准",
            }
        ],
    )
    summary = ws.summarize_document(doc)
    assert summary["review_items"][0]["stem"] == "6 x 7 ="
    assert summary["review_items"][0]["student_answer"] == "40"


def test_lesson_pack_materializes_svg_diagram_and_illustration_and_reuses_on_revision(
    monkeypatch,
):
    from app.application.capabilities.shared_tools import image_tools

    valid_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120">'
        '<rect x="10" y="20" width="90" height="40" fill="#e0f2fe"/>'
        '<text x="55" y="45" text-anchor="middle">观察</text>'
        "</svg>"
    )
    bad_svg = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

    image_calls: list[str] = []

    def fake_call_image_model(*, prompt, **_kwargs):
        image_calls.append(prompt)
        return {
            "status": "ok",
            "data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
        }

    def fake_verified_blocks(items):
        out = [
            {
                **it,
                "status": "not_applicable",
                "profile": {"verifiability": "open_rubric"},
                "needs_manual_review": False,
                "reference_answers": {},
            }
            for it in items
        ]
        return out, tuple(ws.evidence_digest(item) for item in out)

    monkeypatch.setattr(image_tools, "call_image_model", fake_call_image_model)
    monkeypatch.setattr(ws, "verified_blocks", fake_verified_blocks)

    calls = {"n": 0}

    def fake_proposal(unit_id, payload, images):
        calls["n"] += 1
        assert "Markdown" in payload["authoring_rules"]
        if calls["n"] == 1:
            return Lesson(
                title="小学作文方法讲义",
                teaching_notes="## 一、观察细节\n- 用 **五感法** 描写场景",
                variants=["请用五感法描写校园一角（100字左右）。"],
                visuals=[
                    LessonVisual(kind="diagram", caption="写作流程图", source=valid_svg),
                    LessonVisual(kind="diagram", caption="非法图应过滤", source=bad_svg),
                    LessonVisual(
                        kind="illustration",
                        caption="校园观察插画",
                        prompt="小学生在阳光校园里拿着笔记本观察花坛，绘本插画风",
                    ),
                ],
            )
        # Revision omits visuals -> previous verified visuals should be preserved without re-generating
        return Lesson(
            title="小学作文方法讲义（修订）",
            teaching_notes="## 一、观察细节（加强版）\n- 加入动作与心理描写",
            variants=["请用五感法描写校园一角（100字左右）。"],
            visuals=[],
        )

    monkeypatch.setattr(ws, "proposal", fake_proposal)

    doc1 = ws.build_document(
        owner="u1",
        content="做一个讲如何写好小学作文的教案",
        keys=[],
        skill="edu.lesson_pack",
        previous={},
    )
    kinds1 = [b["kind"] for b in doc1.blocks]
    assert kinds1 == ["teaching_notes", "diagram", "illustration", "variant_question"]
    assert doc1.blocks[1]["caption"] == "写作流程图"
    assert doc1.blocks[2]["caption"] == "校园观察插画"
    assert len(image_calls) == 1

    # Revision preserves visuals without re-calling image model
    doc2 = ws.build_document(
        owner="u1",
        content="把教案里加入动作描写",
        keys=[],
        skill="edu.lesson_pack",
        previous={"title": doc1.title, "blocks": doc1.blocks},
    )
    kinds2 = [b["kind"] for b in doc2.blocks]
    assert kinds2 == ["teaching_notes", "diagram", "illustration", "variant_question"]
    assert len(image_calls) == 1


def test_lesson_pack_accepts_visual_type_alias_and_empty_variants(monkeypatch):
    from types import SimpleNamespace
    from app.agent_specs.contracts import validate_output

    valid_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 80">'
        '<rect x="10" y="10" width="80" height="40" fill="#dbeafe"/>'
        "</svg>"
    )
    raw_candidate = {
        "title": "小学记叙文写作方法",
        "teaching_notes": "## 教学目标\n- 把事写清楚、把话写具体",
        "variants": [],
        "visuals": [
            {"type": "diagram", "caption": "写作三步图", "source": valid_svg}
        ],
    }
    # Must pass runtime contract validation even when loaded Admin snapshot has legacy schema
    legacy_unit = SimpleNamespace(
        id="edu.lesson-author",
        kind="agent",
        provider_output_schema=None,
        verdict_schema=None,
        output_schema={
            "type": "object",
            "required": ["title", "teaching_notes", "variants"],
            "properties": {
                "title": {"type": "string"},
                "teaching_notes": {"type": "string"},
                "variants": {"type": "array", "minItems": 1},
            },
            "additionalProperties": False,
        },
    )
    validate_output(legacy_unit, raw_candidate)

    def fake_proposal(unit_id, payload, images):
        return Lesson.model_validate(raw_candidate)

    monkeypatch.setattr(ws, "proposal", fake_proposal)
    doc = ws.build_document(
        owner="u1",
        content="去掉练习题，只保留教案和流程图",
        keys=[],
        skill="edu.lesson_pack",
        previous={},
    )
    assert [b["kind"] for b in doc.blocks] == ["teaching_notes", "diagram"]
    assert doc.blocks[1]["caption"] == "写作三步图"
    assert honest("write", doc) is True
