"""Integration tests for warm-Chromium HtmlSandboxServer over Unix Domain Socket."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.infrastructure.media.html_sandbox import (
    assemble_sandbox_html,
    prerun_html_sandbox,
)
from html_sandbox_executor.server import HtmlSandboxServer, WarmChromiumWorker


@pytest.mark.parametrize("error", [ProcessLookupError, PermissionError])
@pytest.mark.parametrize("alive", [False, True])
def test_discard_process_recovers_when_process_group_is_unavailable(monkeypatch, error, alive):
    worker = WarmChromiumWorker()
    process = Mock(pid=12345)
    process.is_alive.return_value = alive
    connection = Mock()
    worker._process, worker._connection, worker._handled = process, connection, 7
    monkeypatch.setattr("html_sandbox_executor.server.os.killpg", Mock(side_effect=error))

    worker.stop()

    connection.close.assert_called_once_with()
    assert process.kill.call_count == int(alive)
    process.join.assert_called_once_with(timeout=1.0)
    process.close.assert_called_once_with()
    assert (worker._process, worker._connection, worker._handled) == (None, None, 0)


def test_assemble_injects_mathstage_bridge():
    assembled = assemble_sandbox_html("<!DOCTYPE html><html><head></head><body><h1>Hi</h1></body></html>")
    assert 'data-mathstage-lib="bridge"' in assembled
    assert "window.MathStageBridge" in assembled


def test_warm_chromium_uds_server_handles_multiple_requests_and_errors(monkeypatch):
    sock_path = f"/tmp/dx-sbx-{uuid4().hex[:8]}.sock"
    Path(sock_path).unlink(missing_ok=True)
    server = HtmlSandboxServer(sock_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("HTML_SANDBOX_SOCKET", sock_path)

    try:
        html_ok = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"></head>
        <body>
          <h1>乘法竖式：$23 \\times 14 = 322$</h1>
          <canvas id="c" width="320" height="160"></canvas>
          <script>
            const ctx = document.getElementById('c').getContext('2d');
            ctx.fillStyle = '#2563eb';
            ctx.fillRect(10, 10, 140, 70);
          </script>
        </body></html>"""

        t0 = time.perf_counter()
        res1 = prerun_html_sandbox(html_ok, runtime_libs=["katex"], capture_screenshot=True)
        first_ms = (time.perf_counter() - t0) * 1000
        assert res1.passed is True, f"first UDS prerun failed: {res1.errors}"
        assert res1.screenshot_data_url and res1.screenshot_data_url.startswith("data:image/jpeg;base64,")

        # Second request reuses the warm Chromium instance (should be fast)
        html_3d = """<!DOCTYPE html><html><head><style>#b{width:320px;height:220px;}</style></head>
        <body><h2>3D 立方体</h2><div id="b"></div>
        <script>
          const s = new THREE.Scene();
          const cam = new THREE.PerspectiveCamera(45, 320/220, 0.1, 100);
          cam.position.z = 3;
          const r = new THREE.WebGLRenderer();
          r.setSize(320, 220);
          document.getElementById('b').appendChild(r.domElement);
          s.add(new THREE.Mesh(new THREE.BoxGeometry(1,1,1), new THREE.MeshNormalMaterial()));
          r.render(s, cam);
        </script></body></html>"""

        t1 = time.perf_counter()
        res2 = prerun_html_sandbox(html_3d, runtime_libs=["three"], capture_screenshot=True)
        second_ms = (time.perf_counter() - t1) * 1000
        assert res2.passed is True, f"3D UDS prerun failed: {res2.errors}"
        assert res2.screenshot_data_url is not None
        assert first_ms > 0 and second_ms > 0

        # The action comes from the server, even if the HTML declares no controls.
        action = {"control_id": "width", "kind": "slider", "output_id": "area", "expected_text": "35"}
        missing = prerun_html_sandbox(html_ok, learning_actions=[action], capture_screenshot=False)
        assert not missing.passed and any("width" in err for err in missing.errors)
        linked = """<h1>面积演示</h1><div id="sl"></div><output id="area"></output><script>
        const r = MathStageReactive, s = r.createStore({a:4});
        r.slider('#sl',s,'a',{id:'width',min:4,max:6});
        s.subscribe(v => area.textContent=String((v.a+8)*5/2));</script>"""
        checked = prerun_html_sandbox(linked, runtime_libs=["reactive"], learning_actions=[action],
                                      capture_screenshot=False)
        assert checked.passed, checked.errors

        # Broken JS should be caught cleanly without crashing the warm browser
        html_broken = "<!DOCTYPE html><html><body><h1>Oops</h1><script>explodeNow();</script></body></html>"
        res3 = prerun_html_sandbox(html_broken, capture_screenshot=False)
        assert res3.passed is False
        assert any("explodeNow" in e for e in res3.errors)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)
        Path(sock_path).unlink(missing_ok=True)


def test_hung_script_has_a_wall_clock_deadline_and_next_request_recovers():
    worker = WarmChromiumWorker()
    try:
        started = time.monotonic()
        result = worker.evaluate({
            "assembled_html": "<h1>卡死测试</h1><script>setTimeout(() => { while(true) {} }, 20)</script>",
            "timeout_ms": 1000, "capture_screenshot": False,
        }, timeout_seconds=2.0)
        assert result["passed"] is False
        assert time.monotonic() - started < 5
        recovered = worker.evaluate({
            "assembled_html": "<h1>故障后正常请求</h1>", "timeout_ms": 4000, "capture_screenshot": False,
        }, timeout_seconds=6.0)
        assert recovered["passed"] is True, recovered
    finally:
        worker.stop()
