"""Unit tests for deterministic image tools, direct PNG export, and creative delivery fixes."""

from __future__ import annotations

import base64
import io
from copy import deepcopy

from PIL import Image, ImageDraw

from app.agent_runtime.registry import ToolContext
from app.application.agent_entry.role_policy import SAFE_BASE_TOOLS, evaluate_role_policy
from app.agent_runtime.tool_catalog import bootstrap_tools, configured_tools
from app.application.capabilities.shared_tools.core_tools import build_default_registries
from app.application.capabilities.creative.creative_tools import compile_artifact_bytes
from app.application.capabilities.shared_tools.image_tools import (
    build_grading_overlay_annotations,
    handle_image_annotate_overlay,
    handle_image_crop_region,
    handle_image_inspect_crop,
    handle_media_edit_image,
)
from app.application.capabilities.creative.creative_studio import build_creative_document


def _make_png_data_url(width: int = 800, height: int = 196) -> tuple[str, Image.Image]:
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Draw three distinct colored blocks representing 3 questions on the left side.
    draw.rectangle((40, 20, 260, 56), fill=(20, 20, 20))
    draw.rectangle((40, 80, 260, 116), fill=(30, 30, 30))
    draw.rectangle((40, 140, 260, 176), fill=(40, 40, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), img


def _ctx(*images: str, **extras) -> ToolContext:
    return ToolContext(
        actor_id="guardian-1",
        actor_role="guardian",
        thread_id="thread-1",
        extras={"source_images": list(images), **extras},
    )


def test_image_inspect_crop_zooms_and_validates_bounds():
    data_url, _ = _make_png_data_url(400, 200)
    res = handle_image_inspect_crop(
        {"image_ref": 0, "box": [0.5, 0.5, 1.0, 1.0], "zoom": 2.0, "reason": "读取右下角编号"},
        _ctx(data_url),
    )
    assert res["ok"] is True
    assert res["width"] == 400
    assert res["height"] == 200
    assert res["data_url"].startswith("data:image/png;base64,")

    bad = handle_image_inspect_crop({"image_ref": 0, "box": [0.8, 0.2, 0.4, 0.9]}, _ctx(data_url))
    assert bad["ok"] is False
    assert "box" in bad["error"]


def test_image_crop_region_preserves_exact_pixels():
    data_url, orig = _make_png_data_url(400, 200)
    res = handle_image_crop_region(
        {"image_ref": 0, "box": [0.1, 0.1, 0.65, 0.28], "padding_px": 0},
        _ctx(data_url),
    )
    assert res["ok"] is True
    raw = base64.b64decode(res["data_url"].split(",", 1)[1])
    cropped = Image.open(io.BytesIO(raw))
    assert cropped.size == (220, 36)
    expected = orig.crop((40, 20, 260, 56))
    assert list(cropped.getdata()) == list(expected.getdata())


def test_image_annotate_overlay_preserves_dimensions_and_avoids_protected_boxes():
    data_url, orig = _make_png_data_url(800, 196)
    items = [
        {"label": "1", "status": "correct", "bbox": [0.05, 0.10, 0.325, 0.285], "explanation": "与参考答案一致"},
        {
            "label": "2",
            "status": "incorrect",
            "bbox": [0.05, 0.41, 0.325, 0.59],
            "reference_answers": {"main": "11"},
            "explanation": "6+5=11",
        },
        {"label": "3", "status": "correct", "bbox": [0.05, 0.71, 0.325, 0.90], "explanation": "正确"},
    ]
    avoid_boxes, annotations = build_grading_overlay_annotations(items, include_wrong_reason=True)
    # Rule: correct items get ONLY red check marks, NEVER text explanations.
    text_notes = [a for a in annotations if a["type"] == "text"]
    assert len(text_notes) == 1
    assert "11" in text_notes[0]["text"]
    assert [a["type"] for a in annotations if a["type"] in {"check", "cross"}] == [
        "check",
        "cross",
        "check",
    ]

    # Even if an annotation anchor is placed right inside a protected question box,
    # avoid_boxes shifts it rightward so protected question pixels remain 100% untouched.
    overlapping = [
        {"type": "check", "anchor": [0.15, 0.19], "color": "red"},
        {"type": "cross", "anchor": [0.15, 0.50], "color": "red"},
        {"type": "check", "anchor": [0.15, 0.80], "color": "red"},
    ]
    res = handle_image_annotate_overlay(
        {"image_ref": 0, "avoid_boxes": avoid_boxes, "annotations": overlapping},
        _ctx(data_url),
    )
    assert res["ok"] is True
    assert res["width"] == 800
    assert res["height"] == 196
    raw = base64.b64decode(res["data_url"].split(",", 1)[1])
    out = Image.open(io.BytesIO(raw))
    assert out.size == orig.size
    # Protected question region (40, 20, 260, 56) must be 100% pixel-identical to original.
    assert list(out.crop((40, 20, 260, 56)).getdata()) == list(orig.crop((40, 20, 260, 56)).getdata())
    # And red marks must actually exist in the whitespace to the right.
    right_region = out.crop((265, 0, 500, 196))
    assert any(r > 180 and g < 80 and b < 80 for r, g, b in right_region.getdata())


def test_image_annotate_overlay_draws_partial_half_check_mark():
    data_url, orig = _make_png_data_url(300, 120)
    res = handle_image_annotate_overlay(
        {
            "image_ref": 0,
            "annotations": [
                {"type": "partial", "anchor": [0.5, 0.5], "color": "red", "size": 32},
                {"type": "half_check", "anchor": [0.8, 0.5], "color": "red", "size": 32},
            ],
        },
        _ctx(data_url),
    )
    assert res["ok"] is True
    assert res["annotation_count"] == 2
    raw = base64.b64decode(res["data_url"].split(",", 1)[1])
    out = Image.open(io.BytesIO(raw))
    assert out.size == orig.size
    red_pixels = [
        px for px in out.getdata() if px[0] > 180 and px[1] < 80 and px[2] < 80
    ]
    assert len(red_pixels) > 20


def test_media_edit_image_honest_unavailable_and_delegate(monkeypatch):
    data_url, _ = _make_png_data_url(120, 120)
    for key in (
        "IMAGE_EDIT_API_URL",
        "IMAGE_EDIT_API_KEY",
        "IMAGE_EDIT_MODEL",
        "IMAGE_GENERATION_API_URL",
        "IMAGE_GENERATION_API_KEY",
        "IMAGE_GENERATION_MODEL",
        "VLM_API_KEY",
        "DASHSCOPE_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)

    unavail = handle_media_edit_image({"image_ref": 0, "instruction": "把背景改成蓝色"}, _ctx(data_url))
    assert unavail["status"] == "unavailable"
    assert unavail["reason"] == "image_edit_provider_not_configured"

    delegated = handle_media_edit_image(
        {"image_ref": 0, "instruction": "把背景改成蓝色"},
        _ctx(data_url, image_editor=lambda args, ctx: {"status": "ok", "data_url": data_url}),
    )
    assert delegated["status"] == "ok"


def test_bailian_image_provider_defaults_to_qwen_image_3_using_vlm_credentials(monkeypatch):
    from app.application.capabilities.shared_tools.image_tools import _resolve_image_provider_config

    for key in (
        "IMAGE_GENERATION_API_URL",
        "IMAGE_GENERATION_API_KEY",
        "IMAGE_GENERATION_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("VLM_API_KEY", "sk-bailian-test")
    monkeypatch.setenv("VLM_API_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")

    url, api_key, model, is_native = _resolve_image_provider_config()
    assert url == "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
    assert api_key == "sk-bailian-test"
    assert model == "qwen-image-3.0"
    assert is_native is True


def test_image_generation_and_edit_timeouts_cover_qwen_image_latency():
    tools, _ = build_default_registries()
    assert tools.get_spec("media.generate_image").timeout_ms == 205000
    assert tools.get_spec("media.edit_image").timeout_ms == 205000
    assert tools.get_spec("artifact.create_or_revise").timeout_ms == 200000


def test_review_delivery_skips_arithmetic_check_for_annotated_worksheet_and_handles_contract_error(
    monkeypatch,
):
    from app.application.capabilities.creative.creative_studio import review_delivery
    from app.infrastructure.ai.errors import ModelGatewayError

    data_url, _ = _make_png_data_url(800, 196)
    blocks = [
        {
            "kind": "image_asset",
            "source_op": "image_annotate",
            "data_url": data_url,
            "direct_image_export": True,
        }
    ]

    def review_annotation(_unit, _legacy, _instruction, payload, _images):
        assert "calculations 必须为空数组 []" in payload["review_scope"]
        return {"passed": True, "reason": "红笔标记位置准确", "calculations": []}

    monkeypatch.setattr(
        "app.application.capabilities.creative.creative_studio._model_json", review_annotation
    )
    assert review_delivery("原图红笔批改", {}, "红笔批改", blocks, (data_url,)) is None

    # 2) invalid_model_candidate (contract_error) becomes retryable feedback instead of crashing.
    def _raise_contract(*args, **kwargs):
        raise ModelGatewayError("invalid_model_candidate")

    monkeypatch.setattr("app.application.capabilities.creative.creative_studio._model_json", _raise_contract)
    assert review_delivery("原图红笔批改", {}, "红笔批改", blocks, (data_url,)) == "未收到有效的独立交付核验结果"


def test_materialize_photos_rebinds_caption_and_markdown_when_falling_back_to_alternate_ref(
    monkeypatch,
):
    from app.application.capabilities.creative.creative_photos import materialize_photos

    jpeg_buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 140, 160)).save(jpeg_buf, format="JPEG")
    jpeg_bytes = jpeg_buf.getvalue()

    class _FakeSearcher:
        exclude_review_time = False
        photos = {
            "ref-broken": ("https://img.example/broken.jpg", "https://example.com/old", "旧标题A"),
            "ref-ok": ("https://img.example/ok.jpg", "https://example.com/new", "新标题B"),
        }
        photo_groups = {
            "ref-broken": ["ref-broken", "ref-ok"],
            "ref-ok": ["ref-broken", "ref-ok"],
        }

        def photo(self, ref):
            if ref == "ref-broken":
                raise ValueError("download failed")
            return ("https://example.com/new", "新标题B", jpeg_bytes)

    written = {}
    monkeypatch.setattr(
        "app.infrastructure.storage.object_storage.storage.write_reviewed_photo",
        lambda key, data: written.__setitem__(key, data),
    )

    blocks = [
        {
            "kind": "photo",
            "block_id": "p1",
            "query": "月球表面",
            "photo_ref": "ref-broken",
            "caption": "来自 旧标题A（https://example.com/old）",
        },
        {
            "kind": "markdown",
            "block_id": "m1",
            "heading": "来源核对",
            "text": "原始来源网页：旧标题A，链接 https://example.com/old",
        },
    ]
    preview_blocks = [dict(b) for b in blocks]
    seen_reviews = []

    def _review(content, ctx, title, pv_blocks, images):
        seen_reviews.append(deepcopy(pv_blocks))
        # Both photo caption and sibling markdown must already point to the actual fallback source.
        assert "https://example.com/new" in pv_blocks[0]["caption"]
        assert "新标题B" in pv_blocks[0]["caption"]
        assert "https://example.com/new" in pv_blocks[1]["text"]
        assert "https://example.com/old" not in pv_blocks[1]["text"]
        return None

    materialize_photos(
        blocks,
        preview_blocks,
        {"p1"},
        "guardian-1",
        ToolContext(actor_id="guardian-1", actor_role="guardian", extras={"web_search": _FakeSearcher()}),
        content="找月球表面实拍图",
        previous={},
        title="月球表面",
        images=(),
        review=_review,
        prior_images={},
    )
    assert len(seen_reviews) == 1
    assert blocks[0]["source_url"] == "https://example.com/new"
    assert blocks[0]["source_title"] == "新标题B"
    assert "https://example.com/new" in blocks[1]["text"]
    assert "https://example.com/old" not in blocks[1]["text"]
    assert len(written) == 1


def test_creative_studio_materializes_crop_and_annotate_and_exports_direct_png(monkeypatch):
    data_url, orig = _make_png_data_url(800, 196)
    seen_previews: list[list[dict]] = []

    def _review(content, previous, title, preview_blocks, images):
        seen_previews.append(preview_blocks)
        return None

    monkeypatch.setattr("app.application.capabilities.creative.creative_studio.review_delivery", _review)

    doc = build_creative_document(
        content="请直接在这张作业原图每题旁用红色打勾或打叉。",
        images=(data_url,),
        generator=lambda **_: {
            "title": "原图红笔批改",
            "blocks": [
                {
                    "kind": "image_annotate",
                    "image_ref": 0,
                    "avoid_boxes": [[0.05, 0.10, 0.325, 0.285]],
                    "annotations": [
                        {"type": "check", "anchor": [0.40, 0.19], "color": "red"},
                        {"type": "cross", "anchor": [0.40, 0.50], "color": "red"},
                        {"type": "check", "anchor": [0.40, 0.80], "color": "red"},
                    ],
                }
            ],
        },
    )
    assert len(doc.blocks) == 1
    assert doc.blocks[0]["kind"] == "image_asset"
    assert doc.blocks[0]["direct_image_export"] is True
    assert seen_previews and seen_previews[0][0]["data_url"].startswith("data:image/png;base64,")

    # Direct PNG export must return the exact 800x196 image, NOT an A4 HTML screenshot.
    exported_bytes, media_type = compile_artifact_bytes(
        title=doc.title, blocks=doc.blocks, fmt="png"
    )
    assert media_type == "image/png"
    exported_img = Image.open(io.BytesIO(exported_bytes))
    assert exported_img.size == orig.size


def test_pending_only_illustration_skips_sync_placeholder_review_deadlock(monkeypatch):
    review_called = []

    def _fail_if_called(*args, **kwargs):
        review_called.append(args)
        return "交付预览中插画区域显示为“插画待生成”占位符"

    monkeypatch.setattr("app.application.capabilities.creative.creative_studio.review_delivery", _fail_if_called)

    doc = build_creative_document(
        content="画一只穿黄色雨衣的猫，直接给我画好的图片。",
        generator=lambda **_: {
            "title": "雨衣小猫",
            "blocks": [
                {"kind": "illustration", "prompt": "一只穿黄色雨衣的猫在雨天操场", "caption": "雨衣小猫"}
            ],
        },
    )
    assert review_called == []
    assert doc.blocks[0]["kind"] == "illustration"
    assert doc.delivery_note == "插画已排队，完成后可在资源中查看"


def test_new_image_tools_registered_and_legacy_catalog_compatible():
    tools, skills = build_default_registries()
    for tid in ("image.inspect_crop", "image.crop_region", "image.annotate_overlay", "media.edit_image"):
        assert tid in tools._handlers
        assert tid in skills._skills["edu.creative_studio"].tools
    assert "image.annotate_overlay" in skills._skills["edu.worksheet_grading"].tools
    assert "image.inspect_crop" in SAFE_BASE_TOOLS
    assert "image.inspect_crop" in evaluate_role_policy(role="guardian").base_tools

    # Legacy Admin bundle without the 3 new tools must still validate cleanly.
    legacy = deepcopy(bootstrap_tools())
    for key in (
        "tools/image.crop_region.json",
        "tools/image.annotate_overlay.json",
        "tools/media.edit_image.json",
    ):
        legacy.pop(key)
    merged = configured_tools(legacy)
    assert "tools/image.crop_region.json" in merged
    assert "tools/image.annotate_overlay.json" in merged
    assert "tools/media.edit_image.json" in merged
