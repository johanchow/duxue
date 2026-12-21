"""Unit and Playwright E2E tests for declarative GeoGebra-style MathStage SceneSpec."""

from __future__ import annotations

import pytest

from app.infrastructure.media.html_sandbox import prerun_html_sandbox
from app.infrastructure.media.scene_spec import (
    compile_scene_spec_to_html,
    validate_scene_spec,
)


def _triangle_area_spec() -> dict:
    return {
        "title": "三角形面积公式推导与等底等高探究",
        "subtitle": "拖动顶点 C 观察等底等高面积不变，调节底边与高观察面积变化",
        "formula": "$$S = \\frac{1}{2} \\cdot a \\cdot h$$",
        "board": {
            "xRange": [-1, 14],
            "yRange": [-1, 10],
            "keepAspectRatio": True,
            "width": 560,
            "height": 380,
        },
        "params": {
            "base": {"init": 6, "min": 2, "max": 10, "step": 0.5},
            "height": {"init": 4, "min": 1, "max": 8, "step": 0.5},
        },
        "objects": [
            {"id": "A", "type": "point", "x": 1, "y": 1, "fixed": True, "name": "A"},
            {"id": "B", "type": "point", "x": "1 + base", "y": 1, "fixed": True, "name": "B"},
            {"id": "segAB", "type": "segment", "from": "A", "to": "B", "color": "#2563eb", "width": 3},
            {
                "id": "topLine",
                "type": "parallel",
                "line": "segAB",
                "through": [1, "1 + height"],
                "color": "#94a3b8",
                "dashed": True,
            },
            {
                "id": "C",
                "type": "glider",
                "on": "topLine",
                "x": 4,
                "y": 5,
                "name": "C",
                "control_id": "slide_vertex",
                "label": "拖动顶点 C",
            },
            {"id": "H", "type": "foot", "from": "C", "to": "segAB", "name": "H", "color": "#16a34a"},
            {"id": "tri", "type": "polygon", "vertices": ["A", "B", "C"], "color": "#2563eb", "fill": "#3b82f6", "fillOpacity": 0.16},
            {
                "id": "D",
                "type": "point",
                "x": "C.x + base",
                "y": "C.y",
                "name": "D",
                "color": "#7c3aed",
                "visibleWhen": "step >= 1",
            },
            {
                "id": "para",
                "type": "polygon",
                "vertices": ["A", "B", "D", "C"],
                "color": "#7c3aed",
                "fill": "#8b5cf6",
                "fillOpacity": 0.12,
                "visibleWhen": "step >= 1",
            },
        ],
        "controls": [
            {"id": "adjust_base", "kind": "slider", "param": "base", "label": "底边 a", "unit": " cm"},
            {"id": "adjust_height", "kind": "slider", "param": "height", "label": "高 h", "unit": " cm"},
        ],
        "readouts": [
            {"id": "vertex_x", "label": "顶点 C 横坐标", "expr": "C.x", "precision": 2},
            {"id": "base_length", "label": "底边 a", "expr": "base", "unit": " cm", "precision": 1},
            {"id": "height_length", "label": "高 h", "expr": "height", "unit": " cm", "precision": 1},
            {"id": "area_display", "label": "三角形面积 S", "expr": "0.5 * base * height", "areaOf": "tri", "unit": " cm²", "precision": 1},
        ],
        "steps": [
            {"title": "原始三角形", "narration": "给定底边 a 和对应的高 h，先观察三角形 ABC。"},
            {"title": "倍拼成平行四边形", "narration": "将全等三角形旋转 180° 拼合，得到等底等高的平行四边形 ABDC。"},
            {"title": "得出面积公式", "narration": "平行四边形面积为 a×h，因此三角形面积 S = 1/2 × a × h。"},
        ],
    }


def _triangle_learning_actions() -> list[dict]:
    return [
        {
            "control_id": "slide_vertex",
            "kind": "drag_on_path",
            "output_id": "vertex_x",
            "unchanged_ids": ["base_length", "height_length", "area_display"],
        },
        {
            "control_id": "adjust_base",
            "kind": "slider",
            "output_id": "area_display",
        },
        {
            "control_id": "adjust_height",
            "kind": "slider",
            "output_id": "area_display",
        },
    ]


def test_validate_scene_spec_accepts_valid_triangle_and_rejects_broken_specs():
    spec, errors = validate_scene_spec(
        _triangle_area_spec(), learning_actions=_triangle_learning_actions()
    )
    assert errors == []
    assert spec is not None

    # Dangling object reference caught before browser
    bad_ref = _triangle_area_spec()
    bad_ref["objects"][4]["on"] = "nonexistent_line"
    _, ref_errors = validate_scene_spec(bad_ref)
    assert any("nonexistent_line" in e for e in ref_errors)

    # Disallowed function / unknown variable caught before browser
    bad_expr = _triangle_area_spec()
    bad_expr["readouts"][3]["expr"] = "alert(base) + ghostVar"
    _, expr_errors = validate_scene_spec(bad_expr)
    assert any("alert" in e for e in expr_errors)
    assert any("ghostVar" in e for e in expr_errors)

    # Mismatched learning_actions caught before browser
    _, action_errors = validate_scene_spec(
        _triangle_area_spec(),
        learning_actions=[
            {"control_id": "missing_ctrl", "kind": "slider", "output_id": "missing_out"}
        ],
    )
    assert any("missing_ctrl" in e for e in action_errors)
    assert any("missing_out" in e for e in action_errors)


def test_compiled_triangle_scene_spec_passes_real_playwright_sandbox():
    pytest.importorskip("playwright.sync_api")

    spec, errors = validate_scene_spec(
        _triangle_area_spec(), learning_actions=_triangle_learning_actions()
    )
    assert errors == [] and spec is not None

    html_doc, runtime_libs = compile_scene_spec_to_html(spec)
    assert "board-v1" in runtime_libs
    assert "reactive" in runtime_libs
    assert "katex" in runtime_libs

    result = prerun_html_sandbox(
        html_doc,
        runtime_libs=runtime_libs,
        guardian_view=True,
        learning_actions=_triangle_learning_actions(),
        timeout_ms=10000,
        capture_screenshot=True,
    )
    assert result.passed is True, result.errors
    assert result.errors == ()
    assert result.interactions_tested >= 4
    assert result.screenshot_data_url is not None


def test_store_get_no_arg_fallback_and_pageerror_stack_in_sandbox():
    pytest.importorskip("playwright.sync_api")

    # Regression: store.get() without key returns full snapshot instead of undefined
    compat_html = """<!doctype html>
<html><head><meta charset="utf-8"></head><body>
  <div id="sl"></div>
  <div id="out"></div>
  <script>
    const R = window.MathStageReactive;
    const store = R.createStore({ base: 6, height: 4 });
    R.slider('#sl', store, 'base', { id: 'base_sl', label: '底边', min: 2, max: 10, step: 1, outputSelector: '#out' });
    store.subscribe(() => {
      const s = store.get();
      document.getElementById('out').textContent = 'S=' + (0.5 * s.base * s.height);
    });
  </script>
</body></html>"""
    ok_res = prerun_html_sandbox(
        compat_html, runtime_libs=["reactive"], timeout_ms=8000, capture_screenshot=False
    )
    assert ok_res.passed is True, ok_res.errors

    # Regression: JS runtime error includes function stack so courseware.revise doesn't debug blind
    broken_html = """<!doctype html>
<html><head><meta charset="utf-8"></head><body>
  <div id="stage">hello</div>
  <script>
    function brokenReadoutUpdater() {
      const missing = undefined;
      return missing.base;
    }
    brokenReadoutUpdater();
  </script>
</body></html>"""
    err_res = prerun_html_sandbox(
        broken_html, runtime_libs=[], timeout_ms=8000, capture_screenshot=False
    )
    assert err_res.passed is False
    assert any("JS 运行错误:" in e and "brokenReadoutUpdater" in e for e in err_res.errors), err_res.errors


def test_director_adapter_compiles_scene_spec_and_rejects_invalid_spec(monkeypatch):
    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareInvariantViolationError,
        VerificationBaseline,
    )
    from app.infrastructure.ai import mentor_courseware_adapters as adapters

    baseline = VerificationBaseline.create(
        confidence="high",
        stem_text="三角形面积公式推导",
        summary_answer="S = 1/2 * a * h",
        subject="math",
    )
    monkeypatch.setattr(
        adapters,
        "_call_chat_json",
        lambda **_: {
            "change_summary": "声明式三角形面积课件",
            "methodology_key": "倍拼转化法",
            "runtime_libs": ["board-v1", "reactive"],
            "fallback_summary": "S = 1/2 * a * h",
            "scene_spec": _triangle_area_spec(),
            "html_document": "",
        },
    )
    draft = adapters.ModelDirectorAdapter().draft_initial(
        prompt_text="制作讲解三角形面积计算的动态交互课件",
        baseline=baseline,
        learning_actions=tuple(_triangle_learning_actions()),
    )
    assert "MathStageBoard.mountSpec" in draft.html_document
    assert "board-v1" in draft.runtime_libs and "reactive" in draft.runtime_libs

    bad_spec = _triangle_area_spec()
    bad_spec["objects"][4]["on"] = "missing_line"
    monkeypatch.setattr(
        adapters,
        "_call_chat_json",
        lambda **_: {
            "change_summary": "坏声明",
            "runtime_libs": ["board-v1"],
            "fallback_summary": "summary",
            "scene_spec": bad_spec,
            "html_document": "",
        },
    )
    with pytest.raises(CoursewareInvariantViolationError, match="声明式场景校验失败"):
        adapters.ModelDirectorAdapter().draft_initial(
            prompt_text="制作讲解三角形面积计算的动态交互课件",
            baseline=baseline,
            learning_actions=tuple(_triangle_learning_actions()),
        )


def test_real_v3_output_contracts_accept_top_level_scene_spec_and_reject_empty_draft():
    import json
    from pathlib import Path

    from pydantic import ValidationError

    from app.agent_specs.admin_bundle import compile_bundle
    from app.agent_specs.contracts import validate_output
    from scripts.upgrade_mathstage import upgrade_learning_actions

    original = json.loads(
        (Path(__file__).parents[2] / "fixtures/mathstage-admin.json").read_text()
    )
    upgraded = upgrade_learning_actions(original)
    compiled = compile_bundle(upgraded["bundle"])

    author_payload = {
        "change_summary": "声明式三角形面积课件",
        "methodology_key": "倍拼转化法",
        "runtime_libs": ["board-v1", "reactive"],
        "fallback_summary": "S = 1/2 * a * h",
        "scene_spec": _triangle_area_spec(),
        "html_document": "",
    }
    for unit_id in ("courseware.author", "courseware.author-fast"):
        unit = compiled.catalog.units[unit_id]
        assert unit.output_contract == f"{unit_id}.output.v3"
        validate_output(unit, author_payload)

    # Empty html_document AND empty scene_spec must still be rejected by v3 contract.
    empty_payload = {**author_payload, "scene_spec": None, "html_document": ""}
    with pytest.raises(ValidationError):
        validate_output(
            compiled.catalog.units["courseware.author"], empty_payload
        )

    revise_unit = compiled.catalog.units["courseware.revise"]
    assert revise_unit.output_contract == "courseware.revise.output.v3"
    validate_output(
        revise_unit,
        {
            **author_payload,
            "patches": [],
            "requires_reverify": False,
            "is_visual_only": False,
        },
    )


def test_prerun_html_sandbox_prevalidates_embedded_scene_spec_before_browser():
    broken_html = """<!doctype html>
<html><body>
  <div id="stage"></div>
  <script type="application/json" id="mathstage-scene-spec">
    {"objects": [{"id": "C", "type": "glider", "on": "missing_line"}]}
  </script>
  <script>
    window.MathStageBoard.mountSpec('#stage', JSON.parse(document.getElementById('mathstage-scene-spec').textContent));
  </script>
</body></html>"""
    res = prerun_html_sandbox(
        broken_html,
        runtime_libs=["board-v1", "reactive"],
        learning_actions=_triangle_learning_actions(),
        capture_screenshot=False,
    )
    assert res.passed is False
    assert res.stage == "scene_spec_validation"
    assert any("missing_line" in e for e in res.errors), res.errors


def test_style_aliases_and_collect_all_diagnostics():
    # Cosmetic JSXGraph aliases & unknown style keys must NOT block compilation.
    spec_data = _triangle_area_spec()
    spec_data["objects"][2].pop("color", None)
    spec_data["objects"][2].pop("width", None)
    spec_data["objects"][2]["strokeColor"] = "#2b6cb0"
    spec_data["objects"][2]["strokeWidth"] = 3
    spec_data["objects"][2]["dash"] = 2
    spec_data["objects"][2]["customCosmeticProp"] = "ignored"
    spec_data["objects"][6].pop("fill", None)
    spec_data["objects"][6]["fillColor"] = "#2b6cb0"
    spec, errors = validate_scene_spec(spec_data, learning_actions=_triangle_learning_actions())
    assert errors == [] and spec is not None
    assert spec.objects[2].color == "#2b6cb0"
    assert spec.objects[2].width == 3
    assert spec.objects[2].dashed is True
    assert spec.objects[6].fill == "#2b6cb0"

    # Collect-All: schema error AND missing learning_actions are returned in ONE pass.
    broken = _triangle_area_spec()
    broken["objects"][0]["type"] = "bogus_shape"
    _, all_errors = validate_scene_spec(
        broken,
        learning_actions=[
            {"control_id": "dragVertexB", "kind": "drag_point", "output_id": "missingOut"}
        ],
    )
    assert any("bogus_shape" in e or "协议校验失败" in e for e in all_errors), all_errors
    assert any("dragVertexB" in e for e in all_errors), all_errors
    assert any("missingOut" in e for e in all_errors), all_errors

    # Putting drag_point in controls[] gives actionable placement guidance; slider destination_id is ignored.
    bad_drag_ctrl = _triangle_area_spec()
    bad_drag_ctrl["controls"].append({"id": "drag_vertex_B", "kind": "drag_point"})
    _, drag_ctrl_errs = validate_scene_spec(
        bad_drag_ctrl,
        learning_actions=[
            {"control_id": "drag_vertex_B", "kind": "drag_point", "output_id": "area_display"},
            {"control_id": "adjust_base", "kind": "slider", "output_id": "area_display", "destination_id": "max_value"},
        ],
    )
    assert any("objects[]" in e and "drag_vertex_B" in e for e in drag_ctrl_errs), drag_ctrl_errs
    assert not any("max_value" in e for e in drag_ctrl_errs), drag_ctrl_errs


def test_string_ternary_readout_and_expr_initialized_drag_point_pass_sandbox():
    pytest.importorskip("playwright.sync_api")

    spec_data = {
        "title": "平行四边形割补演示",
        "board": {"xRange": [-1, 12], "yRange": [-1, 8]},
        "params": {
            "base": {"init": 6, "min": 2, "max": 10, "step": 0.5},
            "height": {"init": 4, "min": 1, "max": 7, "step": 0.5},
            "cutMove": {"init": 0, "min": 0, "max": 1, "step": 0.1},
        },
        "objects": [
            {"id": "A", "type": "point", "x": 1, "y": 1, "fixed": True, "name": "A"},
            {"id": "B", "type": "point", "x": "1 + base", "y": 1, "fixed": False, "name": "B", "control_id": "dragVertexB"},
            {"id": "C", "type": "point", "x": "B.x + 2 * (1 - cutMove)", "y": "1 + height", "fixed": True, "name": "C"},
            {"id": "D", "type": "point", "x": "1 + 2 * (1 - cutMove)", "y": "1 + height", "fixed": True, "name": "D"},
            {"id": "poly", "type": "polygon", "vertices": ["A", "B", "C", "D"]},
        ],
        "controls": [
            {"id": "toggleCutMove", "kind": "slider", "param": "cutMove", "label": "割补演示", "min": 0, "max": 1, "step": 0.1}
        ],
        "readouts": [
            {"id": "bx_val", "label": "B 点横坐标", "expr": "B.x", "precision": 1},
            {"id": "transformationHint", "label": "割补提示", "expr": 'cutMove < 0.1 ? "原始平行四边形" : "已平移成长方形"'},
        ],
    }
    actions = [
        {"control_id": "dragVertexB", "kind": "drag_point", "output_id": "bx_val"},
        {"control_id": "toggleCutMove", "kind": "slider", "output_id": "transformationHint"},
    ]
    spec, errs = validate_scene_spec(spec_data, learning_actions=actions)
    assert errs == [] and spec is not None
    html_doc, libs = compile_scene_spec_to_html(spec)
    res = prerun_html_sandbox(
        html_doc, runtime_libs=libs, learning_actions=actions, timeout_ms=10000, capture_screenshot=False
    )
    assert res.passed is True, res.errors


def test_board_v1_routes_to_complex_strong_path_and_reactive_docs_list_all_11_kinds(monkeypatch):
    from types import SimpleNamespace

    from app.application.ports.mentor_courseware import CoursewareIntent
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai import mentor_courseware_adapters as adapters
    from app.infrastructure.media.html_sandbox import PRIMITIVE_DOCS

    for kind in (
        "slider",
        "toggle",
        "stepper",
        "playback",
        "drag_point",
        "drag_on_path",
        "drag_handle",
        "hotspot_select",
        "predict_verify",
        "preset_state",
        "reset_all",
    ):
        assert kind in PRIMITIVE_DOCS["reactive"]

    fake_unit = SimpleNamespace(
        output_contract="courseware.plan.output.v3",
        output_schema={
            "properties": {
                "recommended_primitives": {
                    "items": {"enum": ["board-v1", "reactive", "katex"]}
                }
            }
        },
    )
    monkeypatch.setattr(
        "app.agent_specs.definitions.load_definitions",
        lambda: SimpleNamespace(units={"courseware.plan": fake_unit}),
    )
    monkeypatch.setattr(
        adapters,
        "_call_chat_json",
        lambda **_: {
            "recommended_primitives": ["board-v1", "reactive", "katex"],
            "complexity": "standard",
            "learning_actions": [
                {
                    "control_id": "dragVertexB",
                    "kind": "drag_point",
                    "output_id": "areaDisplay",
                    "expected_text": "面积 = 底 × 高",
                }
            ],
        },
    )
    baseline = VerificationBaseline.create(
        confidence="high",
        stem_text="平行四边形面积推导",
        summary_answer="S = a * h",
        subject="math",
    )
    planned = adapters.ModelDirectorAdapter().plan_primitives(
        prompt_text="制作平行四边形面积动态交互课件",
        baseline=baseline,
    )
    # Even when a legacy Admin plan prompt emits board-v1/reactive, plan_primitives filters
    # them out so new generations default to native SVG/Canvas 2D on the strong author path.
    assert isinstance(planned, CoursewareIntent)
    assert planned.primitives == ("katex",)
    assert planned.complexity == "complex"


def test_native_svg_pointer_drag_and_slider_smoke_test_without_private_libs():
    pytest.importorskip("playwright.sync_api")

    native_html = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>原生 SVG 平行四边形面积演示</title></head>
<body>
  <h2>平行四边形面积 = 底 × 高</h2>
  <svg id="stage" width="420" height="240" viewBox="0 0 420 240" style="border:1px solid #cbd5e1">
    <polygon id="para" fill="rgba(37,99,235,0.18)" stroke="#1d4ed8" stroke-width="2.5"></polygon>
    <circle id="handleC" data-draggable="true" r="10" fill="#dc2626" style="cursor:grab;touch-action:none"></circle>
  </svg>
  <div>
    <label>底边 a: <input id="base" type="range" min="3" max="10" step="0.5" value="6"></label>
    <button id="nextBtn" type="button">下一步</button>
    <button id="resetBtn" type="button">重置</button>
    <div id="readout">面积 = 24 cm²</div>
  </div>
  <script>
    let base = 6, height = 4, offset = 2, step = 0;
    const poly = document.getElementById('para');
    const handle = document.getElementById('handleC');
    const readout = document.getElementById('readout');
    const baseInput = document.getElementById('base');
    function render() {
      const s = 30, ax = 40, ay = 200;
      const bx = ax + base * s, dx = ax + offset * s, dy = ay - height * s, cx = bx + offset * s;
      poly.setAttribute('points', `${ax},${ay} ${bx},${ay} ${cx},${dy} ${dx},${dy}`);
      handle.setAttribute('cx', String(dx));
      handle.setAttribute('cy', String(dy));
      readout.textContent = `底=${base}cm 高=${height}cm 面积=${(base * height).toFixed(1)} cm² 步骤=${step}`;
    }
    baseInput.addEventListener('input', () => { base = Number(baseInput.value); render(); });
    document.getElementById('nextBtn').addEventListener('click', () => { step = Math.min(3, step + 1); render(); });
    document.getElementById('resetBtn').addEventListener('click', () => { base = 6; offset = 2; step = 0; baseInput.value = '6'; render(); });
    let dragging = false;
    handle.addEventListener('pointerdown', e => { dragging = true; handle.setPointerCapture(e.pointerId); });
    handle.addEventListener('pointermove', e => {
      if (!dragging) return;
      const rect = document.getElementById('stage').getBoundingClientRect();
      offset = Math.max(0, Math.min(5, (e.clientX - rect.left - 40) / 30));
      render();
    });
    handle.addEventListener('pointerup', () => { dragging = false; });
    render();
  </script>
</body></html>"""
    ok = prerun_html_sandbox(
        native_html, runtime_libs=[], timeout_ms=10000, capture_screenshot=True
    )
    assert ok.passed is True, ok.errors
    assert ok.interactions_tested >= 4

    # Adversarial: dead native slider (no input listener -> no visual or text change) must be caught.
    dead_slider_html = """<!doctype html>
<html><body>
  <h2>死滑块测试</h2>
  <input id="dead" type="range" min="1" max="10" value="3">
  <div id="info">固定文本</div>
</body></html>"""
    bad = prerun_html_sandbox(
        dead_slider_html, runtime_libs=[], timeout_ms=8000, capture_screenshot=False
    )
    assert bad.passed is False
    assert any("native slider" in e and "未观察到变化" in e for e in bad.errors), bad.errors


def test_draft_revision_falls_back_to_full_html_on_patch_mismatch(monkeypatch):
    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareVersion,
        VerificationBaseline,
    )
    from app.infrastructure.ai import mentor_courseware_adapters as adapters

    current = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash="h1",
        change_summary="v1",
        verification_status="verified",
        steps=(),
        html_document="<html><body><div>old</div></body></html>",
        runtime_libs=("katex",),
        fallback_summary="summary",
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="平行四边形面积", summary_answer="S=ah", subject="math"
    )
    calls = []

    def fake_call(**kwargs):
        calls.append(kwargs["user"])
        if len(calls) == 1:
            return {
                "change_summary": "patch attempt",
                "runtime_libs": ["katex"],
                "fallback_summary": "summary",
                "patches": [{"search": "nonexistent snippet", "replace": "new"}],
                "html_document": "",
            }
        return {
            "change_summary": "full html fallback",
            "runtime_libs": ["katex"],
            "fallback_summary": "summary",
            "patches": [],
            "html_document": "<html><body><div>updated with vertex drag</div></body></html>",
        }

    monkeypatch.setattr(adapters, "_call_chat_json", fake_call)
    res = adapters.ModelDirectorAdapter().draft_revision(
        current_version=current,
        baseline=baseline,
        instruction="支持拖动平行四边形顶点",
    )
    assert len(calls) == 2
    assert "force_full_html" in calls[1]
    assert "updated with vertex drag" in res.html_document
    assert res.change_summary == "full html fallback"






def test_independent_geometric_oracle_catches_off_rail_vertex_and_frozen_slider():
    pytest.importorskip("playwright.sync_api")

    # Adversarial 1: C is mistakenly a free drag_point instead of a glider on topLine.
    # Dragging C moves it off y = 1 + height, changing the real triangle area while
    # the readout `0.5 * base * height` stays constant -> independent Shoelace oracle catches it!
    off_rail = _triangle_area_spec()
    off_rail["objects"][4] = {
        "id": "C",
        "type": "point",
        "x": 4,
        "y": 5,
        "name": "C",
        "control_id": "slide_vertex",
        "label": "拖动顶点 C",
    }
    spec1, errs1 = validate_scene_spec(off_rail)
    assert errs1 == [] and spec1 is not None
    html1, libs1 = compile_scene_spec_to_html(spec1)
    res1 = prerun_html_sandbox(
        html1, runtime_libs=libs1, timeout_ms=10000, capture_screenshot=False
    )
    assert res1.passed is False
    assert any("渲染面积" in e and "不一致" in e for e in res1.errors), res1.errors

    # Adversarial 2: slider updates a readout number without moving any rendered geometry point.
    frozen = {
        "title": "假联动测试",
        "board": {"xRange": [-1, 10], "yRange": [-1, 8]},
        "params": {"k": {"init": 2, "min": 1, "max": 8, "step": 1}},
        "objects": [
            {"id": "A", "type": "point", "x": 1, "y": 1, "fixed": True, "name": "A"},
            {"id": "B", "type": "point", "x": 5, "y": 1, "fixed": True, "name": "B"},
            {"id": "segAB", "type": "segment", "from": "A", "to": "B"},
        ],
        "controls": [
            {"id": "fake_slider", "kind": "slider", "param": "k", "label": "参数 k"}
        ],
        "readouts": [
            {"id": "k_val", "label": "读数 k", "expr": "k"}
        ],
    }
    spec2, errs2 = validate_scene_spec(frozen)
    assert errs2 == [] and spec2 is not None
    html2, libs2 = compile_scene_spec_to_html(spec2)
    res2 = prerun_html_sandbox(
        html2,
        runtime_libs=libs2,
        learning_actions=[{"control_id": "fake_slider", "kind": "slider", "output_id": "k_val"}],
        timeout_ms=10000,
        capture_screenshot=False,
    )
    assert res2.passed is False
    assert any("几何对象坐标未同步变化" in e for e in res2.errors), res2.errors



