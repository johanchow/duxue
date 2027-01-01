"""SSRF-safe deterministic HTML & PDF web fetcher with lossless pagination."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import re
import socket
import threading
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from lxml import html as lxml_html

from app.infrastructure.net.retrieval_context import (
    RetrievalContext,
    SourceRecord,
    make_source_ref,
    normalize_url,
)

MAX_HTML_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_PDF_PAGES = 30
CACHE_TTL_SECONDS = 900.0
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_SHARED_CACHE_LOCK = threading.Lock()
_SHARED_CACHE: dict[str, tuple[float, SourceRecord]] = {}

_PAYWALL_HINTS = (
    "请先登录",
    "登录后查看",
    "开通vip",
    "开通会员",
    "立即充值",
    "付费下载完整版",
    "vip免费下载",
)
_NOISE_TAGS = {"script", "style", "noscript", "svg", "iframe", "nav", "footer", "aside", "form"}
_BLOCK_TAGS = {"p", "div", "section", "article", "li", "blockquote", "pre", "br", "hr"}


def _https_url(value: str) -> httpx.URL | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url = httpx.URL(value.strip())
        if url.scheme in {"http", "https"} and url.host and not url.userinfo and url.port is None:
            return url
    except httpx.InvalidURL:
        pass
    return None


async def _download_public(url: str, *, timeout: float) -> tuple[str, str, bytes, int]:
    """Download a public HTTP(S) resource with DNS-level SSRF checks on every redirect."""
    current = url
    for _ in range(4):
        target = _https_url(current)
        if target is None:
            raise ValueError("invalid_url")
        host = target.raw_host.decode("ascii")
        port = 443 if target.scheme == "https" else 80
        addresses = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
        ips = [ipaddress.ip_address(row[4][0]) for row in addresses]
        if not ips or any(
            not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_private or ip.is_loopback
            for ip in ips
        ):
            raise ValueError("non_public_destination")
        ip_str = str(ips[0])
        connect_url = target.copy_with(host=ip_str)
        headers = {
            "Host": target.netloc.decode("ascii"),
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        extensions = {"sni_hostname": host} if target.scheme == "https" else {}
        async with httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)),
        ) as client, client.stream(
            "GET", connect_url, headers=headers, extensions=extensions
        ) as response:
            if response.is_redirect and response.headers.get("location"):
                current = urljoin(str(target), response.headers["location"])
                continue
            status = response.status_code
            ctype = (response.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
            if status in (401, 403):
                return str(target), ctype, b"", status
            if status >= 400:
                return str(target), ctype, b"", status
            max_bytes = MAX_PDF_BYTES if "pdf" in ctype or str(target).lower().endswith(".pdf") else MAX_HTML_BYTES
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise ValueError("oversized_response")
            return str(target), ctype, bytes(data), status
    raise ValueError("too_many_redirects")


def _preserve_formulas_and_parse(raw_html: str) -> tuple[str, str, list[dict[str, str]]]:
    """Deterministically extract clean text + preserved TeX formulas + tables + outbound links."""
    # Preserve MathJax <script type="math/tex">...</script> before stripping scripts.
    formula_map: dict[str, str] = {}

    def _stash_tex(match: re.Match[str]) -> str:
        tex = match.group(2).strip()
        if not tex:
            return ""
        is_display = "display" in (match.group(1) or "").lower()
        token = f"__DUXUE_TEX_{len(formula_map)}__"
        formula_map[token] = f"$${tex}$$" if is_display else f"${tex}$"
        return f"<span>{token}</span>"

    pre = re.sub(
        r'<script[^>]*type=["\']math/tex([^"\']*)["\'][^>]*>(.*?)</script>',
        _stash_tex,
        raw_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    try:
        doc = lxml_html.fromstring(pre)
    except Exception:  # noqa: BLE001
        return "", "", []

    title = ""
    title_nodes = doc.xpath("//title/text()")
    if title_nodes:
        title = re.sub(r"\s+", " ", str(title_nodes[0])).strip()[:250]

    # Preserve data-latex / KaTeX annotation[encoding="application/x-tex"].
    for elem in doc.xpath("//*[@data-latex]"):
        tex = (elem.get("data-latex") or "").strip()
        if tex:
            token = f"__DUXUE_TEX_{len(formula_map)}__"
            formula_map[token] = f"${tex}$"
            elem.text = token
            for child in list(elem):
                elem.remove(child)
    for ann in doc.xpath('//annotation[@encoding="application/x-tex"]'):
        tex = (ann.text_content() or "").strip()
        if tex and ann.getparent() is not None:
            token = f"__DUXUE_TEX_{len(formula_map)}__"
            formula_map[token] = f"${tex}$"
            parent = ann.getparent()
            parent.text = token
            for child in list(parent):
                parent.remove(child)

    # Collect outbound links before stripping nav (prefer links with informative text).
    links: list[dict[str, str]] = []
    seen_hrefs: set[str] = set()
    for a in doc.xpath("//a[@href]"):
        href = (a.get("href") or "").strip()
        label = re.sub(r"\s+", " ", (a.text_content() or "")).strip()[:120]
        if not href or href.startswith(("#", "javascript:", "mailto:")) or len(label) < 4:
            continue
        if href in seen_hrefs:
            continue
        seen_hrefs.add(href)
        links.append({"text": label, "url": href})
        if len(links) >= 24:
            break

    # Remove noise elements.
    for tag in _NOISE_TAGS:
        for node in doc.xpath(f"//{tag}"):
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)

    # Choose main content container when available.
    candidates = doc.xpath("//article | //main | //*[@id='content' or @id='article' or contains(@class,'article') or contains(@class,'content')]")
    root = doc.find("body")
    if root is None:
        root = doc
    best = root
    best_len = 0
    for cand in candidates:
        clen = len(re.sub(r"\s+", "", cand.text_content() or ""))
        if clen > best_len and clen >= 200:
            best = cand
            best_len = clen

    lines: list[str] = []

    def _emit_table(table_elem) -> None:
        rows = []
        for tr in table_elem.xpath(".//tr"):
            cells = [
                re.sub(r"\s+", " ", (cell.text_content() or "")).strip().replace("|", "\\|")
                for cell in tr.xpath("./th|./td")
            ]
            if any(cells):
                rows.append(cells)
        if not rows:
            return
        cols = max(len(r) for r in rows)
        header = rows[0] + [""] * (cols - len(rows[0]))
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join(["---"] * cols) + " |")
        for r in rows[1:]:
            padded = r + [""] * (cols - len(r))
            lines.append("| " + " | ".join(padded) + " |")
        lines.append("")

    def _walk(node) -> None:
        tag = node.tag.lower() if isinstance(node.tag, str) else ""
        if tag in _NOISE_TAGS:
            return
        if tag == "table":
            _emit_table(node)
            return
        if tag in {"h1", "h2", "h3", "h4"}:
            txt = re.sub(r"\s+", " ", node.text_content() or "").strip()
            if txt:
                level = int(tag[1])
                lines.append(f"{'#' * level} {txt}")
                lines.append("")
            return
        if tag == "img":
            alt = (node.get("alt") or "").strip()[:120]
            src = (node.get("src") or node.get("data-src") or "").strip()
            if src and not src.startswith("data:"):
                lines.append(f"![{alt or '图片'}]({src})")
            return
        if tag == "br":
            lines.append("")
            return
        if tag in {"p", "li"}:
            parts: list[str] = []
            if node.text:
                parts.append(node.text)
            for child in node:
                if not isinstance(child.tag, str):
                    if child.tail:
                        parts.append(child.tail)
                    continue
                ctag = child.tag.lower()
                if ctag == "img":
                    alt = (child.get("alt") or "").strip()[:120]
                    src = (child.get("src") or child.get("data-src") or "").strip()
                    if src and not src.startswith("data:"):
                        parts.append(f"![{alt or '图片'}]({src})")
                elif ctag == "table":
                    if parts:
                        lines.append(re.sub(r"\s+", " ", "".join(parts)).strip())
                        parts.clear()
                    _emit_table(child)
                else:
                    parts.append(child.text_content() or "")
                if child.tail:
                    parts.append(child.tail)
            text = re.sub(r"\s+", " ", "".join(parts)).strip()
            if text:
                prefix = "- " if tag == "li" else ""
                lines.append(f"{prefix}{text}")
            return
        if node.text and node.text.strip():
            lines.append(re.sub(r"\s+", " ", node.text).strip())
        for child in node:
            if not isinstance(child.tag, str):
                if child.tail and child.tail.strip():
                    lines.append(re.sub(r"\s+", " ", child.tail).strip())
                continue
            _walk(child)
            if child.tail and child.tail.strip():
                lines.append(re.sub(r"\s+", " ", child.tail).strip())

    _walk(best)
    cleaned = "\n".join(line for line in lines if line is not None)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    for token, tex in formula_map.items():
        cleaned = cleaned.replace(token, tex)
    return title, cleaned, links


def _extract_pdf(data: bytes) -> tuple[str, dict[str, Any], str]:
    import pymupdf

    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        total_pages = len(doc)
        text_pages: list[int] = []
        scanned_pages: list[int] = []
        chunks: list[str] = []
        for idx in range(min(total_pages, MAX_PDF_PAGES)):
            page = doc[idx]
            txt = (page.get_text("text") or "").strip()
            page_no = idx + 1
            if len(re.sub(r"\s+", "", txt)) >= 30:
                text_pages.append(page_no)
                chunks.append(f"## 第 {page_no} 页\n{txt}")
            else:
                scanned_pages.append(page_no)
        meta = {
            "total_pages": total_pages,
            "extracted_limit": min(total_pages, MAX_PDF_PAGES),
            "text_pages": text_pages,
            "scanned_pages": scanned_pages,
        }
        if not text_pages and scanned_pages:
            return "", meta, "needs_ocr"
        extractability = "full_text" if not scanned_pages else "partial_or_preview"
        return "\n\n".join(chunks), meta, extractability
    finally:
        doc.close()


def _build_overview(record: SourceRecord) -> str:
    headings = [
        line.strip()
        for line in record.content.splitlines()
        if line.strip().startswith("#")
    ][:20]
    head = record.content[:1500]
    tail = record.content[-800:] if record.total_chars > 2500 else ""
    parts = [f"标题：{record.title}"]
    if headings:
        parts.append("目录/小节：\n" + "\n".join(headings))
    parts.append("开头内容：\n" + head)
    if tail:
        parts.append("末尾内容：\n" + tail)
    return "\n\n".join(parts)


def _format_fetch_response(
    record: SourceRecord,
    *,
    mode: str,
    offset: int,
    limit: int,
) -> dict[str, Any]:
    if mode == "overview" and record.total_chars > limit:
        body = _build_overview(record)
        has_more = True
        slice_offset = 0
    else:
        slice_offset = max(0, min(offset, record.total_chars))
        body = record.content[slice_offset : slice_offset + limit]
        has_more = (slice_offset + len(body)) < record.total_chars
    wrapped = (
        f'<external_source url="{record.url}" source_ref="{record.source_ref}">\n'
        f"{body}\n"
        f"</external_source>"
    )
    return {
        "status": "ok" if record.extractability not in ("broken", "restricted") else record.extractability,
        "source_ref": record.source_ref,
        "url": record.url,
        "title": record.title,
        "published_time": record.published_time,
        "content_type": record.content_type,
        "extractability": record.extractability,
        "reason_code": record.reason_code,
        "total_chars": record.total_chars,
        "offset": slice_offset,
        "has_more": has_more,
        "page_meta": record.page_meta,
        "content": wrapped,
        "outbound_links": record.outbound_links[:12],
    }


def _resolve_outbound_links(base_url: str, raw_links: list[dict[str, str]]) -> list[dict[str, str]]:
    base_host = urlsplit(base_url).netloc.lower()
    same_domain: list[dict[str, str]] = []
    other: list[dict[str, str]] = []
    for item in raw_links:
        abs_url = urljoin(base_url, item["url"])
        if not abs_url.startswith(("http://", "https://")) or len(abs_url) > 2048:
            continue
        entry = {"text": item["text"], "url": abs_url}
        if urlsplit(abs_url).netloc.lower() == base_host:
            same_domain.append(entry)
        else:
            other.append(entry)
    return (same_domain + other)[:12]


class WebFetcher:
    """Fetches & caches public web pages / PDFs inside a RetrievalContext."""

    def fetch(
        self,
        *,
        ctx: RetrievalContext,
        url: str | None = None,
        source_ref: str | None = None,
        mode: str = "full",
        offset: int = 0,
        limit: int = 12000,
    ) -> dict[str, Any]:
        # 1. Paginate already-fetched content in current context without spending fetch budget.
        existing: SourceRecord | None = None
        if source_ref:
            existing = ctx.get_by_ref(source_ref)
            if existing is None:
                return {"status": "not_found", "error": "unknown source_ref"}
            if existing.fetched:
                return _format_fetch_response(existing, mode=mode, offset=offset, limit=limit)
            url = existing.url
        if not url:
            return {"status": "invalid_request", "error": "url or source_ref is required"}

        by_url = ctx.get_by_url(url)
        if by_url is not None and by_url.fetched:
            return _format_fetch_response(by_url, mode=mode, offset=offset, limit=limit)

        if not ctx.budget.consume_fetch(1):
            return {"status": "budget_exhausted", "budget": ctx.budget.snapshot()}

        norm = normalize_url(url)
        now_ts = time.monotonic()
        with _SHARED_CACHE_LOCK:
            cached = _SHARED_CACHE.get(norm)
            if cached is not None and (now_ts - cached[0]) < CACHE_TTL_SECONDS:
                rec = cached[1]
                ctx.store_fetched(rec)
                return _format_fetch_response(rec, mode=mode, offset=offset, limit=limit)

        timeout = max(3.0, min(15.0, ctx.budget.remaining_seconds() or 12.0))
        try:
            final_url, ctype, raw_bytes, http_status = asyncio.run(
                asyncio.wait_for(_download_public(url, timeout=timeout), timeout=timeout + 1.0)
            )
        except (TimeoutError, httpx.TimeoutException):
            return {"status": "timeout", "url": url, "extractability": "broken", "reason_code": "timeout"}
        except ValueError as exc:
            return {"status": "denied", "url": url, "extractability": "restricted", "reason_code": str(exc)}
        except httpx.HTTPError:
            return {"status": "unavailable", "url": url, "extractability": "broken", "reason_code": "http_error"}

        ref = existing.source_ref if existing else make_source_ref(final_url)
        if http_status in (401, 403):
            rec = SourceRecord(
                source_ref=ref,
                url=final_url,
                title=existing.title if existing else "",
                published_time=existing.published_time if existing else None,
                extractability="restricted",
                reason_code=f"http_{http_status}",
                fetched=True,
            )
            ctx.store_fetched(rec)
            return _format_fetch_response(rec, mode=mode, offset=offset, limit=limit)
        if http_status >= 400:
            rec = SourceRecord(
                source_ref=ref,
                url=final_url,
                title=existing.title if existing else "",
                published_time=existing.published_time if existing else None,
                extractability="broken",
                reason_code=f"http_{http_status}",
                fetched=True,
            )
            ctx.store_fetched(rec)
            return _format_fetch_response(rec, mode=mode, offset=offset, limit=limit)

        if "pdf" in ctype or final_url.lower().endswith(".pdf"):
            try:
                text, page_meta, extractability = _extract_pdf(raw_bytes)
            except Exception:  # noqa: BLE001
                text, page_meta, extractability = "", None, "broken"
            rec = SourceRecord(
                source_ref=ref,
                url=final_url,
                title=(existing.title if existing and existing.title else final_url.rsplit("/", 1)[-1]),
                published_time=existing.published_time if existing else None,
                content_type="pdf",
                extractability=extractability,
                reason_code="scanned_pdf" if extractability == "needs_ocr" else None,
                content=text,
                total_chars=len(text),
                page_meta=page_meta,
                content_hash=hashlib.sha256(raw_bytes).hexdigest()[:16],
                fetched=True,
            )
        elif "html" in ctype or "xml" in ctype or not ctype or ctype.startswith("text/"):
            decoded = raw_bytes.decode("utf-8", errors="replace")
            title, text, raw_links = _preserve_formulas_and_parse(decoded)
            resolved_links = _resolve_outbound_links(final_url, raw_links)
            lower_text = text.lower()
            reason_code: str | None = None
            if len(raw_bytes) > 20_000 and len(text) < 200:
                extractability = "restricted"
                reason_code = "dynamic_render_required"
            elif any(hint in lower_text for hint in _PAYWALL_HINTS) and len(text) < 1200:
                extractability = "partial_or_preview"
                reason_code = "login_or_paywall"
            elif len(text) < 120:
                extractability = "partial_or_preview"
                reason_code = "short_content"
            else:
                extractability = "full_text"
            rec = SourceRecord(
                source_ref=ref,
                url=final_url,
                title=title or (existing.title if existing else ""),
                published_time=existing.published_time if existing else None,
                content_type="html",
                extractability=extractability,
                reason_code=reason_code,
                content=text,
                total_chars=len(text),
                outbound_links=resolved_links,
                content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
                fetched=True,
            )
        else:
            rec = SourceRecord(
                source_ref=ref,
                url=final_url,
                title=existing.title if existing else "",
                published_time=existing.published_time if existing else None,
                content_type=ctype or "binary",
                extractability="needs_ocr" if ctype.startswith("image/") else "restricted",
                reason_code="unsupported_content_type",
                fetched=True,
            )

        ctx.store_fetched(rec)
        with _SHARED_CACHE_LOCK:
            _SHARED_CACHE[norm] = (now_ts, rec)
        return _format_fetch_response(rec, mode=mode, offset=offset, limit=limit)
