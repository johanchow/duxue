"""Phase 3 tests: dual teaching_mode, host problem_source, walkthrough shell, timeline, ghost-slider catch, elastic collision & convex lens."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from playwright.sync_api import sync_playwright

import scripts.upgrade_mathstage as upgrader
from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.mathstage import DualModeInteractionPlan
from app.application.queries.mentor_courseware import MentorCoursewareQueryService
from app.contexts.tutoring.domain.mentor_courseware import (
    MentorCourseware,
    VerificationBaseline,
)
from app.infrastructure.media.html_sandbox import (
    assemble_sandbox_html,
    prerun_html_sandbox,
)


def _elastic_collision_walkthrough_html(*, with_extension: bool) -> str:
    ext_block = (
        """
      extension: {
        enabled: true,
        label: '拓展探究',
        title: '单次碰撞变质量比实验 (k = M/m)',
        caption: '改变质量比 k，按 v1 = (1-k)/(1+k) * v0 实时重算，返回原题不改变原题条件。',
        readouts: [
          { key: 'v1', label: '碰后玻璃球速度', unit: 'm/s', outputKey: 'ext_v1', digits: 3 },
          { key: 'vs', label: '碰后钢球速度', unit: 'm/s', outputKey: 'ext_vs', digits: 3 },
        ],
        controls: [
          { id: 'ext-k', kind: 'slider', label: '质量比 k = M/m', stateKey: 'k', paramKey: 'k', min: 1, max: 6, step: 0.5, value: 3 },
        ],
      },"""
        if with_extension
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>弹性碰撞链 · 三问动态讲题</title>
</head>
<body class="dx-stage">
  <div id="dx-app"></div>
  <script>
  (function(){{
    var kit = window.MathStageKit;
    var extState = {{ k: 3, v0: 4 }};
    var mainWorld = null;
    var extWorld = null;
    var tl = null;
    var currentQ = 0;
    var currentStep = 0;

    function drawMainAt(progress, activeEvent) {{
      if (!mainWorld) return;
      mainWorld.clear();
      // Fixed ground & axis in y-UP world coords
      mainWorld.line(-5, -0.5, 5, -0.5, {{ stroke: kit.COLORS.muted, 'stroke-width': 2.4 }});
      var R = 0.35;
      var contactGlassX = 0.65;
      var steelStartX = contactGlassX + 2 * R; // 1.35 (touching at contact without overlap)
      var glassX, steelX, badge;
      if (progress <= 0.5) {{
        var u = progress / 0.5;
        glassX = -2.2 + (contactGlassX - (-2.2)) * u;
        steelX = steelStartX;
        badge = progress >= 0.46 ? '接触瞬间：动量与动能守恒' : '玻璃球接近钢球 (v0)';
      }} else {{
        var w = (progress - 0.5) / 0.5;
        if (currentQ === 0) {{
          // Equal mass M = m: velocity exchange, glass stops, steel leaves at v0
          glassX = contactGlassX;
          steelX = steelStartX + 2.4 * w;
          badge = '等质量交换速度：玻璃球停下，右球获 v0';
        }} else {{
          // M = 3m: glass rebounds LEFT at -v0/2, steel moves RIGHT at +v0/2
          glassX = contactGlassX - 1.5 * w;
          steelX = steelStartX + 1.5 * w;
          badge = currentQ === 1 ? '碰后反弹：v1 = -v0/2（向左），速率 v0/2' : '每次碰撞速率折半，第 2n 次后 Ek = m v0^2 / (2*16^n)';
        }}
      }}
      mainWorld.add('circle', {{
        cx: mainWorld.toPxX(glassX).toFixed(1),
        cy: mainWorld.toPxY(0).toFixed(1),
        r: mainWorld.scaleX(R).toFixed(1),
        fill: kit.COLORS.accent,
        stroke: kit.COLORS.ink,
        'stroke-width': 2,
        'data-dx-object': 'glass_ball',
      }});
      mainWorld.add('circle', {{
        cx: mainWorld.toPxX(steelX).toFixed(1),
        cy: mainWorld.toPxY(0).toFixed(1),
        r: mainWorld.scaleX(R).toFixed(1),
        fill: kit.COLORS.muted,
        stroke: kit.COLORS.ink,
        'stroke-width': 2,
        'data-dx-object': 'steel_ball',
      }});
      mainWorld.label(0, 1.4, activeEvent ? activeEvent.label : badge, {{ fill: kit.COLORS.primary, bold: true, fontSize: 13 }});
      mainWorld.label(-4.6, -1.2, '主线锁定题设：' + (currentQ === 0 ? 'M = m' : 'M = 3m（取 n=3 示意）'), {{ anchor: 'start', fill: kit.COLORS.muted, fontSize: 12 }});
    }}

    function drawExtension() {{
      if (!extWorld) return;
      extWorld.clear();
      var k = extState.k;
      var v0 = extState.v0;
      var v1 = ((1 - k) / (1 + k)) * v0;
      var vs = (2 / (1 + k)) * v0;
      extWorld.line(-5, -0.5, 5, -0.5, {{ stroke: kit.COLORS.muted, 'stroke-width': 2 }});
      var gx = 0.5 + (v1 / v0) * 2.2;
      var sx = 1.4 + (vs / v0) * 2.2;
      extWorld.point(gx, 0, {{ fill: kit.COLORS.accent, r: 14, label: '玻璃球 v1=' + v1.toFixed(2) }});
      extWorld.point(sx, 0, {{ fill: kit.COLORS.success, r: 14, label: '钢球 V1=' + vs.toFixed(2) }});
      shell.renderExtension({{
        readouts: {{ v1: v1, vs: vs }},
        controls: {{ 'ext-k': {{ value: k, display: k.toFixed(1) }} }},
        caption: '当前质量比 k=' + k + '：v1 = ' + v1.toFixed(3) + ' m/s，V1 = ' + vs.toFixed(3) + ' m/s',
      }});
    }}

    var shell = window.MathStageShell.mount('#dx-app', {{
      teachingMode: 'problem_walkthrough',
      composition: 'guided_sequence',
      problem: {{
        stem: '光滑水平面上左右两列相同小钢球每列 n 个，中间质量 m 的玻璃球以 v0 向右弹性正碰。',
      }},
      subquestions: [
        {{
          id: 'q1',
          label: '第 (1) 问',
          prompt: '若钢球质量为 m，求最右侧钢球最终运动的速度大小。',
          steps: [
            {{ title: '初始状态', text: '玻璃球以 v0 向右接近右列首个静止钢球。', progress: 0.0 }},
            {{ title: '接近过程', text: '光滑水平面匀速接近，无能量损失。', progress: 0.25 }},
            {{ title: '接触交换速度', text: '等质量弹性正碰交换速度：玻璃球停下，首个钢球获得 v0。', formula: 'v_1=0,\\;V_1=v_0', progress: 0.5 }},
            {{ title: '列内链式传递', text: '速度逐球无损传递到最右侧钢球。', progress: 0.75 }},
            {{ title: '得出结论', text: '最右侧钢球最终速度大小为 v0。', formula: 'v_{{最右}}=v_0', progress: 1.0 }},
          ],
        }},
        {{
          id: 'q2',
          label: '第 (2) 问',
          prompt: '若钢球质量为 3m，求第一次碰撞后玻璃球的速度大小 v1。',
          steps: [
            {{ title: '选取正方向', text: '取向右为正方向，玻璃球质量 m，钢球质量 3m。', progress: 0.0 }},
            {{ title: '动量与动能守恒', text: '接触瞬间满足一维弹性正碰守恒方程。', formula: 'm v_0=m v_1+3m V_1', progress: 0.5 }},
            {{ title: '求解速率大小', text: '解得 v1 = -v0/2（负号向左），速度大小为 v0/2。', formula: '|v_1|=\\frac{{v_0}}{{2}}', progress: 1.0 }},
          ],
        }},
        {{
          id: 'q3',
          label: '第 (3) 问',
          prompt: '若钢球质量为 3m，求玻璃球经历 2n 次碰撞后的动能 Ek。',
          steps: [
            {{ title: '建立递推关系', text: '每次撞静止 3m 球速率折半：|v_j| = v0 / 2^j。', progress: 0.5 }},
            {{ title: '计算 2n 次后动能', text: '经 2n 次碰撞后速率为 v0/4^n，动能为 m v0^2 / (2·16^n)。', formula: 'E_k=\\frac{{m v_0^2}}{{2\\cdot 16^n}}', progress: 1.0 }},
          ],
        }},
      ],
      allowFullSolution: true,
      fullSolution: [
        {{ title: '第 (1) 问', body: '等质量弹性正碰速度交换', answer: 'v0' }},
        {{ title: '第 (2) 问', body: '弹性正碰公式代 M=3m', answer: 'v0/2' }},
        {{ title: '第 (3) 问', body: '2n 次折半递推求动能', answer: 'm v0^2 / (2·16^n)' }},
      ],{ext_block}
      onChange: function(snap) {{
        currentQ = snap.subquestionIndex;
        currentStep = snap.currentStep;
        if (!snap.inExtension && tl) {{
          var sqSteps = [
            [0.0, 0.25, 0.5, 0.75, 1.0],
            [0.0, 0.5, 1.0],
            [0.5, 1.0],
          ][currentQ] || [0];
          tl.seek(sqSteps[currentStep] || 0);
        }} else if (snap.inExtension) {{
          drawExtension();
        }}
      }},
      onExtensionAction: function(act) {{
        if (act.type === 'reset_extension') extState.k = 3;
        else if (act.type === 'set' && act.key === 'k') extState.k = Number(act.value);
        drawExtension();
      }},
    }});

    mainWorld = kit.createWorld({{
      container: shell.stageRoot,
      width: 680,
      height: 280,
      xRange: [-5, 5],
      yRange: [-1.8, 2.0],
      ariaLabel: '弹性碰撞动态舞台',
    }});
    if (shell.extensionStageRoot) {{
      extWorld = kit.createWorld({{
        container: shell.extensionStageRoot,
        width: 680,
        height: 260,
        xRange: [-5, 5],
        yRange: [-1.6, 1.8],
        ariaLabel: '质量比拓展实验舞台',
      }});
      drawExtension();
    }}
    tl = kit.timeline({{
      duration: 1600,
      events: [{{ at: 0.5, label: '碰撞接触', pauseMs: 250 }}],
      onFrame: drawMainAt,
      onStateChange: function(info) {{ shell.setPlayButtonLabel(info.playing); }},
    }});
  }})();
  </script>
</body>
</html>"""


def test_teaching_mode_contract_and_clean_problem_source():
    plan = DualModeInteractionPlan.model_validate(
        {
            "recommended_primitives": ["katex"],
            "complexity": "complex",
            "grounding_mode": "problem_solving",
            "teaching_mode": "problem_walkthrough",
            "composition": "guided_sequence",
            "stages": [
                {"mode": "guided_derivation", "goal": "等质量速度交换"},
                {"mode": "guided_derivation", "goal": "3m 碰撞与 2n 次递推"},
            ],
            "extension": {"enabled": True, "mode": "sandbox_lab"},
        }
    )
    assert plan.teaching_mode == "problem_walkthrough"
    assert plan.extension and plan.extension.enabled is True

    gid = uuid4()
    cw = MentorCourseware.create(
        guardian_id=gid,
        prompt_text="根据上传图片制作1个动态课件，支持调质量比",
        attachment_keys=("guardian/u1/q.png",),
    )
    baseline = VerificationBaseline.create(
        confidence="high",
        summary_answer="(1) v0; (2) v0/2; (3) m v0^2 / (2·16^n)",
        stem_text="光滑水平面上左右两列相同小钢球每列 n 个。",
        subject="物理",
        approaches=[
            {
                "id": "A1",
                "milestones": [
                    {"id": "M1", "goal": "等质量速度交换"},
                    {"id": "M2", "goal": "M=3m 第一次碰后速率"},
                ],
            }
        ],
    )
    cw.attach_baseline(baseline)

    repo = MagicMock()
    repo.get.return_value = cw
    status_store = MagicMock()
    status_store.get_status.return_value = None
    svc = MentorCoursewareQueryService(repo, status_store)
    view = svc.get_view(courseware_id=cw.courseware_id, guardian_id=gid)
    assert view["teaching_mode"] == "problem_walkthrough"
    ps = view["problem_source"]
    assert ps["stem_text"] == "光滑水平面上左右两列相同小钢球每列 n 个。"
    assert "制作1个动态课件" not in ps["stem_text"]
    assert ps["photo_count"] == 1
    assert ps["has_verified_solution"] is True
    assert len(ps["subquestions"]) == 2

    # Concept exploration without attachments returns concept_exploration & no problem_source
    cw2 = MentorCourseware.create(guardian_id=gid, prompt_text="曹冲称象原理演示")
    cw2.attach_baseline(
        VerificationBaseline.create(
            confidence="low",
            summary_answer="",
            stem_text="曹冲称象原理演示",
            subject="principle_demo",
        )
    )
    repo.get.return_value = cw2
    view2 = svc.get_view(courseware_id=cw2.courseware_id, guardian_id=gid)
    assert view2["teaching_mode"] == "concept_exploration"
    assert view2["problem_source"] is None


def test_sandbox_catches_ghost_slider_and_rejects_page_flip_exploration():
    # Ghost slider anti-pattern (elastic collision v1 Q3): moving kSlider only updates #kVal; readout stays -2.0 m/s!
    ghost_html = """<!DOCTYPE html><html><body><h3>弹性碰撞第3问（假滑块反例）</h3>
      <svg viewBox="0 0 300 120" width="300" height="120"><circle cx="150" cy="60" r="14" fill="#0ea5e9"/></svg>
      <div class="dx-row">
        <label for="kSlider">质量比 k</label>
        <input id="kSlider" type="range" min="1" max="6" step="0.5" value="3" data-dx-param="mass_ratio"
          oninput="document.getElementById('kVal').textContent=this.value">
        <span id="kVal">3</span>
      </div>
      <div id="result">碰后玻璃球速度：-2.0 m/s（固定按 M=3m 计算）</div>
    </body></html>"""
    res_ghost = prerun_html_sandbox(
        ghost_html, capture_screenshot=False, require_direct_interaction=True
    )
    assert not res_ghost.passed
    assert any("假滑块" in e for e in res_ghost.errors), res_ghost.errors

    # Pure page-flip pseudo-exploration must be rejected in concept_exploration mode
    pseudo_explore = """<!DOCTYPE html><html><body><h3>伪探索翻页课件</h3>
      <p id="slide">第 1 页：浮力概念介绍</p>
      <button id="next" onclick="document.getElementById('slide').textContent='第 2 页：阿基米德原理'">下一页</button>
    </body></html>"""
    res_pseudo = prerun_html_sandbox(
        pseudo_explore,
        capture_screenshot=False,
        require_direct_interaction=True,
        teaching_mode="concept_exploration",
    )
    assert not res_pseudo.passed
    assert any("纯翻页" in e for e in res_pseudo.errors), res_pseudo.errors


def test_elastic_collision_three_variants_walkthrough_extension_and_exploration():
    # Variant A: pure walkthrough passes sandbox WITHOUT needing a parameter slider and captures timeline storyboard!
    wt_html = _elastic_collision_walkthrough_html(with_extension=False)
    res_a = prerun_html_sandbox(
        wt_html,
        runtime_libs=("kit", "shell"),
        capture_screenshot=True,
        require_direct_interaction=True,
        teaching_mode="problem_walkthrough",
    )
    assert res_a.passed, res_a.errors
    assert res_a.storyboard_data_url is not None
    assert any("碰撞接触" in lbl for lbl in res_a.frame_labels), res_a.frame_labels

    # Variant B: walkthrough + isolated extension — verify progressive append, per-Q state, non-penetrating collision, and k=1,3,6 isolation!
    ext_html = _elastic_collision_walkthrough_html(with_extension=True)
    res_b = prerun_html_sandbox(
        ext_html,
        runtime_libs=("kit", "shell"),
        capture_screenshot=True,
        require_direct_interaction=True,
        teaching_mode="problem_walkthrough",
    )
    assert res_b.passed, res_b.errors

    assembled = assemble_sandbox_html(ext_html, runtime_libs=("kit", "shell"))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1024, "height": 768})
            page.set_content(assembled, wait_until="load")

            # Progressive append: advance Q1 from step 0 -> step 4, then click step 1; all 5 steps stay visible!
            for _ in range(4):
                page.locator("#dx-step-next").click()
            assert page.locator(".dx-wt-step").count() == 5
            page.locator('[data-dx-step-idx="1"]').click()
            assert page.locator(".dx-wt-step").count() == 5
            assert "is-current" in (page.locator('[data-dx-step-idx="1"]').get_attribute("class") or "")

            # Switch to Q2, advance to step 2, switch back to Q1 -> Q1 preserves step 1 & 5 revealed steps!
            page.locator("#dx-q-1").click()
            page.locator("#dx-step-next").click()
            page.locator("#dx-step-next").click()
            assert page.locator(".dx-wt-step").count() == 3

            # Verify continuous collision physics on Q2 (M=3m): at t=0.50 non-penetrating contact; at t=1.00 glass rebounds LEFT!
            page.evaluate("() => window.__MATHSTAGE_TIMELINE__.seek(0.5)")
            g_contact = page.locator('[data-dx-object="glass_ball"]').bounding_box()
            s_contact = page.locator('[data-dx-object="steel_ball"]').bounding_box()
            assert g_contact and s_contact
            assert s_contact["x"] >= g_contact["x"] + g_contact["width"] - 2.0  # no overlap/penetration

            page.evaluate("() => window.__MATHSTAGE_TIMELINE__.seek(1.0)")
            g_after = page.locator('[data-dx-object="glass_ball"]').bounding_box()
            s_after = page.locator('[data-dx-object="steel_ball"]').bounding_box()
            assert g_after["x"] < g_contact["x"] - 10.0  # glass rebounds LEFT
            assert s_after["x"] > s_contact["x"] + 10.0  # steel moves RIGHT

            # Switch back to Q1 -> Q1 progress preserved
            page.locator("#dx-q-0").click()
            assert page.locator(".dx-wt-step").count() == 5
            # Replay Q1 resets ONLY Q1; Q2 still retains 3 revealed steps
            page.locator("#dx-step-replay").click()
            assert page.locator(".dx-wt-step").count() == 1
            page.locator("#dx-q-1").click()
            assert page.locator(".dx-wt-step").count() == 3

            # Enter isolated extension -> test k=1, 3, 6 real linkage -> return to Q2 untouched!
            page.locator("#dx-enter-extension").click()
            assert page.locator("#dx-panel-extension").is_visible()
            for k_val, expected_v1 in ((1.0, 0.0), (3.0, -2.0), (6.0, -2.857)):
                page.locator("#ext-k").fill(str(k_val))
                page.locator("#ext-k").dispatch_event("input")
                observed = float(page.locator("#dx-ext-out-v1").inner_text())
                assert observed == pytest.approx(expected_v1, abs=0.01)
            page.locator("#dx-exit-extension").click()
            assert page.locator("#dx-panel-walkthrough").is_visible()
            assert page.locator(".dx-wt-step").count() == 3  # Q2 untouched!

            # Dual viewport zero horizontal overflow
            for vw, vh in ((1024, 768), (390, 844)):
                page.set_viewport_size({"width": vw, "height": vh})
                overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert overflow <= 1, f"Walkthrough overflowed at {vw}x{vh}: {overflow}px"
            page.close()
        finally:
            browser.close()

    # Variant C: pure concept_exploration with real variable slider k=1,3,6 verified by data-dx-checks
    explore_html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>弹性碰撞质量比探索</title></head>
    <body class="dx-stage"><div id="dx-app"></div>
      <div hidden data-dx-checks='[{"set":{"k":1},"field":"v1","op":"approx","expected":0},{"set":{"k":3},"field":"v1","op":"approx","expected":-2},{"set":{"k":6},"field":"v1","op":"approx","expected":-2.857}]'></div>
      <script>
      (function(){
        var kit = window.MathStageKit;
        var shell = window.MathStageShell.mount('#dx-app', {
          composition: 'single_stage',
          readouts: [{ key: 'v1', label: '碰后玻璃球速度', unit: 'm/s', outputKey: 'v1', digits: 3 }],
          controls: [{ id: 'ctrl-k', kind: 'slider', label: '质量比 k=M/m', stateKey: 'k', paramKey: 'k', min: 1, max: 6, step: 0.5, value: 3 }],
        });
        var world = kit.createWorld({ container: shell.stageRoot, width: 640, height: 240, xRange: [-5, 5], yRange: [-1.5, 1.5] });
        kit.run({
          shell: shell,
          initialState: { k: 3, v0: 4 },
          compute: function(st) {
            var v1 = ((1 - st.k) / (1 + st.k)) * st.v0;
            return {
              stageTitle: '质量比探索',
              caption: 'k=' + st.k + ' 时 v1=' + v1.toFixed(3) + ' m/s',
              v1: v1,
              readouts: { v1: v1 },
              controls: { 'ctrl-k': { value: st.k } },
            };
          },
          draw: function(st, d) {
            world.clear();
            world.axes({ stepX: 2, stepY: 1 });
            world.arrow(0, 0, d.v1, 0, { color: kit.COLORS.primary, label: 'v1' });
          },
        });
      })();
      </script>
    </body></html>"""
    res_c = prerun_html_sandbox(
        explore_html,
        runtime_libs=("kit", "shell"),
        capture_screenshot=True,
        require_direct_interaction=True,
        teaching_mode="concept_exploration",
    )
    assert res_c.passed, res_c.errors


def test_convex_lens_walkthrough_focal_boundary_and_student_protection():
    def _lens_html(*, allow_solution: bool) -> str:
        sol_cfg = (
            "allowFullSolution: true, fullSolution: [{ title: '成像结论', body: 'u=20cm, f=10cm -> v=20cm 倒立等大实像', answer: 'v = 20 cm' }],"
            if allow_solution
            else "allowFullSolution: false,"
        )
        return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>凸透镜成像讲题</title></head>
        <body class="dx-stage"><div id="dx-app"></div>
        <div hidden data-dx-checks='[{{"set":{{"u":10}},"field":"v","op":"undefined"}},{{"set":{{"u":20}},"field":"v","op":"approx","expected":20}}]'></div>
        <script>
        (function(){{
          var kit = window.MathStageKit;
          var uState = 20, f = 10;
          var shell = window.MathStageShell.mount('#dx-app', {{
            teachingMode: 'problem_walkthrough',
            problem: {{ stem: '凸透镜焦距 f=10cm，蜡烛置于 u=20cm 处，求像距与像的性质。' }},
            subquestions: [{{
              id: 'q1', label: '第 (1) 问', prompt: '求 u=20cm 时的像距 v。',
              steps: [
                {{ title: '代入透镜公式', text: '1/f = 1/u + 1/v', progress: 0.5 }},
                {{ title: '求得像距', text: 'u=2f 时成倒立等大实像，v=20cm。', progress: 1.0 }},
              ],
            }}],
            {sol_cfg}
            extension: {{
              enabled: true,
              label: '拓展调物距',
              readouts: [{{ key: 'v', label: '像距 v', unit: 'cm', outputKey: 'v', digits: 1 }}],
              controls: [{{ id: 'ctrl-u', kind: 'slider', label: '物距 u', stateKey: 'u', paramKey: 'u', min: 5, max: 30, step: 1, value: 20 }}],
            }},
            onChange: function(snap) {{ if (snap.inExtension) renderExt(); }},
            onExtensionAction: function(act) {{
              if (act.type === 'set' && act.key === 'u') uState = Number(act.value);
              if (act.type === 'reset_extension') uState = 20;
              renderExt();
            }},
          }});
          var world = kit.createWorld({{ container: shell.stageRoot, width: 620, height: 240, xRange: [-30, 30], yRange: [-10, 10] }});
          function renderExt() {{
            var v = Math.abs(uState - f) < 1e-9 ? kit.undef('u=f 平行光不成像') : (uState * f) / (uState - f);
            shell.renderExtension({{ readouts: {{ v: v }}, controls: {{ 'ctrl-u': {{ value: uState }} }} }});
          }}
          kit.timeline({{
            duration: 1200,
            events: [{{ at: 0.5, label: '经透镜折射' }}],
            onFrame: function(p) {{
              world.clear();
              world.axes({{ stepX: 10, stepY: 5 }});
              world.line(-20, 4, -20 + 40 * p, 4 - 8 * p, {{ stroke: kit.COLORS.primary, 'stroke-width': 2.5 }});
            }},
          }});
          shell.setView('extension');
          renderExt();
        }})();
        </script></body></html>"""

    # Adult version passes focal boundary check u=10 -> 未定义 and includes solution tab
    adult_html = _lens_html(allow_solution=True)
    res_adult = prerun_html_sandbox(
        adult_html, runtime_libs=("kit", "shell"), capture_screenshot=False, teaching_mode="problem_walkthrough"
    )
    assert res_adult.passed, res_adult.errors

    # Student protected version physically omits solution tab & panel from DOM (zero hidden answers!)
    student_html = _lens_html(allow_solution=False)
    assembled = assemble_sandbox_html(student_html, runtime_libs=("kit", "shell"))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1024, "height": 768})
            page.set_content(assembled, wait_until="load")
            assert page.locator("#dx-view-solution").count() == 0
            assert page.locator("#dx-panel-solution").count() == 0
            assert "倒立等大实像，v = 20 cm" not in page.content()
            page.close()
        finally:
            browser.close()


def test_upgrade_v4_phase3_cleans_conflicting_prompts_and_is_idempotent():
    fixture_path = Path(__file__).parents[2] / "fixtures" / "mathstage-admin.json"
    record = json.loads(fixture_path.read_text(encoding="utf-8"))
    base = {**record, "environment": "test", "kind": "draft"}
    # Simulate a rev 37 draft that already ran --interactions + --grounding
    rev37 = upgrader.upgrade_interactions(upgrader.upgrade_grounding(base))
    assert "局部推导只展开当前内容" in rev37["bundle"]["files"]["agents/courseware.author.json"]["prompt"]["template"]

    p3 = upgrader.upgrade_v4_phase3(rev37)
    files = p3["bundle"]["files"]
    assert files["agents/courseware.plan.json"]["output_contract"] == "courseware.plan.output.v7"
    assert "teaching_mode" in files["agents/courseware.plan.json"]["output_schema"]["properties"]
    author_tmpl = files["agents/courseware.author.json"]["prompt"]["template"]
    assert files["agents/courseware.author.json"]["output_contract"] == "courseware.author.output.v4"
    assert "kit" in files["agents/courseware.author.json"]["output_schema"]["properties"]["runtime_libs"]["items"]["enum"]
    assert "shell" in files["agents/courseware.author.json"]["output_schema"]["properties"]["runtime_libs"]["items"]["enum"]
    assert "template_id" in files["agents/courseware.plan.json"]["output_schema"]["properties"]
    assert "局部推导只展开当前内容" not in author_tmpl
    assert "以点击为核心的原生按钮或 SVG 热点" not in author_tmpl
    assert "MathStageShell.mount" in author_tmpl and "MathStageKit" in author_tmpl
    assert "手写 `data-dx-path`" in author_tmpl
    assert "problem_walkthrough" in author_tmpl and "concept_exploration" in author_tmpl
    assert "局部补丁优先" in files["agents/courseware.revise.json"]["prompt"]["template"]
    assert files["gates/courseware.review.json"]["output_contract"] == "courseware.review.output.v3"
    assert "repair_scope" in files["gates/courseware.review.json"]["provider_output_schema"]["properties"]
    compiled = compile_bundle(p3["bundle"])
    assert compiled.digest == p3["digest"]

    # Strictly idempotent
    p3_again = upgrader.upgrade_v4_phase3(p3)
    assert p3_again["digest"] == p3["digest"]


def test_katex_exposes_render_math_in_element_alias_so_html_steps_never_escape():
    html = """<!DOCTYPE html><html><body>
      <div id="steps"><div class="step"><div class="t">第 1 步 · 建系</div><div class="h">以 $A$ 为原点</div></div></div>
      <script>
      (function(){
        var el = document.getElementById('steps');
        var K = window.katex;
        if (K && K.renderMathInElement) {
          K.renderMathInElement(el, { delimiters: [{left:'$',right:'$',display:false}], throwOnError: false });
        } else {
          // Simulates LLM fallback that mistakenly assigns raw innerHTML to textContent when K.renderMathInElement is missing.
          el.textContent = el.innerHTML;
        }
      })();
      </script>
    </body></html>"""
    assembled = assemble_sandbox_html(html, runtime_libs=("katex",))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 800, "height": 400})
            page.set_content(assembled, wait_until="load")
            body_text = page.locator("body").inner_text()
            assert "<div" not in body_text
            assert "第 1 步 · 建系" in body_text
            assert page.locator("#steps .katex").count() >= 1
            page.close()
        finally:
            browser.close()


def test_workflow_routes_golden_template_without_calling_author_llm():
    from app.application.ports.mentor_courseware import (
        CoursewareIntent,
        HtmlSandboxCheckResult,
        PedagogicalJudgeResult,
    )
    from tests.unit.tutoring.test_html_courseware_gates import _setup

    cid, repo, _, _, director, judge, renderer, _, orch = _setup()
    director.plan_primitives = MagicMock(
        return_value=CoursewareIntent(
            primitives=(),
            complexity="complex",
            interaction={"composition": "continuous_scene", "stages": [{"mode": "direct_action", "goal": "称象"}]},
            grounding_mode="principle_demo",
            teaching_mode="concept_exploration",
            template_id="buoyancy_caochong",
        )
    )
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
        passed=True,
        screenshot_data_url="data:image/jpeg;base64,OK",
    )
    judge.review.return_value = PedagogicalJudgeResult(
        passed=True,
        scientific_status="passed",
    )
    orch.run_initial(cid)
    cw = repo.get(cid)
    assert cw.status == "ready"
    assert director.draft_initial.call_count == 0  # bypassed 75s Author LLM completely!
    assert cw.current_version.runtime_libs == ("kit", "shell")
    assert "mountBuoyancyCaochong" in cw.current_version.html_document


def test_detect_contract_drift_and_release_runtime_warning(tmp_path, caplog):
    import logging

    from app.agent_specs.mathstage import LATEST_CONTRACTS, detect_contract_drift
    from app.agent_specs.release_runtime import ReleaseRuntime

    fixture_path = Path(__file__).parents[2] / "fixtures" / "mathstage-admin.json"
    record = json.loads(fixture_path.read_text(encoding="utf-8"))

    # Legacy fixture must report drift for all lagging MathStage units
    legacy_drifts = detect_contract_drift(record["bundle"]["files"])
    drifted_ids = {d["unit_id"] for d in legacy_drifts}
    assert set(LATEST_CONTRACTS.keys()).issubset(drifted_ids)

    # Upgraded v4-phase3 bundle must report zero drift
    base = {**record, "environment": "test", "kind": "draft"}
    upgraded = upgrader.upgrade_v4_phase3(upgrader.upgrade_interactions(upgrader.upgrade_grounding(base)))
    assert detect_contract_drift(upgraded["bundle"]["files"]) == []

    # ReleaseRuntime.accept emits [config-drift] warnings on lagging release, silent on upgraded
    rt = ReleaseRuntime(
        source="http://127.0.0.1:9999/api/internal",
        token="test",
        cache=tmp_path / "release.json",
        expected_environment="test",
    )
    with caplog.at_level(logging.WARNING, logger="app.agent_specs.release_runtime"):
        rt.accept({**record, "id": "rel-legacy", "environment": "test", "kind": "release"})
    assert any("[config-drift]" in rec.message for rec in caplog.records)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.agent_specs.release_runtime"):
        rt.accept({**upgraded, "id": "rel-v4", "environment": "test", "kind": "release"})
    assert not any("[config-drift]" in rec.message for rec in caplog.records)


def test_director_adapter_runs_pure_latest_path_without_opt_in_gating(monkeypatch):
    from app.application.ports.mentor_courseware import CoursewareIntent
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter

    fixture_path = Path(__file__).parents[2] / "fixtures" / "mathstage-admin.json"
    record = json.loads(fixture_path.read_text(encoding="utf-8"))
    monkeypatch.setattr(
        "app.agent_specs.definitions.load_definitions",
        lambda: compile_bundle(record["bundle"]).catalog,
    )

    captured_plan_user: dict = {}
    captured_author_user: dict = {}

    def _fake_call_chat_json(*, component, user="", **kw):
        if component == "courseware.plan":
            captured_plan_user.update(json.loads(user))
            return {
                "recommended_primitives": ["katex"],
                "complexity": "complex",
                "grounding_mode": "principle_demo",
                "teaching_mode": "concept_exploration",
                "template_id": "buoyancy_caochong",
            }
        captured_author_user.update(json.loads(user))
        return {
            "html_document": "<!DOCTYPE html><html><body>ok</body></html>",
            "runtime_libs": ["kit", "shell"],
            "title": "演示",
            "summary": "说明",
            "learning_steps": [],
            "checkpoints": [],
        }

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _fake_call_chat_json,
    )

    adapter = ModelDirectorAdapter()
    intent = adapter.plan_primitives(prompt_text="曹冲称象原理演示", baseline=None, has_attachments=False)
    assert isinstance(intent, CoursewareIntent)
    assert intent.template_id == "buoyancy_caochong"
    assert any(t["id"] == "buoyancy_caochong" for t in captured_plan_user["available_templates"])

    baseline = VerificationBaseline.create(
        confidence="high", stem_text="弹性碰撞题干", summary_answer="v0/2", subject="物理"
    )
    draft = adapter.draft_initial(
        prompt_text="弹性碰撞讲题",
        baseline=baseline,
        recommended_primitives=("katex",),
        teaching_mode="problem_walkthrough",
    )
    assert draft.runtime_libs == ("kit", "shell")
    assert "MathStageShell" in captured_author_user["shell_kit_preference"]
    assert any(d["id"] == "kit" for d in captured_author_user["available_primitives"])
    assert any(d["id"] == "shell" for d in captured_author_user["available_primitives"])


def test_stage_kit_geometry_primitives_build_exact_triangle_to_parallelogram():
    html = """<!DOCTYPE html><html><body class="dx-stage"><div id="dx-app"></div>
      <script>
      (function(){
        var kit = window.MathStageKit;
        var world = kit.createWorld({ container: '#dx-app', width: 600, height: 300, xRange: [-2, 10], yRange: [-1, 5] });
        var A = [0, 0], B = [6, 0], C = [2, 3];
        var M = kit.midpoint(B, C);
        var tri2 = kit.rotatePoints([A, B, C], M, Math.PI);
        var para = kit.orderCCW([A, B, tri2[0], C]);
        world.polygon([A, B, C], { fill: 'rgba(14,165,233,0.25)', stroke: kit.COLORS.primary });
        world.polygon(tri2, { fill: 'rgba(249,115,22,0.25)', stroke: kit.COLORS.accent });
        world.polygon(para, { fill: 'none', stroke: kit.COLORS.slate, dash: '4 3' });
        world.axes({ step: { x: 2, y: 1 } });
        var lEl = world.line(A, B, { stroke: kit.COLORS.ink, strokeWidth: 2.4, dash: '4 3' });
        var aEl = world.arrow(A, C, { color: kit.COLORS.primary, strokeWidth: 2.2, label: 'AC' });
        world.point(M, { label: 'M' });
        world.label(B, 'B');
        window.__GEO_RESULT__ = {
          tri1Area: kit.polygonArea([A, B, C]),
          tri2Area: kit.polygonArea(tri2),
          paraArea: kit.polygonArea(para),
          reflectedC: kit.reflectPoint(C, A, B),
          vecLen: kit.vecLen(kit.vecSub(B, A)),
          polyCount: world.svg.querySelectorAll('polygon').length,
          lineX1: lEl.getAttribute('x1'),
          lineStrokeWidth: lEl.getAttribute('stroke-width'),
          lineDash: lEl.getAttribute('stroke-dasharray'),
          arrowX2: aEl.getAttribute('x2'),
        };
      })();
      </script>
    </body></html>"""
    assembled = assemble_sandbox_html(html, runtime_libs=("kit",))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 800, "height": 400})
            page.set_content(assembled, wait_until="load")
            res = page.evaluate("() => window.__GEO_RESULT__")
            assert res["tri1Area"] == pytest.approx(9.0, abs=1e-6)
            assert res["tri2Area"] == pytest.approx(9.0, abs=1e-6)
            assert res["paraArea"] == pytest.approx(18.0, abs=1e-6)
            assert res["reflectedC"][0] == pytest.approx(2.0, abs=1e-6)
            assert res["reflectedC"][1] == pytest.approx(-3.0, abs=1e-6)
            assert res["vecLen"] == pytest.approx(6.0, abs=1e-6)
            assert res["polyCount"] == 3
            assert res["lineX1"] != "NaN" and float(res["lineX1"]) >= 0
            assert res["lineStrokeWidth"] == "2.4"
            assert res["lineDash"] == "4 3"
            assert res["arrowX2"] != "NaN" and float(res["arrowX2"]) >= 0
            page.close()
        finally:
            browser.close()


def test_repair_scope_routes_rewrite_logic_and_regenerate_appropriately():
    from app.application.ports.mentor_courseware import (
        HtmlSandboxCheckResult,
        PedagogicalJudgeResult,
    )
    from tests.unit.tutoring.test_html_courseware_gates import _draft, _setup

    # 1) rewrite_logic -> passes repair_scope="rewrite_logic" to draft_revision
    cid1, repo1, _, _, director1, judge1, renderer1, _, orch1 = _setup()
    renderer1.verify_html_stage.return_value = HtmlSandboxCheckResult(True, screenshot_data_url="data:image/jpeg;base64,OK")
    judge1.review.side_effect = [
        PedagogicalJudgeResult(False, critique="旋转顶点错位", scientific_status="failed", repair_scope="rewrite_logic"),
        PedagogicalJudgeResult(True, scientific_status="passed"),
    ]
    orch1.run_initial(cid1)
    assert director1.draft_revision.call_count == 1
    assert director1.draft_revision.call_args.kwargs.get("repair_scope") == "rewrite_logic"
    assert repo1.get(cid1).current_version.delivery_grade == "verified"

    # 2) regenerate -> drops broken draft and calls draft_initial with anti-pattern feedback instead of draft_revision
    cid2, repo2, _, _, director2, judge2, renderer2, _, orch2 = _setup()
    director2.draft_initial.side_effect = [
        _draft("<h1>坏模型</h1>"),
        _draft("<h1>重建正确模型</h1>"),
    ]
    renderer2.verify_html_stage.return_value = HtmlSandboxCheckResult(True, screenshot_data_url="data:image/jpeg;base64,OK")
    judge2.review.side_effect = [
        PedagogicalJudgeResult(False, critique="浮力方向反了", scientific_status="failed", repair_scope="regenerate"),
        PedagogicalJudgeResult(True, scientific_status="passed"),
    ]
    orch2.run_initial(cid2)
    assert director2.draft_revision.call_count == 0
    assert director2.draft_initial.call_count == 2
    assert "浮力方向反了" in director2.draft_initial.call_args_list[1].kwargs["prompt_text"]
    assert repo2.get(cid2).current_version.delivery_grade == "verified"


def test_walkthrough_renders_inline_katex_and_auto_full_solution_tab():
    """Inline $...$ in caption/steps renders via KaTeX and missing fullSolution auto-builds the 完整解题 tab."""
    html = """<!doctype html><html><head><style>:root{--dx-text:#ffffff;}</style></head><body><div id="dx-app"></div><script>
    (function(){
      var kit = window.MathStageKit;
      var shell = window.MathStageShell.mount('#dx-app', {
        teachingMode: 'problem_walkthrough',
        problem: { stem: '已知椭圆焦距 $2c=4$，过点 $(2,1)$。' },
        subquestions: [
          {
            id: 'q1',
            label: '第 (1) 问',
            prompt: '求椭圆 $C$ 的标准方程。',
            steps: [
              {
                title: '第 1 步：确定焦点与关系式',
                text: '避免误用 $a^2=b^2-c^2$，应使用 $a^2=b^2+c^2$。',
                caption: '舞台中橙色为轴上焦点 $(\\\\pm2,0)$、灰点为题面所给 $(2,1)$、绿色为 $b$、红色为 $a$。',
                formula: '$a^2 = b^2 + 4$'
              },
              {
                title: '代入已知点求解',
                text: '将 $(2,1)$ 代入椭圆方程解得 $a^2=6, b^2=2$。',
                caption: '最终得 $\\\\frac{x^2}{6}+\\\\frac{y^2}{2}=1$。',
                formula: '\\\\frac{x^2}{6}+\\\\frac{y^2}{2}=1'
              }
            ]
          }
        ],
        onChange: function() {}
      });
      var world = kit.createWorld(shell.stageRoot, { width: 480, height: 300, xmin: -4, xmax: 4, ymin: -3, ymax: 3 });
      world.axes({ stepX: 1, stepY: 1 });
    })();
    </script></body></html>"""

    # Note: deliberately omit "katex" from runtime_libs to verify shell auto-injects KaTeX when $...$ is present
    assembled = assemble_sandbox_html(html, runtime_libs=("kit", "shell"))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1024, "height": 768})
            page.set_content(assembled, wait_until="load")

            # 1) Caption bar & derivation step body render KaTeX without raw '$'
            assert page.locator("#dx-stage-caption .katex").count() >= 4
            assert "$" not in page.locator("#dx-stage-caption").inner_text()
            assert page.locator("#dx-derivation-list .katex").count() >= 2
            assert "$" not in page.locator("#dx-derivation-list").inner_text()

            # 1b) Formula box stays dark ink on white background even under dark --dx-text, and step number never duplicates
            formula_color = page.locator("#dx-derivation-list .dx-wt-step-formula").first.evaluate(
                "el => getComputedStyle(el).color"
            )
            assert formula_color == "rgb(15, 23, 42)"
            step_head_text = page.locator("#dx-derivation-list .dx-wt-step-head").first.inner_text()
            assert step_head_text.count("第 1 步") == 1
            assert "确定焦点与关系式" in step_head_text

            # 2) Auto-synthesized "完整解题" tab exists and shows all steps at once
            sol_tab = page.locator("#dx-view-solution")
            assert sol_tab.count() == 1
            assert sol_tab.inner_text() == "完整解题"
            sol_tab.click()
            sol_panel = page.locator("#dx-panel-solution")
            assert sol_panel.is_visible()
            assert sol_panel.locator(".katex").count() >= 4
            assert "第 2 步 · 代入已知点求解" in sol_panel.inner_text()

            # 3) Clicking "舞台演示 ↗" on step 2 jumps straight back to walkthrough step 2
            sol_panel.get_by_role("button", name="舞台演示 ↗").nth(1).click()
            assert page.locator("#dx-panel-walkthrough").is_visible()
            assert "第 2 / 2 步" in page.locator("#dx-step-counter").inner_text()
            page.close()
        finally:
            browser.close()


def test_walkthrough_step_aliases_default_autoplay_and_static_stage_gate():
    """Shell exposes step/extension aliases & default autoplay; sandbox blocks static no-op walkthrough stages."""
    static_dead_html = """<!doctype html><html><body><div id="dx-app"></div><script>
    (function(){
      var kit = window.MathStageKit;
      var world = null;
      var shell = window.MathStageShell.mount('#dx-app', {
        teachingMode: 'problem_walkthrough',
        problem: { stem: '测试静态死图拦截' },
        subquestions: [
          {
            id: 'q1',
            label: '第 (1) 问',
            prompt: '共 2 步但画面永远静止',
            steps: [
              { title: '步骤1', text: '静态画面' },
              { title: '步骤2', text: '画面未变' }
            ]
          }
        ],
        onChange: function() {}
      });
      world = kit.createWorld({ container: shell.stageRoot, width: 480, height: 300, xRange: [-4, 4], yRange: [-3, 3] });
      world.axes({ step: 1 });
      world.point([0, 0], { color: kit.COLORS.primary });
    })();
    </script></body></html>"""

    dead_res = prerun_html_sandbox(
        static_dead_html,
        runtime_libs=("kit", "shell"),
        capture_screenshot=False,
        teaching_mode="problem_walkthrough",
    )
    assert not dead_res.passed
    assert any("舞台图形无任何变化" in e for e in dead_res.errors)

    # Alias compatibility (s.step / s.extension) + built-in autoplay when no custom timeline exists
    alias_html = """<!doctype html><html><body><div id="dx-app"></div><script>
    (function(){
      var kit = window.MathStageKit;
      var world = null;
      var curStep = 0;
      function draw(){
        if (!world) return;
        world.clear();
        world.axes({ step: 1 });
        world.point([curStep, 0], { color: kit.COLORS.primary, r: 5 + curStep * 2 });
        if (curStep >= 1) world.line([0, 0], [2, 1], { stroke: kit.COLORS.accent, strokeWidth: 3 });
      }
      var shell = window.MathStageShell.mount('#dx-app', {
        teachingMode: 'problem_walkthrough',
        problem: { stem: '测试兼容别名与默认播放' },
        subquestions: [
          {
            id: 'q1',
            label: '第 (1) 问',
            prompt: '观察点与线段随步骤变化',
            steps: [
              { title: '画原点', text: '初始原点' },
              { title: '连线段', text: '新增线段' }
            ]
          }
        ],
        onChange: function(s) {
          if (typeof s.step === 'number') curStep = s.step;
          draw();
        }
      });
      world = kit.createWorld({ container: shell.stageRoot, width: 480, height: 300, xRange: [-4, 4], yRange: [-3, 3] });
      draw();
    })();
    </script></body></html>"""

    ok_res = prerun_html_sandbox(
        alias_html,
        runtime_libs=("kit", "shell"),
        capture_screenshot=False,
        teaching_mode="problem_walkthrough",
    )
    assert ok_res.passed, ok_res.errors

    assembled = assemble_sandbox_html(alias_html, runtime_libs=("kit", "shell"))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1024, "height": 768})
            page.set_content(assembled, wait_until="load")
            assert "第 1 / 2 步" in page.locator("#dx-step-counter").inner_text()
            page.locator("#dx-step-play").click()
            page.wait_for_timeout(2000)
            assert "第 2 / 2 步" in page.locator("#dx-step-counter").inner_text()
            page.close()
        finally:
            browser.close()
