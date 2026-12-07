"""Unix-only warm-Chromium HTML sandbox server.

Production isolation (network_mode: none, read_only, cgroups, zero secrets) is
enforced by docker-compose.sandbox.yml. Keeps a single warm Chromium browser on
a separately killable Playwright process and creates a fresh offline BrowserContext per
request for low-latency, isolated prerun verification.
"""

from __future__ import annotations

import base64
import json
import multiprocessing
import os
import signal
import socketserver
import threading
import time
from pathlib import Path
from typing import Any

MAX_WIRE_BYTES = 4_000_000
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


_READ_CONTROL = "id => window.__MATHSTAGE_CONTROLS__.find(c => c.id === id).readValue()"


def _drag_control(page: Any, target: Any, cid: str, before: Any) -> None:
    target.scroll_into_view_if_needed(timeout=800)
    box = target.bounding_box()
    if not box:
        raise ValueError("拖动目标不可见")
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        double_focus = target.get_attribute("data-double-focus")
        if double_focus and float(double_focus) != before:
            svg = target.locator("xpath=ancestor::*[local-name()='svg'][1]")
            mark = svg.get_by_text("2F", exact=True).first.bounding_box()
            if not mark:
                raise ValueError("缺少 2F 刻度")
            page.mouse.move(mark["x"] + mark["width"] / 2, y, steps=5)
            metrics = page.evaluate(
                "id => window.__MATHSTAGE_CONTROLS__.find(c => c.id === id).readDerivedMetrics()",
                cid,
            )
            if (
                metrics["objectDistance"] != float(double_focus)
                or metrics["imageDistance"] != float(double_focus)
                or not svg.get_by_text("像 (倒立等大实像)", exact=True).is_visible()
            ):
                raise ValueError("物体拖至 2F 后，像距或可见成像结果错误")
        else:
            page.mouse.move(x + 26, y + 18, steps=5)
        if page.evaluate(_READ_CONTROL, cid) == before:
            page.mouse.move(x - 26, y - 18, steps=8)
    finally:
        page.mouse.up()


def _exercise_controls(page: Any, errors: list[str]) -> int:
    from playwright.sync_api import Error as PlaywrightError

    controls = page.evaluate("""() => (window.__MATHSTAGE_CONTROLS__ || [])
        .map(c => ({id: c.id, kind: c.kind, label: c.label, outputSelector: c.outputSelector, initial: c.readValue()}))""")
    required = page.evaluate("() => window.MathStageRequiredControls ?? []")
    if not isinstance(required, list) or not all(
        isinstance(cid, str) for cid in required
    ):
        errors.append("MathStageRequiredControls 须为控件 ID 数组")
        return 0
    missing = set(required) - {c["id"] for c in controls}
    if missing:
        errors.append("缺少课件声明的交互控件: " + ", ".join(sorted(missing)))
        return 0
    primary = [c for c in controls if c["kind"] != "reset_all" and c["id"] in required]
    secondary = [
        c for c in controls if c["kind"] != "reset_all" and c["id"] not in required
    ]
    actions = primary + secondary[: max(0, 6 - len(primary))]
    resets = [c for c in controls if c["kind"] == "reset_all"]
    resets = [c for c in resets if c["id"] in required] or resets[:1]
    tested = 0
    for ctrl in actions + resets:
        cid, kind = ctrl["id"], ctrl["kind"]
        try:
            escaped = page.evaluate("id => CSS.escape(id)", cid)
            target = page.locator(f"[data-ms-control={escaped}]")
            if target.count() != 1:
                raise ValueError("缺少唯一的界面操作目标")
            before = page.evaluate(_READ_CONTROL, cid)
            is_range = target.evaluate("el => el.type === 'range'")
            region = (
                page.locator(ctrl["outputSelector"]) if ctrl["outputSelector"] else page
            )
            mask = [page.locator(".ms-slider-wrap")]
            if is_range:
                target.scroll_into_view_if_needed(timeout=800)
            previous_output = (
                region.screenshot(mask=mask, timeout=900) if is_range else None
            )
            if is_range:
                direction = target.evaluate(
                    "el => Number(el.value) < (Number(el.max)+Number(el.min))/2"
                )
                target.press("End" if direction else "Home", timeout=800)
            elif kind.startswith("drag_") or kind == "slider":
                _drag_control(page, target, cid, before)
            elif kind in {"stepper", "preset_state"}:
                target.locator("button:enabled").first.click(timeout=800)
            else:
                target.click(timeout=800)
            page.evaluate(
                "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
            )
            if kind == "reset_all":
                for other in actions:
                    if page.evaluate(_READ_CONTROL, other["id"]) != other["initial"]:
                        raise ValueError("复位后仍有已修改的控件")
            elif page.evaluate(_READ_CONTROL, cid) == before or (
                is_range
                and region.screenshot(mask=mask, timeout=900) == previous_output
            ):
                raise ValueError("操作后未观察到变化")
            tested += 1
        except (ValueError, PlaywrightError) as exc:
            errors.append(f"交互控件未生效: {ctrl['label']} ({kind}): {exc}")
            break
    return tested


def _browser_process(connection) -> None:
    """Own all Playwright/Chromium descendants in a separately killable session."""
    os.setsid()
    # Read before launching Playwright, so sending a large document cannot wait
    # behind browser startup. Untrusted execution starts only after this read.
    request = connection.recv()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = None
        try:
            while True:
                try:
                    if browser is None or not browser.is_connected():
                        browser = playwright.chromium.launch(
                            headless=True,
                            args=[
                                "--no-sandbox",
                                "--disable-dev-shm-usage",
                                "--use-gl=angle",
                                "--use-angle=swiftshader",
                                "--enable-unsafe-swiftshader",
                            ],
                        )
                    result = WarmChromiumWorker._execute_in_browser(browser, request)
                except Exception as exc:  # noqa: BLE001 - isolate every browser failure from the socket server
                    result = _error_response(
                        f"沙箱预运行异常: {exc}", stage="browser_prerun"
                    )
                    if browser is not None:
                        browser.close()
                        browser = None
                connection.send(result)
                request = connection.recv()
        except (EOFError, BrokenPipeError):
            pass
        finally:
            if browser is not None:
                browser.close()
            connection.close()


class WarmChromiumWorker:
    """Serialize work in a warm child process; kill its entire session on deadline."""

    def __init__(self, *, recycle_every: int = MAX_REQUESTS_BEFORE_RECYCLE) -> None:
        self._recycle_every = max(1, recycle_every)
        self._handled = 0
        self._process = None
        self._connection = None
        self._lock = threading.Lock()

    def start(self) -> None:
        # Lazy spawn avoids inheriting API threads, database handles and model clients.
        pass

    def _discard_process(self) -> None:
        process, self._process = self._process, None
        connection, self._connection = self._connection, None
        if connection is not None:
            connection.close()
        if process is not None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                if process.is_alive():
                    process.kill()
            process.join(timeout=1.0)
            process.close()
        self._handled = 0

    def stop(self) -> None:
        with self._lock:
            self._discard_process()

    def evaluate(
        self, request: dict[str, Any], *, timeout_seconds: float = 12.0
    ) -> dict[str, Any]:
        if not isinstance(request, dict):
            return _error_response("请求必须为对象", stage="invalid_input")
        try:
            timeout_ms = min(
                max(int(request.get("timeout_ms") or DEFAULT_TIMEOUT_MS), 1000), 15000
            )
        except (ValueError, TypeError):
            return _error_response("无效 timeout_ms", stage="invalid_input")
        # One end-to-end deadline covers queueing, cold start, evaluation, screenshot and cleanup.
        deadline = time.monotonic() + min(timeout_seconds, timeout_ms / 1000.0 + 2.0)
        if not self._lock.acquire(
            timeout=max(0, min(1.0, deadline - time.monotonic()))
        ):
            return _error_response("沙箱并发已满，请稍后重试", stage="resource_limit")
        try:
            if self._process is not None and (
                not self._process.is_alive() or self._handled >= self._recycle_every
            ):
                self._discard_process()
            if self._process is None:
                context = multiprocessing.get_context("spawn")
                parent, child = context.Pipe()
                process = context.Process(
                    target=_browser_process, args=(child,), daemon=True
                )
                process.start()
                child.close()
                self._process, self._connection = process, parent
            self._connection.send(request)
            if not self._connection.poll(max(0, deadline - time.monotonic())):
                self._discard_process()
                return _error_response(
                    "沙箱预运行超时，执行进程已回收", stage="timeout"
                )
            result = self._connection.recv()
            self._handled += 1
            return result
        except (EOFError, BrokenPipeError, OSError) as exc:
            self._discard_process()
            return _error_response(f"沙箱执行进程异常: {exc}", stage="browser_prerun")
        finally:
            self._lock.release()

    @staticmethod
    def _execute_in_browser(browser: Any, req: dict[str, Any]) -> dict[str, Any]:
        assembled_html = str(req.get("assembled_html") or "")
        if not assembled_html.strip():
            return _error_response("HTML 文档为空", stage="invalid_input")
        timeout_ms = min(
            max(int(req.get("timeout_ms") or DEFAULT_TIMEOUT_MS), 1000), 15000
        )
        capture_screenshot = bool(req.get("capture_screenshot", True))

        errors: list[str] = []
        screenshot_url: str | None = None
        text_preview = ""

        context = browser.new_context(
            viewport={"width": 1024, "height": 1440},
            java_script_enabled=True,
            offline=True,
        )
        try:
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.on("pageerror", lambda exc: errors.append(f"JS 运行错误: {exc}"))
            page.on(
                "console",
                lambda msg: (
                    errors.append(f"Console 错误: {msg.text}")
                    if msg.type == "error"
                    else None
                ),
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
                screenshot_url = "data:image/jpeg;base64," + base64.b64encode(
                    raw_jpg
                ).decode("ascii")
            interactions_tested = 0
            if not errors:
                interactions_tested = _exercise_controls(page, errors)
        finally:
            context.close()

        if errors:
            return {
                "passed": False,
                "errors": errors[:8],
                "screenshot_data_url": None,
                "text_preview": text_preview,
                "stage": "browser_prerun",
                "interactions_tested": interactions_tested,
            }
        return {
            "passed": True,
            "errors": [],
            "screenshot_data_url": screenshot_url,
            "text_preview": text_preview,
            "stage": "ok",
            "interactions_tested": interactions_tested,
        }


class _SandboxHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(20.0)
        try:
            raw = self.rfile.readline(MAX_WIRE_BYTES + 1)
            if not raw:
                return
            if len(raw) > MAX_WIRE_BYTES or not raw.endswith(b"\n"):
                result = _error_response(
                    "请求超出长度限制或格式错误", stage="invalid_input"
                )
            else:
                req = json.loads(raw)
                result = self.server.worker.evaluate(req)  # type: ignore[attr-defined]
            self.wfile.write(
                json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n"
            )
        except (ValueError, OSError):
            return


class HtmlSandboxServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(
        self, address: str, *, worker: WarmChromiumWorker | None = None
    ) -> None:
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
                    json.dumps(
                        _error_response("沙箱并发已满", stage="resource_limit")
                    ).encode("utf-8")
                    + b"\n"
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
    socket_path = os.environ.get(
        "HTML_SANDBOX_SOCKET", "/run/html-sandbox/sandbox.sock"
    )
    Path(socket_path).parent.mkdir(parents=True, exist_ok=True)
    Path(socket_path).unlink(missing_ok=True)
    with HtmlSandboxServer(socket_path) as server:
        server.serve_forever()
