"""Tests for PPTX/DOCX deterministic export and media.parse_attachment (PDF/DOCX/PPTX)."""

from __future__ import annotations

import base64
import io

import pymupdf
import pytest
from docx import Document
from PIL import Image
from pptx import Presentation

from app.agent_runtime.registry import ToolContext
from app.application.capabilities.shared_tools.attachment_parser import (
    handle_media_parse_attachment,
    parse_attachment_bytes,
)
from app.application.capabilities.shared_tools.core_tools import build_default_registries
from app.application.capabilities.creative.creative_tools import compile_artifact_bytes


def _sample_png_data_url() -> str:
    img = Image.new("RGB", (64, 48), color=(37, 99, 235))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _sample_blocks() -> list[dict]:
    return [
        {
            "kind": "markdown",
            "heading": "一、二次函数核心性质",
            "text": "## 开口与对称轴\n- 开口方向由系数 a 决定\n- 对称轴为 x = -b / (2a)",
        },
        {
            "kind": "variant_question",
            "label": "变式题 1",
            "stem": "已知 y = x^2 - 2x - 3，求顶点坐标。",
            "reference_answers": {"顶点": "(1, -4)"},
            "explanation": "配方得 y = (x - 1)^2 - 4。",
            "needs_manual_review": False,
        },
        {
            "kind": "grading_item",
            "label": "第 2 题",
            "stem": "解方程 2x + 3 = 9",
            "student_answer": "x = 4",
            "status": "needs_manual_review",
            "reference_answers": {"x": "3"},
            "explanation": "字迹模糊待复核",
            "needs_manual_review": True,
        },
        {
            "kind": "photo",
            "caption": "示意图",
            "data_url": _sample_png_data_url(),
            "source_title": "教学图库",
            "source_url": "https://example.org/fig1",
        },
    ]


def test_compile_artifact_pptx_roundtrip():
    raw, media_type = compile_artifact_bytes(
        title="初三二次函数微专题",
        blocks=_sample_blocks(),
        fmt="pptx",
    )
    assert media_type == (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )
    assert raw.startswith(b"PK\x03\x04")

    prs = Presentation(io.BytesIO(raw))
    # Cover + 4 blocks = 5 slides
    assert len(prs.slides) == 5
    all_text = "\n".join(
        shape.text_frame.text
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_text_frame
    )
    assert "初三二次函数微专题" in all_text
    assert "变式题 1" in all_text
    assert "待人工复核" in all_text
    # Speaker notes contain reference answer on question slide
    assert "(1, -4)" in prs.slides[2].notes_slide.notes_text_frame.text


def test_compile_artifact_docx_roundtrip():
    raw, media_type = compile_artifact_bytes(
        title="初三二次函数讲义",
        blocks=_sample_blocks(),
        fmt="docx",
    )
    assert media_type == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert raw.startswith(b"PK\x03\x04")

    doc = Document(io.BytesIO(raw))
    joined = "\n".join(p.text for p in doc.paragraphs)
    assert "初三二次函数讲义" in joined
    assert "变式题 1" in joined
    assert "配方得" in joined
    assert "人工复核" in joined


def test_parse_attachment_pdf_text_and_scanned_page():
    pdf = pymupdf.open()
    page1 = pdf.new_page()
    page1.insert_text((72, 72), "Page 1: Solve quadratic equation x^2 - 5x + 6 = 0.")
    # Page 2 has no text (scanned-like) -> should auto-rasterize
    pdf.new_page()
    pdf_bytes = pdf.tobytes()
    pdf.close()

    parsed = parse_attachment_bytes(
        pdf_bytes, filename="exam.pdf", start_page=1, end_page=2
    )
    assert parsed["ok"] is True
    assert parsed["format"] == "pdf"
    assert parsed["total_pages"] == 2
    assert "x^2 - 5x + 6 = 0" in parsed["pages"][0]["text"]
    assert parsed["pages"][0]["is_scanned_like"] is False
    assert parsed["pages"][1]["is_scanned_like"] is True
    assert parsed["pages"][1]["page_image_data_url"].startswith("data:image/png;base64,")


def test_parse_attachment_docx_and_pptx_roundtrip():
    docx_bytes, _ = compile_artifact_bytes(
        title="物理力学教案", blocks=_sample_blocks(), fmt="docx"
    )
    parsed_docx = parse_attachment_bytes(docx_bytes, filename="lesson.docx")
    assert parsed_docx["ok"] is True
    assert parsed_docx["format"] == "docx"
    assert parsed_docx["embedded_image_count"] == 1
    assert "物理力学教案" in parsed_docx["text_preview"]

    pptx_bytes, _ = compile_artifact_bytes(
        title="物理力学课件", blocks=_sample_blocks(), fmt="pptx"
    )
    parsed_pptx = parse_attachment_bytes(pptx_bytes, filename="slides.pptx")
    assert parsed_pptx["ok"] is True
    assert parsed_pptx["format"] == "pptx"
    assert parsed_pptx["total_slides"] == 5
    assert "(1, -4)" in parsed_pptx["slides"][2]["notes"]


def test_parse_attachment_tool_registered_and_validates_errors():
    tool_reg, skill_reg = build_default_registries()
    assert tool_reg.get_spec("media.parse_attachment") is not None
    assert "media.parse_attachment" in skill_reg.get("edu.lesson_pack").tools
    assert "media.parse_attachment" in skill_reg.get("edu.worksheet_grading").tools

    docx_bytes, _ = compile_artifact_bytes(
        title="快速测试", blocks=[{"kind": "text", "text": "Hello K12"}], fmt="docx"
    )
    ctx = ToolContext(actor_role="teacher", actor_id="t1")
    out = handle_media_parse_attachment(
        {
            "filename": "note.docx",
            "content_base64": base64.b64encode(docx_bytes).decode("ascii"),
        },
        ctx,
    )
    assert out["ok"] is True
    assert "Hello K12" in out["text_preview"]

    with pytest.raises(ValueError, match="不支持的附件格式"):
        parse_attachment_bytes(b"plain binary junk", filename="unknown.bin")


def test_compile_artifact_docx_rich_markdown_formatting():
    md_text = "\n".join(
        [
            "## 写作三步法",
            "学会 **观察细节**、*描写动作* 与 `列提纲` 就能告别流水账。",
            "",
            "> 好句示例：阳光洒在课桌上，像铺了一层金粉。",
            "",
            "1. 先确定中心事件",
            "2. 再补充五感细节",
            "",
            "| 环节 | 关键动作 | 常见误区 |",
            "| --- | --- | --- |",
            "| 审题 | 圈出 **关键词** | 跑题偏题 |",
            "| 修改 | 删去空话 | 只改错别字 |",
            "",
            "---",
            "参考阅读：[写作指南](https://example.org/guide)",
        ]
    )
    blocks = [
        {"kind": "teaching_notes", "text": md_text},
        {
            "kind": "illustration",
            "caption": "观察与描写示意图",
            "data_url": _sample_png_data_url(),
        },
    ]
    raw, _ = compile_artifact_bytes(title="小学作文方法讲义", blocks=blocks, fmt="docx")
    doc = Document(io.BytesIO(raw))

    joined = "\n".join(p.text for p in doc.paragraphs)
    assert "写作三步法" in joined
    assert "观察细节" in joined
    assert "**" not in joined
    assert "好句示例：阳光洒在课桌上" in joined
    assert "写作指南" in joined
    assert "https://example.org/guide" not in joined

    # Bold run preserved on inline markdown
    bold_texts = [r.text for p in doc.paragraphs for r in p.runs if r.bold]
    assert "观察细节" in bold_texts

    # Markdown table compiled into a real Word table
    assert len(doc.tables) == 1
    table = doc.tables[0]
    assert len(table.rows) == 3
    assert table.rows[0].cells[0].text == "环节"
    assert table.rows[1].cells[1].text == "圈出 关键词"

    # PPTX also strips raw markdown markers cleanly
    pptx_raw, _ = compile_artifact_bytes(title="小学作文方法课件", blocks=blocks, fmt="pptx")
    prs = Presentation(io.BytesIO(pptx_raw))
    pptx_text = "\n".join(
        shape.text_frame.text
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_text_frame
    )
    assert "观察细节" in pptx_text
    assert "**" not in pptx_text
