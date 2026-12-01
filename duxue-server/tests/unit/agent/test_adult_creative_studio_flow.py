"""Unit tests for adult edu.creative_studio document generation, lifecycle, and export."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.artifacts import DocumentCommand
from app.application.commands import workspace_documents
from app.application.queries.artifact_library import saved_artifacts
from app.application.workflows.creative_studio import build_creative_document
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
    monkeypatch.setattr("app.application.workflows.creative_studio.review_delivery", lambda *args: None)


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
            "app.application.workflows.creative_studio.generate_creative_payload",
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
    from app.application.agent.selected_skill import run_adult_composite_turn

    choices = iter(
        [
            SkillChoice(action="run_skill", skill="edu.creative_studio", sub_goal=sub_goal),
            SkillChoice(action="finish", skill="general", sub_goal=sub_goal, finish_reason="all_done", answer="已为你生成华尔街街道分布图。"),
        ]
    )
    monkeypatch.setattr(
        "app.application.workflows.education_workspace.choose_skill",
        lambda **_: next(choices),
    )
    monkeypatch.setattr(
        "app.application.workflows.creative_studio.generate_creative_payload",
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
    assert outcome.completed_skills == ("edu.creative_studio",)
    assert len(outcome.documents) == 1
    assert outcome.documents[0].kind == "creative_work"
    assert outcome.documents[0].blocks[0]["kind"] == "diagram"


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
        "app.application.workflows.creative_studio.review_delivery", review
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
