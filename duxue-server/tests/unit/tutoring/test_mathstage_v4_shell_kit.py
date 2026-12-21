"""Phase 2 tests: StageShell, StageKit Core, Quadratic open prototype, and Caochong golden template."""

from __future__ import annotations

import pytest
from playwright.sync_api import sync_playwright
from pydantic import ValidationError

from app.infrastructure.media.html_sandbox import (
    assemble_sandbox_html,
    check_html_static_safety,
    prerun_html_sandbox,
)
from app.infrastructure.media.stage_templates import (
    BuoyancyCaochongConfig,
    assemble_template_html,
    classify_template_change,
)

_QUADRATIC_PROTOTYPE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>二次函数图像探究</title>
</head>
<body class="dx-stage">
  <div id="dx-app"></div>
  <div hidden data-dx-checks='[{"set":{"a":0},"field":"vertex_x","op":"undefined"},{"set":{"a":2},"field":"vertex_x","op":"approx","expected":0.5}]'></div>
  <script>
  (function(){
    var kit = window.MathStageKit;
    var shell = window.MathStageShell.mount('#dx-app', {
      composition: 'single_stage',
      controlsTitle: '调节系数 y = ax² + bx + c',
      stages: [{ id: 'main', label: '函数探究' }],
      readouts: [
        { key: 'vertexX', label: '对称轴 x = -b/2a', outputKey: 'vertex_x', digits: 2 },
        { key: 'vertexY', label: '顶点纵坐标', outputKey: 'vertex_y', digits: 2 },
        { key: 'delta', label: '判别式 Δ', outputKey: 'delta', digits: 2 },
      ],
      controls: [
        { id: 'ctrl-a', kind: 'slider', label: '二次项系数 a', stateKey: 'a', paramKey: 'a', min: -3, max: 3, step: 0.5, value: 1 },
        { id: 'ctrl-b', kind: 'slider', label: '一次项系数 b', stateKey: 'b', paramKey: 'b', min: -4, max: 4, step: 1, value: -2 },
        { id: 'ctrl-c', kind: 'slider', label: '常数项 c', stateKey: 'c', paramKey: 'c', min: -4, max: 4, step: 1, value: -1 },
      ],
    });
    var world = kit.createWorld({
      container: shell.stageRoot,
      width: 680,
      height: 380,
      xRange: [-6, 6],
      yRange: [-6, 6],
      ariaLabel: '二次函数坐标系',
    });
    kit.run({
      shell: shell,
      initialState: { a: 1, b: -2, c: -1 },
      compute: function(st) {
        var degenerate = Math.abs(st.a) < 1e-9;
        var vx = degenerate ? kit.undef('a = 0 时退化为直线，无抛物线对称轴') : (-st.b / (2 * st.a));
        var vy = degenerate ? kit.undef('a = 0 时无顶点') : (st.a * vx * vx + st.b * vx + st.c);
        var delta = st.b * st.b - 4 * st.a * st.c;
        return {
          stageIndex: 0,
          stageTitle: '二次函数 y = ax² + bx + c',
          caption: degenerate
            ? '当 a = 0 时，图像退化为一次函数直线，顶点与对称轴均未定义。'
            : '拖动滑块改变 a、b、c，观察开口方向、对称轴与顶点实时联动。',
          statusText: degenerate ? '退化边界：a = 0 → y = ' + st.b + 'x + ' + st.c : '开口' + (st.a > 0 ? '向上' : '向下'),
          statusTone: degenerate ? 'warn' : 'ok',
          degenerate: degenerate,
          vx: vx,
          vy: vy,
          readouts: { vertexX: vx, vertexY: vy, delta: delta },
          controls: {
            'ctrl-a': { value: st.a },
            'ctrl-b': { value: st.b },
            'ctrl-c': { value: st.c },
          },
        };
      },
      draw: function(st, d) {
        world.clear();
        world.axes({ stepX: 2, stepY: 2 });
        world.curve(function(x) { return st.a * x * x + st.b * x + st.c; }, { color: kit.COLORS.primary, width: 3 });
        if (!d.degenerate) {
          world.line(d.vx, -6, d.vx, 6, { stroke: kit.COLORS.auxiliary, 'stroke-dasharray': '5 4', 'stroke-width': 1.6 });
          world.point(d.vx, d.vy, { fill: kit.COLORS.unknown, label: '顶点(' + d.vx.toFixed(1) + ',' + d.vy.toFixed(1) + ')' });
        }
      },
    });
  })();
  </script>
</body>
</html>"""


def test_quadratic_prototype_with_shell_and_kit_passes_sandbox_and_viewports():
    res = prerun_html_sandbox(
        _QUADRATIC_PROTOTYPE_HTML,
        runtime_libs=("kit", "shell"),
        capture_screenshot=True,
        require_direct_interaction=True,
    )
    assert res.passed, res.errors
    assert res.screenshot_data_url is not None
    assert res.storyboard_data_url is not None

    assembled = assemble_sandbox_html(_QUADRATIC_PROTOTYPE_HTML, runtime_libs=("kit", "shell"))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            for width, height in ((390, 844), (1024, 768)):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.set_content(assembled, wait_until="load")
                overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert overflow <= 1, f"viewport {width}x{height} overflowed by {overflow}px"
                intact = page.evaluate("() => window.__MATHSTAGE_SHELL_INTACT__()")
                assert intact["ok"] is True
                assert page.evaluate("() => window.__MATHSTAGE_KIT_FAULTS__") == []
                page.close()
        finally:
            browser.close()


def test_stagekit_blocks_raw_nan_and_infinity_as_runtime_faults():
    faulty_html = """<!DOCTYPE html><html><body class="dx-stage">
      <div id="dx-app"></div>
      <script>
      (function(){
        var kit = window.MathStageKit;
        var shell = window.MathStageShell.mount('#dx-app', {
          composition: 'single_stage',
          readouts: [{ key: 'slope', label: '斜率', outputKey: 'slope', digits: 2 }],
          controls: [{ id: 'ctrl-x', kind: 'slider', label: 'dx', stateKey: 'dx', min: 0, max: 2, step: 1, value: 0 }],
        });
        kit.run({
          shell: shell,
          initialState: { dx: 0 },
          compute: function(st) {
            // Bug: divides by zero without kit.undef(), yielding raw NaN/Infinity!
            return {
              stageTitle: '故障示例',
              caption: '测试非有限数值拦截',
              readouts: { slope: 1 / st.dx },
              controls: { 'ctrl-x': { value: st.dx } },
            };
          },
        });
      })();
      </script>
    </body></html>"""
    res = prerun_html_sandbox(faulty_html, runtime_libs=("kit", "shell"), capture_screenshot=False)
    assert not res.passed
    assert any("StageKit 数值计算故障" in e for e in res.errors), res.errors


def test_stageshell_static_and_runtime_tamper_guardrails():
    # Static check blocks direct tampering with shell hook or shell attributes.
    static_bad = "<script>window.__MATHSTAGE_SHELL_INTACT__ = function(){ return {ok:true}; };</script>"
    violations = check_html_static_safety(static_bad)
    assert violations and any("StageShell" in v for v in violations)

    static_attr_bad = "<script>document.querySelector('[data-dx-shell-root]').remove();</script>"
    violations2 = check_html_static_safety(static_attr_bad)
    assert violations2 and any("StageShell" in v for v in violations2)

    # Runtime check catches indirect removal of shell root DOM.
    runtime_bad = """<!DOCTYPE html><html><body class="dx-stage">
      <div id="dx-app"></div>
      <script>
      window.MathStageShell.mount('#dx-app', {
        composition: 'single_stage',
        readouts: [{ key: 'v', label: '数值' }],
        controls: [{ id: 'btn', kind: 'action', label: '点我' }],
      });
      document.getElementById('dx-app').innerHTML = '<div>舞台把壳覆盖掉了</div>';
      </script>
    </body></html>"""
    res = prerun_html_sandbox(runtime_bad, runtime_libs=("kit", "shell"), capture_screenshot=False)
    assert not res.passed
    assert any("StageShell 外壳结构" in e for e in res.errors), res.errors


def test_caochong_config_joint_reachability_and_change_classification():
    # Valid custom parameters
    valid = BuoyancyCaochongConfig(target_mass_kg=1800, stone_presets_kg=[60, 100, 150])
    assert valid.target_mass_kg == 1800

    # Jointly unreachable: 2000kg cannot be matched with integer multiples of 300kg stones
    with pytest.raises(ValidationError, match="联合参数不可达"):
        BuoyancyCaochongConfig(target_mass_kg=2000, stone_presets_kg=[300])

    # Exceeds max_stones
    with pytest.raises(ValidationError, match="max_stones"):
        BuoyancyCaochongConfig(target_mass_kg=2000, stone_presets_kg=[50], max_stones=20)

    # Hull overflow: (1000 + 2800) / (1000 * 4.0) = 0.95m > 0.8 * 0.94 = 0.752m
    with pytest.raises(ValidationError, match="船体尺度与载荷不匹配"):
        BuoyancyCaochongConfig(boat_mass_kg=1000, target_mass_kg=2800, hull_area_m2=4.0, hull_height_m=0.8)

    base = BuoyancyCaochongConfig().model_dump()
    assert classify_template_change("buoyancy_caochong", base, {**base, "show_formula": True}) == "presentation_only"
    assert classify_template_change("buoyancy_caochong", base, {**base, "target_mass_kg": 1600}) == "scientific_params"
    assert classify_template_change("buoyancy_caochong", base, {**base, "subject_name": "犀牛"}) == "pedagogical_semantics"


def test_caochong_golden_template_real_chromium_physics_flow_and_viewports():
    html, libs, cfg = assemble_template_html("buoyancy_caochong", {"show_formula": False})
    assert libs == ("kit", "shell")
    assert cfg["target_mass_kg"] == 2000

    res = prerun_html_sandbox(
        html,
        runtime_libs=libs,
        capture_screenshot=True,
        require_direct_interaction=True,
    )
    assert res.passed, res.errors
    assert res.screenshot_data_url is not None
    assert res.storyboard_data_url is not None
    assert len(res.frame_labels) >= 3

    assembled = assemble_sandbox_html(html, runtime_libs=libs)

    def _y_of(page, obj_name: str) -> float:
        box = page.locator(f'[data-dx-object="{obj_name}"]').bounding_box()
        assert box is not None, f"missing svg object {obj_name}"
        return box["y"] + box["height"] / 2.0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1024, "height": 768})
            page.set_content(assembled, wait_until="load")

            water_y = _y_of(page, "waterline")
            boat_empty_y = _y_of(page, "boat_bottom")
            # In SVG pixel space (y grows downward), submerged boat bottom must be BELOW waterline (y > water_y).
            assert boat_empty_y > water_y

            # Stage 1 -> 2: elephant boards -> boat MUST move DOWNWARD (larger screen y, more negative world y)
            page.locator("#act-board").click()
            boat_loaded_y = _y_of(page, "boat_bottom")
            assert boat_loaded_y > boat_empty_y + 15.0, (
                f"Expected boat to sink downward (larger screen y): empty={boat_empty_y}, loaded={boat_loaded_y}"
            )
            assert float(page.locator("#dx-out-boatY").inner_text()) == pytest.approx(-0.7, abs=0.01)

            # Stage 2 -> 3: draw waterline mark on hull at waterline
            page.locator("#act-mark").click()
            mark_y_loaded = _y_of(page, "water_mark")
            assert abs(mark_y_loaded - water_y) < 2.5

            # Stage 3 -> 4: unload elephant -> boat floats UP and red mark rises ABOVE waterline
            page.locator("#act-unload").click()
            boat_after_unload_y = _y_of(page, "boat_bottom")
            mark_y_unloaded = _y_of(page, "water_mark")
            assert abs(boat_after_unload_y - boat_empty_y) < 1.5
            assert mark_y_unloaded < water_y - 15.0

            # Stage 4 -> 5: add & remove stones, verify monotone sink/rise and exact alignment
            page.locator("#act-start-stones").click()
            page.locator("#stone-inc").click()
            y_one_stone = _y_of(page, "boat_bottom")
            assert y_one_stone > boat_after_unload_y + 1.0
            page.locator("#stone-dec").click()
            assert abs(_y_of(page, "boat_bottom") - boat_after_unload_y) < 1.0

            page.locator("#act-fill-target").click()
            assert float(page.locator("#dx-out-load").inner_text()) == 2000.0
            assert abs(_y_of(page, "water_mark") - water_y) < 2.5
            assert page.locator("#act-explore").is_visible()

            # Stage 6: transfer exploration with heavier stones (100 kg)
            page.locator("#act-explore").click()
            assert float(page.locator("#dx-out-load").inner_text()) == 0.0
            page.locator("#act-fill-target").click()
            assert float(page.locator("#dx-out-load").inner_text()) == 2000.0
            assert "20 块" in page.locator("#ctrl-stones-val").inner_text()
            assert abs(_y_of(page, "water_mark") - water_y) < 2.5

            # Local stage retry clears stones while staying on stage 6
            page.locator("#dx-retry-stage").click()
            assert float(page.locator("#dx-out-load").inner_text()) == 0.0
            assert page.locator("#preset-mass-0").is_visible()

            # Full reset returns to stage 1 empty boat
            page.locator("#dx-reset-all").click()
            assert page.locator("#act-board").is_visible()
            assert abs(_y_of(page, "boat_bottom") - boat_empty_y) < 1.5

            # Check responsive viewports (1024px desktop + 390px mobile) have no horizontal overflow
            for vw, vh in ((1024, 768), (390, 844)):
                page.set_viewport_size({"width": vw, "height": vh})
                overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert overflow <= 1, f"Caochong template overflowed at {vw}x{vh}: {overflow}px"
                assert page.evaluate("() => window.__MATHSTAGE_SHELL_INTACT__().ok") is True
                assert page.evaluate("() => window.__MATHSTAGE_KIT_FAULTS__") == []
            page.close()
        finally:
            browser.close()
