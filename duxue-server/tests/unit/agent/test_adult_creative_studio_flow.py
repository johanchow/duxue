"""Unit tests for adult edu.creative_studio document generation, lifecycle, and export."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.artifacts import DocumentCommand
from app.application.commands import workspace_documents
from app.application.queries.artifact_library import saved_artifacts
from app.application.services.creative.creative_studio import (
    build_creative_document,
    review_delivery as _REAL_REVIEW_DELIVERY,
)
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import ConversationThread, OutboxEvent

_SVG_V1 = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 400">'
    '<rect x="20" y="20" width="760" height="360" rx="14" fill="#f8fafc" stroke="#1e293b"/>'
    '<text x="400" y="200" text-anchor="middle" font-size="22" fill="#0f172a">华尔街街道与知名公司</text>'
    "</svg>"
)
_SVG_V2 = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 400">'
    '<rect x="20" y="20" width="760" height="360" rx="14" fill="#eef2ff" stroke="#312e81"/>'
    '<text x="400" y="200" text-anchor="middle" font-size="22" fill="#1e1b4b">华尔街街道与知名公司（修订版）</text>'
    "</svg>"
)


@pytest.fixture(autouse=True)
def accept_candidate(monkeypatch):
    monkeypatch.setattr("app.application.services.creative.creative_studio.review_delivery", lambda *args: None)


def test_build_creative_document_bounded_repair_and_honest_fallback():
    calls: list[str | None] = []

    def _repairable_gen(*, content, previous=None, repair_feedback=None):
        calls.append(repair_feedback)
        if len(calls) == 1:
            return {
                "title": "华尔街街道图",
                "blocks": [
                    {
                        "kind": "diagram",
                        "format": "svg",
                        "source": '<svg viewBox="0 0 100 100"><script>alert(1)</script><rect width="10" height="10"/></svg>',
                    }
                ],
            }
        return {
            "title": "华尔街街道图",
            "blocks": [
                {"kind": "diagram", "format": "svg", "source": _SVG_V1, "caption": "核心街道分布"},
                {"kind": "markdown", "heading": "重点机构", "text": "纽约证券交易所位于 Wall St 11 号。"},
            ],
        }

    doc = build_creative_document(content="画一张华尔街街道图", generator=_repairable_gen)
    assert len(calls) == 2
    assert calls[1] is not None and "script" in calls[1]
    assert doc.kind == "creative_work"
    assert doc.blocks[0]["kind"] == "diagram"

    def _always_bad_diagram(*, content, previous=None, repair_feedback=None):
        return {
            "title": "坏图降级测试",
            "blocks": [
                {"kind": "diagram", "format": "svg", "source": "<svg></svg>"},
                {"kind": "markdown", "heading": "文字说明", "text": "仅保留合法文字内容。"},
            ],
        }

    degraded = build_creative_document(content="画图", generator=_always_bad_diagram)
    assert all(b["kind"] != "diagram" for b in degraded.blocks)
    assert any(b.get("heading") == "能力与校验说明" for b in degraded.blocks)


def test_adult_creative_work_lifecycle_save_undo_redo_and_zero_ward_footprint(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    guardian_id = str(uuid4())
    with Session(engine) as db:
        thread = ConversationThread(guardian_id=guardian_id, title="华尔街图解")
        db.add(thread)
        db.flush()

        doc = build_creative_document(
            content="画华尔街街道图",
            generator=lambda **_: {
                "title": "华尔街街道分布图",
                "blocks": [
                    {"kind": "diagram", "format": "svg", "source": _SVG_V1, "caption": "v1"},
                    {"kind": "markdown", "heading": "摘要", "text": "涵盖 Wall St、Broadway、Broad St。"},
                ],
            },
        )
        created = workspace_documents.create(db, doc, guardian_id, thread, [])
        db.commit()
        assert created["artifact_type"] == "creative_work"

        # View & Save (adult creative_work MUST NOT emit ward CreationFootprintRecorded.v1)
        art_id = created["artifact_id"]
        saved_view = workspace_documents.change(
            db,
            guardian_id,
            art_id,
            DocumentCommand(action="save", command_id="cmd-save-1", expected_revision=1),
        )
        assert saved_view["saved"] is True
        assert saved_view["verification_status"] == "creative"
        assert db.query(OutboxEvent).count() == 0

        # Library lists adult creative_work
        lib = saved_artifacts(
            db, owner_id=guardian_id, role="guardian", artifact_type="creative_work", cursor=None
        )
        assert len(lib["items"]) == 1
        assert lib["items"][0]["artifact_type"] == "creative_work"

        # Revise -> v2, then Undo -> v1, then Redo -> v2
        monkeypatch.setattr(
            "app.application.services.creative.creative_studio.generate_creative_payload",
            lambda **_: {
                "title": "华尔街街道分布图（修订）",
                "blocks": [
                    {"kind": "diagram", "format": "svg", "source": _SVG_V2, "caption": "v2", "block_id": doc.blocks[0]["block_id"]},
                ],
            },
        )
        revised = workspace_documents.change(
            db,
            guardian_id,
            art_id,
            DocumentCommand(
                action="revise",
                command_id="cmd-rev-1",
                expected_revision=saved_view["state_revision"],
                instruction="把底色改成浅蓝并标注修订版",
            ),
        )
        assert revised["blocks"][1] == doc.blocks[1]
        assert revised["version"] == 2
        assert revised["can_undo"] is True

        undone = workspace_documents.change(
            db,
            guardian_id,
            art_id,
            DocumentCommand(
                action="undo",
                command_id="cmd-undo-1",
                expected_revision=revised["state_revision"],
            ),
        )
        assert undone["version"] == 1
        assert undone["can_redo"] is True

        redone = workspace_documents.change(
            db,
            guardian_id,
            art_id,
            DocumentCommand(
                action="redo",
                command_id="cmd-redo-1",
                expected_revision=undone["state_revision"],
            ),
        )
        assert redone["version"] == 2


@pytest.mark.parametrize("sub_goal", [None, "", "  ", "绘制华尔街街道与知名公司分布图"])
def test_adult_composite_turn_routes_creative_studio_and_produces_diagram(monkeypatch, sub_goal):
    from app.agent_specs.education_workspace import SkillChoice
    from app.application.agent_entry.adult_turn import run_adult_composite_turn

    from app.agent_runtime.loop import EduAgentOrchestrator

    runs = []
    original = EduAgentOrchestrator.run

    def counted(self, **kwargs):
        runs.append(kwargs["ctx"].actor_role)
        return original(self, **kwargs)

    monkeypatch.setattr(EduAgentOrchestrator, "run", counted)
    choices = iter(
        [
            SkillChoice(action="run_skill", skill="edu.creative_studio", sub_goal=sub_goal),
            SkillChoice(action="finish", skill="general", sub_goal=sub_goal, finish_reason="all_done", answer="已为你生成华尔街街道分布图。"),
        ]
    )
    monkeypatch.setattr(
        "app.application.services.workspace.education_workspace.choose_skill",
        lambda **_: next(choices),
    )
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.generate_creative_payload",
        lambda **_: {
            "title": "华尔街街道与知名公司分布图",
            "blocks": [
                {"kind": "diagram", "format": "svg", "source": _SVG_V1, "caption": "核心街道分布"},
                {"kind": "markdown", "heading": "重点机构", "text": "纽约证券交易所位于 Wall St 11 号。"},
            ],
        },
    )

    outcome = run_adult_composite_turn(
        role="guardian",
        owner=str(uuid4()),
        thread_id=str(uuid4()),
        message="用一个图，说明一下华尔街有哪些街道，各有什么重量级的公司",
        attachments=[],
        previous={},
        invoke_domain=lambda: {"content": "unused"},
    )
    assert runs == ["guardian"]
    assert outcome.completed_skills == ("edu.creative_studio",)
    assert len(outcome.documents) == 1
    assert outcome.documents[0].kind == "creative_work"
    assert outcome.documents[0].blocks[0]["kind"] == "diagram"


def test_adult_composite_turn_records_sub_goal_and_deduplicates_same_title(monkeypatch):
    from app.agent_specs.education_workspace import SkillChoice
    from app.application.agent_entry.adult_turn import run_adult_composite_turn

    seen_completed = []
    choices = iter(
        [
            SkillChoice(action="run_skill", skill="edu.creative_studio", sub_goal="精简音标册子版本一"),
            SkillChoice(action="run_skill", skill="edu.creative_studio", sub_goal="精简音标册子版本二"),
            SkillChoice(action="finish", skill="general", finish_reason="all_done", answer="已完成精简版音标册子。"),
        ]
    )

    def fake_choose(**kwargs):
        seen_completed.append(list(kwargs.get("completed_steps") or []))
        return next(choices)

    monkeypatch.setattr(
        "app.application.services.workspace.education_workspace.choose_skill",
        fake_choose,
    )
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.generate_creative_payload",
        lambda **_: {
            "title": "英语国际音标48音·精简版",
            "blocks": [
                {"kind": "markdown", "heading": "元音", "text": "/iː/ see, tree"},
            ],
        },
    )

    outcome = run_adult_composite_turn(
        role="guardian",
        owner=str(uuid4()),
        thread_id=str(uuid4()),
        message="去掉顶部使用说明，只保留全部音标部分",
        attachments=[],
        previous={},
        invoke_domain=lambda: {"content": "unused"},
    )
    assert len(outcome.documents) == 1
    assert seen_completed[1][0]["sub_goal"] == "精简音标册子版本一"


@pytest.mark.parametrize(
    "op,explicit_id,expected_target",
    [
        ("revise", "art-existing-1", "art-existing-1"),
        ("revise", None, "art-active-1"),
        ("create", None, None),
    ],
)
def test_adult_composite_turn_respects_llm_create_vs_revise(
    monkeypatch, op, explicit_id, expected_target
):
    from app.agent_specs.education_workspace import SkillChoice
    from app.application.agent_entry.adult_turn import run_adult_composite_turn

    choices = iter(
        [
            SkillChoice(
                action="run_skill",
                skill="edu.creative_studio",
                sub_goal="更新音标册子",
                artifact_operation=op,
                target_artifact_id=explicit_id,
            ),
            SkillChoice(action="finish", skill="general", finish_reason="all_done", answer="已完成。"),
        ]
    )
    monkeypatch.setattr(
        "app.application.services.workspace.education_workspace.choose_skill",
        lambda **_: next(choices),
    )
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.generate_creative_payload",
        lambda **_: {
            "title": "英语国际音标48音",
            "blocks": [{"kind": "markdown", "heading": "元音", "text": "[/iː/](phoneme:ipa:i_long)"}],
        },
    )

    outcome = run_adult_composite_turn(
        role="guardian",
        owner=str(uuid4()),
        thread_id=str(uuid4()),
        message="按要求处理册子",
        attachments=[],
        previous={},
        active_artifact={"artifact_id": "art-active-1", "artifact_type": "creative_work"},
        invoke_domain=lambda: {"content": "unused"},
    )
    assert len(outcome.documents) == 1
    assert outcome.document_targets == (expected_target,)


def test_illustration_caption_edit_keeps_original_media_and_reviews_actual_image(monkeypatch):
    source = {
        "block_id": "page-1",
        "kind": "illustration",
        "asset_key": "existing",
        "data_url": "data:image/png;base64,aW1hZ2U=",
        "prompt": "海洋",
        "caption": "旧图注",
    }
    observed = []

    def review(instruction, history, title, blocks, images):
        observed.extend(blocks)

    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.review_delivery", review
    )
    doc = build_creative_document(
        content="只改图注",
        previous={"blocks": [source]},
        generator=lambda **_: {
            "title": "海洋",
            "blocks": [
                {
                    "block_id": "page-1",
                    "kind": "illustration",
                    "prompt": "海洋",
                    "caption": "新图注",
                }
            ],
        },
    )
    assert (
        doc.blocks[0]["asset_key"] == "existing"
        and doc.blocks[0]["caption"] == "新图注"
    )
    assert doc.delivery_note is None and "data_url" not in doc.blocks[0]
    assert observed[0]["data_url"] == source["data_url"]


def test_photo_revision_reviews_pixels_and_preserves_sibling(monkeypatch):
    from app.agent_specs.education_workspace import SearchStep
    from app.application.services.creative import creative_studio as studio
    from app.infrastructure.storage.object_storage import storage

    assert (
        SearchStep(query="海岛", learning_purpose="观察", mode="image").mode == "image"
    )
    writes = {}
    monkeypatch.setattr(storage, "write_reviewed_photo", writes.__setitem__)
    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *args: iter(
            [
                ("https://example.org/a", "城市", b"city"),
                ("https://example.org/b", "海岛摄影集", b"island"),
            ]
        ),
    )
    reviewed = []

    def review(content, previous, title, blocks, images):
        photo = blocks[0]
        reviewed.append(photo["source_title"])
        assert photo["data_url"].startswith("data:image/jpeg;base64,")
        return "主体不匹配" if photo["source_title"] == "城市" else None

    monkeypatch.setattr(studio, "review_delivery", review)
    sibling = {"kind": "markdown", "block_id": "text", "text": "保留"}
    previous = {
        "blocks": [
            {"kind": "illustration", "block_id": "img", "prompt": "海岛"},
            sibling,
        ]
    }
    doc = build_creative_document(
        content="把这张换成实拍",
        previous=previous,
        owner="adult",
        generator=lambda **_: {
            "title": "海岛",
            "blocks": [
                {
                    "kind": "photo",
                    "query": "海岛 实拍",
                    "block_id": "img",
                    "caption": "海岛",
                }
            ],
        },
    )
    assert reviewed == ["城市", "海岛摄影集"]
    photo, text = doc.blocks
    assert text == sibling and photo["block_id"] == "img"
    assert photo["kind"] == "photo" and "data_url" not in photo
    assert writes == {photo["asset_key"]: b"island"}


@pytest.mark.parametrize(
    ("status", "detail"),
    [
        ("unavailable", "暂不可用"),
        ("timeout", "超时"),
        ("no_match", "未检索到"),
        ("found", "未能下载"),
    ],
)
def test_new_photo_failure_is_actionable(status, detail, monkeypatch):
    from fastapi import HTTPException

    from app.agent_runtime.registry import ToolContext
    from app.infrastructure.ai.learning_search import LearningSearch

    searcher = LearningSearch()

    def search(args):
        assert args["mode"] == "image"
        return {"status": status, "results": [{"photo_ref": "bad"}]}

    monkeypatch.setattr(searcher, "search", search)
    ctx = ToolContext(
        actor_id="adult", actor_role="guardian", extras={"web_search": searcher}
    )
    with pytest.raises(HTTPException) as exc:
        build_creative_document(
            content="制作实拍卡片",
            owner="adult",
            tool_context=ctx,
            generator=lambda **_: {
                "title": "海岛",
                "blocks": [{"kind": "photo", "query": "海岛"}],
            },
        )
    assert detail in exc.value.detail and "上传" in exc.value.detail


def test_preselected_photo_reuses_same_search_and_tries_other_candidates(monkeypatch):
    from app.agent_runtime.registry import ToolContext
    from app.application.services.creative.creative_photos import photo_candidates
    from app.infrastructure.ai.learning_search import LearningSearch

    searcher = LearningSearch()
    searcher.photos.update({"a": (), "b": ()})
    searcher.photo_groups["b"] = ["a", "b"]
    monkeypatch.setattr(searcher, "photo", lambda ref: ref)
    ctx = ToolContext(
        actor_id="adult", actor_role="teacher", extras={"web_search": searcher}
    )
    assert list(photo_candidates({"photo_ref": "b", "query": "海岛"}, ctx)) == [
        "b",
        "a",
    ]


def test_planner_image_search_accepts_empty_optional_reply():
    from app.agent_specs.education_workspace import SkillChoice

    step = SkillChoice.model_validate(
        {
            "skill": "general",
            "action": "call_read_tool",
            "answer": "",
            "search": {
                "query": "摄影",
                "learning_purpose": "实拍举例",
                "mode": "image",
            },
        }
    )
    assert step.answer is None and step.search.mode == "image"


def test_rejected_photo_never_replaces_prior_version_or_writes_asset(monkeypatch):
    from fastapi import HTTPException

    from app.infrastructure.storage.object_storage import storage

    old = {"kind": "markdown", "block_id": "b", "text": "保留原版"}
    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *_: iter([("https://example.org", "来源存疑", b"pixels")]),
    )
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.review_delivery",
        lambda *_: "地点与要求不符",
    )
    monkeypatch.setattr(
        storage,
        "write_reviewed_photo",
        lambda *_: pytest.fail("rejected asset written"),
    )
    with pytest.raises(HTTPException, match="来源与画面核对"):
        build_creative_document(
            content="改成实拍",
            owner="adult",
            previous={"blocks": [old]},
            generator=lambda **_: {
                "title": "照片",
                "blocks": [{"kind": "photo", "query": "海岛", "block_id": "b"}],
            },
        )
    assert old == {"kind": "markdown", "block_id": "b", "text": "保留原版"}


def test_single_photo_delete_add_keeps_visual_slot(monkeypatch):
    from app.infrastructure.storage.object_storage import storage

    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *_: iter([("https://example.org/page", "摄影档案", b"pixels")]),
    )
    monkeypatch.setattr(storage, "write_reviewed_photo", lambda *_: None)
    sibling = {"kind": "markdown", "block_id": "end", "text": "保留"}
    doc = build_creative_document(
        content="换图",
        owner="adult",
        previous={"blocks": [{"kind": "diagram", "block_id": "img"}, sibling]},
        generator=lambda **_: {
            "title": "岛",
            "remove_ids": ["img"],
            "blocks": [{"kind": "photo", "operation": "add", "query": "海岛"}],
        },
    )
    assert [b["block_id"] for b in doc.blocks] == ["img", "end"]
    assert doc.blocks[0]["kind"] == "photo" and doc.blocks[1] == sibling


def test_photo_repairs_source_caption_and_target_independently(monkeypatch):
    from app.agent_specs.education_workspace import PhotoRepair
    from app.infrastructure.storage.object_storage import storage

    queries = []

    def candidates(block, ctx):
        queries.append(block["query"])
        yield ("https://example.org/1", "旧图", b"old")
        if block["query"] == "来源图库":
            yield ("https://example.org/2", "新图", b"new")
            yield ("https://example.org/3", "另一张", b"third")

    reviews = []

    def review(content, context, title, blocks, images):
        idx = next(i for i, b in enumerate(blocks) if b["kind"] == "photo")
        photo = blocks[idx]
        reviews.append((photo["source_title"], idx, photo["caption"]))
        if photo["source_title"] == "旧图":
            return PhotoRepair(action="new_source", value="来源图库")
        if idx != 0:
            return PhotoRepair(action="target", value="front")
        if photo["caption"] == "旧图注":
            return PhotoRepair(action="caption", value="核对后的图注")

    writes = {}
    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates", candidates
    )
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.review_delivery", review
    )
    monkeypatch.setattr(storage, "write_reviewed_photo", writes.__setitem__)
    old = [
        {"kind": "diagram", "block_id": "front"},
        {"kind": "illustration", "block_id": "middle"},
    ]
    doc = build_creative_document(
        content="替换顶部主图",
        owner="a",
        previous={"blocks": old},
        generator=lambda **_: {
            "title": "海岛",
            "blocks": [
                {
                    "kind": "photo",
                    "target_block_id": "middle",
                    "caption": "旧图注",
                    "query": "海岛",
                }
            ],
        },
    )
    assert queries == ["海岛", "来源图库"]
    assert reviews == [
        ("旧图", 1, "旧图注"),
        ("新图", 1, "旧图注"),
        ("新图", 0, "旧图注"),
        ("新图", 0, "核对后的图注"),
    ]
    assert doc.blocks[0]["block_id"] == "front" and doc.blocks[1] == old[1]
    assert list(writes.values()) == [b"new"]


def test_revision_degradation_records_receipt_without_changing_artifact(monkeypatch):
    from app.application.services.creative.creative_photos import photo_failure

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    owner = str(uuid4())
    calls = []

    def decline(**kwargs):
        calls.append(kwargs["content"])
        raise photo_failure("现有来源不足以确认照片的地点或主体")

    with Session(engine) as db:
        thread = ConversationThread(guardian_id=owner, title="海岛")
        db.add(thread)
        db.flush()
        doc = build_creative_document(
            content="卡片",
            generator=lambda **_: {
                "title": "海岛",
                "blocks": [{"kind": "markdown", "text": "原内容"}],
            },
        )
        aid = workspace_documents.create(db, doc, owner, thread, [])["artifact_id"]
        db.commit()
        monkeypatch.setattr("app.application.agent_entry.adult_turn.prepare_adult_document", decline)
        cmd = DocumentCommand(
            action="revise",
            command_id="review-declined",
            expected_revision=1,
            instruction="替换照片",
        )
        result = workspace_documents.change(
            db, owner, aid, cmd, origin_thread=thread.id
        )
        assert (
            result["delivery_status"] == "not_completed"
            and "保留原版本" in result["content"]
        )
        assert result["version"] == result["state_revision"] == 1
        assert result["blocks"] == doc.blocks
        assert (
            workspace_documents.change(db, owner, aid, cmd, origin_thread=thread.id)
            == result
        )
        from app.infrastructure.persistence.models import GuardianConversationTurn

        message = db.query(GuardianConversationTurn).one()
        assert result["message_id"] == message.id
        assert (
            message.content == cmd.instruction
            and message.reply["content"] == result["content"]
        )
        assert calls == ["替换照片"]


def test_photo_failure_is_normal_composite_reply(monkeypatch):
    from app.application.agent_entry.adult_turn import run_adult_composite_turn
    from app.application.services.creative.creative_photos import photo_failure

    def decline(**kwargs):
        raise photo_failure("图片检索超时")

    monkeypatch.setattr(workspace_documents.workspace, "build_document", decline)
    turn = run_adult_composite_turn(
        role="guardian",
        owner=str(uuid4()),
        thread_id=str(uuid4()),
        message="实拍图",
        attachments=[],
        previous={},
        skill_hint="edu.creative_studio",
        invoke_domain=dict,
    )
    assert not turn.documents and not turn.completed_skills
    assert (
        turn.reply["delivery_status"] == "not_completed"
        and "超时" in turn.summary_content
    )


def test_ambiguous_target_asks_before_search(monkeypatch):
    from app.application.services.creative.creative_photos import PhotoUnavailable

    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *_: pytest.fail("ambiguous target triggered a search"),
    )
    with pytest.raises(PhotoUnavailable) as exc:
        build_creative_document(
            content="换图",
            owner="adult",
            previous={
                "blocks": [
                    {"kind": "diagram", "block_id": "front"},
                    {"kind": "illustration", "block_id": "inner"},
                ]
            },
            generator=lambda **_: {
                "title": "海岛",
                "blocks": [{"kind": "photo", "operation": "clarify"}],
            },
        )
    assert "哪张图" in exc.value.reply(revision=True)["content"]


def test_explicit_photo_add_keeps_existing_visual(monkeypatch):
    from app.infrastructure.storage.object_storage import storage

    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *_: iter([("https://example.org/page", "摄影档案", b"pixels")]),
    )
    monkeypatch.setattr(storage, "write_reviewed_photo", lambda *_: None)
    old = {"kind": "diagram", "block_id": "original"}
    doc = build_creative_document(
        content="新增一张实拍",
        owner="adult",
        previous={"blocks": [old]},
        generator=lambda **_: {
            "title": "海岛",
            "blocks": [{"kind": "photo", "operation": "add", "query": "海岛"}],
        },
    )
    assert len(doc.blocks) == 2 and doc.blocks[0] == old
    assert doc.blocks[1]["kind"] == "photo" and doc.blocks[1]["block_id"] != "original"


def test_photo_swap_cannot_fill_placeholder_and_leave_only_visible_mock(monkeypatch):
    from app.application.services.creative.creative_photos import PhotoUnavailable

    old = [
        {"kind": "diagram", "block_id": "hero", "source": _SVG_V1},
        {"kind": "illustration", "block_id": "pending", "prompt": "岛"},
    ]

    def author(**kwargs):
        assert kwargs["previous"]["visible_visual_ids"] == ["hero"]
        return {
            "title": "群岛",
            "blocks": [{"kind": "photo", "target_block_id": "pending", "query": "岛"}],
        }

    with pytest.raises(PhotoUnavailable):
        build_creative_document(
            content="我要用实拍而不是模拟图",
            owner="adult",
            previous={"blocks": old},
            generator=author,
        )


def test_explicit_placeholder_replacement_preserves_visible_diagram(monkeypatch):
    from app.infrastructure.storage.object_storage import storage

    old = [
        {"kind": "diagram", "block_id": "hero", "source": _SVG_V1},
        {"kind": "markdown", "block_id": "text", "text": "原文"},
        {"kind": "illustration", "block_id": "pending", "prompt": "群岛"},
    ]
    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *_: iter([("https://example.org/page", "摄影档案", b"pixels")]),
    )
    monkeypatch.setattr(storage, "write_reviewed_photo", lambda *_: None)
    doc = build_creative_document(
        content="填充占位图",
        owner="adult",
        previous={"blocks": old},
        generator=lambda **_: {
            "title": "群岛",
            "blocks": [
                {
                    "kind": "photo",
                    "query": "群岛实拍",
                    "target_block_id": "pending",
                    "target_basis": "explicit_placeholder",
                }
            ],
        },
    )
    assert doc.blocks[:2] == old[:2]
    assert doc.blocks[2]["block_id"] == "pending" and doc.blocks[2]["kind"] == "photo"


def test_explicit_revision_can_move_existing_verified_photo_without_search(monkeypatch):
    photo = {
        "kind": "photo",
        "block_id": "photo",
        "asset_key": "existing",
        "source_title": "档案",
        "source_url": "https://example.org/photo",
        "data_url": "data:image/jpeg;base64,aQ==",
        "caption": "海岛",
    }
    old = [
        {"kind": "diagram", "block_id": "hero", "source": _SVG_V1},
        {"kind": "markdown", "block_id": "text", "text": "保留"},
        photo,
    ]

    def review(_, history, title, blocks, images):
        assert (
            blocks[0]["data_url"] == photo["data_url"]
            and blocks[0]["block_id"] == "hero"
        )

    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.review_delivery", review
    )
    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *_: pytest.fail("unexpected search"),
    )
    doc = build_creative_document(
        content="用这张实拍换掉模拟图",
        owner="adult",
        previous={"blocks": old},
        generator=lambda **_: {
            "title": "群岛",
            "blocks": [
                {
                    "kind": "photo",
                    "target_block_id": "hero",
                    "reuse_photo_block_id": "photo",
                }
            ],
            "remove_ids": ["photo"],
        },
    )
    assert [b["kind"] for b in doc.blocks] == ["photo", "markdown"]
    assert doc.blocks[0]["asset_key"] == "existing" and doc.blocks[1] == old[1]


def test_replace_photo_preserves_unrelated_map_and_text(monkeypatch):
    from app.infrastructure.storage.object_storage import storage

    monkeypatch.setattr(
        "app.application.services.creative.creative_photos.photo_candidates",
        lambda *_: iter([("https://example.org/page", "摄影档案", b"pixels")]),
    )
    monkeypatch.setattr(storage, "write_reviewed_photo", lambda *_: None)
    old = [
        {"kind": "diagram", "block_id": "hero", "source": _SVG_V1},
        {"kind": "markdown", "block_id": "text", "text": "原文"},
        {"kind": "diagram", "block_id": "map", "title": "定位地图", "source": _SVG_V2},
    ]
    doc = build_creative_document(
        content="换成一张实拍图",
        owner="adult",
        previous={"blocks": old},
        generator=lambda **_: {
            "title": "群岛",
            "blocks": [{"kind": "photo", "target_block_id": "hero", "query": "群岛"}],
        },
    )
    assert doc.blocks[0]["block_id"] == "hero" and doc.blocks[0]["kind"] == "photo"
    assert doc.blocks[1:] == old[1:]


def test_creative_studio_soft_review_rejection_delivers_draft_with_note_instead_of_422(
    monkeypatch,
):
    from app.application.services.creative import creative_studio

    monkeypatch.setattr(
        creative_studio,
        "review_delivery",
        lambda *_a, **_kw: "配色对比度可进一步优化",
    )

    def generator(**_kw):
        return {
            "title": "分数乘法思维导图",
            "blocks": [
                {
                    "kind": "markdown",
                    "heading": "核心步骤",
                    "text": "分子相乘作分子，分母相乘作分母，先约分再计算。",
                }
            ],
            "remove_ids": [],
        }

    doc = creative_studio.build_creative_document(
        content="做一份分数乘法知识卡片",
        previous={},
        images=[],
        generator=generator,
    )
    assert doc.title == "分数乘法思维导图"
    assert doc.delivery_note is not None
    assert "草稿待核对" in doc.delivery_note
    assert "配色对比度可进一步优化" in doc.delivery_note
    assert any(b.get("heading") == "能力与校验说明" for b in doc.blocks)


def test_multi_photo_delivers_without_extra_whole_doc_review_and_drops_only_failed_photo(
    monkeypatch,
):
    from app.application.services.creative import creative_photos, creative_studio
    from app.infrastructure.storage.object_storage import storage

    saved_keys: list[str] = []
    monkeypatch.setattr(storage, "write_reviewed_photo", lambda k, _b: saved_keys.append(k))
    review_calls: list[str] = []

    def fake_review(query, _ctx, _title, _blocks, _imgs):
        review_calls.append(query)
        return None

    monkeypatch.setattr(creative_studio, "review_delivery", fake_review)

    def fake_candidates(block, _ctx):
        if block["query"] == "荔林小学大门":
            return iter([("https://example.org/school", "荔林小学官网", b"good-jpeg")])
        raise creative_photos.photo_failure("未检索到匹配的实拍照片")

    monkeypatch.setattr(creative_photos, "photo_candidates", fake_candidates)

    doc = build_creative_document(
        content="帮我找荔林小学的图片和介绍",
        owner="adult",
        generator=lambda **_: {
            "title": "荔林小学介绍",
            "blocks": [
                {"kind": "markdown", "heading": "学校简介", "text": "位于深圳市南山区大南山麓。"},
                {"kind": "photo", "query": "荔林小学大门", "caption": "荔林小学大门"},
                {"kind": "photo", "query": "荔林小学操场", "caption": "荔林小学操场"},
            ],
        },
    )
    # Only the passed photo is saved; no extra whole-document review was called.
    assert len(saved_keys) == 1
    assert review_calls == ["荔林小学大门"]
    photo_blocks = [b for b in doc.blocks if b.get("kind") == "photo"]
    assert len(photo_blocks) == 1
    assert photo_blocks[0]["caption"] == "荔林小学大门"
    assert doc.delivery_note is not None and "部分照片已移除" in doc.delivery_note
    assert any(b.get("heading") == "能力与校验说明" for b in doc.blocks)


def test_creative_revision_repairs_unaddressed_blocks_from_editable_targets():
    prior = {
        "blocks": [
            {"kind": "markdown", "block_id": "lyrics", "text": "春天来啦"},
            {"kind": "markdown", "block_id": "rhythm", "text": "每句拍手"},
        ],
    }
    calls = []

    def author(*, repair_feedback, **_):
        calls.append(repair_feedback)
        if repair_feedback is None:
            return {"title": "儿歌", "blocks": [
                {"kind": "markdown", "text": "春风来啦"},
                {"kind": "markdown", "text": "一起读吧"},
            ]}
        assert "第 1 块" in repair_feedback and "第 2 块" in repair_feedback
        assert "lyrics" in repair_feedback and "rhythm" in repair_feedback
        return {"title": "儿歌", "blocks": [
            {"kind": "markdown", "block_id": "lyrics", "text": "春风来啦"},
            {"kind": "markdown", "operation": "add", "text": "一起读吧"},
        ]}

    doc = build_creative_document(
        content="把第一句改成春风来啦，再加一句一起读吧",
        previous=prior,
        generator=author,
    )
    assert len(calls) == 2
    assert [b["text"] for b in doc.blocks] == ["春风来啦", "每句拍手", "一起读吧"]
    assert [b["block_id"] for b in doc.blocks[:2]] == ["lyrics", "rhythm"]


def test_creative_revision_with_no_valid_target_reports_plain_language():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as failure:
        build_creative_document(
            content="改一下文稿",
            previous={"blocks": [{"kind": "markdown", "block_id": "lyrics", "text": "旧稿"}]},
            generator=lambda **_: {"title": "儿歌", "blocks": [
                {"kind": "markdown", "text": "新稿"},
                {"kind": "markdown", "text": "第二段"},
            ]},
        )
    assert failure.value.status_code == 422
    assert failure.value.detail == "这次修改未能定位到原稿中的段落，原稿已保留。请指出要修改的段落，或说明要新增的内容。"


@pytest.mark.parametrize("main", [False, True])
@pytest.mark.parametrize("goals, expected", [
    (["工人", "工厂主", " 工厂主 "], ["工人", "工厂主"]),
    (["工人", "工厂主", "记者", "医生"], ["工人", "工厂主", "记者"]),
])
def test_reuse_skill_for_distinct_outputs_only(monkeypatch, main, goals, expected):
    from app.agent_specs.education_workspace import MainAgentStep, SkillChoice
    from app.application.agent_entry.adult_turn import run_adult_composite_turn
    from app.application.services.workspace import education_workspace as ws

    choices = iter(goals)
    def choose(**kwargs):
        return (MainAgentStep if main else SkillChoice)(
            action="run_skill", skill="edu.creative_studio", sub_goal=next(choices)
        )

    monkeypatch.setattr(ws, "has_main_agent", lambda: main)
    monkeypatch.setattr(ws, "run_main_step" if main else "choose_skill", choose)
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.generate_creative_payload",
        lambda content, **_: {"title": content, "blocks": [{"kind": "markdown", "text": content}]},
    )
    result = run_adult_composite_turn(
        role="teacher", owner=str(uuid4()), thread_id=str(uuid4()),
        message="制作角色卡", attachments=[], previous={}, invoke_domain=lambda: pytest.fail(),
    )
    assert [doc.title for doc in result.documents] == expected


def test_review_delivery_omits_raw_diagram_source_and_sends_rendered_preview(monkeypatch):
    from app.application.services.creative import creative_studio

    captured: dict[str, object] = {}

    monkeypatch.setattr(
        creative_studio,
        "compile_artifact_bytes",
        lambda *, title, blocks, fmt: (b"fake-png-bytes", "image/png"),
    )

    def fake_model_json(unit, legacy_unit, instruction, payload, images):
        captured["unit"] = unit
        captured["payload"] = payload
        captured["images"] = images
        return {"passed": True, "reason": "", "calculations": []}

    monkeypatch.setattr(creative_studio, "_model_json", fake_model_json)

    blocks = [
        {
            "block_id": "d1",
            "kind": "diagram",
            "format": "svg",
            "title": "杠杆受力示意图",
            "caption": "标出支点与力臂",
            "source": "<svg xmlns='http://www.w3.org/2000/svg'><path d='M0 0 L10 10'/></svg>",
            "data_url": "data:image/svg+xml;base64,abc",
        },
        {
            "block_id": "m1",
            "kind": "markdown",
            "heading": "结论",
            "text": "动力×动力臂=阻力×阻力臂",
        },
    ]

    err = _REAL_REVIEW_DELIVERY("画一张杠杆受力图", {}, "杠杆原理", blocks, ())
    assert err is None
    assert captured["unit"] == "edu.creative-review"
    candidate = captured["payload"]["candidate"]
    assert candidate[0] == {
        "block_id": "d1",
        "kind": "diagram",
        "format": "svg",
        "title": "杠杆受力示意图",
        "caption": "标出支点与力臂",
        "rendered_in_preview": True,
    }
    assert "source" not in candidate[0]
    assert "data_url" not in candidate[0]
    assert candidate[1] == blocks[1]
    assert len(captured["images"]) == 1
    assert captured["images"][0].startswith("data:image/png;base64,")
