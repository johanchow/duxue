"""Unix-only warm-Chromium HTML sandbox server.

Production isolation (network_mode: none, read_only, cgroups, zero secrets) is
enforced by docker-compose.sandbox.yml. Keeps a single warm Chromium browser on
a dedicated Playwright thread and creates a fresh offline BrowserContext per
request for low-latency, isolated prerun verification.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import socketserver
import threading
from pathlib import Path
from typing import Any

MAX_WIRE_BYTES = 2_400_000
MAX_REQUESTS_BEFORE_RECYCLE = 50
DEFAULT_TIMEOUT_MS = 8000
MAX_CONCURRENT_REQUESTS = 4


def _error_response(message: str, stage: str = "sandbox_error") -> dict[str, Any]:
    return {
        "passed": False,
        "errors": [message],
        "screenshot_data_url": None,
        "text_preview": "",
        "stage": stage,
    }


class WarmChromiumWorker:
    """Single-threaded Playwright owner keeping a warm Chromium process alive."""

    def __init__(self, *, recycle_every: int = MAX_REQUESTS_BEFORE_RECYCLE) -> None:
        self._recycle_every = max(1, recycle_every)
        self._jobs: queue.Queue[tuple[dict[str, Any], queue.Queue[dict[str, Any]]] | None] = queue.Queue(
            maxsize=MAX_CONCURRENT_REQUESTS * 2
        )
        self._thread = threading.Thread(target=self._run_loop, name="html-sandbox-chromium", daemon=True)
        self._started = False
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if not self._started:
                self._started = True
                self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started = False
        self._jobs.put(None)
        self._thread.join(timeout=5.0)

    def evaluate(self, request: dict[str, Any], *, timeout_seconds: float = 12.0) -> dict[str, Any]:
        self.start()
        reply_q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        try:
            self._jobs.put((request, reply_q), timeout=1.0)
        except queue.Full:
            return _error_response("沙箱并发已满，请稍后重试", stage="resource_limit")
        try:
            return reply_q.get(timeout=timeout_seconds)
        except queue.Empty:
            return _error_response("沙箱预运行超时", stage="timeout")

    def _run_loop(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = None
            handled = 0

            def ensure_browser():
                nonlocal browser, handled
                if browser is None or not browser.is_connected() or handled >= self._recycle_every:
                    if browser is not None:
                        try:
                            browser.close()
                        except Exception:
                            pass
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
                    handled = 0
                return browser

            try:
                while True:
                    item = self._jobs.get()
                    if item is None:
                        break
                    req, reply_q = item
                    try:
                        b = ensure_browser()
                        res = self._execute_in_browser(b, req)
                        handled += 1
                    except Exception as exc:  # noqa: BLE001
                        res = _error_response(f"沙箱预运行异常: {exc}", stage="browser_prerun")
                        if browser is not None:
                            try:
                                browser.close()
                            except Exception:
                                pass
                            browser = None
                    reply_q.put(res)
            finally:
                if browser is not None:
                    try:
                        browser.close()
                    except Exception:
                        pass

    @staticmethod
    def _execute_in_browser(browser: Any, req: dict[str, Any]) -> dict[str, Any]:
        assembled_html = str(req.get("assembled_html") or "")
        if not assembled_html.strip():
            return _error_response("HTML 文档为空", stage="invalid_input")
        timeout_ms = min(max(int(req.get("timeout_ms") or DEFAULT_TIMEOUT_MS), 1000), 15000)
        capture_screenshot = bool(req.get("capture_screenshot", True))

        errors: list[str] = []
        screenshot_url: str | None = None
        text_preview = ""

        context = browser.new_context(
            viewport={"width": 1024, "height": 680},
            java_script_enabled=True,
            offline=True,
        )
        try:
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.on("pageerror", lambda exc: errors.append(f"JS 运行错误: {exc}"))
            page.on(
                "console",
                lambda msg: errors.append(f"Console 错误: {msg.text}") if msg.type == "error" else None,
            )
            page.set_content(assembled_html, wait_until="load", timeout=timeout_ms)
            page.wait_for_timeout(320)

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
            context.close()

        if errors:
            return {
                "passed": False,
                "errors": errors[:8],
                "screenshot_data_url": None,
                "text_preview": text_preview,
                "stage": "browser_prerun",
            }
        return {
            "passed": True,
            "errors": [],
            "screenshot_data_url": screenshot_url,
            "text_preview": text_preview,
            "stage": "ok",
        }


class _SandboxHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(15.0)
        try:
            raw = self.rfile.readline(MAX_WIRE_BYTES + 1)
            if not raw:
                return
            if len(raw) > MAX_WIRE_BYTES or not raw.endswith(b"\n"):
                result = _error_response("请求超出长度限制或格式错误", stage="invalid_input")
            else:
                req = json.loads(raw)
                result = self.server.worker.evaluate(req)  # type: ignore[attr-defined]
            self.wfile.write(json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n")
        except (ValueError, OSError):
            return


class HtmlSandboxServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, address: str, *, worker: WarmChromiumWorker | None = None) -> None:
        self.slots = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)
        self.worker = worker or WarmChromiumWorker()
        self.worker.start()
        super().__init__(address, _SandboxHandler)
        os.chmod(address, 0o666)

    def process_request(self, request, client_address) -> None:
        if not self.slots.acquire(blocking=False):
            try:
                request.settimeout(0.2)
                request.sendall(
                    json.dumps(_error_response("沙箱并发已满", stage="resource_limit")).encode("utf-8") + b"\n"
                )
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def server_close(self) -> None:
        try:
            self.worker.stop()
        finally:
            super().server_close()


if __name__ == "__main__":
    socket_path = os.environ.get("HTML_SANDBOX_SOCKET", "/run/html-sandbox/sandbox.sock")
    Path(socket_path).parent.mkdir(parents=True, exist_ok=True)
    Path(socket_path).unlink(missing_ok=True)
    with HtmlSandboxServer(socket_path) as server:
        server.serve_forever()
