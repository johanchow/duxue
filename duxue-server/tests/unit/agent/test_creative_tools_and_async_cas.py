"""Unit tests for Phase 1 creative tools, PDF/PNG export, and async worker CAS."""

from __future__ import annotations

import base64
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_catalog import bootstrap_tools, configured_tools
from app.application.commands import artifact_workspace
from app.application.commands.artifact_media_async import (
    publish_async_artifact_revision,
)
from app.application.capabilities.shared_tools.core_tools import build_default_registries
from app.application.capabilities.creative.creative_tools import (
    compute_export_cache_key,
    handle_artifact_compile_export,
    handle_diagram_render_and_verify,
    handle_media_generate_image,
)
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import ArtifactVersion, EduArtifact, now

_VALID_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
    '<rect x="10" y="10" width="380" height="180" rx="12" fill="#f8fafc" stroke="#334155"/>'
    '<text x="200" y="105" text-anchor="middle" font-size="18" fill="#0f172a">Wall Street Map</text>'
    "</svg>"
)


def _ctx(**extras) -> ToolContext:
    return ToolContext(
        actor_id="guardian-1",
        actor_role="guardian",
        thread_id="thread-1",
        extras=extras,
    )


def test_diagram_render_and_verify_svg_and_mermaid():
    ok = handle_diagram_render_and_verify(
        {"format": "svg", "source": _VALID_SVG, "title": "华尔街街道图"},
        _ctx(),
    )
    assert ok["ok"] is True
    assert len(ok["content_hash"]) == 64

    for bad_svg in (
        '<svg viewBox="0 0 100 100"><script>alert(1)</script><rect width="10" height="10"/></svg>',
        '<svg viewBox="0 0 100 100"><rect onclick="alert(1)" width="10" height="10"/></svg>',
        '<svg><rect width="10" height="10"/></svg>',
        '<svg viewBox="0 0 100 100"></svg>',
        "<svg><unclosed></svg>",
    ):
        rejected = handle_diagram_render_and_verify({"format": "svg", "source": bad_svg}, _ctx())
        assert rejected["ok"] is False
        assert rejected["error"]

    m_ok = handle_diagram_render_and_verify(
        {"format": "mermaid", "source": "flowchart LR\n  A[Wall St] --> B[NYSE]"},
        _ctx(),
    )
    assert m_ok["ok"] is True

    m_bad = handle_diagram_render_and_verify(
        {"format": "mermaid", "source": "not_a_diagram\n  A --> B"},
        _ctx(),
    )
    assert m_bad["ok"] is False


def test_artifact_compile_export_real_pdf_png_svg_and_cache_key():
    blocks = [
        {"kind": "diagram", "format": "svg", "source": _VALID_SVG, "caption": "核心街道分布"},
        {"kind": "markdown", "heading": "说明", "text": "华尔街与百老汇交汇处为核心金融区。"},
    ]
    key_v1 = compute_export_cache_key(title="华尔街图解", blocks=blocks, fmt="pdf", template_version="t1")
    key_v2 = compute_export_cache_key(title="华尔街图解", blocks=blocks, fmt="pdf", template_version="t2")
    assert key_v1 != key_v2

    svg_res = handle_artifact_compile_export({"format": "svg", "title": "华尔街图解", "blocks": blocks}, _ctx())
    assert svg_res["ok"] is True
    assert base64.b64decode(svg_res["content_base64"]).lstrip().startswith(b"<svg")

    pdf_res = handle_artifact_compile_export({"format": "pdf", "title": "华尔街图解", "blocks": blocks}, _ctx())
    assert pdf_res["ok"] is True
    assert pdf_res["media_type"] == "application/pdf"
    assert base64.b64decode(pdf_res["content_base64"]).startswith(b"%PDF-")

    png_res = handle_artifact_compile_export({"format": "png", "title": "华尔街图解", "blocks": blocks}, _ctx())
    assert png_res["ok"] is True
    assert png_res["media_type"] == "image/png"
    assert base64.b64decode(png_res["content_base64"]).startswith(b"\x89PNG")


def test_media_generate_image_reports_unavailable_honestly_when_unconfigured(monkeypatch):
    for key in (
        "IMAGE_GENERATION_API_URL",
        "IMAGE_GENERATION_API_KEY",
        "IMAGE_GENERATION_MODEL",
        "VLM_API_KEY",
        "DASHSCOPE_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    res = handle_media_generate_image({"prompt": "画一幅华尔街插画"}, _ctx())
    assert res["status"] == "unavailable"
    assert res["reason"] == "image_provider_not_configured"


def test_tool_registry_and_legacy_catalog_compatibility():
    tools, skills = build_default_registries()
    assert "diagram.render_and_verify" in tools._handlers
    assert "artifact.compile_export" in tools._handlers
    assert "media.generate_image" in tools._handlers
    assert "diagram.render_and_verify" in skills._skills["edu.creative_studio"].tools

    legacy_only = deepcopy(bootstrap_tools())
    legacy_only.pop("tools/diagram.render_and_verify.json")
    legacy_only.pop("tools/artifact.compile_export.json")
    validated = configured_tools(legacy_only)
    assert "tools/diagram.render_and_verify.json" in validated
    assert "tools/artifact.compile_export.json" in validated


def test_async_worker_deduplication_and_stale_cas_rejection_after_undo():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        art = EduArtifact(
            id=str(uuid4()),
            owner_id=str(uuid4()),
            artifact_type="creative_work",
            title="华尔街街道图",
            expires_at=now() + timedelta(hours=4),
            payload={"owner_role": "guardian"},
        )
        db.add(art)
        db.flush()
        db.add(
            ArtifactVersion(
                artifact_id=art.id,
                version_no=1,
                payload={"title": "华尔街街道图", "blocks": [{"kind": "markdown", "text": "v1"}]},
            )
        )
        db.commit()

        # 1) Publish async v2 with frozen (base_version=1, state_revision=1)
        r1 = publish_async_artifact_revision(
            db,
            artifact_id=art.id,
            revision_id="rev-job-1",
            frozen_base_version=1,
            frozen_state_revision=1,
            candidate_payload={"title": "华尔街街道图 v2", "blocks": [{"kind": "markdown", "text": "v2"}]},
        )
        assert r1["status"] == "published"
        assert r1["result"]["version"] == 2
        assert r1["result"]["state_revision"] == 2

        # 2) Worker redelivery of same revision_id must be deduplicated (no v3 created)
        r2 = publish_async_artifact_revision(
            db,
            artifact_id=art.id,
            revision_id="rev-job-1",
            frozen_base_version=1,
            frozen_state_revision=1,
            candidate_payload={"title": "华尔街街道图 v2", "blocks": [{"kind": "markdown", "text": "v2"}]},
        )
        assert r2["status"] == "duplicate_skipped"
        db.refresh(art)
        assert art.revision == 2
        assert art.branch == [1, 2]

        # 3) User clicks Undo (cursor moves back to v1, revision becomes 3)
        artifact_workspace.apply(db, art, "undo")
        db.commit()
        db.refresh(art)
        assert art.branch[art.cursor] == 1
        assert art.revision == 3

        # 4) Late worker task based on old (v2, revision=2) must be rejected by CAS
        stale = publish_async_artifact_revision(
            db,
            artifact_id=art.id,
            revision_id="rev-job-late",
            frozen_base_version=2,
            frozen_state_revision=2,
            candidate_payload={"title": "迟到覆盖", "blocks": [{"kind": "markdown", "text": "stale"}]},
        )
        assert stale["status"] == "stale_rejected"
        db.refresh(art)
        assert art.branch[art.cursor] == 1
        assert art.revision == 3


def test_export_preserves_answer_values_and_mermaid_rejects_invalid_graph():
    from app.application.capabilities.creative.creative_tools import (
        render_artifact_html,
        verify_mermaid_diagram,
    )

    text = render_artifact_html(
        "练习",
        [
            {
                "kind": "variant_question",
                "stem": "84÷7",
                "reference_answers": {"main": "12"},
            }
        ],
    )
    assert "参考答案：12" in text
    assert not verify_mermaid_diagram("flowchart TD\n]")[0]


def test_delivery_judge_uses_original_input_preview_and_independent_calculation(
    monkeypatch,
):
    from app.application.capabilities.creative import creative_studio as studio

    def verdict(unit, legacy_unit, instructions, payload, images):
        assert payload["context"]["original_request"] == "把数改成84和7"
        assert images[0] == "original-image" and images[-1].startswith(
            "data:image/png;base64,"
        )
        return {
            "passed": True,
            "reason": "",
            "calculations": [{"expression": "84/7", "displayed_answer": "13"}],
        }

    monkeypatch.setattr(studio, "_model_json", verdict)
    monkeypatch.setattr(
        studio, "compile_artifact_bytes", lambda **kw: (b"preview", "image/png")
    )
    reason = studio.review_delivery(
        "核对",
        {"original_request": "把数改成84和7"},
        "竖式",
        [{"kind": "markdown", "text": "84/7=13"}],
        ["original-image"],
    )
    assert "算术结果" in reason


def test_creative_candidate_cannot_reuse_review_after_content_changes():
    from dataclasses import replace

    from app.application.commands.workspace_documents import honest
    from app.application.capabilities.workspace.education_workspace import Document, evidence_digest

    blocks = [{"kind": "markdown", "text": "通过核验的原文"}]
    doc = Document(
        "creative_work",
        "卡片",
        blocks,
        instruction="写说明",
        verified_items=(
            evidence_digest(
                {"title": "卡片", "blocks": blocks, "instruction": "写说明"}
            ),
        ),
    )
    assert honest("write", doc)
    assert not honest(
        "write", replace(doc, blocks=[{"kind": "markdown", "text": "另一份内容"}])
    )


def test_media_recovery_sends_only_committed_queued_jobs_and_never_rebills_unknown(db):
    from app.application.commands import artifact_media_async as media

    timestamp = 1200
    rows = []
    for status in ["queued", "running"]:
        job = {"status": status, "id": str(uuid4()), "at": 100}
        row = EduArtifact(
            id=str(uuid4()),
            owner_id=str(uuid4()),
            artifact_type="creative_work",
            title=status,
            payload={"media_job": job},
        )
        db.add(row)
        rows.append(row)
    db.commit()
    sent = []
    media.recover_media_jobs(db, lambda *args: sent.append(args), timestamp=timestamp)
    assert sent == [(rows[0].id, rows[0].payload["media_job"]["id"])]
    assert rows[1].payload["media_job"]["status"] == "failed"
    media.recover_media_jobs(
        db, lambda *args: sent.append(args), timestamp=timestamp + 10
    )
    assert len(sent) == 1
