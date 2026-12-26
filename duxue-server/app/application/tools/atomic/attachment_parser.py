"""Deterministic multi-format attachment parser (PDF / DOCX / PPTX) for EduAgent."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field
from typing_extensions import TypedDict

from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_definition import tool

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_PARSED_PAGES = 15
MAX_TEXT_CHARS = 60_000
MAX_RENDERED_IMAGES = 6
MAX_ZIP_ENTRIES = 1000
MAX_ZIP_UNCOMPRESSED_BYTES = 80 * 1024 * 1024  # 80 MB zip-bomb guard

_SUPPORTED_KINDS = frozenset({"pdf", "docx", "pptx"})


def _detect_kind(filename: str, content_type: str, data: bytes) -> str:
    ext = Path(filename or "").suffix.lower().lstrip(".")
    ct = (content_type or "").lower()
    if ext == "pdf" or "application/pdf" in ct or data.startswith(b"%PDF-"):
        return "pdf"
    if ext == "docx" or "wordprocessingml" in ct:
        return "docx"
    if ext == "pptx" or "presentationml" in ct:
        return "pptx"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    return "docx"
                if "ppt/presentation.xml" in names:
                    return "pptx"
        except zipfile.BadZipFile:
            pass
    raise ValueError(
        f"不支持的附件格式: {filename or content_type or 'unknown'}（仅支持 PDF / DOCX / PPTX）"
    )


def _validate_zip_safety(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ValueError("压缩包内文件数超过安全上限")
            total = sum(info.file_size for info in infos)
            if total > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError("压缩包解压体积超过安全上限")
    except zipfile.BadZipFile as exc:
        raise ValueError("文档文件已损坏或格式无效") from exc


def _parse_pdf(
    data: bytes,
    *,
    start_page: int,
    end_page: int | None,
    render_pages: bool,
    render_dpi: int,
) -> dict[str, Any]:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"PDF 打开失败: {exc}") from exc

    try:
        total_pages = len(doc)
        if total_pages == 0:
            return {
                "format": "pdf",
                "total_pages": 0,
                "pages": [],
                "truncated": False,
                "text_preview": "",
            }
        first = max(1, start_page)
        last = min(total_pages, end_page if end_page is not None else total_pages)
        if first > last:
            raise ValueError(
                f"无效页码范围: {start_page}-{end_page}（共 {total_pages} 页）"
            )

        truncated = False
        if last - first + 1 > MAX_PARSED_PAGES:
            last = first + MAX_PARSED_PAGES - 1
            truncated = True

        dpi = max(72, min(render_dpi, 200))
        pages_out: list[dict[str, Any]] = []
        rendered_count = 0
        total_chars = 0

        for page_no in range(first, last + 1):
            page = doc[page_no - 1]
            raw_text = (page.get_text("text") or "").strip()
            is_scanned_like = len(raw_text) < 20
            if total_chars + len(raw_text) > MAX_TEXT_CHARS:
                remain = max(0, MAX_TEXT_CHARS - total_chars)
                raw_text = raw_text[:remain]
                truncated = True
            total_chars += len(raw_text)

            entry: dict[str, Any] = {
                "page_no": page_no,
                "text": raw_text,
                "is_scanned_like": is_scanned_like,
                "image_count": len(page.get_images(full=False)),
            }
            if (
                render_pages or is_scanned_like
            ) and rendered_count < MAX_RENDERED_IMAGES:
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                png_bytes = pix.tobytes("png")
                entry["page_image_data_url"] = (
                    "data:image/png;base64,"
                    + base64.b64encode(png_bytes).decode("ascii")
                )
                entry["image_width"] = pix.width
                entry["image_height"] = pix.height
                rendered_count += 1
            pages_out.append(entry)

        preview = "\n\n".join(
            f"[第 {p['page_no']} 页]\n{p['text']}" for p in pages_out if p["text"]
        )[:2000]
        return {
            "format": "pdf",
            "total_pages": total_pages,
            "parsed_range": [first, last],
            "truncated": truncated,
            "pages": pages_out,
            "text_preview": preview,
        }
    finally:
        doc.close()


def _parse_docx(data: bytes) -> dict[str, Any]:
    from docx import Document

    _validate_zip_safety(data)
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"DOCX 解析失败: {exc}") from exc

    sections: list[dict[str, Any]] = []
    total_chars = 0
    truncated = False

    for para in doc.paragraphs:
        text = (para.text or "").strip()
        if not text:
            continue
        if total_chars + len(text) > MAX_TEXT_CHARS:
            text = text[: max(0, MAX_TEXT_CHARS - total_chars)]
            truncated = True
        total_chars += len(text)
        style_name = str(getattr(para.style, "name", "") or "")
        sections.append({"style": style_name, "text": text})
        if truncated:
            break

    tables: list[list[list[str]]] = []
    for tbl in doc.tables[:20]:
        rows: list[list[str]] = []
        for row in tbl.rows[:50]:
            rows.append([(cell.text or "").strip() for cell in row.cells[:20]])
        tables.append(rows)

    embedded_images = sum(
        1
        for rel in doc.part.rels.values()
        if "image" in str(getattr(rel, "reltype", "")).lower()
    )
    preview = "\n".join(item["text"] for item in sections)[:2000]
    return {
        "format": "docx",
        "paragraph_count": len(sections),
        "table_count": len(tables),
        "embedded_image_count": embedded_images,
        "truncated": truncated,
        "paragraphs": sections,
        "tables": tables,
        "text_preview": preview,
    }


def _parse_pptx(
    data: bytes,
    *,
    start_page: int,
    end_page: int | None,
) -> dict[str, Any]:
    from pptx import Presentation

    _validate_zip_safety(data)
    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"PPTX 解析失败: {exc}") from exc

    total_slides = len(prs.slides)
    if total_slides == 0:
        return {
            "format": "pptx",
            "total_slides": 0,
            "slides": [],
            "truncated": False,
            "text_preview": "",
        }
    first = max(1, start_page)
    last = min(total_slides, end_page if end_page is not None else total_slides)
    if first > last:
        raise ValueError(
            f"无效页码范围: {start_page}-{end_page}（共 {total_slides} 页）"
        )

    truncated = False
    if last - first + 1 > MAX_PARSED_PAGES:
        last = first + MAX_PARSED_PAGES - 1
        truncated = True

    slides_out: list[dict[str, Any]] = []
    total_chars = 0

    for slide_idx in range(first, last + 1):
        slide = prs.slides[slide_idx - 1]
        title_text = ""
        if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
            title_text = (slide.shapes.title.text or "").strip()

        texts: list[str] = []
        tables: list[list[list[str]]] = []
        image_count = 0
        for shape in slide.shapes:
            if shape.shape_type == 13:  # MSO_SHAPE_TYPE.PICTURE
                image_count += 1
            if shape.has_text_frame:
                txt = (shape.text_frame.text or "").strip()
                if txt and txt != title_text:
                    texts.append(txt)
            if shape.has_table:
                tbl_rows = [
                    [(c.text or "").strip() for c in r.cells[:20]]
                    for r in shape.table.rows[:30]
                ]
                tables.append(tbl_rows)

        notes_text = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes_text = (slide.notes_slide.notes_text_frame.text or "").strip()

        joined_body = "\n".join(texts)
        if total_chars + len(joined_body) + len(notes_text) > MAX_TEXT_CHARS:
            remain = max(0, MAX_TEXT_CHARS - total_chars)
            joined_body = joined_body[:remain]
            truncated = True
        total_chars += len(joined_body) + len(notes_text)

        slides_out.append(
            {
                "slide_index": slide_idx,
                "title": title_text,
                "text": joined_body,
                "notes": notes_text,
                "tables": tables,
                "image_count": image_count,
            }
        )

    preview = "\n\n".join(
        f"[第 {s['slide_index']} 页] {s['title']}\n{s['text']}".strip()
        for s in slides_out
    )[:2000]
    return {
        "format": "pptx",
        "total_slides": total_slides,
        "parsed_range": [first, last],
        "truncated": truncated,
        "slides": slides_out,
        "text_preview": preview,
    }


def parse_attachment_bytes(
    data: bytes,
    *,
    filename: str = "",
    content_type: str = "",
    start_page: int = 1,
    end_page: int | None = None,
    render_pages: bool = False,
    render_dpi: int = 144,
) -> dict[str, Any]:
    """Parse PDF / DOCX / PPTX bytes into structured text, tables, notes, and page images."""
    if not data:
        raise ValueError("附件内容为空")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValueError(f"附件体积超过 {MAX_ATTACHMENT_BYTES // (1024 * 1024)}MB 上限")

    kind = _detect_kind(filename, content_type, data)
    if kind not in _SUPPORTED_KINDS:
        raise ValueError(f"不支持的附件格式: {kind}")

    if kind == "pdf":
        parsed = _parse_pdf(
            data,
            start_page=start_page,
            end_page=end_page,
            render_pages=render_pages,
            render_dpi=render_dpi,
        )
    elif kind == "docx":
        parsed = _parse_docx(data)
    else:
        parsed = _parse_pptx(data, start_page=start_page, end_page=end_page)

    return {
        "ok": True,
        "filename": filename,
        "byte_size": len(data),
        **parsed,
    }


def _resolve_input_bytes(
    args: dict[str, Any], ctx: ToolContext
) -> tuple[bytes, str, str]:
    filename = str(args.get("filename") or "")
    content_type = str(args.get("content_type") or "")

    raw_b64 = args.get("content_base64") or args.get("data_url")
    if isinstance(raw_b64, str) and raw_b64.strip():
        text = raw_b64.strip()
        if text.startswith("data:") and "," in text:
            header, _, encoded = text.partition(",")
            if not content_type and ";" in header:
                content_type = header[5:].split(";", 1)[0]
            text = encoded
        try:
            return base64.b64decode(text, validate=True), filename, content_type
        except Exception as exc:
            raise ValueError("附件 Base64 解码失败") from exc

    attachment_key = str(args.get("attachment_key") or "").strip()
    if attachment_key:
        resolver = ctx.extras.get("attachment_resolver")
        if callable(resolver):
            resolved = resolver(attachment_key, ctx)
            if isinstance(resolved, tuple) and len(resolved) >= 1:
                data = resolved[0]
                res_name = (
                    resolved[1] if len(resolved) > 1 and resolved[1] else filename
                )
                res_ct = (
                    resolved[2] if len(resolved) > 2 and resolved[2] else content_type
                )
                return bytes(data), str(res_name or ""), str(res_ct or "")
            if isinstance(resolved, (bytes, bytearray)):
                return bytes(resolved), filename, content_type
        raise ValueError("当前上下文未提供受权附件解析器，无法读取 attachment_key")

    raise ValueError(
        "缺少附件内容（请提供 content_base64、data_url 或受权 attachment_key）"
    )


class MediaParseAttachmentArgs(TypedDict, total=False):
    filename: str
    content_type: str
    content_base64: str
    data_url: str
    attachment_key: str
    start_page: Annotated[int, Field(ge=1)]
    end_page: Annotated[int, Field(ge=1)]
    render_pages: bool
    render_dpi: Annotated[int, Field(ge=72, le=200)]


@tool(
    "media.parse_attachment",
    domain="infrastructure",
    description="只读解析上传的 PDF、Word（DOCX）或 PPT（PPTX）教学材料，提取结构化文本、表格、演讲备注与按需页图，支撑二次备课、出题与批改。",
    timeout_ms=20000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_media_parse_attachment(
    args: MediaParseAttachmentArgs, ctx: ToolContext
) -> dict[str, Any]:
    data, filename, content_type = _resolve_input_bytes(args, ctx)
    start_page = int(args.get("start_page") or 1)
    raw_end = args.get("end_page")
    end_page = int(raw_end) if raw_end is not None else None
    render_pages = bool(args.get("render_pages", False))
    render_dpi = int(args.get("render_dpi") or 144)
    return parse_attachment_bytes(
        data,
        filename=filename,
        content_type=content_type,
        start_page=start_page,
        end_page=end_page,
        render_pages=render_pages,
        render_dpi=render_dpi,
    )
