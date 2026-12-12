"""Stable HTML anchor injection and exact source-span localized editing.

Design goals (see docs/technical/topic-mathstage-interactive.md §6.2):
1. Inject deterministic `data-duxue-block-id` / `data-duxue-node-id` anchors into raw HTML
   using exact source offsets without re-serializing unrelated markup.
2. Locate exact raw source character spans `[outer_start, outer_end)` and `[inner_start, inner_end)`
   for any anchor ID so localized edits guarantee byte-for-byte zero diff outside the target span.
3. Enforce strict write boundaries for `replace_text`, `replace_formula`, and `replace_block_html`
   (forbidding `<script>`, `<style>`, inline `on*` handlers, `javascript:` URIs, and unbalanced tags).
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})

_BLOCK_TAGS = frozenset({"section", "article", "header", "footer", "aside", "figure"})
_BLOCK_HINT_RE = re.compile(r"\b(step|card|stage|panel|scene|problem|question|solution|summary|box|block)\b", re.I)

_LEAF_TEXT_TAGS = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "figcaption"})
_FORMULA_HINT_RE = re.compile(r"\b(formula|math|katex|equation|eq)\b", re.I)

_FORBIDDEN_FRAGMENT_RE = re.compile(
    r"<\s*(?:script|style|iframe|object|embed|link)\b|\bon[a-z]+\s*=|javascript\s*:",
    re.I,
)
_FORBIDDEN_CSS_RE = re.compile(
    r"</\s*style|<\s*script|@import\b|expression\s*\(|javascript\s*:|url\s*\(\s*['\"]?\s*https?:",
    re.I,
)
_ROOT_CSS_RE = re.compile(r":root\s*\{[^}]{1,2000}\}", re.S)
_STYLE_OVERRIDE_RE = re.compile(
    r"<style\b[^>]*\bdata-duxue-theme-override\s*=\s*['\"]1['\"][^>]*>.*?</style>",
    re.I | re.S,
)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_ANCHOR_ID_RE = re.compile(r"^(?:blk|node)-[a-zA-Z0-9_-]{1,48}$")


@dataclass(frozen=True)
class AnchorSpan:
    anchor_id: str
    block_id: str | None
    kind: str  # "text" | "formula" | "svg" | "block"
    tag: str
    outer_start: int
    outer_end: int
    inner_start: int
    inner_end: int
    outer_html: str
    inner_html: str
    text_content: str


@dataclass(frozen=True)
class RevisionPlan:
    """Orthogonal Stage-1 revision plan separating Target, Operation, and WriteBoundary."""

    target_scope: str  # "node" | "block" | "multi_block" | "global"
    target_anchor_ids: tuple[str, ...]
    target_status: str  # "resolved" | "ambiguous" | "not_found"
    operation: str  # "replace_text" | "replace_formula" | "update_css" | "insert_after_block" | "replace_block_html" | "update_block_and_script"
    intent_status: str  # "clear" | "needs_clarification"
    clarification_question: str = ""


def _line_offsets(source: str) -> list[int]:
    """Return 0-based character offset of each 1-based line start."""
    offsets = [0]
    pos = 0
    for line in source.splitlines(keepends=True):
        pos += len(line)
        offsets.append(pos)
    return offsets


def _pos_to_index(line_offsets: list[int], line: int, col: int) -> int:
    idx = line - 1
    if idx < 0:
        return 0
    if idx >= len(line_offsets):
        return line_offsets[-1]
    return line_offsets[idx] + col


def _strip_text(raw_html: str) -> str:
    text = html_lib.unescape(_TAG_STRIP_RE.sub(" ", raw_html))
    return _WS_RE.sub(" ", text).strip()


def _attr_map(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
    return {k.lower(): (v or "") for k, v in attrs}


def _classify_node_kind(tag: str, attrs: dict[str, str], in_svg: bool) -> str | None:
    if in_svg and tag == "text":
        return "svg"
    cls_and_id = f"{attrs.get('class', '')} {attrs.get('id', '')}"
    if "data-formula" in attrs or _FORMULA_HINT_RE.search(cls_and_id):
        if tag in {"div", "span", "p", "section"}:
            return "formula"
    if tag in _LEAF_TEXT_TAGS:
        return "text"
    return None


def _is_semantic_block(tag: str, attrs: dict[str, str], body_depth: int) -> bool:
    if body_depth <= 0:
        return False
    if tag in _BLOCK_TAGS:
        return True
    if tag in {"div", "main"}:
        cls_and_id = f"{attrs.get('class', '')} {attrs.get('id', '')}"
        if "data-step" in attrs or _BLOCK_HINT_RE.search(cls_and_id):
            return True
    return False


class _SpanIndexer(HTMLParser):
    """Parse HTML while tracking exact raw-source character offsets for all open/close tags."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self.source = source
        self.line_offsets = _line_offsets(source)
        self.stack: list[dict[str, Any]] = []
        self.elements: list[dict[str, Any]] = []
        self.in_body = False
        self.body_depth = 0
        self.svg_depth = 0
        self.skip_depth = 0  # inside <script> or <style>

    def _current_offset(self) -> int:
        line, col = self.getpos()
        return _pos_to_index(self.line_offsets, line, col)

    def _starttag_end(self, start: int) -> int:
        raw = self.get_starttag_text() or ""
        return start + len(raw)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        start = self._current_offset()
        end_open = self._starttag_end(start)
        amap = _attr_map(attrs)

        if tag_l == "body":
            self.in_body = True
        elif self.in_body:
            self.body_depth += 1

        if tag_l == "svg":
            self.svg_depth += 1
        if tag_l in {"script", "style"}:
            self.skip_depth += 1

        # Enclosing block_id from ancestor stack
        enclosing_block: str | None = amap.get("data-duxue-block-id") or None
        if not enclosing_block:
            for anc in reversed(self.stack):
                if anc.get("block_id"):
                    enclosing_block = anc["block_id"]
                    break

        entry = {
            "tag": tag_l,
            "attrs": amap,
            "outer_start": start,
            "inner_start": end_open,
            "inner_end": end_open,
            "outer_end": end_open,
            "block_id": enclosing_block,
            "in_body": self.in_body and tag_l != "body",
            "body_depth": self.body_depth,
            "in_svg": self.svg_depth > 0 and tag_l != "svg",
            "skipped": self.skip_depth > 0 or tag_l in {"script", "style"},
            "void": tag_l in _VOID_TAGS,
        }
        if tag_l in _VOID_TAGS:
            self.elements.append(entry)
            if self.in_body and tag_l != "body":
                self.body_depth = max(0, self.body_depth - 1)
        else:
            self.stack.append(entry)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        start = self._current_offset()
        end_open = self._starttag_end(start)
        amap = _attr_map(attrs)
        enclosing_block: str | None = amap.get("data-duxue-block-id") or None
        if not enclosing_block:
            for anc in reversed(self.stack):
                if anc.get("block_id"):
                    enclosing_block = anc["block_id"]
                    break
        self.elements.append({
            "tag": tag_l,
            "attrs": amap,
            "outer_start": start,
            "inner_start": end_open,
            "inner_end": end_open,
            "outer_end": end_open,
            "block_id": enclosing_block,
            "in_body": self.in_body and tag_l != "body",
            "body_depth": self.body_depth + (1 if self.in_body else 0),
            "in_svg": self.svg_depth > 0,
            "skipped": self.skip_depth > 0 or tag_l in {"script", "style"},
            "void": True,
        })

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        close_start = self._current_offset()
        close_gt = self.source.find(">", close_start)
        close_end = close_gt + 1 if close_gt != -1 else close_start + len(tag_l) + 3

        # Pop matching tag from stack
        match_idx = -1
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx]["tag"] == tag_l:
                match_idx = idx
                break
        if match_idx != -1:
            while len(self.stack) - 1 >= match_idx:
                entry = self.stack.pop()
                if entry["tag"] == tag_l:
                    entry["inner_end"] = close_start
                    entry["outer_end"] = close_end
                else:
                    entry["inner_end"] = close_start
                    entry["outer_end"] = close_start
                self.elements.append(entry)
                if entry["tag"] == "svg":
                    self.svg_depth = max(0, self.svg_depth - 1)
                if entry["tag"] in {"script", "style"}:
                    self.skip_depth = max(0, self.skip_depth - 1)
                if entry["tag"] == "body":
                    self.in_body = False
                    self.body_depth = 0
                elif self.in_body:
                    self.body_depth = max(0, self.body_depth - 1)


def inject_courseware_anchors(html_document: str) -> str:
    """Idempotently inject `data-duxue-block-id` and `data-duxue-node-id` at exact tag offsets.

    Existing anchor attributes are preserved; unrelated whitespace, quotes, and scripts are untouched.
    """
    if not html_document or not html_document.strip():
        return html_document

    indexer = _SpanIndexer(html_document)
    indexer.feed(html_document)
    indexer.close()

    existing_blocks: set[str] = set()
    existing_nodes: set[str] = set()
    for el in indexer.elements:
        bid = el["attrs"].get("data-duxue-block-id")
        if bid:
            existing_blocks.add(bid)
        nid = el["attrs"].get("data-duxue-node-id")
        if nid:
            existing_nodes.add(nid)

    next_blk = 1
    next_node = 1

    def _alloc_blk() -> str:
        nonlocal next_blk
        while f"blk-{next_blk}" in existing_blocks:
            next_blk += 1
        val = f"blk-{next_blk}"
        existing_blocks.add(val)
        next_blk += 1
        return val

    def _alloc_node() -> str:
        nonlocal next_node
        while f"node-{next_node}" in existing_nodes:
            next_node += 1
        val = f"node-{next_node}"
        existing_nodes.add(val)
        next_node += 1
        return val

    # Sort elements in document order (by outer_start)
    ordered = sorted(indexer.elements, key=lambda e: e["outer_start"])
    insertions: list[tuple[int, str]] = []

    for el in ordered:
        if not el["in_body"] or el["skipped"] or el["void"]:
            continue
        tag = el["tag"]
        attrs = el["attrs"]
        tag_insert_pos = el["outer_start"] + 1 + len(tag)
        if tag_insert_pos > len(html_document):
            continue

        added_attrs: list[str] = []
        if not attrs.get("data-duxue-block-id") and _is_semantic_block(tag, attrs, el["body_depth"]):
            added_attrs.append(f' data-duxue-block-id="{_alloc_blk()}"')

        node_kind = _classify_node_kind(tag, attrs, el["in_svg"])
        if not attrs.get("data-duxue-node-id") and node_kind is not None:
            inner = html_document[el["inner_start"]:el["inner_end"]]
            if _strip_text(inner):
                added_attrs.append(f' data-duxue-node-id="{_alloc_node()}"')

        if added_attrs:
            insertions.append((tag_insert_pos, "".join(added_attrs)))

    if not insertions:
        return html_document

    # Apply insertions in reverse order so earlier offsets stay valid
    out = html_document
    for pos, snippet in sorted(insertions, key=lambda x: x[0], reverse=True):
        out = out[:pos] + snippet + out[pos:]
    return out


def find_anchor_span(html_document: str, *, anchor_id: str) -> AnchorSpan | None:
    """Locate exact raw source character spans for a `data-duxue-node-id` or `data-duxue-block-id`."""
    if not html_document or not anchor_id or not _ANCHOR_ID_RE.match(anchor_id):
        return None

    indexer = _SpanIndexer(html_document)
    indexer.feed(html_document)
    indexer.close()

    for el in indexer.elements:
        attrs = el["attrs"]
        if attrs.get("data-duxue-node-id") == anchor_id or attrs.get("data-duxue-block-id") == anchor_id:
            outer_start, outer_end = el["outer_start"], el["outer_end"]
            inner_start, inner_end = el["inner_start"], el["inner_end"]
            outer_html = html_document[outer_start:outer_end]
            inner_html = html_document[inner_start:inner_end]
            node_kind = _classify_node_kind(el["tag"], attrs, el["in_svg"])
            kind = node_kind if attrs.get("data-duxue-node-id") == anchor_id and node_kind else "block"
            block_id = attrs.get("data-duxue-block-id") or el.get("block_id")
            return AnchorSpan(
                anchor_id=anchor_id,
                block_id=block_id,
                kind=kind,
                tag=el["tag"],
                outer_start=outer_start,
                outer_end=outer_end,
                inner_start=inner_start,
                inner_end=inner_end,
                outer_html=outer_html,
                inner_html=inner_html,
                text_content=_strip_text(inner_html),
            )
    return None


def build_courseware_outline(html_document: str, *, max_blocks: int = 24) -> list[dict[str, str]]:
    """Build a compact outline of anchored blocks for minimal LLM context."""
    if not html_document:
        return []
    indexer = _SpanIndexer(html_document)
    indexer.feed(html_document)
    indexer.close()
    blocks = [
        el for el in sorted(indexer.elements, key=lambda e: e["outer_start"])
        if el["attrs"].get("data-duxue-block-id")
    ]
    outline: list[dict[str, str]] = []
    for el in blocks[:max_blocks]:
        bid = el["attrs"]["data-duxue-block-id"]
        preview = _strip_text(html_document[el["inner_start"]:el["inner_end"]])[:80]
        outline.append({
            "block_id": bid,
            "tag": el["tag"],
            "preview": preview,
        })
    return outline


def build_node_index(html_document: str, *, max_items: int = 48) -> list[dict[str, str]]:
    """Build a compact block+node index (~1-2KB) for natural-language Target localization."""
    if not html_document:
        return []
    indexer = _SpanIndexer(html_document)
    indexer.feed(html_document)
    indexer.close()
    items: list[dict[str, str]] = []
    for el in sorted(indexer.elements, key=lambda e: e["outer_start"]):
        attrs = el["attrs"]
        bid = attrs.get("data-duxue-block-id")
        nid = attrs.get("data-duxue-node-id")
        dom_id = attrs.get("id")
        is_interactive = el["tag"] in {"button", "input", "select", "canvas", "svg"} and bool(dom_id)
        if not bid and not nid and not is_interactive:
            continue
        preview = _strip_text(html_document[el["inner_start"]:el["inner_end"]])[:64]
        if bid:
            items.append({
                "id": bid,
                "parent_block": bid,
                "kind": "block",
                "tag": el["tag"],
                "preview": preview,
            })
        if nid:
            node_kind = _classify_node_kind(el["tag"], attrs, el["in_svg"]) or "text"
            items.append({
                "id": nid,
                "parent_block": bid or el.get("block_id") or "",
                "kind": node_kind,
                "tag": el["tag"],
                "preview": preview,
            })
        elif is_interactive:
            items.append({
                "id": f"#{dom_id}",
                "parent_block": bid or el.get("block_id") or "",
                "kind": "control",
                "tag": el["tag"],
                "preview": preview,
            })
        if len(items) >= max_items:
            break
    return items


def _has_balanced_tags(fragment: str) -> bool:
    """Verify a localized HTML fragment has cleanly balanced open/close tags."""
    stack: list[str] = []
    unbalanced = False

    class _Checker(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            tl = tag.lower()
            if tl not in _VOID_TAGS:
                stack.append(tl)

        def handle_endtag(self, tag: str) -> None:
            nonlocal unbalanced
            tl = tag.lower()
            if tl in _VOID_TAGS:
                return
            if not stack or stack[-1] != tl:
                unbalanced = True
            else:
                stack.pop()

    checker = _Checker()
    checker.feed(fragment)
    checker.close()
    return not unbalanced and len(stack) == 0


def extract_css_summary(html_document: str, *, max_chars: int = 1200) -> str:
    """Extract compact `:root` CSS variables and existing override block for style-only edits."""
    if not html_document:
        return ""
    parts: list[str] = []
    for m in _ROOT_CSS_RE.finditer(html_document):
        parts.append(m.group(0).strip())
    override = _STYLE_OVERRIDE_RE.search(html_document)
    if override:
        parts.append(override.group(0).strip())
    return "\n".join(parts)[:max_chars]


def _collect_existing_anchor_ids(html_document: str) -> tuple[set[str], set[str]]:
    blocks = set(re.findall(r'data-duxue-block-id\s*=\s*["\']([^"\']+)["\']', html_document))
    nodes = set(re.findall(r'data-duxue-node-id\s*=\s*["\']([^"\']+)["\']', html_document))
    return blocks, nodes


def _inject_fresh_anchors_in_fragment(
    fragment: str,
    *,
    existing_blocks: set[str],
    existing_nodes: set[str],
) -> tuple[str, str]:
    """Ensure an inserted HTML fragment has a fresh non-colliding `data-duxue-block-id` and node IDs."""
    next_blk = 1
    while f"blk-{next_blk}" in existing_blocks:
        next_blk += 1
    root_blk_id = f"blk-{next_blk}"
    existing_blocks.add(root_blk_id)

    # Strip any colliding block/node IDs inside the fragment before assigning fresh ones
    cleaned = re.sub(r'\s+data-duxue-(?:block|node)-id\s*=\s*["\'][^"\']*["\']', "", fragment)
    # Attach root_blk_id to the very first opening tag
    m = re.match(r"(\s*<[a-zA-Z][a-zA-Z0-9-]*)", cleaned)
    if not m:
        raise ValueError("新增块 HTML 必须以合法标签开头")
    with_root = cleaned[:m.end()] + f' data-duxue-block-id="{root_blk_id}"' + cleaned[m.end():]

    # Wrap in minimal body to reuse inject_courseware_anchors for inner nodes, then unwrap
    next_node = 1
    while f"node-{next_node}" in existing_nodes:
        next_node += 1

    # Assign fresh node IDs to leaf text tags inside the fragment
    def _add_node_id(match: re.Match[str]) -> str:
        nonlocal next_node
        while f"node-{next_node}" in existing_nodes:
            next_node += 1
        nid = f"node-{next_node}"
        existing_nodes.add(nid)
        next_node += 1
        return f'{match.group(1)} data-duxue-node-id="{nid}"'

    with_nodes = re.sub(
        r"(<(?:p|h[1-6]|li|blockquote|figcaption)\b)(?![^>]*data-duxue-node-id)",
        _add_node_id,
        with_root,
        flags=re.I,
    )
    return with_nodes, root_blk_id


def apply_localized_anchor_edit(
    html_document: str,
    *,
    anchor_id: str,
    op: str,
    new_text: str | None = None,
    new_formula: str | None = None,
    new_html: str | None = None,
    new_css: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Apply a typed localized edit to the exact raw source span of `anchor_id`.

    Guarantees byte-for-byte zero diff outside the target span.
    Raises ValueError on any safety, anchor, or structural violation.
    """
    outline = build_courseware_outline(html_document)

    if op == "update_css":
        if not isinstance(new_css, str) or not new_css.strip():
            raise ValueError("update_css 缺少有效的 new_css")
        css_body = new_css.strip()
        if _FORBIDDEN_CSS_RE.search(css_body):
            raise ValueError("CSS 补丁包含禁止的标签、外链或脚本表达式")
        style_tag = f'<style data-duxue-theme-override="1">\n{css_body}\n</style>'
        existing_override = _STYLE_OVERRIDE_RE.search(html_document)
        if existing_override:
            updated = (
                html_document[:existing_override.start()]
                + style_tag
                + html_document[existing_override.end():]
            )
        else:
            head_close = re.search(r"</head>", html_document, re.I)
            if head_close:
                updated = (
                    html_document[:head_close.start()]
                    + style_tag
                    + "\n"
                    + html_document[head_close.start():]
                )
            else:
                body_close = re.search(r"</body>", html_document, re.I)
                pos = body_close.start() if body_close else len(html_document)
                updated = html_document[:pos] + "\n" + style_tag + "\n" + html_document[pos:]
        if updated == html_document:
            raise ValueError("CSS 补丁与原样式完全相同，未产生改动")
        return updated, {
            "op": "update_css",
            "anchor_id": anchor_id or "theme",
            "block_id": anchor_id or "theme",
            "kind": "style",
            "new_css": css_body,
            "touched_blocks": [anchor_id] if anchor_id else [],
            "total_blocks": max(len(outline), 1),
        }

    span = find_anchor_span(html_document, anchor_id=anchor_id)
    if span is None:
        raise ValueError(f"未在当前课件中找到锚点 {anchor_id}")

    touched_block = span.block_id or span.anchor_id

    if op == "insert_after_block":
        if not isinstance(new_html, str) or not new_html.strip():
            raise ValueError("insert_after_block 缺少有效的 new_html")
        fragment = new_html.strip()
        if _FORBIDDEN_FRAGMENT_RE.search(fragment):
            raise ValueError("新增块 HTML 禁止包含 script/style/iframe 或内联事件处理器")
        if not _has_balanced_tags(fragment):
            raise ValueError("新增块 HTML 存在未闭合标签")
        # If anchor is an inner node, insert after its enclosing block so DOM structure stays clean
        insert_target = span
        if span.block_id and span.block_id != span.anchor_id:
            blk_span = find_anchor_span(html_document, anchor_id=span.block_id)
            if blk_span is not None:
                insert_target = blk_span
        existing_blocks, existing_nodes = _collect_existing_anchor_ids(html_document)
        anchored_frag, new_blk_id = _inject_fresh_anchors_in_fragment(
            fragment,
            existing_blocks=existing_blocks,
            existing_nodes=existing_nodes,
        )
        updated = (
            html_document[:insert_target.outer_end]
            + "\n"
            + anchored_frag
            + html_document[insert_target.outer_end:]
        )
        return updated, {
            "op": "insert_after_block",
            "anchor_id": new_blk_id,
            "after_anchor_id": insert_target.anchor_id,
            "block_id": new_blk_id,
            "kind": "block",
            "new_text": _strip_text(anchored_frag)[:200],
            "touched_blocks": [new_blk_id],
            "total_blocks": len(outline) + 1,
        }

    if op == "replace_text":
        if not isinstance(new_text, str) or not new_text.strip():
            raise ValueError("replace_text 缺少有效的 new_text")
        cleaned = new_text.strip()
        if cleaned == span.text_content:
            raise ValueError("新文本与原内容完全相同，未产生改动")
        escaped = html_lib.escape(cleaned, quote=False)
        updated = html_document[:span.inner_start] + escaped + html_document[span.inner_end:]
        return updated, {
            "op": "replace_text",
            "anchor_id": span.anchor_id,
            "block_id": touched_block,
            "kind": span.kind,
            "old_text": span.text_content,
            "new_text": cleaned,
            "touched_blocks": [touched_block],
            "total_blocks": max(len(outline), 1),
        }

    if op == "replace_formula":
        raw_formula = new_formula if new_formula is not None else new_text
        if not isinstance(raw_formula, str) or not raw_formula.strip():
            raise ValueError("replace_formula 缺少有效的 new_formula")
        cleaned = raw_formula.strip()
        if cleaned == span.text_content:
            raise ValueError("新公式与原公式完全相同，未产生改动")
        escaped = html_lib.escape(cleaned, quote=False)
        updated = html_document[:span.inner_start] + escaped + html_document[span.inner_end:]
        return updated, {
            "op": "replace_formula",
            "anchor_id": span.anchor_id,
            "block_id": touched_block,
            "kind": "formula",
            "old_formula": span.text_content,
            "new_formula": cleaned,
            "old_text": span.text_content,
            "new_text": cleaned,
            "touched_blocks": [touched_block],
            "total_blocks": max(len(outline), 1),
        }

    if op == "replace_block_html":
        if not isinstance(new_html, str) or not new_html.strip():
            raise ValueError("replace_block_html 缺少有效的 new_html")
        fragment = new_html.strip()
        if _FORBIDDEN_FRAGMENT_RE.search(fragment):
            raise ValueError("局部 HTML 片段禁止包含 script/style/iframe 或内联事件处理器")
        if not _has_balanced_tags(fragment):
            raise ValueError("局部 HTML 片段存在未闭合标签")
        if f'"{anchor_id}"' not in fragment and f"'{anchor_id}'" not in fragment:
            raise ValueError(f"局部 HTML 片段必须保留原锚点标识 {anchor_id}")
        if fragment == span.outer_html:
            raise ValueError("新 HTML 片段与原文完全相同，未产生改动")
        updated = html_document[:span.outer_start] + fragment + html_document[span.outer_end:]
        return updated, {
            "op": "replace_block_html",
            "anchor_id": span.anchor_id,
            "block_id": touched_block,
            "kind": span.kind,
            "old_text": span.text_content,
            "new_text": _strip_text(fragment),
            "touched_blocks": [touched_block],
            "total_blocks": max(len(outline), 1),
        }

    raise ValueError(f"不支持的局部补丁类型: {op}")
