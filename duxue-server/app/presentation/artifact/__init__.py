"""Presentation of immutable artifact sources. No user-supplied CSS or theme paths."""

import re
from collections.abc import Sequence
from html import escape
from html.parser import HTMLParser
from pathlib import Path

from app.infrastructure.media.html_sandbox import assemble_sandbox_html

_STYLES = Path(__file__).with_name("styles")
_THEME = (_STYLES / "themes/light.css").read_text(encoding="utf-8")
_CSS = _THEME + (_STYLES / "base.css").read_text(encoding="utf-8")
_COLORS = dict(re.findall(r"(--dx-[a-z-]+):\s*(#[0-9a-fA-F]{6});", _THEME))
_VAR = re.compile(r"var\(\s*(--dx-[a-z-]+)\s*(?:,\s*#[\da-fA-F]{3,8}\s*)?\)")


def stage_styles(source: str) -> str:
    """Leave existing, unthemed stages byte-identical for approval replay."""
    return _CSS if any(k in source for k in ("--dx-", "dx-stage", "dx-card")) else ""


class _DeliveryMarkup(HTMLParser):
    """Remove author checks only from actual start tags. Leave scripts and text intact."""

    def __init__(self, source):
        super().__init__()
        self.offsets = [0, *(m.end() for m in re.finditer("\n", source))]
        self.edits = []
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        if not {"data-dx-checks", "data-dx-path"}.intersection(dict(attrs)):
            return
        line, col = self.getpos()
        start = self.offsets[line - 1] + col
        raw = self.get_starttag_text()
        clean = "".join(
            f" {name}" if value is None else f' {name}="{escape(value)}"'
            for name, value in attrs if name not in {"data-dx-checks", "data-dx-path"}
        )
        end = "/>" if raw.endswith("/>") else ">"
        self.edits.append((start, start + len(raw), f"<{tag}{clean}{end}"))


def render_stage(
    source: str, runtime_libs: Sequence[str] | None, *, guardian_view: bool
) -> str:
    if "data-dx-checks" in source.lower() or "data-dx-path" in source.lower():
        for start, end, clean in reversed(_DeliveryMarkup(source).edits):
            source = source[:start] + clean + source[end:]
    return assemble_sandbox_html(
        source,
        runtime_libs,
        guardian_view=guardian_view,
        stylesheet=stage_styles(source),
    )


def resolve_svg(source: str) -> str:
    """Resolve paint tokens for standalone images without changing visible labels."""
    if "--dx-" not in source:
        return source

    def paint(match: re.Match[str]) -> str:
        return _VAR.sub(lambda m: _COLORS.get(m[1], m[0]), match[0])

    return re.sub(
        r"""\b(?:fill|stroke|color|stop-color|flood-color|style)\s*=\s*(?:"[^"]*"|'[^']*')|<style\b[^>]*>.*?</style>""",
        paint,
        source,
        flags=re.DOTALL,
    )


def display_blocks(blocks: list[dict]) -> list[dict]:
    result = []
    for block in blocks:
        if (
            block.get("kind") == "diagram"
            and (block.get("format") or "svg").lower() == "svg"
        ):
            key = "source" if block.get("source") else "svg"
            if isinstance(block.get(key), str):
                block = {**block, key: resolve_svg(block[key])}
        result.append(block)
    return result


def present_document(doc: dict) -> dict:
    return {**doc, "blocks": display_blocks(doc["blocks"])} if "blocks" in doc else doc
