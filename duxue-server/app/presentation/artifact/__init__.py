"""Presentation of immutable artifact sources. No user-supplied CSS or theme paths."""

import re
from collections.abc import Sequence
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


def render_stage(
    source: str, runtime_libs: Sequence[str] | None, *, guardian_view: bool
) -> str:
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
