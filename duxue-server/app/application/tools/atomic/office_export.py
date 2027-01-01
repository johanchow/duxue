"""Deterministic PPTX and DOCX compilers for structured EduArtifact blocks."""

from __future__ import annotations

import base64
import io
import re
from typing import Any

from PIL import Image

PPTX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation"
)
DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)

_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
_MD_BULLET_RE = re.compile(r"^[-*•]\s+(.*)$")
_MD_ORDERED_RE = re.compile(r"^\d+[.)]\s+(.*)$")
_MD_QUOTE_RE = re.compile(r"^>\s?(.*)$")
_MD_HR_RE = re.compile(r"^(?:[-*_]\s*){3,}$")
_MD_TABLE_SEP_RE = re.compile(r"^\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$")
_MD_INLINE_RE = re.compile(
    r"(\*\*[^*\n]+?\*\*|__[^_\n]+?__|`[^`\n]+?`|\[([^\]\n]+)\]\([^)\n]+\)|\*[^*\n]+?\*)"
)


def _parse_inline_markdown(text: str) -> list[tuple[str, str]]:
    """Split a line of Markdown into (style, text) tokens: plain|bold|italic|code."""
    tokens: list[tuple[str, str]] = []
    pos = 0
    for m in _MD_INLINE_RE.finditer(text):
        if m.start() > pos:
            tokens.append(("plain", text[pos : m.start()]))
        raw = m.group(0)
        if (raw.startswith("**") and raw.endswith("**")) or (
            raw.startswith("__") and raw.endswith("__")
        ):
            tokens.append(("bold", raw[2:-2]))
        elif raw.startswith("`") and raw.endswith("`"):
            tokens.append(("code", raw[1:-1]))
        elif raw.startswith("[") and m.group(2) is not None:
            tokens.append(("plain", m.group(2)))
        elif raw.startswith("*") and raw.endswith("*"):
            tokens.append(("italic", raw[1:-1]))
        else:
            tokens.append(("plain", raw))
        pos = m.end()
    if pos < len(text):
        tokens.append(("plain", text[pos:]))
    return tokens or [("plain", text)]


def _strip_inline_markdown(text: str) -> str:
    return "".join(chunk for _, chunk in _parse_inline_markdown(text))


def _split_md_table_row(line: str) -> list[str]:
    trimmed = line.strip()
    if trimmed.startswith("|"):
        trimmed = trimmed[1:]
    if trimmed.endswith("|"):
        trimmed = trimmed[:-1]
    return [cell.strip() for cell in trimmed.split("|")]


def _append_docx_inline_runs(
    paragraph: Any,
    text: str,
    *,
    base_italic: bool = False,
    base_color: Any = None,
) -> None:
    from docx.shared import RGBColor

    for style, chunk in _parse_inline_markdown(text):
        if not chunk:
            continue
        run = paragraph.add_run(chunk)
        if base_italic:
            run.italic = True
        if base_color is not None:
            run.font.color.rgb = base_color
        if style == "bold":
            run.bold = True
        elif style == "italic":
            run.italic = True
        elif style == "code":
            run.font.name = "Courier New"
            run.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)


def _append_markdown_to_docx(doc: Any, text: str) -> None:
    from docx.shared import Inches, Pt, RGBColor

    lines = (text or "").splitlines()
    i = 0
    in_code_block = False
    code_lines: list[str] = []

    def _flush_code() -> None:
        nonlocal code_lines
        if not code_lines:
            return
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.3)
        run = p.add_run("\n".join(code_lines))
        run.font.name = "Courier New"
        run.font.size = Pt(9.5)
        run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
        code_lines = []

    while i < len(lines):
        raw_line = lines[i]
        stripped = raw_line.strip()

        if stripped.startswith("```"):
            if in_code_block:
                _flush_code()
                in_code_block = False
            else:
                in_code_block = True
            i += 1
            continue

        if in_code_block:
            code_lines.append(raw_line)
            i += 1
            continue

        if not stripped:
            i += 1
            continue

        # Markdown table: header row + separator row + 0..N body rows
        if (
            "|" in stripped
            and i + 1 < len(lines)
            and _MD_TABLE_SEP_RE.match(lines[i + 1].strip())
        ):
            headers = _split_md_table_row(stripped)
            rows_data: list[list[str]] = []
            j = i + 2
            while j < len(lines):
                row_s = lines[j].strip()
                if not row_s or "|" not in row_s:
                    break
                rows_data.append(_split_md_table_row(row_s))
                j += 1
            col_count = max(
                len(headers),
                max((len(r) for r in rows_data), default=0),
            )
            if col_count > 0:
                table = doc.add_table(rows=1 + len(rows_data), cols=col_count)
                try:
                    table.style = "Table Grid"
                except KeyError:
                    pass
                for c_idx in range(col_count):
                    cell_p = table.rows[0].cells[c_idx].paragraphs[0]
                    cell_text = headers[c_idx] if c_idx < len(headers) else ""
                    run = cell_p.add_run(_strip_inline_markdown(cell_text))
                    run.bold = True
                for r_idx, row_cells in enumerate(rows_data, start=1):
                    for c_idx in range(col_count):
                        cell_p = table.rows[r_idx].cells[c_idx].paragraphs[0]
                        cell_text = row_cells[c_idx] if c_idx < len(row_cells) else ""
                        _append_docx_inline_runs(cell_p, cell_text)
            i = j
            continue

        if _MD_HR_RE.match(stripped):
            p_hr = doc.add_paragraph("────────────────────────")
            if p_hr.runs:
                p_hr.runs[0].font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
            i += 1
            continue

        m_head = _MD_HEADING_RE.match(stripped)
        if m_head:
            level = min(len(m_head.group(1)) + 1, 4)
            doc.add_heading(_strip_inline_markdown(m_head.group(2).strip()), level=level)
            i += 1
            continue

        m_quote = _MD_QUOTE_RE.match(stripped)
        if m_quote:
            p_q = doc.add_paragraph()
            p_q.paragraph_format.left_indent = Inches(0.35)
            _append_docx_inline_runs(
                p_q,
                m_quote.group(1).strip(),
                base_italic=True,
                base_color=RGBColor(0x47, 0x55, 0x69),
            )
            i += 1
            continue

        m_bul = _MD_BULLET_RE.match(stripped)
        if m_bul:
            p_b = doc.add_paragraph(style="List Bullet")
            _append_docx_inline_runs(p_b, m_bul.group(1).strip())
            i += 1
            continue

        m_ord = _MD_ORDERED_RE.match(stripped)
        if m_ord:
            p_o = doc.add_paragraph(style="List Number")
            _append_docx_inline_runs(p_o, m_ord.group(1).strip())
            i += 1
            continue

        p = doc.add_paragraph()
        _append_docx_inline_runs(p, stripped)
        i += 1

    if in_code_block:
        _flush_code()


def _decode_data_url_image(data_url: str) -> bytes | None:
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        return None
    _, _, encoded = data_url.partition(",")
    if not encoded:
        return None
    try:
        raw = base64.b64decode(encoded, validate=True)
    except Exception:
        return None
    # Normalize to PNG/JPEG bytes that python-pptx / python-docx accept reliably.
    try:
        with Image.open(io.BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            if fmt in {"PNG", "JPEG"}:
                return raw
            out = io.BytesIO()
            img.convert("RGB").save(out, format="PNG")
            return out.getvalue()
    except Exception:
        return None


def _format_answers(raw_answers: Any) -> str:
    if isinstance(raw_answers, dict):
        items = [
            str(value) if len(raw_answers) == 1 else f"{part}：{value}"
            for part, value in raw_answers.items()
        ]
        return "；".join(items)
    if isinstance(raw_answers, list):
        return "；".join(str(x) for x in raw_answers if str(x).strip())
    return str(raw_answers or "").strip()


def _chunk_text_lines(text: str, *, max_chars: int = 420) -> list[str]:
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for line in lines:
        add_len = len(line) + 1
        if current and size + add_len > max_chars:
            chunks.append("\n".join(current).strip())
            current = [line]
            size = add_len
        else:
            current.append(line)
            size += add_len
    if current:
        joined = "\n".join(current).strip()
        if joined:
            chunks.append(joined)
    return chunks or [""]


def _render_svg_to_png_bytes(svg_source: str) -> bytes | None:
    """Rasterize offline. A viewBox-only SVG needs an explicit nonzero layout width."""
    if not svg_source or not svg_source.strip():
        return None
    try:
        from playwright.sync_api import sync_playwright

        encoded = base64.b64encode(svg_source.encode("utf-8")).decode("ascii")
        html_doc = (
            "<!doctype html><html><body style='margin:0;padding:12px;background:#fff;"
            "display:inline-block;'>"
            f"<img src='data:image/svg+xml;base64,{encoded}' style='width:960px;height:auto;max-height:1600px;object-fit:contain;'/>"
            "</body></html>"
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1000, "height": 700})
                page.route(
                    "**/*",
                    lambda route: (
                        route.continue_()
                        if route.request.url.startswith(("data:", "about:"))
                        else route.abort()
                    ),
                )
                page.set_content(html_doc, wait_until="load", timeout=10000)
                img_el = page.locator("img")
                return img_el.screenshot(type="png", timeout=5000)
            finally:
                browser.close()
    except Exception:
        return None


def _fit_image_box(
    img_bytes: bytes, *, max_width_in: float, max_height_in: float
) -> tuple[float, float]:
    with Image.open(io.BytesIO(img_bytes)) as img:
        w, h = img.size
    if w <= 0 or h <= 0:
        return max_width_in, max_height_in
    ratio = min(max_width_in / w, max_height_in / h)
    return w * ratio, h * ratio


def compile_artifact_pptx(
    *,
    title: str,
    blocks: list[dict[str, Any]],
) -> tuple[bytes, str]:
    """Deterministically compile structured EduArtifact blocks into a 16:9 .pptx file."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    navy = RGBColor(0x1E, 0x3A, 0x5F)
    ink = RGBColor(0x1F, 0x29, 0x37)
    muted = RGBColor(0x64, 0x74, 0x8B)
    accent = RGBColor(0xB9, 0x1C, 0x1C)

    doc_title = (title or "读学教学课件").strip()

    # 1. Cover slide
    cover = prs.slides.add_slide(blank_layout)
    title_box = cover.shapes.add_textbox(Inches(1.0), Inches(2.2), Inches(11.3), Inches(1.8))
    tf = title_box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = doc_title
    p.font.size = Pt(38)
    p.font.bold = True
    p.font.color.rgb = navy
    p.alignment = PP_ALIGN.LEFT

    sub_box = cover.shapes.add_textbox(Inches(1.0), Inches(4.2), Inches(11.3), Inches(1.0))
    stf = sub_box.text_frame
    stf.word_wrap = True
    sp = stf.paragraphs[0]
    sp.text = f"读学 AI 教育工作台生成 · 共 {len(blocks)} 个内容模块"
    sp.font.size = Pt(18)
    sp.font.color.rgb = muted

    def _add_header(slide, heading_text: str) -> None:
        box = slide.shapes.add_textbox(Inches(0.75), Inches(0.45), Inches(11.8), Inches(0.85))
        htf = box.text_frame
        htf.word_wrap = True
        hp = htf.paragraphs[0]
        hp.text = heading_text
        hp.font.size = Pt(24)
        hp.font.bold = True
        hp.font.color.rgb = navy

    def _add_body_lines(slide, text: str, *, top_in: float = 1.45, font_pt: int = 18) -> None:
        box = slide.shapes.add_textbox(Inches(0.8), Inches(top_in), Inches(11.7), Inches(5.6))
        btf = box.text_frame
        btf.word_wrap = True
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            lines = ["（无正文内容）"]
        first_para = True
        for line in lines:
            if _MD_HR_RE.match(line) or _MD_TABLE_SEP_RE.match(line) or line.startswith("```"):
                continue
            para = btf.paragraphs[0] if first_para else btf.add_paragraph()
            first_para = False
            m_head = _MD_HEADING_RE.match(line)
            m_bul = _MD_BULLET_RE.match(line)
            m_quote = _MD_QUOTE_RE.match(line)
            if m_head:
                para.text = _strip_inline_markdown(m_head.group(2).strip())
                para.font.bold = True
                para.font.size = Pt(font_pt + 2)
                para.font.color.rgb = navy
            elif m_bul:
                para.text = f"• {_strip_inline_markdown(m_bul.group(1).strip())}"
                para.font.size = Pt(font_pt)
                para.font.color.rgb = ink
            elif m_quote:
                para.text = f"「{_strip_inline_markdown(m_quote.group(1).strip())}」"
                para.font.italic = True
                para.font.size = Pt(font_pt - 1)
                para.font.color.rgb = muted
            else:
                tokens = _parse_inline_markdown(line)
                for style, chunk in tokens:
                    if not chunk:
                        continue
                    run = para.add_run()
                    run.text = chunk
                    run.font.size = Pt(font_pt)
                    run.font.color.rgb = ink
                    if style == "bold":
                        run.font.bold = True
                    elif style == "italic":
                        run.font.italic = True
            para.space_after = Pt(8)

    for index, block in enumerate(blocks, start=1):
        kind = str(block.get("kind") or "text")
        if kind in {"variant_question", "grading_item"}:
            slide = prs.slides.add_slide(blank_layout)
            label = str(block.get("label") or f"第 {index} 题")
            badge = " [待人工复核]" if block.get("needs_manual_review") else ""
            _add_header(slide, f"{label}{badge}")

            lines: list[str] = []
            stem = str(block.get("stem") or "").strip()
            if stem:
                lines.append(f"题干：{stem}")
            if kind == "grading_item":
                student = str(block.get("student_answer") or "").strip()
                status = str(block.get("status") or "").strip()
                lines.append(f"学生作答：{student or '（未作答）'}  [{status}]")
            ans = _format_answers(block.get("reference_answers"))
            if ans:
                lines.append(f"参考答案：{ans}")
            explanation = str(block.get("explanation") or "").strip()
            if explanation:
                lines.append(f"解析：{explanation}")

            _add_body_lines(slide, "\n".join(lines), top_in=1.45, font_pt=17)

            if block.get("needs_manual_review"):
                warn_box = slide.shapes.add_textbox(Inches(0.8), Inches(6.75), Inches(11.5), Inches(0.45))
                wp = warn_box.text_frame.paragraphs[0]
                wp.text = "提示：本题置信度不足，建议教师人工复核后再讲解。"
                wp.font.size = Pt(13)
                wp.font.bold = True
                wp.font.color.rgb = accent

            notes_parts = [p for p in [f"参考答案：{ans}" if ans else "", f"解析：{explanation}" if explanation else ""] if p]
            if notes_parts:
                slide.notes_slide.notes_text_frame.text = "\n".join(notes_parts)

        elif kind in {"illustration", "photo", "image_asset"}:
            slide = prs.slides.add_slide(blank_layout)
            caption = str(block.get("caption") or block.get("title") or f"图 {index}")
            _add_header(slide, caption)
            img_bytes = _decode_data_url_image(str(block.get("data_url") or ""))
            if img_bytes:
                w_in, h_in = _fit_image_box(img_bytes, max_width_in=10.8, max_height_in=4.8)
                left_in = (13.333 - w_in) / 2
                top_in = 1.45 + (4.8 - h_in) / 2
                slide.shapes.add_picture(
                    io.BytesIO(img_bytes),
                    Inches(left_in),
                    Inches(top_in),
                    width=Inches(w_in),
                    height=Inches(h_in),
                )
            else:
                note = str(block.get("note") or "图片素材暂不可用")
                _add_body_lines(slide, note, top_in=2.4, font_pt=18)

            src_title = str(block.get("source_title") or "").strip()
            src_url = str(block.get("source_url") or "").strip()
            if src_title or src_url:
                foot = slide.shapes.add_textbox(Inches(0.8), Inches(6.55), Inches(11.7), Inches(0.5))
                fp = foot.text_frame.paragraphs[0]
                fp.text = f"来源：{src_title}" + (f" ({src_url})" if src_url else "")
                fp.font.size = Pt(12)
                fp.font.color.rgb = muted

        elif kind == "video_ref":
            slide = prs.slides.add_slide(blank_layout)
            v_title = str(block.get("title") or f"参考视频 {index}")
            _add_header(slide, f"参考视频：{v_title}")
            guide = str(block.get("watch_guide") or block.get("caption") or "").strip()
            src_url = str(block.get("source_url") or "").strip()
            domain = str(block.get("source_domain") or "").strip()
            body_lines = []
            if guide:
                body_lines.append(f"导看要点：{guide}")
            if domain:
                body_lines.append(f"来源：{domain}")
            if src_url:
                body_lines.append(f"视频链接：{src_url}")
            _add_body_lines(slide, "\n".join(body_lines) or v_title, top_in=1.6, font_pt=17)

        elif kind == "diagram":
            slide = prs.slides.add_slide(blank_layout)
            caption = str(block.get("caption") or block.get("title") or f"结构图 {index}")
            _add_header(slide, caption)
            svg_src = str(block.get("source") or block.get("svg") or "")
            png_bytes = _render_svg_to_png_bytes(svg_src) if str(block.get("format") or "svg").lower() == "svg" else None
            if png_bytes:
                w_in, h_in = _fit_image_box(png_bytes, max_width_in=10.8, max_height_in=5.0)
                left_in = (13.333 - w_in) / 2
                slide.shapes.add_picture(
                    io.BytesIO(png_bytes),
                    Inches(left_in),
                    Inches(1.45),
                    width=Inches(w_in),
                    height=Inches(h_in),
                )
            else:
                _add_body_lines(slide, f"图表说明：{caption}", top_in=2.0, font_pt=18)

        else:
            heading = str(block.get("heading") or block.get("title") or f"内容 {index}")
            text = str(block.get("text") or block.get("content") or "").strip()
            chunks = _chunk_text_lines(text, max_chars=420)
            for c_idx, chunk in enumerate(chunks, start=1):
                slide = prs.slides.add_slide(blank_layout)
                slide_heading = heading if len(chunks) == 1 else f"{heading}（{c_idx}/{len(chunks)}）"
                _add_header(slide, slide_heading)
                _add_body_lines(slide, chunk, top_in=1.45, font_pt=18)

    buf = io.BytesIO()
    prs.save(buf)
    raw = buf.getvalue()
    if not raw.startswith(b"PK\x03\x04"):
        raise RuntimeError("PPTX 导出校验失败：文件头无效")
    # Deterministic round-trip integrity check
    verify_prs = Presentation(io.BytesIO(raw))
    if len(verify_prs.slides) < 1:
        raise RuntimeError("PPTX 导出校验失败：未生成幻灯片")
    return raw, PPTX_MEDIA_TYPE


def compile_artifact_docx(
    *,
    title: str,
    blocks: list[dict[str, Any]],
) -> tuple[bytes, str]:
    """Deterministically compile structured EduArtifact blocks into an A4 .docx file."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Mm, Pt, RGBColor

    doc = Document()
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(20)
        section.bottom_margin = Mm(20)
        section.left_margin = Mm(20)
        section.right_margin = Mm(20)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Microsoft YaHei"
    normal_style.font.size = Pt(11)

    doc_title = (title or "读学文档").strip()
    doc.add_heading(doc_title, level=0)

    for index, block in enumerate(blocks, start=1):
        kind = str(block.get("kind") or "text")
        if kind in {"variant_question", "grading_item"}:
            label = str(block.get("label") or f"第 {index} 题")
            heading_text = f"{label} [待人工复核]" if block.get("needs_manual_review") else label
            doc.add_heading(heading_text, level=2)

            stem = str(block.get("stem") or "").strip()
            if stem:
                p_stem = doc.add_paragraph()
                _append_docx_inline_runs(p_stem, stem)
            if kind == "grading_item":
                student = str(block.get("student_answer") or "").strip()
                status = str(block.get("status") or "").strip()
                p_stu = doc.add_paragraph()
                r1 = p_stu.add_run("学生作答：")
                r1.bold = True
                p_stu.add_run(f"{student or '（未作答）'} [{status}]")
            ans = _format_answers(block.get("reference_answers"))
            if ans:
                p_ans = doc.add_paragraph()
                r_ans = p_ans.add_run("参考答案：")
                r_ans.bold = True
                p_ans.add_run(ans)
            explanation = str(block.get("explanation") or "").strip()
            if explanation:
                p_exp = doc.add_paragraph()
                r_exp = p_exp.add_run("解析：")
                r_exp.bold = True
                _append_docx_inline_runs(p_exp, explanation)
            if block.get("needs_manual_review"):
                p_warn = doc.add_paragraph()
                rw = p_warn.add_run("注：本题识别/核验置信度不足，请人工复核。")
                rw.bold = True
                rw.font.color.rgb = RGBColor(0xB9, 0x1C, 0x1C)

        elif kind in {"illustration", "photo", "image_asset"}:
            caption = str(block.get("caption") or block.get("title") or "")
            img_bytes = _decode_data_url_image(str(block.get("data_url") or ""))
            if img_bytes:
                w_in, _ = _fit_image_box(img_bytes, max_width_in=5.8, max_height_in=4.5)
                p_img = doc.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.add_run().add_picture(io.BytesIO(img_bytes), width=Inches(w_in))
            else:
                note = str(block.get("note") or "图片素材待生成")
                doc.add_paragraph(f"[{note}]")
            if caption:
                p_cap = doc.add_paragraph(caption)
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                if p_cap.runs:
                    p_cap.runs[0].italic = True
            src_title = str(block.get("source_title") or "").strip()
            src_url = str(block.get("source_url") or "").strip()
            if kind == "photo" and (src_title or src_url):
                p_src = doc.add_paragraph(
                    f"来源：{src_title}" + (f"（{src_url}）" if src_url else "")
                )
                p_src.alignment = WD_ALIGN_PARAGRAPH.CENTER

        elif kind == "video_ref":
            v_title = str(block.get("title") or f"参考视频 {index}")
            p_vt = doc.add_paragraph()
            r_vt = p_vt.add_run(f"参考视频：{v_title}")
            r_vt.bold = True
            guide = str(block.get("watch_guide") or block.get("caption") or "").strip()
            if guide:
                doc.add_paragraph(f"导看要点：{guide}")
            src_url = str(block.get("source_url") or "").strip()
            domain = str(block.get("source_domain") or "").strip()
            if src_url or domain:
                doc.add_paragraph(
                    f"来源：{domain}" + (f"（{src_url}）" if src_url else "")
                )

        elif kind == "diagram":
            caption = str(block.get("caption") or block.get("title") or f"结构图 {index}")
            svg_src = str(block.get("source") or block.get("svg") or "")
            png_bytes = (
                _render_svg_to_png_bytes(svg_src)
                if str(block.get("format") or "svg").lower() == "svg"
                else None
            )
            if png_bytes:
                w_in, _ = _fit_image_box(png_bytes, max_width_in=5.8, max_height_in=4.5)
                p_img = doc.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.add_run().add_picture(io.BytesIO(png_bytes), width=Inches(w_in))
            p_cap = doc.add_paragraph(caption)
            p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER

        else:
            heading = str(block.get("heading") or block.get("title") or "").strip()
            if heading:
                doc.add_heading(_strip_inline_markdown(heading), level=2)
            text = str(block.get("text") or block.get("content") or "")
            _append_markdown_to_docx(doc, text)

    buf = io.BytesIO()
    doc.save(buf)
    raw = buf.getvalue()
    if not raw.startswith(b"PK\x03\x04"):
        raise RuntimeError("DOCX 导出校验失败：文件头无效")
    # Deterministic round-trip integrity check
    verify_doc = Document(io.BytesIO(raw))
    if not verify_doc.paragraphs:
        raise RuntimeError("DOCX 导出校验失败：未生成文档内容")
    return raw, DOCX_MEDIA_TYPE
