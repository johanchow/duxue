"""MathStage HTML sandbox: static security gate, offline asset assembly, Playwright prerun, and patcher."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import socket
from typing import Sequence

SUPPORTED_RUNTIME_LIBS: frozenset[str] = frozenset({"katex", "three"})
MAX_RAW_HTML_BYTES = 320_000
_VENDOR_DIR = Path(__file__).resolve().parent / "vendor"

_SANDBOX_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:;"
)

_STATIC_VIOLATION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "禁止加载外部脚本 (external <script src>)",
        re.compile(r"<\s*script\b[^>]*\bsrc\s*=", re.IGNORECASE),
    ),
    (
        "禁止加载外部样式或资源 (external <link href>)",
        re.compile(r"<\s*link\b[^>]*\bhref\s*=\s*['\"]?\s*(https?:|//)", re.IGNORECASE),
    ),
    (
        "禁止 CSS @import 外部地址",
        re.compile(r"@import\s+(?:url\s*\()?['\"]?\s*(https?:|//)", re.IGNORECASE),
    ),
    (
        "禁止网络请求 API (fetch / XMLHttpRequest / WebSocket / EventSource / sendBeacon)",
        re.compile(
            r"\b(?:fetch\s*\(|XMLHttpRequest\b|WebSocket\b|EventSource\b|navigator\.sendBeacon\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "禁止访问宿主窗口或跨框架通信 (window.parent / top / opener)",
        re.compile(r"\b(?:window\.(?:parent|top|opener)|parent\.postMessage|top\.postMessage)\b"),
    ),
    (
        "禁止访问 Cookie 或浏览器持久化存储 (document.cookie / localStorage / sessionStorage / indexedDB)",
        re.compile(r"\b(?:document\.cookie|localStorage|sessionStorage|indexedDB)\b"),
    ),
    (
        "禁止嵌套 iframe / object / embed",
        re.compile(r"<\s*(?:iframe|object|embed)\b", re.IGNORECASE),
    ),
)

_KATEX_FONT_URL_RE = re.compile(r"url\([^)]*fonts/[^)]*\)", re.IGNORECASE)
_KATEX_AUTO_RENDER_INIT = """
(function(){
  function runKaTeX(){
    if (typeof window.renderMathInElement === 'function') {
      window.renderMathInElement(document.body, {
        delimiters: [
          {left: '$$', right: '$$', display: true},
          {left: '\\\\[', right: '\\\\]', display: true},
          {left: '$', right: '$', display: false},
          {left: '\\\\(', right: '\\\\)', display: false}
        ],
        throwOnError: false
      });
    }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', runKaTeX);
  } else {
    runKaTeX();
  }
})();
""".strip()


_MATHSTAGE_BRIDGE_SCRIPT = """
(function(){
  function post(payload){
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage(payload, '*');
      }
    } catch (_) {}
  }
  function emitSize(){
    var root = document.documentElement;
    var body = document.body;
    var h = Math.max(
      body ? body.scrollHeight : 0,
      root ? root.scrollHeight : 0
    );
    if (h > 40) post({ type: 'mathstage:size', height: Math.ceil(h) });
  }
  window.MathStageBridge = Object.freeze({
    ask: function(promptText){
      var text = String(promptText || '').trim();
      if (!text) return;
      post({ type: 'mathstage:prompt', prompt: text.slice(0, 600) });
    },
    resize: emitSize
  });
  window.addEventListener('error', function(e){
    post({ type: 'mathstage:error', message: String((e && e.message) || '脚本运行异常') });
  });
  window.addEventListener('unhandledrejection', function(e){
    var reason = e && e.reason ? (e.reason.message || String(e.reason)) : '异步脚本异常';
    post({ type: 'mathstage:error', message: String(reason) });
  });
  function boot(){
    post({ type: 'mathstage:ready' });
    emitSize();
    if (typeof ResizeObserver === 'function' && document.body) {
      new ResizeObserver(emitSize).observe(document.body);
    }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
""".strip()


@dataclass(frozen=True)
class SandboxPrerunResult:
    passed: bool
    errors: tuple[str, ...] = ()
    screenshot_data_url: str | None = None
    text_preview: str = ""
    stage: str = "ok"


@lru_cache(maxsize=8)
def _load_vendor_text(filename: str) -> str:
    path = _VENDOR_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Offline vendor asset missing: {path}")
    return path.read_text(encoding="utf-8")


def _offline_katex_head_block() -> str:
    css = _KATEX_FONT_URL_RE.sub("local('Times New Roman')", _load_vendor_text("katex.min.css"))
    js = _load_vendor_text("katex.min.js")
    auto_render = _load_vendor_text("auto-render.min.js")
    return (
        f"<style data-mathstage-lib=\"katex\">{css}</style>\n"
        f"<script data-mathstage-lib=\"katex\">{js}</script>\n"
        f"<script data-mathstage-lib=\"katex-auto-render\">{auto_render}</script>\n"
        f"<script data-mathstage-lib=\"katex-init\">{_KATEX_AUTO_RENDER_INIT}</script>"
    )


def _offline_three_head_block() -> str:
    js = _load_vendor_text("three.min.js")
    return f"<script data-mathstage-lib=\"three\">{js}</script>"


def normalize_runtime_libs(libs: Sequence[str] | None) -> tuple[str, ...]:
    if not libs:
        return ()
    seen: list[str] = []
    for item in libs:
        name = str(item or "").strip().lower()
        if name in SUPPORTED_RUNTIME_LIBS and name not in seen:
            seen.append(name)
    return tuple(seen)


def assemble_sandbox_html(html_document: str, runtime_libs: Sequence[str] | None = None) -> str:
    """Inject strict offline CSP, MathStageBridge, and requested local libraries (katex / three)."""
    libs = normalize_runtime_libs(runtime_libs)
    head_parts = [
        f'<meta http-equiv="Content-Security-Policy" content="{_SANDBOX_CSP}">',
        f'<script data-mathstage-lib="bridge">{_MATHSTAGE_BRIDGE_SCRIPT}</script>',
    ]
    if "katex" in libs:
        head_parts.append(_offline_katex_head_block())
    if "three" in libs:
        head_parts.append(_offline_three_head_block())
    injection = "\n".join(head_parts) + "\n"

    doc = html_document.strip()
    head_open = re.search(r"<head\b[^>]*>", doc, re.IGNORECASE)
    if head_open:
        idx = head_open.end()
        return doc[:idx] + "\n" + injection + doc[idx:]
    html_open = re.search(r"<html\b[^>]*>", doc, re.IGNORECASE)
    if html_open:
        idx = html_open.end()
        return doc[:idx] + f"\n<head>\n{injection}</head>\n" + doc[idx:]
    return f"<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"UTF-8\">\n{injection}</head>\n<body>\n{doc}\n</body>\n</html>"


def check_html_static_safety(html_document: str) -> list[str]:
    """Deterministic static safety gate before launching headless browser."""
    if not isinstance(html_document, str) or not html_document.strip():
        return ["HTML 文档为空"]
    encoded_size = len(html_document.encode("utf-8"))
    if encoded_size > MAX_RAW_HTML_BYTES:
        return [f"HTML 文档过大 ({encoded_size} bytes > {MAX_RAW_HTML_BYTES} bytes)"]
    violations: list[str] = []
    for message, pattern in _STATIC_VIOLATION_RULES:
        if pattern.search(html_document):
            violations.append(message)
    return violations


def apply_html_patches(
    html_document: str,
    patches: Sequence[dict[str, str]],
) -> tuple[str, list[str]]:
    """Apply ordered search/replace patches atomically; return (patched_html, errors)."""
    if not patches:
        return html_document, ["补丁列表为空"]
    updated = html_document
    errors: list[str] = []
    for idx, patch in enumerate(patches, start=1):
        search = patch.get("search") if isinstance(patch, dict) else None
        replace = patch.get("replace") if isinstance(patch, dict) else None
        if not isinstance(search, str) or not search:
            errors.append(f"第 {idx} 条补丁缺少有效 search 片段")
            continue
        if not isinstance(replace, str):
            errors.append(f"第 {idx} 条补丁缺少有效 replace 字符串")
            continue
        if search not in updated:
            snippet = search.strip().replace("\n", " ")[:60]
            errors.append(f"第 {idx} 条补丁未命中原文: {snippet!r}")
            continue
        updated = updated.replace(search, replace, 1)
    if errors:
        return html_document, errors
    return updated, []


def _prerun_via_socket(
    socket_path: str,
    assembled_html: str,
    *,
    timeout_ms: int,
    capture_screenshot: bool,
) -> SandboxPrerunResult:
    """Dispatch prerun to the dedicated offline warm-Chromium container over Unix Domain Socket."""
    payload = (
        json.dumps(
            {
                "assembled_html": assembled_html,
                "timeout_ms": timeout_ms,
                "capture_screenshot": capture_screenshot,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        + b"\n"
    )
    timeout_sec = max(timeout_ms / 1000.0 + 4.0, 8.0)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout_sec)
            sock.connect(socket_path)
            sock.sendall(payload)
            chunks: list[bytes] = []
            while True:
                part = sock.recv(65536)
                if not part:
                    break
                chunks.append(part)
                if b"\n" in part:
                    break
        raw = b"".join(chunks).split(b"\n", 1)[0]
        data = json.loads(raw.decode("utf-8"))
        return SandboxPrerunResult(
            passed=bool(data.get("passed")),
            errors=tuple(str(e) for e in (data.get("errors") or ())),
            screenshot_data_url=data.get("screenshot_data_url"),
            text_preview=str(data.get("text_preview") or ""),
            stage=str(data.get("stage") or ("ok" if data.get("passed") else "browser_prerun")),
        )
    except Exception as exc:  # noqa: BLE001
        return SandboxPrerunResult(
            passed=False,
            errors=(f"独立沙箱容器通信异常: {exc}",),
            stage="sandbox_transport",
        )


def prerun_html_sandbox(
    html_document: str,
    *,
    runtime_libs: Sequence[str] | None = None,
    timeout_ms: int = 8000,
    capture_screenshot: bool = True,
    socket_path: str | None = None,
) -> SandboxPrerunResult:
    """Run static safety checks and offline headless Chromium verification (UDS container or local)."""
    violations = check_html_static_safety(html_document)
    if violations:
        return SandboxPrerunResult(passed=False, errors=tuple(violations), stage="static_safety")

    assembled = assemble_sandbox_html(html_document, runtime_libs)
    uds = socket_path if socket_path is not None else os.environ.get("HTML_SANDBOX_SOCKET", "").strip()
    if uds:
        return _prerun_via_socket(
            uds,
            assembled,
            timeout_ms=timeout_ms,
            capture_screenshot=capture_screenshot,
        )

    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    screenshot_url: str | None = None
    text_preview = ""

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--use-gl=angle",
                    "--use-angle=swiftshader",
                    "--enable-unsafe-swiftshader",
                ],
            )
            try:
                context = browser.new_context(
                    viewport={"width": 1024, "height": 680},
                    java_script_enabled=True,
                    offline=True,
                )
                context.route("**/*", lambda route: route.abort())
                page = context.new_page()
                page.on("pageerror", lambda exc: errors.append(f"JS 运行错误: {exc}"))
                page.on(
                    "console",
                    lambda msg: errors.append(f"Console 错误: {msg.text}")
                    if msg.type == "error"
                    else None,
                )
                page.set_content(assembled, wait_until="load", timeout=timeout_ms)
                page.wait_for_timeout(350)

                health = page.evaluate(
                    """() => {
                      const body = document.body;
                      if (!body) return { ok: false, reason: '缺少 document.body', text: '' };
                      const text = (body.innerText || '').trim();
                      const rect = body.getBoundingClientRect();
                      const hasMedia = Array.from(document.querySelectorAll('canvas, svg')).some(el => {
                        const r = el.getBoundingClientRect();
                        return r.width > 8 && r.height > 8;
                      });
                      const ok = (rect.height > 20) && (text.length >= 6 || hasMedia);
                      return { ok, reason: ok ? '' : '页面疑似白屏或无可见内容', text: text.slice(0, 240) };
                    }"""
                )
                text_preview = str(health.get("text") or "")
                if not health.get("ok"):
                    errors.append(str(health.get("reason") or "页面渲染为空"))

                if not errors and capture_screenshot:
                    raw_jpg = page.screenshot(type="jpeg", quality=76, full_page=False)
                    screenshot_url = "data:image/jpeg;base64," + base64.b64encode(raw_jpg).decode("ascii")
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"沙箱预运行异常: {exc}")

    if errors:
        return SandboxPrerunResult(
            passed=False,
            errors=tuple(errors[:8]),
            text_preview=text_preview,
            stage="browser_prerun",
        )
    return SandboxPrerunResult(
        passed=True,
        errors=(),
        screenshot_data_url=screenshot_url,
        text_preview=text_preview,
        stage="ok",
    )
