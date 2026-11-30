"""Unit and Playwright sandbox prerun tests for MathStage HTML."""

from __future__ import annotations

from app.infrastructure.media.html_sandbox import (
    apply_html_patches,
    assemble_sandbox_html,
    check_html_static_safety,
    prerun_html_sandbox,
)


def test_static_safety_blocks_external_network_and_storage():
    assert check_html_static_safety("")
    assert check_html_static_safety('<script src="https://cdn.example.com/a.js"></script>')
    assert check_html_static_safety('<link rel="stylesheet" href="https://cdn.example.com/a.css">')
    assert check_html_static_safety("<script>fetch('/api/secret')</script>")
    assert check_html_static_safety("<script>window.parent.postMessage('hi', '*')</script>")
    assert check_html_static_safety("<script>console.log(document.cookie)</script>")
    assert check_html_static_safety("<script>localStorage.setItem('a', '1')</script>")
    assert check_html_static_safety("<iframe srcdoc='<p>nested</p>'></iframe>")


def test_static_safety_allows_clean_offline_html():
    html = """<!DOCTYPE html>
    <html lang="zh-CN">
    <head><meta charset="UTF-8"><title>乘法竖式</title></head>
    <body><h1>23 × 14 = 322</h1><canvas id="c" width="300" height="200"></canvas>
    <script>
      const ctx = document.getElementById('c').getContext('2d');
      ctx.fillStyle = '#2563EB';
      ctx.fillRect(10, 10, 120, 60);
    </script></body></html>"""
    assert check_html_static_safety(html) == []


def test_apply_html_patches_atomic_and_precise():
    original = "<div><h1 class='title'>乘法竖式</h1><span class='carry'>1</span></div>"
    patched, errors = apply_html_patches(
        original,
        [
            {"search": "class='title'>乘法竖式", "replace": "class='title'>两位数乘法竖式"},
            {"search": "class='carry'>1", "replace": "class='carry' style='color:red'>1"},
        ],
    )
    assert errors == []
    assert "两位数乘法竖式" in patched
    assert "style='color:red'>1" in patched

    # Atomic rollback if any patch misses
    unchanged, errs = apply_html_patches(
        original,
        [
            {"search": "乘法竖式", "replace": "已修改"},
            {"search": "不存在的片段", "replace": "x"},
        ],
    )
    assert len(errs) == 1
    assert unchanged == original


def test_assemble_injects_csp_and_offline_libs():
    html = "<!DOCTYPE html><html><head><title>Demo</title></head><body><p>$a^2+b^2=c^2$</p></body></html>"
    assembled = assemble_sandbox_html(html, ["katex", "three"])
    assert "Content-Security-Policy" in assembled
    assert 'data-mathstage-lib="katex"' in assembled
    assert 'data-mathstage-lib="three"' in assembled


def test_prerun_passes_interactive_canvas_and_katex_and_captures_screenshot():
    html = """<!DOCTYPE html>
    <html lang="zh-CN">
    <head><meta charset="UTF-8"><style>body{font-family:sans-serif;padding:24px;background:#fff;}</style></head>
    <body>
      <h1>乘法竖式演示：$23 \\times 14 = 322$</h1>
      <canvas id="stage" width="400" height="220"></canvas>
      <script>
        const ctx = document.getElementById('stage').getContext('2d');
        ctx.fillStyle = '#1d4ed8';
        ctx.fillRect(20, 20, 180, 90);
      </script>
    </body>
    </html>"""
    res = prerun_html_sandbox(html, runtime_libs=["katex"], capture_screenshot=True)
    assert res.passed is True, f"unexpected errors: {res.errors}"
    assert res.screenshot_data_url is not None
    assert res.screenshot_data_url.startswith("data:image/jpeg;base64,")
    assert "乘法竖式演示" in res.text_preview


def test_prerun_passes_offline_threejs_3d_scene():
    html = """<!DOCTYPE html>
    <html lang="zh-CN">
    <head><meta charset="UTF-8"><style>body{margin:0;background:#111;color:#fff;} #box{width:400px;height:300px;}</style></head>
    <body>
      <h2>3D 正方体截面演示</h2>
      <div id="box"></div>
      <script>
        if (typeof THREE === 'undefined') throw new Error('THREE not loaded');
        const scene = new THREE.Scene();
        const camera = new THREE.PerspectiveCamera(45, 400/300, 0.1, 100);
        camera.position.z = 4;
        const renderer = new THREE.WebGLRenderer({ antialias: true });
        renderer.setSize(400, 300);
        document.getElementById('box').appendChild(renderer.domElement);
        const cube = new THREE.Mesh(
          new THREE.BoxGeometry(1.5, 1.5, 1.5),
          new THREE.MeshNormalMaterial()
        );
        scene.add(cube);
        renderer.render(scene, camera);
      </script>
    </body>
    </html>"""
    res = prerun_html_sandbox(html, runtime_libs=["three"], capture_screenshot=True)
    assert res.passed is True, f"unexpected 3D errors: {res.errors}"
    assert res.screenshot_data_url is not None


def test_prerun_catches_js_runtime_error_and_blank_screen():
    broken = """<!DOCTYPE html><html><head></head><body>
      <h1>Broken</h1>
      <script>nonExistentFunctionCall();</script>
    </body></html>"""
    res = prerun_html_sandbox(broken, capture_screenshot=False)
    assert res.passed is False
    assert res.stage == "browser_prerun"
    assert any("nonExistentFunctionCall" in e for e in res.errors)

    blank = "<!DOCTYPE html><html><head></head><body></body></html>"
    res_blank = prerun_html_sandbox(blank, capture_screenshot=False)
    assert res_blank.passed is False
    assert any("白屏" in e for e in res_blank.errors)
