"""End-to-end tests for MathStage dual-track interactive engine and Playwright smoke checks."""

from __future__ import annotations

from itertools import pairwise

import pytest

from app.agent_specs.mathstage import CoursewarePlan, HtmlDraft
from app.infrastructure.media.html_sandbox import (
    PRIMITIVE_CATALOG,
    SUPPORTED_RUNTIME_LIBS,
    assemble_sandbox_html,
    prerun_html_sandbox,
    primitive_docs_for,
)


def test_reactive_and_jsxgraph_injection_order_and_contracts():
    assert "reactive" in SUPPORTED_RUNTIME_LIBS
    assert any(item["id"] == "board-v1" for item in PRIMITIVE_CATALOG)
    assert [d["id"] for d in primitive_docs_for(["reactive", "board-v1"])] == [
        "reactive",
        "board-v1",
    ]

    plan = CoursewarePlan(
        recommended_primitives=["board-v1", "physics"], complexity="standard"
    )
    assert plan.recommended_primitives == ["board-v1", "physics"]

    draft = HtmlDraft(
        change_summary="动态几何交互测试",
        runtime_libs=["board-v1"],
        fallback_summary="静态降级摘要",
        html_document="<html><body><div id='board'></div></body></html>",
    )
    assembled = assemble_sandbox_html(draft.html_document, draft.runtime_libs)
    idx_reactive = assembled.index('data-mathstage-lib="reactive"')
    idx_jsxgraph = assembled.index('data-mathstage-lib="jsxgraph"')
    idx_geom = assembled.index('data-mathstage-lib="board-v1"')
    assert idx_reactive < idx_jsxgraph < idx_geom

    # Plain and legacy static lessons retain their original dependency set.
    assembled_plain = assemble_sandbox_html(
        "<html><body><div>hello world</div></body></html>", []
    )
    assert 'data-mathstage-lib="reactive"' not in assembled_plain
    assert 'data-mathstage-lib="jsxgraph"' not in assemble_sandbox_html(
        draft.html_document, ["geom"]
    )


def test_jsxgraph_board_constraints_and_reactive_physics_in_chromium():
    playwright = pytest.importorskip("playwright.sync_api")

    raw_html = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Interactive Engine Test</title></head>
<body>
  <div id="board"></div>
  <div id="slider-a"></div>
  <div id="readout"></div><div id="reset"></div><div id="predict"></div>
  <div id="optics"></div>
  <script>
    const R = window.MathStageReactive;
    const store = R.createStore({ a: 1, u: 25 });
    store.derived('quadAt2', s => s.a * 4);

    const b = window.MathStageBoard.create('#board', {
      xRange: [-6, 6], yRange: [-5, 5], keepAspectRatio: true
    });
    const A = b.point(0, 0, { name: 'A', fixed: true });
    const B = b.point(4, 0, { name: 'B', fixed: true });
    const C = b.point(2, 3, { name: 'C' });
    const ab = b.segment(A, B);
    const M = b.midpoint(A, B, { name: 'M' });
    const H = b.foot(C, ab, { name: 'H' });
    const P = b.glider(1, 0, ab, { name: 'P' });
    b.functionGraph(x => store.get('a') * x * x / 4, { color: '#7c3aed' });

    R.slider('#slider-a', store, 'a', { label: '系数 a', min: -2, max: 3, step: 0.5 });

    R.resetButton('#reset', store);
    R.predictVerify('#predict', {getPrediction:()=>0, getTruth:()=>12345, format: (p,t)=>String(t)});
    function updateReadout() {
      document.getElementById('readout').textContent =
        'C=(' + C.X().toFixed(2) + ',' + C.Y().toFixed(2) + ') Hx=' + H.X().toFixed(2) +
        ' P=(' + P.X().toFixed(2) + ',' + P.Y().toFixed(2) + ') a=' + store.get('a');
    }
    b.onUpdate(updateReadout);
    store.subscribe(snap => {
      b.update();
      updateReadout();
      window.__opticsRes = window.MathStagePhysics.optics('#optics', {
        lensType: 'convex', focalLength: 10, objectDistance: snap.u, objectHeight: 4,
        draggableObject: true,
        onObjectMove: nextU => store.set('u', nextU)
      });
    });

    window.__verifyInteractive = () => {
      const controls = window.__MATHSTAGE_CONTROLS__;
      const kinds = controls.map(c => c.kind);
      const before = {
        cx: C.X(), cy: C.Y(), hx: H.X(), hy: H.Y(),
        px: P.X(), py: P.Y(), mx: M.X(), my: M.Y(),
        u: store.get('u'), nature: window.__opticsRes.nature
      };
      // Drive drag_point C, drag_on_path P, slider a, and optics drag_handle
      controls.filter(c => c.kind !== "reset_all").forEach(c => c.applyTestStep());
      const after = {
        cx: C.X(), cy: C.Y(), hx: H.X(), hy: H.Y(),
        px: P.X(), py: P.Y(), mx: M.X(), my: M.Y(),
        a: store.get('a'), quadAt2: store.get('quadAt2'),
        u: store.get('u'), nature: window.__opticsRes.nature
      };
      R.resetAll();
      const restored = { cx: C.X(), cy: C.Y(), a: store.get('a'), u: store.get('u') };
      return { kinds, before, after, restored };
    };
  </script>
</body>
</html>"""

    assembled = assemble_sandbox_html(raw_html, ["reactive", "board-v1", "physics"])
    errors: list[str] = []
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(
                viewport={"width": 1024, "height": 1440}, has_touch=True
            )
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "console",
                lambda m: errors.append(m.text) if m.type == "error" else None,
            )
            page.route("**/*", lambda route: route.abort())
            page.set_content(assembled, wait_until="load", timeout=15000)
            box = page.locator(".ms-optics-object rect").bounding_box()
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(x, y)
            page.mouse.down()
            distances = []
            for offset in (8, 16, 24, 32):
                page.mouse.move(x + offset, y)
                distances.append(page.evaluate("store.get('u')"))
            # Move to 2F using the visible focus mark in the same gesture.
            focus_marks = page.locator("#optics svg text").filter(has_text="2F")
            focus = focus_marks.first.bounding_box()
            page.mouse.move(focus["x"] + focus["width"] / 2, y)
            page.mouse.up()
            assert page.evaluate("[store.get('u'), __opticsRes.imageDistance]") == [
                20,
                20,
            ]
            assert "倒立等大实像" in page.locator("#optics").inner_text()
            assert all(a > b for a, b in pairwise(distances))
            page.locator("#predict button").click()
            assert "12345" not in page.locator("#predict").inner_text()
            page.evaluate("C.setPosition(JXG.COORDS_BY_USER, [0, 0]); b.update()")
            page.locator("#reset button").click()
            assert page.evaluate("[C.X(), C.Y(), store.get('u')]") == [2, 3, 25]
            assert not page.locator(".ms-predict-result").is_visible()
            cdp = page.context.new_cdp_session(page)
            touch_values = []
            for event, offset in (
                ("touchStart", 0),
                ("touchMove", 8),
                ("touchMove", 16),
            ):
                cdp.send(
                    "Input.dispatchTouchEvent",
                    {"type": event, "touchPoints": [{"x": x + offset, "y": y}]},
                )
                touch_values.append(page.evaluate("store.get('u')"))
            cdp.send(
                "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
            )
            assert all(a > b for a, b in pairwise(touch_values))
            page.locator("#reset button").click()
            res = page.evaluate("() => window.__verifyInteractive()")
            page.goto("about:blank")
            page.set_content(
                assemble_sandbox_html(
                    raw_html, ["board-v1", "physics"], guardian_view=True
                )
            )
            page.locator("#predict button").click()
            assert page.locator(".ms-predict-result").inner_text() == "12345"
        finally:
            browser.close()

    assert errors == []
    assert {"drag_point", "drag_on_path", "slider", "drag_handle"}.issubset(
        set(res["kinds"])
    )
    # Point C moved and altitude foot H stayed perpendicularly aligned on y=0 with H.X == C.X
    assert abs(res["after"]["cx"] - res["before"]["cx"]) > 0.1
    assert abs(res["after"]["hx"] - res["after"]["cx"]) < 1e-4
    assert abs(res["after"]["hy"]) < 1e-4
    # Glider P moved along segment AB (y stays 0, 0 <= x <= 4)
    assert abs(res["after"]["px"] - res["before"]["px"]) > 0.1
    assert abs(res["after"]["py"]) < 1e-4
    assert 0.0 <= res["after"]["px"] <= 4.0
    # Optics drag moved u to 2f=20 -> 倒立等大实像
    assert res["after"]["u"] == 20
    assert res["after"]["nature"] == "倒立等大实像"
    # resetAll restored initial coordinates and store state
    assert abs(res["restored"]["cx"] - 2.0) < 1e-4
    assert abs(res["restored"]["cy"] - 3.0) < 1e-4
    assert res["restored"]["a"] == 1
    assert res["restored"]["u"] == 25


def test_prerun_html_sandbox_runs_interactive_smoke_and_catches_broken_controls():
    pytest.importorskip("playwright.sync_api")

    good_html = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Good Interactive</title></head>
<body>
  <h2>二次函数演示</h2>
  <div id="board"></div>
  <div id="sl"></div>
  <div id="tg"></div>
  <div id="pr"></div>
  <div id="pv"></div>
  <div id="rs"></div>
  <div id="info"></div>
  <script>
    const R = window.MathStageReactive;
    const store = R.createStore({ a: 1, showGrid: true });
    const b = window.MathStageBoard.create('#board', { xRange: [-5, 5], yRange: [-5, 5] });
    const P = b.point(1, 1, { name: 'P' });
    b.functionGraph(x => store.get('a') * x * x);
    R.slider('#sl', store, 'a', { label: '系数 a', min: -2, max: 3, step: 0.5 });
    R.toggle('#tg', store, 'showGrid', { label: '显示辅助说明' });
    R.presetButtons('#pr', store, [{ label: '开口向下', values: { a: -1 } }]);
    R.predictVerify('#pv', { getPrediction: () => store.get('a'), getTruth: () => 1 });
    R.resetButton('#rs', store);
    store.subscribe(s => {
      b.update();
      document.getElementById('info').textContent = 'a=' + s.a + ', grid=' + s.showGrid + ', P=' + P.X().toFixed(1);
    });
  </script>
</body>
</html>"""

    ok = prerun_html_sandbox(
        good_html, runtime_libs=["reactive", "board-v1"], socket_path=""
    )
    assert ok.passed is True, ok.errors
    assert ok.interactions_tested >= 4
    assert ok.screenshot_data_url is not None

    dead_control_html = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Dead Control</title></head>
<body>
  <div id="box">静态内容不变</div>
  <script>
    window.MathStageReactive.registerControl({
      id: 'dead_slider',
      kind: 'slider',
      label: '假滑块',
      readValue: () => 1,
      applyTestStep: () => {}
    });
  </script>
</body>
</html>"""

    bad = prerun_html_sandbox(
        dead_control_html, runtime_libs=["reactive"], socket_path=""
    )
    assert bad.passed is False
    assert any("交互控件未生效" in e for e in bad.errors)

    crashing_control_html = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Crashing Control</title></head>
<body>
  <div id="box"><button onclick="throw new Error('boom on interact')">交互崩溃回归测试页面</button></div>
  <script>
    window.MathStageReactive.registerControl({
      id: 'crash_btn', element: document.querySelector("button"),
      kind: 'predict_verify',
      label: '报错步进器',
      readValue: () => 0,
      applyTestStep: () => { throw new Error('boom on interact'); }
    });
  </script>
</body>
</html>"""

    crashed = prerun_html_sandbox(
        crashing_control_html, runtime_libs=["reactive"], socket_path=""
    )
    assert crashed.passed is False
    assert any("boom on interact" in e for e in crashed.errors)


def test_unconnected_slider_fails_real_input_check():
    html = """<body><h2>固定函数图</h2><div id="slider"></div>
        <script>const R = MathStageReactive;
        R.slider('#slider', R.createStore({a: 1}), 'a', {min: 0,max: 5});</script></body>"""
    result = prerun_html_sandbox(html, runtime_libs=["reactive"], socket_path="")
    assert not result.passed
    assert any("操作后未观察到变化" in e for e in result.errors)


def test_early_dynamic_geom_draft_keeps_its_dependencies():
    html = "<script>window.MathStageBoard.create('#board')</script>"
    assembled = assemble_sandbox_html(html, ["geom"])
    for lib in ("jsxgraph", "reactive", "board-v1", "geom"):
        assert f'data-mathstage-lib="{lib}"' in assembled


def test_optics_prerun_checks_visible_image_at_double_focus():
    html = """<body><div id="o"></div><script>
        const s = MathStageReactive.createStore({u:25});
        s.subscribe(v => {
          MathStagePhysics.optics('#o',{objectDistance:v.u, draggableObject:true,
            onObjectMove:u=>s.set('u',u)});
          if (v.u === 20) document.querySelector('#o svg').lastElementChild.textContent = '错误的像';
        });</script></body>"""
    result = prerun_html_sandbox(
        html, runtime_libs=["reactive", "physics"], socket_path=""
    )
    assert not result.passed
    assert any("可见成像结果错误" in e for e in result.errors), result.errors


def test_declared_required_action_must_exist():
    html = """<h1>可拖动的实验</h1><script>
        window.MathStageRequiredControls = ['move-object'];
        </script>"""
    result = prerun_html_sandbox(html, runtime_libs=["reactive"], socket_path="")
    assert not result.passed
    assert any("move-object" in e for e in result.errors)
