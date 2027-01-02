"""Unit and Playwright sandbox prerun tests for MathStage HTML."""

from __future__ import annotations

from playwright.sync_api import sync_playwright

from app.infrastructure.media.html_sandbox import (
    apply_html_patches,
    assemble_sandbox_html,
    check_html_static_safety,
    extract_focus_hints,
    prerun_html_sandbox,
)


def test_picker_targets_title_without_promoting_stage_to_edit_anchor():
    html = assemble_sandbox_html(
        """<!doctype html><html><body><section id="stage" data-duxue-block-id="whole">
        <h1><span>三角形</span>面积</h1><div class="title">底和高</div>
        <h2 data-duxue-node-id="subtitle"><b>练习</b>一</h2>
        <p>其他内容</p></section></body></html>""",
        guardian_view=True,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(has_touch=True)
        page.set_content("""<iframe sandbox="allow-scripts"></iframe><script>
            window.picks = [];
            onmessage = e => { if (e.data.type === 'mathstage:selected') picks.push(e.data); };
            </script>""")
        page.eval_on_selector("iframe", "(f, html) => f.srcdoc = html", html)
        frame = page.frame_locator("iframe")
        frame.locator("h1").wait_for()
        for index, (target, text, anchor) in enumerate([
            ("h1 span", "三角形面积", ""),
            (".title", "底和高", ""),
            ("h2 b", "练习一", "subtitle"),
        ]):
            page.evaluate("""document.querySelector('iframe').contentWindow.postMessage(
                {type:'mathstage:picker', enabled:true}, '*')""")
            frame.locator(target).tap()
            page.wait_for_function("i => picks.length > i", arg=index, timeout=2000)
            pick = page.evaluate("picks.at(-1)")
            assert pick["textExcerpt"] == text
            assert pick["anchorId"] == anchor
            assert pick["blockId"] == "whole"
            assert pick["anchorKind"] == "text"
            if anchor:
                assert pick["selector"] == "#" + anchor
        browser.close()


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


def test_apply_html_patches_common_indent_fallback_preserves_relative_indent():
    original = (
        "function buildVertical(a, b) {\n"
        "    if (a > 0) {\n"
        "        const col = 1 - j;\n"
        "        return col;\n"
        "    }\n"
        "}\n"
    )
    # Uniform shared indent shift matches uniquely and re-indents replacement cleanly
    patched, errors = apply_html_patches(
        original,
        [
            {
                "search": "if (a > 0) {\n    const col = 1 - j;\n    return col;\n}",
                "replace": "if (a > 0) {\n    const col = totalCols - 2 - j;\n    return col;\n}",
            }
        ],
    )
    assert errors == []
    assert "        const col = totalCols - 2 - j;\n" in patched

    # Relative indentation difference (e.g. inside <pre> or template literal) must NOT match
    pre_doc = "<pre>\n  2 3\n  × 1 4\n</pre>\n"
    unchanged, errs = apply_html_patches(
        pre_doc,
        [{"search": "  2 3\n    × 1 4", "replace": "  23\n    ×14"}],
    )
    assert len(errs) == 1
    assert unchanged == pre_doc

    # Ambiguous duplicate lines must still be rejected
    dup = "  const x = 1;\n    const x = 1;\n"
    unchanged2, errs2 = apply_html_patches(dup, [{"search": "const x = 1;", "replace": "const x = 2;"}])
    assert len(errs2) == 1
    assert unchanged2 == dup


def test_extract_focus_hints_parses_line_col_and_identifier_without_duplicating_source():
    lines = [f"const line{i} = {i};" for i in range(1, 60)]
    lines[29] = "function buildVertical(a, b) { return a * b; }"
    html = "\n".join(lines)

    hints_ident = extract_focus_hints(html, "请修改 `buildVertical` 函数里的列偏移逻辑", radius=2)
    assert hints_ident == ["L28-L32（标识符 `buildVertical`）"]

    # :45:12 must extract ONLY line 45, never column 12
    hints_col = extract_focus_hints(html, "Uncaught ReferenceError at <anonymous>:45:12", radius=2)
    assert hints_col == ["L43-L47（行号 L45）"]


def test_interpret_judge_response_validates_findings_and_preserves_all_p0s():
    from app.infrastructure.ai.mentor_courseware_adapters import (
        _interpret_judge_response,
    )

    # Malformed findings MUST NEVER upgrade a rejected verdict to passed
    malformed = _interpret_judge_response({"passed": False, "findings": [{}]})
    assert malformed.passed is False
    assert "judge_invalid_findings" in malformed.issues

    # Valid P1/P2 only -> passes without blocking
    p1_only = _interpret_judge_response(
        {
            "passed": False,
            "findings": [
                {
                    "severity": "P1",
                    "category": "visual_alignment",
                    "location": "L120",
                    "observed": "大数自定义输入略显拥挤",
                    "expected": "适当增加内边距",
                }
            ],
        }
    )
    assert p1_only.passed is True

    # 3 P0s + 1 P1 -> blocks, preserves ALL 3 P0s in issues, caps repair critique to top 2
    mixed = _interpret_judge_response(
        {
            "passed": False,
            "findings": [
                {"severity": "P0", "category": "math_logic", "location": "buildVertical L30", "observed": "部分积未左移", "expected": "末位对齐十位", "do_not_break": "保留面积模型"},
                {"severity": "P1", "category": "pedagogy", "location": "footer", "observed": "字号偏小", "expected": "调大字号"},
                {"severity": "P0", "category": "interaction_bug", "location": "playBtn", "observed": "重播不重置进位", "expected": "重播清空状态"},
                {"severity": "P0", "category": "visual_alignment", "location": "grid", "observed": "第三个P0应保留在issues", "expected": "次轮再修"},
            ],
        }
    )
    assert mixed.passed is False
    assert len(mixed.issues) == 3
    assert any("第三个P0应保留在issues" in i for i in mixed.issues)
    assert "共发现 3 项 P0 问题" in mixed.critique
    assert "部分积未左移" in mixed.critique
    assert "重播不重置进位" in mixed.critique
    assert "第三个P0应保留在issues" not in mixed.critique
    assert "保留面积模型" in mixed.critique


def test_sandbox_bridge_intercepts_window_alert_as_inline_toast():
    assembled = assemble_sandbox_html(
        "<!DOCTYPE html><html><head></head><body><button onclick=\"alert('超范围')\">应用</button></body></html>",
        runtime_libs=("arith",),
    )
    assert "window.alert = showToast" in assembled
    assert "mathstage-sandbox-toast" in assembled
    assert "notice: showToast" in assembled
    assert "clampInt(opts.a, 0, 999999, 23)" in assembled
    assert "clampInt(opts.dividend, 0, 99999999, 85)" in assembled


def test_repair_script_latex_escapes_fixes_js_string_and_is_idempotent():
    from app.infrastructure.media.html_sandbox import repair_script_latex_escapes

    raw = (
        "<!DOCTYPE html><html><body><div id='out'></div>"
        "<script>"
        "const step = '方向向量：$\\vec{AC} = (\\sqrt{2},\\,2,\\,0)$，点积：$\\vec{AC}\\cdot\\vec{PO} = \\sqrt{2}\\times 0$，余弦：$\\cos\\theta = \\dfrac{2}{\\sqrt{18}}$';"
        "const plain = 'line1\\nline2\\tindent';"
        "const rawTpl = String.raw`$\\vec{AB}$`;"
        "</script>"
        "<script type='application/json'>{\"formula\": \"$\\\\vec{AB}$\"}</script>"
        "</body></html>"
    )
    fixed = repair_script_latex_escapes(raw)
    assert r"\\vec{AC}" in fixed
    assert r"\\sqrt{2}" in fixed
    assert r"\\," in fixed
    assert r"\\cdot" in fixed
    assert r"\\times" in fixed
    assert r"\\cos\\theta" in fixed
    assert r"\\dfrac{2}{\\sqrt{18}}" in fixed
    # Ordinary JS escapes outside math spans and String.raw / JSON scripts are untouched
    assert "const plain = 'line1\\nline2\\tindent';" in fixed
    assert "const rawTpl = String.raw`$\\vec{AB}$`;" in fixed
    assert '<script type=\'application/json\'>{"formula": "$\\\\vec{AB}$"}</script>' in fixed
    # Idempotent
    assert repair_script_latex_escapes(fixed) == fixed


def test_prerun_renders_repaired_js_latex_without_corrupted_commands():
    html = (
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'></head><body>"
        "<div id='out'></div>"
        "<script>"
        "document.getElementById('out').innerHTML = "
        "'$\\vec{AC} \\cdot \\vec{PO} = \\sqrt{2} \\times 0 + 2$, $\\cos\\theta = \\dfrac{2}{3\\sqrt{2}}$';"
        "</script></body></html>"
    )
    res = prerun_html_sandbox(html, runtime_libs=["katex"], capture_screenshot=False)
    assert res.passed is True, f"unexpected errors: {res.errors}"
    for broken in ("ec{AC}", "imes", "heta", "dfrac", "cdot"):
        assert broken not in res.text_preview, f"found corrupted LaTeX token {broken!r} in {res.text_preview!r}"


def test_three_real_webgl_orbit_reset_and_frame_sampling():
    html = assemble_sandbox_html("<html><head></head><body></body></html>", runtime_libs=("three",))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page()
        page.set_content(html)
        page.evaluate("""() => {
          const r = MathStage3D.createRenderer();
          r.setSize(160, 160);
          document.body.append(r.domElement);
          const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(55,1,.1,20);
          camera.position.z = 4;
          scene.add(new THREE.Mesh(new THREE.BoxGeometry(2,1,1), new THREE.MeshNormalMaterial()));
          window.orbit = MathStage3D.orbit(r, camera, () => r.render(scene,camera));
          window.renderer = r;
        }""")
        assert page.evaluate("renderer.getContext().getContextAttributes().preserveDrawingBuffer")
        assert page.evaluate("renderer.getContext().getContextAttributes().antialias")
        assert page.evaluate("""() => {
          const r = MathStage3D.createRenderer({antialias:false, preserveDrawingBuffer:false});
          const attrs = r.getContext().getContextAttributes();
          r.dispose();
          return !attrs.antialias && !attrs.preserveDrawingBuffer;
        }""")
        assert page.evaluate("renderer.domElement.style.touchAction") == "none"
        canvas = page.locator("canvas")
        sample = """async c => {
          await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
          return c.toDataURL().slice(0, 2000);
        }"""
        before = canvas.screenshot()
        original = canvas.evaluate(sample)
        page.mouse.move(60, 60)
        page.mouse.down()
        page.mouse.move(110, 80, steps=4)
        page.mouse.up()
        assert canvas.screenshot() != before
        assert canvas.evaluate(sample) != original
        page.evaluate("orbit.reset()")
        assert canvas.screenshot() == before
        page.evaluate("orbit.dispose()")
        page.mouse.move(40, 50)
        page.mouse.down()
        page.mouse.move(120, 90)
        page.mouse.up()
        assert canvas.screenshot() == before
        page.evaluate("renderer.dispose()")
        assert page.evaluate("!THREE.__dxPatched")
        browser.close()


def test_mathstage3d_earth_sun_frame_invariants():
    import json
    from playwright.sync_api import sync_playwright
    from app.infrastructure.media.html_sandbox import PRIMITIVE_DOCS

    assert "MathStage3D.earthSunFrame" in PRIMITIVE_DOCS["three"]
    html = assemble_sandbox_html(
        """<!DOCTYPE html><html><body><pre id="out"></pre><script>
        const out = {};
        for (const [name, lam] of [['vernal',0],['summer',90],['autumn',180],['winter',270]]) {
          const f = MathStage3D.earthSunFrame({ obliquityDeg: 23.44, lambdaDeg: lam, orbitRadius: 6 });
          const n = new THREE.Vector3(...f.north);
          const s = new THREE.Vector3(...f.sunDir);
          const dawn = new THREE.Vector3(...f.dawn);
          const dusk = new THREE.Vector3(...f.dusk);
          const vDawnDotSun = new THREE.Vector3().crossVectors(n, dawn).dot(s);
          const vDuskDotSun = new THREE.Vector3().crossVectors(n, dusk).dot(s);
          out[name] = {
            dec: Math.round(f.declinationDeg * 100) / 100,
            north: f.north.map(v => Math.round(v * 1000) / 1000),
            earthPos: f.earthPos.map(v => Math.round(v * 100) / 100),
            dawnDotSun: Math.round(dawn.dot(s) * 1000) / 1000,
            vDawnDotSun: Math.round(vDawnDotSun * 1000) / 1000,
            vDuskDotSun: Math.round(vDuskDotSun * 1000) / 1000,
            day40N: Math.round(f.dayLengthHours(40) * 100) / 100,
            day75N: Math.round(f.dayLengthHours(75) * 100) / 100,
          };
        }
        document.getElementById('out').textContent = JSON.stringify(out);
        </script></body></html>""",
        runtime_libs=["three"],
    )
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        page.set_content(html)
        data = json.loads(page.locator("#out").inner_text())
        b.close()

    assert data["vernal"]["north"] == data["summer"]["north"] == data["autumn"]["north"] == data["winter"]["north"]
    assert abs(data["vernal"]["dec"]) < 0.01
    assert abs(data["summer"]["dec"] - 23.44) < 0.01
    assert abs(data["autumn"]["dec"]) < 0.01
    assert abs(data["winter"]["dec"] + 23.44) < 0.01
    assert data["vernal"]["earthPos"] == [0, 0, -6]
    assert data["summer"]["earthPos"] == [-6, 0, 0]
    assert data["autumn"]["earthPos"] == [0, 0, 6]
    assert data["winter"]["earthPos"] == [6, 0, 0]
    for key in ("vernal", "summer", "autumn", "winter"):
        assert abs(data[key]["dawnDotSun"]) < 0.01
        assert data[key]["vDawnDotSun"] > 0.5
        assert data[key]["vDuskDotSun"] < -0.5
    assert data["vernal"]["day40N"] == 12.0
    assert data["summer"]["day40N"] > 14.5
    assert data["summer"]["day75N"] == 24.0
    assert data["winter"]["day75N"] == 0.0


def test_mathstage_shell_extension_reparents_unified_stage_root():
    html = assemble_sandbox_html(
        """<!DOCTYPE html><html><body class="dx-stage"><div id="dx-app"></div><script>
        var shell = window.MathStageShell.mount('#dx-app', {
          teachingMode: 'problem_walkthrough',
          problem: { stem: '测试题目' },
          subquestions: [{ id: 'q1', label: '第(1)问', steps: [{ title: '步骤1', text: '内容' }] }],
          extension: {
            enabled: true,
            label: '拓展探究',
            controls: [{ id: 't', kind: 'slider', label: '参数 t', min: -2, max: 2, step: 0.5, value: 0 }],
            readouts: [{ key: 'ab', label: '|AB|' }]
          },
          onStep: function() {},
          onExtensionAction: function() {}
        });
        var world = window.MathStageKit.createWorld({ container: shell.stageRoot, xRange: [-2, 2], yRange: [-2, 2] });
        world.axes({ step: 1 });
        </script></body></html>""",
        runtime_libs=["kit", "shell"],
    )
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        page.set_content(html)
        assert page.locator("#dx-stage-root svg").is_visible()
        page.locator("#dx-enter-extension").click()
        assert page.locator("#dx-panel-extension #dx-stage-root svg").is_visible()
        assert page.evaluate("() => window.__MATHSTAGE_SHELL_INTACT__().ok") is True
        page.locator("#dx-exit-extension").click()
        assert page.locator("#dx-panel-walkthrough #dx-stage-root svg").is_visible()
        assert page.evaluate("() => window.__MATHSTAGE_SHELL_INTACT__().ok") is True
        b.close()


def test_mathstage_shell_lazy_independent_extension_preserves_main_stage():
    html = assemble_sandbox_html(
        """<!DOCTYPE html><html><body class="dx-stage"><div id="dx-app"></div><script>
        var extWorld = null;
        var shell = window.MathStageShell.mount('#dx-app', {
          teachingMode: 'problem_walkthrough',
          problem: { stem: '测试题目' },
          subquestions: [{ id: 'q1', label: '第(1)问', steps: [{ title: '步骤1', text: '内容' }] }],
          extension: {
            enabled: true,
            label: '拓展探究',
            controls: [{ id: 't', kind: 'slider', label: '参数 t', min: -2, max: 2, step: 0.5, value: 0 }],
            readouts: [{ key: 'ab', label: '|AB|' }]
          },
          onChange: function(snap) {
            if (snap.view === 'extension' && !extWorld) {
              extWorld = window.MathStageKit.createWorld({
                container: shell.extensionStageRoot, xRange: [-3, 3], yRange: [-3, 3]
              });
              extWorld.axes({ step: 1 });
            }
          },
          onExtensionAction: function() {}
        });
        var mainWorld = window.MathStageKit.createWorld({
          container: shell.stageRoot, xRange: [-2, 2], yRange: [-2, 2]
        });
        mainWorld.axes({ step: 1 });
        </script></body></html>""",
        runtime_libs=["kit", "shell"],
    )
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        page.set_content(html)
        assert page.locator("#dx-panel-walkthrough #dx-stage-root svg").is_visible()
        page.locator("#dx-enter-extension").click()
        assert page.locator("#dx-ext-stage-root svg").is_visible()
        assert page.evaluate("() => window.__MATHSTAGE_SHELL_INTACT__().ok") is True
        page.locator("#dx-exit-extension").click()
        assert page.locator("#dx-panel-walkthrough #dx-stage-root svg").is_visible()
        assert page.locator("#dx-panel-walkthrough #dx-stage-root svg").count() == 1
        assert page.evaluate("() => window.__MATHSTAGE_SHELL_INTACT__().ok") is True
        b.close()
