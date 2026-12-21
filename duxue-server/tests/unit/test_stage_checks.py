import json

from playwright.sync_api import sync_playwright

from app.infrastructure.ai import client
from app.infrastructure.media.html_sandbox import (
    assemble_sandbox_html,
    prerun_html_sandbox,
)
from html_sandbox_executor.stage_checks import verify_checks


def check(op, field, x, **extra):
    return {"op": op, "set": {"x": x}, "field": field, **extra}


CHECKS = [
    check("equal", "time", 2, then={"x": 4}),
    check("ratio", "distance", 2, then={"x": 4}, factor=2),
    check("opposite", "current", -1, then={"x": 1}),
    check("conservation", "total", 5, parts=["purple", "white"]),
    check("undefined", "slope", 0),
    check("approx", "area", 4, expected=12),
]
HTML = """<!doctype html><body data-dx-checks='CHECKS'>
<label>拖动观察不同参数下的实验结果<input type="range" min="-8" max="8" value="0" data-dx-param="x" id="slider"></label>
<span data-dx-output="total">500</span><span data-dx-output="purple">362</span>
<span data-dx-output="white">138</span><span data-dx-output="time" data-dx-unit="s">1.43</span>
<span data-dx-output="distance" id="d"></span><span data-dx-output="current" id="i"></span>
<span data-dx-output="slope" id="s"></span><span data-dx-output="area" id="a"></span>
<span hidden data-dx-output="hidden">42</span><span data-dx-output="invalid">123abc</span>
<script>
function render(){
 const x=slider.valueAsNumber;
 d.textContent=x*1.43;i.textContent=-x;s.textContent=x===0?'未定义':2+x;
 a.textContent=x*(6-.75*x);
}
slider.oninput=render; render();
</script></body>"""


def test_stage_checks_in_real_executor():
    result = prerun_html_sandbox(HTML.replace("CHECKS", json.dumps(CHECKS)))
    assert result.passed, result.errors
    assert len(result.stage_checks) == 6
    assert result.stage_checks[3]["samples"] == [[500, 362, 138]]


def test_only_visible_registered_values_and_negative_controls():
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page()
        page.set_content(assemble_sandbox_html(HTML))
        result = page.evaluate("()=>window.__DX_STAGE_STATE__('parameters')")
        assert result["version"] == 2 and result["parameters"] == {"x": 0}
        assert result["observations"] == {
            "total": 500,
            "purple": 362,
            "white": 138,
            "time": 1.43,
            "distance": 0,
            "current": 0,
            "slope": None,
            "area": 0,
        }
        for invalid in [
            check("equal", "distance", 1, then={"x": 2}),
            check("ratio", "distance", 1, then={"x": 2}, factor=3),
            check("opposite", "time", -1, then={"x": 1}),
            check("conservation", "total", 3, parts=["purple", "area"]),
            check("undefined", "hidden", 0),
            check("undefined", "missing", 0),
            check("approx", "area", 2, expected=12),
            check("approx", "time", 10, expected=1.43),
            check("approx", "time", 2, expected=1.43, script="alert(1)"),
            check("equal", "time", 2, then={"x": 2}),
        ]:
            assert verify_checks(page, HTML.replace("CHECKS", json.dumps([invalid])))[
                0
            ], invalid
        page.set_content(assemble_sandbox_html(HTML.replace("'未定义'", "2")))
        assert verify_checks(page, HTML.replace("CHECKS", json.dumps([CHECKS[4]])))[0]
        assert verify_checks(page, "<body>legacy</body>") == ([], [])


def test_repair_reserves_time_and_resets(monkeypatch):
    now = 0
    monkeypatch.setattr(client, "monotonic", lambda: now)
    with client.repair_budget(120):
        assert client.can_start_repair()
        with client.model_time_budget(15):
            assert not client.can_start_repair()
        now = 100
        assert not client.can_start_repair()
    assert client.can_start_repair()


def test_delivery_does_not_expose_internal_checks_or_edit_scripts():
    from app.presentation.artifact import render_stage

    source = HTML.replace("CHECKS", json.dumps(CHECKS)).replace(
        "<body ", '<body class="dx-stage" '
    )
    source += "<script>const example = 'data-dx-checks';</script>"
    html = render_stage(source, None, guardian_view=False)
    assert '<body class="dx-stage">' in html
    assert "data-dx-checks=" not in html and "data-dx-output=" in html
    assert "const example = 'data-dx-checks';" in html


def test_outputs_only_and_invalid_values():
    from uuid import uuid4

    import pytest

    from app.application.ports.stage_observation import StageObservation

    base = {"thread_id": uuid4(), "artifact_id": uuid4(), "version": 2}
    assert StageObservation(**base, observations={"slope": None}).parameters == {}
    for value in ["2", False, float("nan"), 1e13]:
        with pytest.raises(ValueError):
            StageObservation(**base, observations={"x": value})


def test_click_path_checks_stage_lock_reentry_reset_and_delivery():
    from app.presentation.artifact import render_stage

    path = [{"blocked": "add"}] + [
        {"click": key, "output": "reading", "expect": expected}
        for key, expected in [
            ("mark", "标记0"), ("add", "标记1"), ("other", "器材"),
            ("back", "标记1"), ("retry", "标记0"), ("reset", "初始")
        ]
    ] + [{"blocked": "add"}]
    html = """<!doctype html><body data-dx-path='PATH'>
    <h2>标记水线后添加石头，切换模式再回看</h2><div id="reading">初始</div>
    <button id="mark" onclick="add.disabled=false;show()">标记</button>
    <button id="add" disabled onclick="n++;show()">添石</button>
    <button id="other" onclick="reading.textContent='器材'">器材</button>
    <button id="back" onclick="show()">返回</button>
    <button id="retry" onclick="n=0;show()">重试</button>
    <button id="reset" onclick="n=0;add.disabled=true;reading.textContent='初始'">全部重置</button>
    <script>let n=0;function show(){reading.textContent='标记'+n}</script></body>"""
    html = html.replace("PATH", json.dumps(path, ensure_ascii=False))
    assert "data-dx-path" not in render_stage(html, (), guardian_view=True)
    result = prerun_html_sandbox(html, require_direct_interaction=True)
    assert result.passed, result.errors
    assert len(result.stage_checks) == 6
    broken = prerun_html_sandbox(html.replace(" disabled onclick", " onclick"))
    assert not broken.passed and "前置条件" in str(broken.errors)


def test_svg_group_click_uses_a_painted_child_not_the_gap():
    html = """<!doctype html><body><h2>选择任意一个绿色区域观察器官名称</h2>
    <svg width="300" height="100">
      <rect width="300" height="100" fill="gray"/>
      <g id="leaf" onclick="result.textContent='叶绿体'">
        <circle cx="40" cy="50" r="20"/><circle cx="260" cy="50" r="20"/>
      </g>
    </svg><div id="result">未选择</div>
    <div hidden data-dx-path='[{"click":"leaf","output":"result","expect":"叶绿体"}]'></div>
    </body>"""
    result = prerun_html_sandbox(html, require_direct_interaction=True)
    assert result.passed, result.errors
    assert result.stage_checks[0]["after"] == "叶绿体"


def test_click_path_combines_with_numeric_checks_and_ignores_script_literals():
    html = HTML.replace("CHECKS", json.dumps(CHECKS[:1])).replace(
        "</body>", """<button id="pick" onclick="detail.textContent='等时'">比较</button>
        <span id="detail">观察</span><script>const attr="data-dx-path";</script></body>"""
    )
    ordinary = prerun_html_sandbox(html)
    assert ordinary.passed and len(ordinary.stage_checks) == 1
    path = """<div hidden data-dx-path='[{"click":"pick","output":"detail"}]'></div>"""
    combined = prerun_html_sandbox(html.replace("</body>", path + "</body>"))
    assert combined.passed, combined.errors
    assert combined.stage_checks[0]["after"] == "等时"
    assert combined.stage_checks[1:] == ordinary.stage_checks


def test_attribute_swallows_script_reports_source_before_browser():
    html = """<!doctype html><body>
<span data-tex='g=10 N/kg></span>
<script>document.querySelector('span').textContent='重力常量示意';</script></body>"""
    result = prerun_html_sandbox(html)
    assert result.stage == "html_structure"
    assert "data-tex" in result.errors[0] and "第 2 行" in result.errors[0]


def test_moving_slider_can_be_operated_but_dead_slider_still_fails():
    html = """<!doctype html><body><style>@keyframes slide {to {transform:translateX(160px)}}
    input {animation:slide 1s linear infinite alternate}</style>
    <p>调整自变量并观察实验读数如何变化</p><div id="reading">0</div>
    <input id="motion" type="range" value="0" oninput="reading.textContent=this.value"></body>"""
    result = prerun_html_sandbox(html, require_direct_interaction=True)
    assert result.passed, result.errors
    dead = prerun_html_sandbox(html.replace("reading.textContent=this.value", ""))
    assert not dead.passed and "未观察到变化" in str(dead.errors)


def test_slider_position_retries_only_one_timeout():
    from unittest.mock import Mock

    import pytest
    from playwright.sync_api import Error, TimeoutError

    from html_sandbox_executor.server import _position_native_slider

    slider = Mock()
    slider.evaluate.side_effect = [TimeoutError("busy"), None]
    _position_native_slider(slider)
    assert slider.evaluate.call_count == 2
    slider.evaluate.reset_mock()
    slider.evaluate.side_effect = TimeoutError("busy")
    with pytest.raises(TimeoutError):
        _position_native_slider(slider)
    assert slider.evaluate.call_count == 2
    slider.evaluate.reset_mock()
    slider.evaluate.side_effect = Error("invalid script")
    with pytest.raises(Error):
        _position_native_slider(slider)
    assert slider.evaluate.call_count == 1


def test_structural_guard_distinguishes_encoded_examples_and_duplicate_controls():
    from app.infrastructure.media.html_sandbox import _structure_errors

    assert not _structure_errors("""<span title="&lt;/span&gt;&lt;script&gt;">例</span>
        <script>const example = "<button id='a'>";</script><button id="a">开始</button>""")
    assert "ID 重复" in _structure_errors('<div id="a"></div><input id="a">')[0]


def test_nested_repair_window_cannot_extend_outer_deadline(monkeypatch):
    now = [0]
    monkeypatch.setattr(client, "monotonic", lambda: now[0])
    with client.repair_budget(30), client.repair_budget(120):
        now[0] = 10
        assert not client.can_start_repair()
    assert client.can_start_repair()
