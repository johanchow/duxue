from uuid import uuid4

import pytest
from playwright.sync_api import sync_playwright
from pydantic import ValidationError

from app.application.ports.stage_observation import StageObservation
from app.infrastructure.media.html_sandbox import (
    assemble_sandbox_html,
    prerun_html_sandbox,
)

HTML = """<!doctype html><body><div id="root"></div><script>
const shell=MathStageShell.mount('#root',{teachingMode:'problem_walkthrough',
 onChange(s) { document.querySelector('#dx-stage-root').innerHTML =
   '<svg viewBox="0 0 200 100"><circle cy="50" r="25" cx="'+(40+s.currentStep*100)+'"/></svg>'; },
 subquestions:[{id:'q1',label:'第一问',steps:[
 {text:'观察起点',progress:0},{caption:'请预测终点',waitForStudent:true,progress:1}]},
 {id:'q2',label:'第二问',steps:[{text:'回顾变化'}]}]});
</script></body>"""


def test_live_step_bridge():
    doc = assemble_sandbox_html(HTML, ["shell", "kit"])
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_content('<iframe sandbox="allow-scripts"></iframe>')
        page.locator("iframe").evaluate("(f, doc)=>f.srcdoc=doc", doc)
        page.frame_locator("iframe").locator(".dx-wt-step").first.wait_for(timeout=3000)

        def send(**args):
            return page.evaluate(
                """args=>new Promise(resolve=>{
              const c=new MessageChannel();
              c.port1.onmessage=e=>resolve(e.data);
              document.querySelector('iframe').contentWindow.postMessage(args,'*',[c.port2]);
              setTimeout(()=>resolve(null),500);
            })""",
                args,
            )

        assert send(type="mathstage:read")["currentStep"] == 0
        target = {
            "type": "mathstage:control",
            "op": "gotoStep",
            "subquestionId": "q1",
            "currentStep": 1,
        }
        assert send(**target)["status"] == "applied"
        assert send(**target)["currentStep"] == 1
        assert send(**{**target, "currentStep": 2})["status"] == "rejected"
        assert (
            send(**{**target, "subquestionId": "q2", "currentStep": 0})["subquestionId"]
            == "q2"
        )
        assert send(**target)["currentStep"] == 1
        assert send(type="mathstage:control", op="eval")["status"] == "rejected"
        assert "text" not in send(type="mathstage:read")
        browser.close()


def test_preflight_projects_narration():
    result = prerun_html_sandbox(
        HTML, runtime_libs=["kit", "shell"], capture_screenshot=False
    )
    assert result.passed, result.errors
    assert result.teaching["questions"]["q1"][1] == {
        "text": "请预测终点",
        "wait": True,
        "progress": 1,
    }


def test_observation_validates_step_pairs():
    base = {
        "thread_id": uuid4(),
        "artifact_id": uuid4(),
        "version": 2,
        "view": "walkthrough",
    }
    StageObservation(**base, subquestion_id="q1", current_step=0)
    for invalid in (
        {"current_step": 1},
        {"subquestion_id": "q1"},
        {"progress": 2},
        {"subquestion_id": "q1", "current_step": True},
    ):
        with pytest.raises(ValidationError):
            StageObservation(**base, **invalid)


EXPLORE = """<!doctype html><body><div id="root"></div><script>
const shell = MathStageShell.mount('#root',{stages:[{id:'a',label:'测量',narration:'拖动边长看看面积。'},
  {id:'b',label:'观察',narration:'比较面积。'}],controls:[
  {kind:'slider',id:'x',label:'长度',min:0,max:10,value:3,paramKey:'length',unit:'cm'}],
  readouts:[{key:'a',label:'面积',outputKey:'area'}]});
function draw(x){
 shell.stageRoot.innerHTML='<svg viewBox="0 0 120 120"><rect width="'+(10*x)+'" height="'+(10*x)+'" fill="blue"/></svg>';
 shell.render({}, {caption:x===3?'当前长度三厘米':'长度已变',readouts:{a:x*x},controls:{x:{value:x}}});
}
shell.setActionHandler(a=>draw(a.type==='set'?Number(a.value):3));
draw(3);
</script></body>"""


def test_exploration_reads_dynamic_controls_and_rejects_stale_introduction():
    doc = assemble_sandbox_html(EXPLORE, ["shell", "kit"])
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_content(doc)
        snapshot = page.evaluate("() => window.__DX_STAGE_STATE__('parameters')")
        assert snapshot["parameters"] == {"length": 3}
        assert snapshot["observations"] == {"area": 9}
        assert (
            page.evaluate("MathStageShell.teachingManifest().intro") == "当前长度三厘米"
        )
        page.evaluate(
            "shell.render({}, {stageIndex:1,caption:'长度已变',readouts:{a:16}})"
        )
        status = page.evaluate("""()=> new Promise(resolve=>{
            const c = new MessageChannel();
            c.port1.onmessage = e => resolve(e.data.status);
            window.postMessage({type:'mathstage:control',op:'intro',caption:'当前长度三厘米'},'*',[c.port2]);
        })""")
        assert status == "rejected"
        guide = page.evaluate("""()=> new Promise(resolve=>{
            const c = new MessageChannel();
            c.port1.onmessage = e => resolve(e.data);
            window.postMessage({type:'mathstage:control',op:'guide'},'*',[c.port2]);
        })""")
        assert guide == {"status": "applied", "guideIndex": 1}
        browser.close()


def test_question_only_resolves_text_from_pinned_version(monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.application.queries import stage_observation as query

    thread, identifier = uuid4(), uuid4()
    row = SimpleNamespace(id=identifier, title="测量", source_thread_id=thread)
    source = {"teaching": {"questions": {"q1": [{"text": "先观察"}]}}}
    monkeypatch.setattr(query, "owned_stage", lambda *a, **kw: (row, source))
    obs = StageObservation(
        thread_id=thread,
        artifact_id=identifier,
        version=1,
        view="walkthrough",
        subquestion_id="q1",
        current_step=0,
    )
    assert (
        query.resolve_observation(None, None, "ward", thread, obs)["step_text"]
        == "先观察"
    )
    with pytest.raises(HTTPException) as err:
        query.resolve_observation(
            None, None, "ward", thread, obs.model_copy(update={"current_step": 1})
        )
    assert err.value.status_code == 422
