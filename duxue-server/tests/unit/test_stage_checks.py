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
