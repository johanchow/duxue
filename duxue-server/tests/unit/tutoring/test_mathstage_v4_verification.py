"""Phase 1 tests: multi-state storyboard capture, 4-state scientific gate, and 6-case tri-state regressions."""

from __future__ import annotations

import base64
import json
from io import BytesIO

import pytest
from PIL import Image

from app.application.tools.workflows.courseware.mathstage_workflow import (
    Exploration,
    produce,
)
from app.application.ports.mentor_courseware import (
    DirectorDraftResult,
    HtmlSandboxCheckResult,
    PedagogicalJudgeResult,
)
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareInvariantViolationError,
    VerificationBaseline,
)
from app.infrastructure.ai import mentor_courseware_adapters as adapters
from app.infrastructure.media.html_sandbox import prerun_html_sandbox
from tests.unit.tutoring.test_html_courseware_gates import _setup


def test_sandbox_captures_multistate_storyboard_for_click_path_and_slider():
    click_html = """<!DOCTYPE html><html><body>
      <svg viewBox="0 0 400 260" width="400" height="260">
        <rect x="0" y="130" width="400" height="130" fill="#dbeafe"/>
        <rect id="boat" x="140" y="100" width="120" height="40" fill="#94a3b8"/>
      </svg>
      <button id="board" onclick="document.getElementById('boat').setAttribute('y','120');document.getElementById('out').textContent='大象已上船，船体下沉';">大象上船</button>
      <button id="stone" onclick="document.getElementById('boat').setAttribute('y','120');document.getElementById('out').textContent='装入8块石头对齐水线';">装石头</button>
      <div id="out">空船浮在水面</div>
      <div hidden data-dx-path='[{"click":"board","output":"out"},{"click":"stone","output":"out"}]'></div>
    </body></html>"""
    res = prerun_html_sandbox(click_html, capture_screenshot=True, require_direct_interaction=True)
    assert res.passed, res.errors
    assert res.screenshot_data_url is not None
    assert res.storyboard_data_url is not None
    assert len(res.frame_labels) >= 3
    raw = base64.b64decode(res.storyboard_data_url.split(",", 1)[1])
    img = Image.open(BytesIO(raw))
    assert img.width >= 960  # stitched horizontally (>= 2 frames * 480px)

    slider_html = """<!DOCTYPE html><html><body>
      <input id="mass" type="range" min="0" max="100" value="10"
        oninput="document.getElementById('val').textContent='总重 ' + this.value + ' kg'">
      <div id="val">总重 10 kg</div>
    </body></html>"""
    res2 = prerun_html_sandbox(slider_html, capture_screenshot=True, require_direct_interaction=True)
    assert res2.passed, res2.errors
    assert res2.storyboard_data_url is not None
    assert len(res2.frame_labels) >= 3  # initial + max + reverse min
    assert any("max" in lbl for lbl in res2.frame_labels)
    assert any("min" in lbl for lbl in res2.frame_labels)


def test_judge_adapter_attaches_storyboard_and_enforces_scientific_veto(monkeypatch):
    captured: list[dict] = []

    def fake_call(**kwargs):
        captured.append(kwargs)
        # Even if model mistakenly outputs passed=True, scientific_status="failed" must force passed=False.
        return {
            "passed": True,
            "scientific_status": "failed",
            "critique": "加石头时船底反而向上移动，违背浮力规律",
            "issues": ["svg_y_inverted"],
        }

    monkeypatch.setattr(adapters, "_call_chat_json", fake_call)
    judge = adapters.ModelPedagogicalJudgeAdapter()
    baseline = VerificationBaseline.create(
        confidence="low", summary_answer="", subject="principle_demo", stem_text="曹冲称象"
    )
    draft = DirectorDraftResult(
        change_summary="曹冲称象",
        methodology_key="等效替代",
        html_document="<html><body>demo</body></html>",
    )
    verdict = judge.review(
        prompt_text="曹冲称象",
        baseline=baseline,
        draft=draft,
        screenshot_data_url="data:image/jpeg;base64,AAA",
        storyboard_data_url="data:image/jpeg;base64,BBB",
        frame_labels=("initial", "click #board", "click #stone"),
    )
    assert verdict.passed is False
    assert verdict.scientific_status == "failed"
    user_parts = captured[0]["user"]
    assert isinstance(user_parts, list) and len(user_parts) == 3  # text + screenshot + storyboard
    payload = json.loads(user_parts[0]["text"])
    assert payload["storyboard_frames"] == ["initial", "click #board", "click #stone"]
    assert "多态对照连环图" in payload["storyboard_note"]


def test_scientific_failed_blocks_delivery_without_broken_fallback_summary():
    cid, repo, _, _, _, judge, renderer, _, orch = _setup()
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
        passed=True,
        screenshot_data_url="data:image/jpeg;base64,BROKENSHOT",
        storyboard_data_url="data:image/jpeg;base64,STORY",
        frame_labels=("initial", "click #board"),
    )
    judge.review.return_value = PedagogicalJudgeResult(
        passed=False,
        scientific_status="failed",
        critique="大象上船后船反而向上移动 72px，方向错误",
        issues=("boat_moves_up_on_load",),
    )
    orch.run_initial(cid)
    cw = repo.get(cid)
    assert cw.status == "failed"
    assert cw.versions == []  # never published broken animation, screenshot, or summary!
    assert "scientific" in (cw.failure_reason or "") or cw.failure_reason == "production_failed"


def test_insufficient_evidence_never_marks_verified_and_blocks_ward_exploration():
    cid, repo, _, _, _, judge, renderer, _, orch = _setup()
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
        passed=True,
        screenshot_data_url="data:image/jpeg;base64,OK",
    )
    judge.review.return_value = PedagogicalJudgeResult(
        passed=True,  # even if model says passed=True, workflow enforces veto
        scientific_status="insufficient_evidence",
        critique="关键对象不可观测",
    )
    orch.run_initial(cid)
    cw = repo.get(cid)
    assert cw.status == "ready"
    assert cw.current_version.delivery_grade == "draft_needs_review"
    assert "review_unavailable" in cw.current_version.review_warnings
    assert any("insufficient_evidence" in n for n in cw.current_version.review_notes)

    # Ward exploration must reject insufficient_evidence outright.
    exploration = Exploration(courseware_id=str(cid), prompt_text="探索电磁感应")
    with pytest.raises(CoursewareInvariantViolationError):
        produce(orch, exploration)


@pytest.mark.parametrize(
    "case_name,bad_html,good_html",
    [
        (
            "caochong_buoyancy",
            # Anti-pattern: deckY = 260 - draft (boat floats UP as load increases; fails scientific check)
            """<!DOCTYPE html><html><body><h3>曹冲称象浮力实验</h3>
              <input id="load" type="range" min="0" max="32000" value="8000" data-dx-param="load"
                oninput="const d=this.value*0.003;document.getElementById('boatY').textContent=(260-d).toFixed(1)">
              <span id="boatY" data-dx-output="boat_y">236.0</span>
              <div hidden data-dx-checks='[{"set":{"load":32000},"field":"boat_y","op":"approx","expected":356}]'></div>
            </body></html>""",
            # Good: boat_y increases downward as load increases
            """<!DOCTYPE html><html><body><h3>曹冲称象浮力实验</h3>
              <input id="load" type="range" min="0" max="32000" value="8000" data-dx-param="load"
                oninput="const d=this.value*0.003;document.getElementById('boatY').textContent=(260+d).toFixed(1)">
              <span id="boatY" data-dx-output="boat_y">284.0</span>
              <div hidden data-dx-checks='[{"set":{"load":32000},"field":"boat_y","op":"approx","expected":356}]'></div>
            </body></html>""",
        ),
        (
            "lenz_law_direction",
            # Anti-pattern: reversing pole keeps same current sign
            """<!DOCTYPE html><html><body><h3>电磁感应与楞次定律</h3>
              <input id="pole" type="range" min="-1" max="1" step="2" value="1" data-dx-param="pole"
                oninput="document.getElementById('cur').textContent='5'">
              <span id="cur" data-dx-output="current">5</span>
              <div hidden data-dx-checks='[{"set":{"pole":1},"then":{"pole":-1},"field":"current","op":"opposite"}]'></div>
            </body></html>""",
            """<!DOCTYPE html><html><body><h3>电磁感应与楞次定律</h3>
              <input id="pole" type="range" min="-1" max="1" step="2" value="1" data-dx-param="pole"
                oninput="document.getElementById('cur').textContent=String(5*Number(this.value))">
              <span id="cur" data-dx-output="current">5</span>
              <div hidden data-dx-checks='[{"set":{"pole":1},"then":{"pole":-1},"field":"current","op":"opposite"}]'></div>
            </body></html>""",
        ),
        (
            "derivative_zero_undefined",
            # Anti-pattern: clamps dx=0 to 0.004 and prints finite 2.00
            """<!DOCTYPE html><html><body><h3>导数与割线极限</h3>
              <input id="dx" type="range" min="-1" max="1" step="0.1" value="0.1" data-dx-param="dx"
                oninput="const d=Number(this.value)||0.004;document.getElementById('slope').textContent=(2+d).toFixed(2)">
              <span id="slope" data-dx-output="secant">2.10</span>
              <div hidden data-dx-checks='[{"set":{"dx":0},"field":"secant","op":"undefined"}]'></div>
            </body></html>""",
            """<!DOCTYPE html><html><body><h3>导数与割线极限</h3>
              <input id="dx" type="range" min="-1" max="1" step="0.1" value="0.1" data-dx-param="dx"
                oninput="const d=Number(this.value);document.getElementById('slope').textContent=d===0?'未定义':(2+d).toFixed(2)">
              <span id="slope" data-dx-output="secant">2.10</span>
              <div hidden data-dx-checks='[{"set":{"dx":0},"field":"secant","op":"undefined"}]'></div>
            </body></html>""",
        ),
        (
            "seasons_axial_tilt",
            # Anti-pattern: axis rotates with orbital phase instead of staying parallel
            """<!DOCTYPE html><html><body><h3>地球公转与四季成因</h3>
              <input id="ph" type="range" min="0" max="360" value="0" data-dx-param="phase"
                oninput="const a=Number(this.value)*Math.PI/180,cx=200+80*Math.cos(a),cy=150+80*Math.sin(a);const e=document.getElementById('earth');e.setAttribute('transform','translate('+cx+','+cy+') rotate('+this.value+')');document.getElementById('deg').textContent=this.value+'°'">
              <span id="deg">0°</span>
              <svg viewBox="0 0 400 300" width="400" height="300" data-dx-model="orbit" data-dx-orbit-check="1">
                <circle data-dx-sun cx="200" cy="150" r="18" fill="orange"/>
                <g id="earth" transform="translate(280,150)">
                  <circle data-dx-earth cx="0" cy="0" r="10" fill="blue"/>
                  <line data-dx-axis x1="-6" y1="14" x2="6" y2="-14" stroke="red" stroke-width="2"/>
                </g>
              </svg>
            </body></html>""",
            """<!DOCTYPE html><html><body><h3>地球公转与四季成因</h3>
              <input id="ph" type="range" min="0" max="360" value="0" data-dx-param="phase"
                oninput="const a=Number(this.value)*Math.PI/180,cx=200+80*Math.cos(a),cy=150+80*Math.sin(a);document.getElementById('earth').setAttribute('transform','translate('+cx+','+cy+')');document.getElementById('deg').textContent=this.value+'°'">
              <span id="deg">0°</span>
              <svg viewBox="0 0 400 300" width="400" height="300" data-dx-model="orbit" data-dx-orbit-check="1">
                <circle data-dx-sun cx="200" cy="150" r="18" fill="orange"/>
                <g id="earth" transform="translate(280,150)">
                  <circle data-dx-earth cx="0" cy="0" r="10" fill="blue"/>
                  <line data-dx-axis x1="-6" y1="14" x2="6" y2="-14" stroke="red" stroke-width="2"/>
                </g>
              </svg>
            </body></html>""",
        ),
        (
            "mendel_conservation",
            # Anti-pattern: AA + Aa + aa does not equal total
            """<!DOCTYPE html><html><body><h3>孟德尔分离规律抽样</h3>
              <input id="n" type="range" min="100" max="500" step="100" value="200" data-dx-param="n"
                oninput="const t=Number(this.value);document.getElementById('tot').textContent=t;document.getElementById('aa1').textContent=50;document.getElementById('aa2').textContent=50;document.getElementById('aa3').textContent=50;">
              <span id="tot" data-dx-output="total">200</span>
              <span id="aa1" data-dx-output="AA">50</span>
              <span id="aa2" data-dx-output="Aa">50</span>
              <span id="aa3" data-dx-output="aa">50</span>
              <div hidden data-dx-checks='[{"set":{"n":400},"field":"total","op":"conservation","parts":["AA","Aa","aa"]}]'></div>
            </body></html>""",
            """<!DOCTYPE html><html><body><h3>孟德尔分离规律抽样</h3>
              <input id="n" type="range" min="100" max="500" step="100" value="200" data-dx-param="n"
                oninput="const t=Number(this.value),a=Math.round(t*0.25),b=Math.round(t*0.5),c=t-a-b;document.getElementById('tot').textContent=t;document.getElementById('aa1').textContent=a;document.getElementById('aa2').textContent=b;document.getElementById('aa3').textContent=c;">
              <span id="tot" data-dx-output="total">200</span>
              <span id="aa1" data-dx-output="AA">50</span>
              <span id="aa2" data-dx-output="Aa">100</span>
              <span id="aa3" data-dx-output="aa">50</span>
              <div hidden data-dx-checks='[{"set":{"n":400},"field":"total","op":"conservation","parts":["AA","Aa","aa"]}]'></div>
            </body></html>""",
        ),
        (
            "convex_lens_focal_boundary",
            # Anti-pattern: at u=f=10 outputs finite fake image distance 999
            """<!DOCTYPE html><html><body><h3>凸透镜成像焦点边界</h3>
              <input id="u" type="range" min="5" max="30" step="1" value="20" data-dx-param="u"
                oninput="const u=Number(this.value),f=10;document.getElementById('v').textContent=u===f?'999':(u*f/(u-f)).toFixed(1)">
              <span id="v" data-dx-output="v">20.0</span>
              <div hidden data-dx-checks='[{"set":{"u":10},"field":"v","op":"undefined"}]'></div>
            </body></html>""",
            """<!DOCTYPE html><html><body><h3>凸透镜成像焦点边界</h3>
              <input id="u" type="range" min="5" max="30" step="1" value="20" data-dx-param="u"
                oninput="const u=Number(this.value),f=10;document.getElementById('v').textContent=u===f?'未定义':(u*f/(u-f)).toFixed(1)">
              <span id="v" data-dx-output="v">20.0</span>
              <div hidden data-dx-checks='[{"set":{"u":10},"field":"v","op":"undefined"}]'></div>
            </body></html>""",
        ),
    ],
)
def test_six_scientific_regression_pairs_reject_bad_and_pass_good(case_name, bad_html, good_html):
    bad = prerun_html_sandbox(bad_html, capture_screenshot=False, require_direct_interaction=True)
    assert not bad.passed, f"{case_name} bad example unexpectedly passed"
    good = prerun_html_sandbox(good_html, capture_screenshot=False, require_direct_interaction=True)
    assert good.passed, f"{case_name} good example failed: {good.errors}"


def test_upgrade_v4_review_upgrades_review_contract_and_is_idempotent():
    from pathlib import Path

    import scripts.upgrade_mathstage as upgrader
    from app.agent_specs.admin_bundle import compile_bundle

    fixture_path = Path(__file__).parents[2] / "fixtures" / "mathstage-admin.json"
    record = json.loads(fixture_path.read_text(encoding="utf-8"))
    base = {**record, "environment": "test", "kind": "draft"}
    upgraded = upgrader.upgrade_v4_review(base)
    review_doc = upgraded["bundle"]["files"]["gates/courseware.review.json"]
    assert review_doc["output_contract"] == "courseware.review.output.v2"
    assert "scientific_status" in review_doc["provider_output_schema"]["properties"]
    assert "多态对照连环图" in review_doc["prompt"]["template"]
    compiled = compile_bundle(upgraded["bundle"])
    assert compiled.digest == upgraded["digest"]

    # Idempotent when applied twice
    again = upgrader.upgrade_v4_review(upgraded)
    assert again["digest"] == upgraded["digest"]
    assert again["bundle"]["files"]["gates/courseware.review.json"]["prompt"]["template"] == review_doc["prompt"]["template"]
