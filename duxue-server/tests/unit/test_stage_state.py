import pytest
from playwright.sync_api import sync_playwright

from app.infrastructure.media.html_sandbox import (
    assemble_sandbox_html,
    prerun_html_sandbox,
)
from app.infrastructure.media.stage_state import stage_manifest
from html_sandbox_executor.server import _verify_orbit

ORBIT = """<!doctype html><body>
<label>移动地球观察地轴与太阳的相对方向
<input type="range" data-dx-param="phase" min="0" max="360" value="45" data-dx-unit="deg"></label>
<svg width="300" height="300" viewBox="-150 -150 300 300" data-dx-model="orbit">
<circle data-dx-sun cx="0" cy="0" r="24"/>
<g id="planet"><circle data-dx-earth cx="0" cy="0" r="14"/>
<line data-dx-axis x1="-8" y1="20" x2="8" y2="-20" stroke="red"/></g>
</svg><script>
const phase=document.querySelector('input');
const earth=document.getElementById('planet');
function move(){
 const a=Number(phase.value);
 earth.setAttribute('transform','rotate('+a+') translate(95 0) rotate('+(-a)+')');
}
phase.addEventListener('input',move);move();
</script></body>"""


def test_orbit_checks_transformed_endpoints_and_restores_control():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_content(assemble_sandbox_html(ORBIT))
        assert _verify_orbit(page) == []
        assert page.locator("input").input_value() == "45"
        page.close()
        page = browser.new_page()
        page.set_content(assemble_sandbox_html(ORBIT.replace("(-a)", "0")))
        assert "地轴方向" in _verify_orbit(page)[0]
        page.locator("#planet").evaluate("node => node.style.opacity = 0")
        assert "无法读取" in _verify_orbit(page)[0]
        browser.close()


def test_orbit_preflight_blocks_false_axis_even_with_forged_legacy_state():
    source = ORBIT.replace("(-a)", "0").replace(
        "const phase",
        "window.__MATHSTAGE_SCENE_STATE__=()=>({orbit:{correct:true}});const phase",
    )
    result = prerun_html_sandbox(source, capture_screenshot=False)
    assert not result.passed
    assert "地轴方向" in str(result.errors)


def test_isolated_frame_only_replies_to_a_port_and_never_exports_geometry():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_content('<iframe sandbox="allow-scripts"></iframe>')
        page.evaluate(
            """html => new Promise(done=>{
          const frame=document.querySelector('iframe');
          frame.onload=()=>done(true); frame.srcdoc=html;
        })""",
            assemble_sandbox_html(ORBIT),
        )
        result = page.evaluate("""() => new Promise(resolve=>{
          const {port1,port2}=new MessageChannel();
          port1.onmessage=e=>resolve(e.data);
          document.querySelector('iframe').contentWindow.postMessage({type:'mathstage:read'},'*',[port2]);
          setTimeout(()=>resolve(null),500);
        })""")
        assert result == {"version": 1, "parameters": {"phase": 45}}
        browser.close()


def test_only_bounded_numeric_controls_are_registered():
    manifest = stage_manifest(
        ORBIT
        + """
      <input type="number" id="other"><input type="range" data-dx-param="dup"><input type="range" data-dx-param="dup">
      <input type="range" data-dx-param="x" data-dx-unit="&lt;/script&gt;">
      <input type="range" id="legacy"><input type="range" data-dx-param="unbounded" max="Infinity">
      <input type="text" id="text"><input type="hidden" id="secret">"""
    )
    assert manifest == {
        "controls": {"phase": {"min": 0, "max": 360, "unit": "deg"}},
        "orbit": True,
    }


@pytest.mark.parametrize("value", [True, "123", float("inf"), None])
def test_snapshot_protocol_rejects_non_numbers(value):
    from uuid import uuid4

    from app.application.ports.stage_observation import StageObservation

    with pytest.raises(ValueError):
        StageObservation(
            thread_id=uuid4(), artifact_id=uuid4(), version=1, parameters={"x": value}
        )


def test_mentor_transport_preserves_current_observation_without_changing_question(
    monkeypatch,
):
    import json

    from app.application.capabilities.workspace.guardian_mentor import (
        QwenMentorExplainGateway,
    )
    from app.bootstrap.settings import settings
    from app.infrastructure.ai import components

    observation = {"parameters": {"tilt": {"value": 0, "unit": "deg"}}}
    sent = []

    class Captured(BaseException):
        pass

    def capture(**kwargs):
        sent.append(json.dumps(kwargs["messages"], ensure_ascii=False))
        raise Captured

    monkeypatch.setattr(components, "complete_json_chat", capture)
    gateway = QwenMentorExplainGateway(settings)
    for current in [observation, None]:
        with pytest.raises(Captured):
            gateway.explain(
                content="为什么一样？",
                verified_solution=None,
                recent_utterances=[],
                current_images=[],
                stage_observation=current,
            )
    assert "stage_observation" in sent[0] and "tilt" in sent[0]
    assert "tilt" not in sent[1]
