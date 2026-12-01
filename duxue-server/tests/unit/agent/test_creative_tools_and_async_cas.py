"""Unit tests for Phase 1 creative tools, PDF/PNG export, and async worker CAS."""

from __future__ import annotations

import base64
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.agent.registry import ToolContext
from app.application.agent.tool_catalog import bootstrap_tools, configured_tools
from app.application.commands import artifact_workspace
from app.application.commands.artifact_media_async import publish_async_artifact_revision
from app.application.tools.core_tools import build_default_registries
from app.application.tools.creative_tools import (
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
    monkeypatch.delenv("IMAGE_GENERATION_API_URL", raising=False)
    monkeypatch.delenv("IMAGE_GENERATION_API_KEY", raising=False)
    monkeypatch.delenv("IMAGE_GENERATION_MODEL", raising=False)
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
