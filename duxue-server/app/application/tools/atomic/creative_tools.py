"""Orthogonal creative, diagram verification, media generation, and export tools."""

from __future__ import annotations

import base64
import gzip
import html
import json
import xml.etree.ElementTree as ET
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from typing_extensions import Required, TypedDict

from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_definition import tool
from app.infrastructure.media.subject_diagram import PARAMETRIC_GUIDE, render_parametric
from app.presentation.artifact import display_blocks

RENDERER_VERSION = "duxue-export-v1"
TEMPLATE_VERSION = "duxue-doc-template-v2"

_ALLOWED_SVG_DRAW_TAGS = frozenset(
    {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text"}
)
_FORBIDDEN_SVG_TAGS = frozenset(
    {"script", "foreignobject", "iframe", "object", "embed", "audio", "video"}
)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def verify_svg_diagram(source: str) -> tuple[bool, str | None]:
    """Deterministic XML/SVG safety and renderability check."""
    text = (source or "").strip()
    if not text:
        return False, "SVG 内容为空"
    if len(text) > 120_000:
        return False, "SVG 体积超过 120KB 上限"
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        return False, f"SVG XML 解析失败: {error}"
    if _strip_ns(root.tag) != "svg":
        return False, "根节点必须为 <svg>"

    has_viewbox = bool(root.attrib.get("viewBox")) or (
        bool(root.attrib.get("width")) and bool(root.attrib.get("height"))
    )
    if not has_viewbox:
        return False, "<svg> 缺少 viewBox 或 width/height 尺寸声明"

    draw_count = 0
    for elem in root.iter():
        tag = _strip_ns(elem.tag)
        if tag in _FORBIDDEN_SVG_TAGS:
            return False, f"SVG 包含禁止的标签 <{tag}>"
        if tag in _ALLOWED_SVG_DRAW_TAGS:
            draw_count += 1
        for attr, val in elem.attrib.items():
            attr_name = attr.rsplit("}", 1)[-1].lower()
            val_str = str(val or "").strip().lower()
            if attr_name.startswith("on"):
                return False, f"SVG 包含禁止的事件属性 {attr_name}"
            if "javascript:" in val_str:
                return False, f"SVG 属性 {attr_name} 包含禁止的 javascript: 协议"
            if attr_name in {"href", "xlink:href", "src"} and (
                not val_str.startswith("#")
            ):
                return False, f"SVG 禁止外部链接 {attr_name}"

    if draw_count == 0:
        return False, "SVG 不包含任何可见绘图元素"
    return True, None


@lru_cache(maxsize=1)
def _mermaid_script() -> str:
    path = (
        Path(__file__).resolve().parents[3]
        / "infrastructure/media/mermaid/mermaid-10.9.5.min.js.gz"
    )
    return gzip.decompress(path.read_bytes()).decode()


def render_mermaid(source: str) -> str:
    """Compile with the pinned offline renderer before accepting a diagram."""
    from playwright.sync_api import Error, sync_playwright

    if not source.strip() or len(source) > 12000:
        raise ValueError("Mermaid 内容为空或超过大小限制")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content(
                "<html><head><meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:\"></head><body></body></html>"
            )
            page.add_script_tag(content=_mermaid_script())
            svg = page.evaluate(
                """async source => {
                mermaid.initialize({startOnLoad:false, securityLevel:'strict',
                    deterministicIds:true, deterministicIDSeed:'duxue', htmlLabels:false,
                    flowchart:{htmlLabels:false}, maxTextSize:12000});
                return (await mermaid.render('diagram',source)).svg;
            }""",
                source,
            )
    except Error as exc:
        raise ValueError("Mermaid 图表解析或渲染失败") from exc
    ok, error = verify_svg_diagram(svg)
    if not ok:
        raise ValueError(error)
    return svg


def verify_mermaid_diagram(source: str) -> tuple[bool, str | None]:
    try:
        render_mermaid(source)
    except ValueError as exc:
        return False, str(exc)
    return True, None


class DiagramRenderAndVerifyArgs(TypedDict, total=False):
    format: Required[Literal["svg", "mermaid", "parametric"]]
    source: Required[str]
    title: str


@tool(
    "diagram.render_and_verify",
    domain="infrastructure",
    description="校验并渲染声明式架构图、结构图或分层 SVG，语法或结构错误时返回明确诊断供自修。" + PARAMETRIC_GUIDE,
    timeout_ms=15000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_diagram_render_and_verify(
    args: DiagramRenderAndVerifyArgs, ctx: ToolContext
) -> dict[str, Any]:
    fmt = str(args.get("format") or "svg").lower()
    source = str(args.get("source") or "").strip()
    title = str(args.get("title") or "").strip()
    if fmt == "parametric":
        try:
            source = render_parametric(source)
        except ValueError as exc:
            return {"ok": False, "format": fmt, "error": str(exc)}
        fmt = "svg"
    if fmt == "svg":
        ok, err = verify_svg_diagram(source)
    elif fmt == "mermaid":
        try:
            source = render_mermaid(source)
        except ValueError as exc:
            return {"ok": False, "format": fmt, "error": str(exc)}
        fmt, ok, err = "svg", True, None
    else:
        return {"ok": False, "error": f"不支持的图表格式: {fmt}"}
    if not ok:
        return {"ok": False, "format": fmt, "error": err}
    digest = sha256(f"{fmt}:{source}".encode()).hexdigest()
    return {
        "ok": True,
        "format": fmt,
        "title": title,
        "source": source,
        "content_hash": digest,
    }


def compute_export_cache_key(
    *,
    title: str,
    blocks: list[dict[str, Any]],
    fmt: str,
    scope: list | None = None,
    template_version: str = TEMPLATE_VERSION,
    renderer_version: str = RENDERER_VERSION,
) -> str:
    """Cache key incorporating content, asset refs, template, and renderer version."""
    canonical = json.dumps(
        {
            "title": title,
            "blocks": display_blocks(blocks),
            "format": fmt,
            **({"scope": scope} if scope else {}),
            "template_version": template_version,
            "renderer_version": renderer_version,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


def render_artifact_html(title: str, blocks: list[dict[str, Any]]) -> str:
    """Deterministically compile structured EduArtifact blocks to offline HTML."""
    parts: list[str] = []
    for block in blocks:
        kind = str(block.get("kind") or "text")
        if kind == "write_space":
            parts.append("<div class='write-space'></div>")
        elif kind == "diagram":
            fmt = str(block.get("format") or "svg").lower()
            src = str(block.get("source") or block.get("svg") or "")
            caption = str(block.get("caption") or block.get("title") or "")
            if fmt == "parametric":
                src, fmt = render_parametric(src), "svg"
            if fmt == "svg":
                ok, _ = verify_svg_diagram(src)
                body = (
                    "<img alt='图表' src='data:image/svg+xml;base64,"
                    + base64.b64encode(src.encode()).decode()
                    + "' />"
                    if ok
                    else f"<pre>{html.escape(src)}</pre>"
                )
            else:
                body = render_mermaid(src)
            cap_html = (
                f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
            )
            parts.append(f"<figure class='diagram-block'>{body}{cap_html}</figure>")
        elif kind == "audio_asset":
            media_title = html.escape(str(block.get("title") or "朗读音频"))
            caption = html.escape(str(block.get("caption") or ""))
            parts.append(f"<section><strong>{media_title}</strong><p>{caption}</p></section>")
        elif kind == "video_ref":
            media_title = html.escape(str(block.get("title") or "参考视频"))
            src_url = html.escape(str(block.get("source_url") or ""), quote=True)
            domain = html.escape(str(block.get("source_domain") or ""))
            guide = html.escape(str(block.get("watch_guide") or block.get("caption") or ""))
            link_html = (
                f"<p><a href='{src_url}'>{domain or src_url}</a></p>"
                if src_url.startswith("https://")
                else ""
            )
            guide_html = f"<p>{guide}</p>" if guide else ""
            parts.append(
                f"<section class='card'><strong>参考视频：{media_title}</strong>{guide_html}{link_html}</section>"
            )
        elif kind in {"illustration", "photo", "image_asset"}:
            data_url = str(block.get("data_url") or "")
            caption = str(block.get("caption") or "")
            if data_url.startswith("data:image/"):
                img = f"<img src='{html.escape(data_url, quote=True)}' alt='{html.escape(caption, quote=True)}' />"
            else:
                note = str(block.get("note") or "图片素材待生成")
                img = f"<div class='placeholder'>{html.escape(note)}</div>"
            cap_html = (
                f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
            )
            credit = html.escape(str(block.get("source_title") or ""))
            src_url = html.escape(str(block.get("source_url") or ""))
            attribution = (
                f"<small>来源：{credit}"
                + (f"（{src_url}）" if src_url else "")
                + "</small>"
                if kind == "photo" and (credit or src_url)
                else ""
            )
            parts.append(
                f"<figure class='image-block'>{img}{cap_html}{attribution}</figure>"
            )
        elif kind in {"variant_question", "grading_item"}:
            label = html.escape(str(block.get("label") or ""))
            stem = html.escape(str(block.get("stem") or ""))
            answers = block.get("reference_answers") or {}
            if isinstance(answers, dict):
                answers = [
                    str(value) if len(answers) == 1 else f"{part}：{value}"
                    for part, value in answers.items()
                ]
            answer = html.escape("；".join(map(str, answers)))
            lines = [f"<h3>{label}</h3>", f"<p>{stem}</p>"]
            if kind == "grading_item":
                student = html.escape(str(block.get("student_answer") or ""))
                status = html.escape(str(block.get("status") or ""))
                lines.append(f"<p>学生作答：{student} [{status}]</p>")
            if answer:
                lines.append(f"<p class='meta'>参考答案：{answer}</p>")
            if block.get("explanation"):
                lines.append(f"<p>{html.escape(str(block['explanation']))}</p>")
            if block.get("needs_manual_review"):
                lines.append("<p>待人工复核</p>")
            parts.append("<section class='card'>" + "".join(lines) + "</section>")
        else:
            heading = str(block.get("heading") or block.get("title") or "")
            text = str(block.get("text") or block.get("content") or "")
            h_html = f"<h2>{html.escape(heading)}</h2>" if heading else ""
            p_html = "<br/>".join(html.escape(line) for line in text.splitlines())
            parts.append(
                f"<section class='text-block'>{h_html}<p>{p_html}</p></section>"
            )

    safe_title = html.escape(title or "读学文档")
    body_html = "\n".join(parts)
    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
        f"<title>{safe_title}</title>"
        "<style>"
        "@page { size: A4; margin: 16mm; }"
        "body { font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif; "
        "color: #1f2937; line-height: 1.65; max-width: 820px; margin: 0 auto; padding: 24px; background: #ffffff; }"
        "h1 { font-size: 22px; margin: 0 0 16px; border-bottom: 1px solid #e5e7eb; padding-bottom: 10px; }"
        "h2 { font-size: 16px; margin: 18px 0 8px; color: #111827; }"
        "h3 { font-size: 15px; margin: 0 0 6px; }"
        ".write-space { height: 32mm; border-bottom: 1px solid #777; break-before: avoid; break-inside: avoid; }"
        ".text-block { overflow-wrap: anywhere; orphans: 2; widows: 2; }"
        "h1, h2, h3 { break-after: avoid; }"
        ".image-block { break-before: avoid; break-inside: avoid; }"
        ".image-block img { max-height: 130mm; object-fit: contain; }"
        "figure { margin: 16px 0; padding: 14px; border: 1px solid #e5e7eb; border-radius: 10px; background: #fafafa; text-align: center; }"
        "figure svg { max-width: 100%; height: auto; display: block; margin: 0 auto; }"
        "figure img { max-width: 100%; height: auto; border-radius: 6px; }"
        "figcaption { font-size: 12px; color: #6b7280; margin-top: 8px; }"
        ".card { border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 14px; margin: 12px 0; page-break-inside: avoid; }"
        ".meta { font-size: 13px; color: #4b5563; }"
        "pre.dsl { text-align: left; font-size: 12px; background: #f3f4f6; padding: 10px; border-radius: 6px; overflow-x: auto; }"
        ".placeholder { padding: 20px; color: #6b7280; background: #f3f4f6; border-radius: 6px; }"
        "</style></head><body>"
        f"<h1>{safe_title}</h1>{body_html}</body></html>"
    )


def compile_artifact_bytes(
    *,
    title: str,
    blocks: list[dict[str, Any]],
    fmt: str,
    timeout_ms: int = 20000,
) -> tuple[bytes, str]:
    """Compile structured blocks to deterministic bytes and MIME type."""
    blocks = display_blocks(blocks)
    normalized = fmt.lower()
    if normalized == "svg":
        for block in blocks:
            if (
                block.get("kind") == "diagram"
                and str(block.get("format") or "svg").lower() == "svg"
            ):
                src = str(block.get("source") or block.get("svg") or "")
                ok, err = verify_svg_diagram(src)
                if ok:
                    return src.encode("utf-8"), "image/svg+xml"
                raise ValueError(f"SVG 校验失败: {err}")
        raise ValueError("当前产物不包含可导出的 SVG 图表")

    if normalized == "pptx":
        from app.application.tools.atomic.office_export import (
            compile_artifact_pptx,
        )

        return compile_artifact_pptx(title=title, blocks=blocks)
    if normalized == "docx":
        from app.application.tools.atomic.office_export import (
            compile_artifact_docx,
        )

        return compile_artifact_docx(title=title, blocks=blocks)

    if normalized not in {"pdf", "png"}:
        raise ValueError(f"不支持的导出格式: {fmt}")

    if (
        normalized == "png"
        and len(blocks) == 1
        and blocks[0].get("kind") in {"image_asset", "illustration", "photo"}
        and blocks[0].get("direct_image_export") is True
    ):
        data_url = str(blocks[0].get("data_url") or "")
        if data_url.startswith("data:image/"):
            encoded = data_url.partition(",")[2]
            raw_bytes = base64.b64decode(encoded, validate=True)
            if raw_bytes.startswith(b"\x89PNG"):
                return raw_bytes, "image/png"
            import io

            from PIL import Image

            with Image.open(io.BytesIO(raw_bytes)) as img:
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                return buf.getvalue(), "image/png"

    document_html = render_artifact_html(title, blocks)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                java_script_enabled=False,
                service_workers="block",
                viewport={"width": 1024, "height": 1440},
            )
            page = context.new_page()
            # Block all external network access inside export renderer.
            page.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if route.request.url.startswith(("data:", "about:"))
                    else route.abort()
                ),
            )
            page.set_content(document_html, wait_until="load", timeout=timeout_ms)
            if normalized == "pdf":
                data = page.pdf(format="A4", print_background=True)
                if not data.startswith(b"%PDF-"):
                    raise RuntimeError("PDF 导出校验失败：文件头无效")
                return data, "application/pdf"
            data = page.screenshot(full_page=True, type="png")
            if not data.startswith(b"\x89PNG"):
                raise RuntimeError("PNG 导出校验失败：文件头无效")
            return data, "image/png"
        finally:
            browser.close()


class ArtifactCompileExportArgs(TypedDict, total=False):
    format: Required[Literal["pdf", "docx", "pptx", "png", "svg"]]
    title: Required[str]
    blocks: Required[list[Any]]


@tool(
    "artifact.compile_export",
    domain="artifact_workspace",
    description="将结构化 EduArtifact 确定性编译导出为可打开的 PDF、DOCX、PPTX、PNG 或 SVG 文件。",
    timeout_ms=30000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_artifact_compile_export(
    args: ArtifactCompileExportArgs, ctx: ToolContext
) -> dict[str, Any]:
    fmt = str(args.get("format") or "pdf").lower()
    title = str(args.get("title") or "读学文档")
    blocks = list(args.get("blocks") or [])
    cache_key = compute_export_cache_key(title=title, blocks=blocks, fmt=fmt)
    compiler = ctx.extras.get("artifact_compiler")
    if callable(compiler):
        raw, media_type = compiler(title=title, blocks=blocks, fmt=fmt)
    else:
        raw, media_type = compile_artifact_bytes(title=title, blocks=blocks, fmt=fmt)
    return {
        "ok": True,
        "format": fmt,
        "media_type": media_type,
        "byte_size": len(raw),
        "cache_key": cache_key,
        "content_base64": base64.b64encode(raw).decode("ascii"),
    }


class MediaGenerateImageArgs(TypedDict, total=False):
    prompt: Required[str]
    size: str


@tool(
    "media.generate_image",
    domain="infrastructure",
    description="生成适龄教育插画或绘本配图。",
    timeout_ms=205000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_media_generate_image(
    args: MediaGenerateImageArgs, ctx: ToolContext
) -> dict[str, Any]:
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        return {
            "status": "invalid",
            "reason": "empty_prompt",
            "message": "生图提示词不能为空",
        }

    delegate = ctx.extras.get("image_generator")
    if callable(delegate):
        result = delegate(args, ctx)
    else:
        from app.application.tools.atomic.image_tools import (
            call_image_model,
        )

        result = call_image_model(
            prompt=prompt,
            size=str(args.get("size") or "1024*1024"),
            idempotency_key=ctx.extras.get("idempotency_key"),
            unavailable_reason="image_provider_not_configured",
            unavailable_message="当前环境未配置百炼/外部生图密钥，无法生成位图图片；可改用矢量结构图或文字卡片。",
        )

    if (
        isinstance(result, dict)
        and result.get("status") == "ok"
        and ctx.extras.get("persist_asset") is True
        and isinstance(result.get("data_url"), str)
        and result["data_url"].startswith("data:image/")
    ):
        raw = base64.b64decode(result["data_url"].split(",", 1)[1], validate=True)
        digest = str(result.get("content_hash") or sha256(raw).hexdigest())
        owner = ctx.actor_id or "guardian"
        asset_key = f"guardian/{owner}/creative/{digest}.png"
        ctx.extras.setdefault("generated_assets", {})[asset_key] = raw
        ctx.extras.setdefault("generated_data_urls", {})[asset_key] = result["data_url"]
        return {
            "status": "ok",
            "asset_key": asset_key,
            "content_hash": digest,
            "byte_size": len(raw),
            "model": result.get("model"),
        }
    return result
