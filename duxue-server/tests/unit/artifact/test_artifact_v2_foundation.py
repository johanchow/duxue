"""Unit & persistence tests for Artifact v2 foundation (containers, TaskContract, ContentRef)."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.application.commands.edu_contents import publish_content, resolve_content
from app.application.queries.artifact_library import saved_artifacts
from app.contexts.artifact_workspace.domain.v2_contract import (
    ContentRef,
    SourceDefect,
    TaskContract,
    container_kind_for,
    validate_blocks_against_contract,
)
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import (
    CreativeWork,
    InteractiveCourseware,
    LessonPack,
)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_task_contract_catches_missing_questions_and_interaction():
    contract = TaskContract(
        audience="teacher",
        objective="椭圆三问压轴题讲义与动态演示",
        expected_question_count=3,
        requires_interaction=True,
        source_defects=[
            SourceDefect(
                location="第(1)问",
                description="椭圆焦点印为 (2,1)，不在坐标轴上",
                assumed_correction="按 (2,0) 求解离心率 e=2/3",
            )
        ],
    )

    bad = validate_blocks_against_contract(
        contract,
        [{"kind": "markdown", "text": "只写了文字，漏掉了题目块和互动舞台"}],
    )
    assert not bad.passed
    assert "question_count_mismatch:0<3" in bad.violations
    assert "missing_required_interaction" in bad.violations

    good = validate_blocks_against_contract(
        contract,
        [
            {"kind": "variant_question", "stem": "Q1"},
            {"kind": "variant_question", "stem": "Q2"},
            {"kind": "variant_question", "stem": "Q3"},
            {"kind": "stage_ref", "artifact_id": str(uuid4()), "version": 1},
        ],
    )
    assert good.passed
    assert good.violations == []


def test_task_contract_blocks_direct_answer_in_protected_delivery():
    contract = TaskContract(
        audience="student",
        objective="启发辅导椭圆第(2)问",
        forbid_direct_answers=True,
    )
    leaked = validate_blocks_against_contract(
        contract,
        [{"kind": "variant_question", "stem": "求 m", "reference_answers": ["2"]}],
    )
    assert not leaked.passed
    assert "forbidden_answer_exposed" in leaked.violations


def test_edu_contents_immutable_versions_and_ownership(db_session):
    owner_a = str(uuid4())
    owner_b = str(uuid4())

    ref_v1 = publish_content(
        db_session,
        owner_id=owner_a,
        kind="problem",
        body={"stem": "椭圆右顶点 A，求离心率", "answer": "2/3"},
        source={"kind": "photo_ocr"},
        verification={"status": "verified", "defect_note": "焦点 (2,1) 疑似 (2,0)"},
    )
    ref_v2 = publish_content(
        db_session,
        owner_id=owner_a,
        kind="problem",
        body={"stem": "椭圆右顶点 A，求离心率（已修订）", "answer": "2/3"},
        content_id=ref_v1.content_id,
    )
    db_session.commit()

    assert ref_v1.version == 1
    assert ref_v2.version == 2
    assert resolve_content(db_session, owner_id=owner_a, ref=ref_v1)["body"]["stem"] == "椭圆右顶点 A，求离心率"
    assert resolve_content(db_session, owner_id=owner_a, ref=ref_v2)["body"]["stem"].endswith("（已修订）")

    with pytest.raises(HTTPException) as exc:
        resolve_content(db_session, owner_id=owner_b, ref=ref_v1)
    assert exc.value.status_code == 404

    with pytest.raises(HTTPException) as exc_update:
        publish_content(
            db_session,
            owner_id=owner_b,
            kind="problem",
            body={"stem": "越权修改"},
            content_id=ref_v1.content_id,
        )
    assert exc_update.value.status_code == 403


def test_saved_artifacts_filters_by_explicit_owner_role_and_container_kind(db_session):
    account = str(uuid4())
    doc = LessonPack(
        owner_id=account,
        owner_role="guardian",
        container_kind="block_doc",
        title="二次函数讲义",
        saved=True,
        branch=[1],
        cursor=0,
        payload={},
    )
    stage = InteractiveCourseware(
        owner_id=account,
        owner_role="guardian",
        container_kind="interactive_stage",
        title="椭圆动态讲题",
        saved=True,
        branch=[1],
        cursor=0,
        payload={},
    )
    ward_story = CreativeWork(
        ward_id=account,
        title="太阳离家出走",
        saved=True,
        branch=[1],
        cursor=0,
        payload={},
    )
    db_session.add_all([doc, stage, ward_story])
    db_session.commit()

    assert container_kind_for("interactive_courseware") == "interactive_stage"
    assert container_kind_for("lesson_pack") == "block_doc"
    assert ward_story.owner_role == "ward"
    assert ward_story.container_kind == "block_doc"

    guardian_docs = saved_artifacts(
        db_session,
        owner_id=account,
        role="guardian",
        artifact_type=None,
        container_kind="block_doc",
        cursor=None,
    )
    assert [item["title"] for item in guardian_docs["items"]] == ["二次函数讲义"]
    assert guardian_docs["items"][0]["container_kind"] == "block_doc"

    guardian_stages = saved_artifacts(
        db_session,
        owner_id=account,
        role="guardian",
        artifact_type=None,
        container_kind="interactive_stage",
        cursor=None,
    )
    assert [item["title"] for item in guardian_stages["items"]] == ["椭圆动态讲题"]
    assert guardian_stages["items"][0]["container_kind"] == "interactive_stage"

    ward_items = saved_artifacts(
        db_session,
        owner_id=account,
        role="ward",
        artifact_type=None,
        container_kind="block_doc",
        cursor=None,
    )
    assert [item["title"] for item in ward_items["items"]] == ["太阳离家出走"]


def test_block_doc_hydrates_content_ref_and_stage_ref_safely(db_session):
    from app.application.commands import workspace_documents
    from app.infrastructure.persistence.models import ArtifactVersion

    owner = str(uuid4())
    other = str(uuid4())

    cref = publish_content(
        db_session,
        owner_id=owner,
        kind="problem",
        body={"stem": "椭圆右顶点 A，求离心率", "answer": "2/3"},
    )
    stage = InteractiveCourseware(
        owner_id=owner,
        owner_role="guardian",
        container_kind="interactive_stage",
        title="椭圆中垂线动态演示",
        saved=True,
        branch=[1],
        cursor=0,
        payload={},
    )
    db_session.add(stage)
    db_session.flush()
    db_session.add(ArtifactVersion(artifact_id=stage.id, version_no=1, payload={"html": "<div/>"}))

    other_stage = InteractiveCourseware(
        owner_id=other,
        owner_role="guardian",
        container_kind="interactive_stage",
        title="他人私有舞台",
        saved=True,
        branch=[1],
        cursor=0,
        payload={},
    )
    db_session.add(other_stage)
    db_session.flush()
    db_session.add(ArtifactVersion(artifact_id=other_stage.id, version_no=1, payload={"html": "<div/>"}))

    doc = LessonPack(
        owner_id=owner,
        owner_role="guardian",
        container_kind="block_doc",
        title="椭圆综合讲义",
        saved=True,
        branch=[1],
        cursor=0,
        payload={},
    )
    db_session.add(doc)
    db_session.flush()
    db_session.add(
        ArtifactVersion(
            artifact_id=doc.id,
            version_no=1,
            payload={
                "title": "椭圆综合讲义",
                "layout_mode": "paged",
                "blocks": [
                    {
                        "block_id": "q1",
                        "kind": "variant_question",
                        "stem": "原题引用",
                        "content_ref": cref.model_dump(),
                    },
                    {
                        "block_id": "s1",
                        "kind": "stage_ref",
                        "artifact_id": stage.id,
                        "version": 1,
                    },
                    {
                        "block_id": "s_other",
                        "kind": "stage_ref",
                        "artifact_id": other_stage.id,
                        "version": 1,
                    },
                ],
            },
        )
    )
    db_session.commit()

    detail = workspace_documents.view(db_session, doc)
    assert detail["container_kind"] == "block_doc"
    assert detail["layout_mode"] == "paged"
    assert detail["blocks"][0]["content_available"] is True
    assert detail["blocks"][0]["resolved_content"]["body"]["answer"] == "2/3"
    assert detail["blocks"][1]["stage_summary"]["available"] is True
    assert detail["blocks"][1]["stage_summary"]["title"] == "椭圆中垂线动态演示"
    assert detail["blocks"][2]["stage_summary"]["available"] is False


def test_issue_record_freezes_v1_even_after_v2_revision(db_session):
    from app.application.commands.edu_issues import issue_worksheet, resolve_issue_record
    from app.infrastructure.persistence.models import ArtifactVersion

    teacher = str(uuid4())
    sheet = LessonPack(
        owner_id=teacher,
        owner_role="guardian",
        container_kind="block_doc",
        title="七年级平行线作业",
        saved=True,
        branch=[1, 2],
        cursor=1,
        payload={},
    )
    db_session.add(sheet)
    db_session.flush()
    db_session.add(
        ArtifactVersion(
            artifact_id=sheet.id,
            version_no=1,
            payload={
                "title": "七年级平行线作业 v1",
                "blocks": [
                    {
                        "block_id": "b1",
                        "kind": "variant_question",
                        "stem": "原第1题",
                        "reference_answers": ["45°"],
                        "score_possible": 5,
                    }
                ],
            },
        )
    )
    db_session.add(
        ArtifactVersion(
            artifact_id=sheet.id,
            version_no=2,
            payload={
                "title": "七年级平行线作业 v2",
                "blocks": [
                    {
                        "block_id": "b1",
                        "kind": "variant_question",
                        "stem": "改版后第1题",
                        "reference_answers": {"1": "60°", "2": "120°"},
                        "status": "needs_manual_review",
                        "needs_manual_review": True,
                        "score_possible": 10,
                    }
                ],
            },
        )
    )
    db_session.commit()

    issued = issue_worksheet(
        db_session,
        owner_id=teacher,
        artifact_id=sheet.id,
        version_no=1,
        audience="student",
    )
    issued_v2 = issue_worksheet(
        db_session,
        owner_id=teacher,
        artifact_id=sheet.id,
        version_no=2,
        audience="student",
    )
    db_session.commit()

    frozen = resolve_issue_record(db_session, owner_id=teacher, issue_id=issued["issue_id"])
    assert frozen["version_no"] == 1
    assert frozen["question_order"][0]["stem"] == "原第1题"
    assert frozen["scoring_rubric"][0]["reference_answers"] == ["45°"]
    assert frozen["scoring_rubric"][0]["score_possible"] == 5

    frozen_v2 = resolve_issue_record(db_session, owner_id=teacher, issue_id=issued_v2["issue_id"])
    assert frozen_v2["scoring_rubric"][0]["reference_answers"] == {"1": "60°", "2": "120°"}
    assert frozen_v2["scoring_rubric"][0]["status"] == "needs_manual_review"
    assert frozen_v2["scoring_rubric"][0]["needs_manual_review"] is True


def test_as_block_doc_unifies_story_pages_and_live_talk_report(db_session):
    from app.application.commands import artifact_workspace
    from app.infrastructure.persistence.models import ArtifactVersion, LiveTalkReport

    ward = str(uuid4())
    story = CreativeWork(
        ward_id=ward,
        title="太阳离家出走",
        saved=True,
        branch=[1],
        cursor=0,
        payload={},
    )
    db_session.add(story)
    db_session.flush()
    db_session.add(
        ArtifactVersion(
            artifact_id=story.id,
            version_no=1,
            payload=[{"block_id": "p1", "text": "第一页故事", "scene": "日出"}],
        )
    )

    talk = LiveTalkReport(
        owner_id=ward,
        owner_role="ward",
        container_kind="block_doc",
        title="对谈复盘 · 英语点餐",
        branch=[1],
        cursor=0,
        payload={},
    )
    db_session.add(talk)
    db_session.flush()
    db_session.add(
        ArtifactVersion(
            artifact_id=talk.id,
            version_no=1,
            payload={
                "objective": "英语点餐对话",
                "feedback": "能主动说 Can I have...",
                "evidence": ["Can I have a burger please?"],
            },
        )
    )
    db_session.commit()

    story_doc = artifact_workspace.as_block_doc(db_session, story)
    assert story_doc["container_kind"] == "block_doc"
    assert story_doc["layout_mode"] == "paged"
    assert story_doc["readonly"] is False
    assert story_doc["blocks"][0]["text"] == "第一页故事"

    talk_doc = artifact_workspace.as_block_doc(db_session, talk)
    assert talk_doc["container_kind"] == "block_doc"
    assert talk_doc["layout_mode"] == "scroll"
    assert talk_doc["readonly"] is True
    assert len(talk_doc["blocks"]) == 2
    assert talk_doc["blocks"][0]["heading"] == "英语点餐对话"


def test_workspace_documents_enforces_and_freezes_task_contract():
    from app.application.capabilities.workspace.education_workspace import Document
    from app.application.commands.workspace_documents import _enforce_task_contract

    contract = TaskContract(
        audience="teacher",
        objective="出 2 道平行线变式题",
        expected_question_count=2,
    )
    incomplete = Document(
        kind="lesson_pack",
        title="平行线练习",
        blocks=[{"kind": "variant_question", "stem": "仅 1 题"}],
        source_images=[],
        verified_items=(),
    )
    partial = _enforce_task_contract(incomplete, contract)
    assert partial["delivery_grade"] == "draft_needs_review"
    assert "question_count_mismatch:1<2" in partial["review_warnings"]
    assert partial["repair_actions"][0]["scope"] == "append_missing_questions"
    assert partial["repair_actions"][0]["missing_count"] == 1

    empty = Document(
        kind="lesson_pack",
        title="空文档",
        blocks=[],
        source_images=[],
        verified_items=(),
    )
    with pytest.raises(HTTPException) as exc:
        _enforce_task_contract(empty, contract)
    assert exc.value.status_code == 422

    complete = Document(
        kind="lesson_pack",
        title="平行线练习",
        blocks=[
            {"kind": "variant_question", "stem": "第 1 题"},
            {"kind": "variant_question", "stem": "第 2 题"},
        ],
        source_images=[],
        verified_items=(),
    )
    frozen = _enforce_task_contract(complete, contract)
    assert frozen["delivery_grade"] == "verified"
    assert frozen["review_warnings"] == []
    assert frozen["contract"]["expected_question_count"] == 2


def test_doc_repairs_target_only_failing_blocks_by_error_type():
    from app.contexts.artifact_workspace.domain.v2_contract import (
        apply_deterministic_repairs,
        plan_doc_repairs,
    )

    contract = TaskContract(
        audience="student",
        objective="椭圆第(2)问启发练习与动态演示",
        expected_question_count=2,
        requires_interaction=True,
        forbid_direct_answers=True,
    )
    blocks = [
        {"block_id": "intro", "kind": "markdown", "text": "先回忆向量定比分点公式"},
        {
            "block_id": "q1",
            "kind": "variant_question",
            "stem": "若 a=4 且 PA=2MP，如何表示 P 点坐标？",
            "reference_answers": ["m=2"],
            "explanation": "直接泄露了最终答案",
        },
    ]

    actions = plan_doc_repairs(contract, blocks)
    scopes = [a.scope for a in actions]
    assert scopes == [
        "strip_protected_fields",
        "append_missing_questions",
        "attach_stage_ref",
    ]
    assert actions[0].target_block_ids == ["q1"]
    assert actions[1].missing_count == 1

    cleaned = apply_deterministic_repairs(blocks, actions)
    assert cleaned[0] is blocks[0]
    assert cleaned[1]["block_id"] == "q1"
    assert "reference_answers" not in cleaned[1]
    assert "explanation" not in cleaned[1]
    assert cleaned[1]["stem"] == blocks[1]["stem"]
