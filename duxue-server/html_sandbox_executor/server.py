"""Unix-only warm-Chromium HTML sandbox server.

Production isolation (network_mode: none, read_only, cgroups, zero secrets) is
enforced by docker-compose.sandbox.yml. Keeps a single warm Chromium browser on
a separately killable Playwright process and creates a fresh offline BrowserContext per
request for low-latency, isolated prerun verification.
"""

from __future__ import annotations

import base64
import json
import math
import multiprocessing
import os
import signal
import socketserver
import threading
import time
from pathlib import Path
from typing import Any

from html_sandbox_executor.stage_checks import verify_checks

MAX_WIRE_BYTES = 4_000_000
MAX_REQUESTS_BEFORE_RECYCLE = 50
DEFAULT_TIMEOUT_MS = 8000
MAX_CONCURRENT_REQUESTS = 4


def _error_response(message: str, stage: str = "sandbox_error") -> dict[str, Any]:
    return {
        "passed": False,
        "errors": [message],
        "screenshot_data_url": None,
        "text_preview": "",
        "stage": stage,
    }


_READ_CONTROL = "id => window.__MATHSTAGE_CONTROLS__.find(c => c.id === id).readValue()"


def _shoelace_area(vertices: list[list[float]]) -> float:
    n = len(vertices)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = vertices[i]
        x2, y2 = vertices[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def _point_to_line_dist(pt: list[float], p1: list[float], p2: list[float]) -> float:
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    denom = math.hypot(dx, dy)
    if denom < 1e-9:
        return math.hypot(pt[0] - p1[0], pt[1] - p1[1])
    return abs(dx * (pt[1] - p1[1]) - dy * (pt[0] - p1[0])) / denom


def _read_scene_state(page: Any) -> dict[str, Any] | None:
    return page.evaluate(
        """() => window.__DX_STAGE_STATE__ ? window.__DX_STAGE_STATE__().scene :
            (typeof window.__MATHSTAGE_SCENE_STATE__ === 'function' ? window.__MATHSTAGE_SCENE_STATE__() : null)"""
    )


def _verify_orbit(page: Any) -> list[str]:
    """Measure the displayed SVG at four orbital phases, independent of authored readouts."""
    samples = page.evaluate("""async () => {
      const controls = document.querySelectorAll('input[type=range][data-dx-param=phase]');
      if (document.querySelectorAll('svg[data-dx-model="orbit"]').length !== 1 || controls.length !== 1 || !window.__DX_STAGE_STATE__) return [];
      const slider = controls[0], saved = slider.value;
      const move = async n => {
        slider.value = n;
        slider.dispatchEvent(new Event('input', {bubbles:true}));
        slider.dispatchEvent(new Event('change', {bubbles:true}));
        await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      };
      const samples = [];
      try {
        for (const phase of [0,90,180,270]) {
          await move(phase);
          const state = window.__DX_STAGE_STATE__("orbit");
          samples.push(state.parameters.phase === phase ? state.orbit : null);
        }
      } finally { await move(saved); }
      return samples;
    }""")
    if not isinstance(samples, list) or len(samples) != 4:
        return ["公转模型缺少可采样的 phase 控件"]

    def unit(a, b):
        if not all(
            isinstance(p, list)
            and len(p) == 2
            and all(type(x) in (int, float) and math.isfinite(x) for x in p)
            for p in (a, b)
        ):
            raise ValueError
        x, y = b[0] - a[0], b[1] - a[1]
        length = math.hypot(x, y)
        if not math.isfinite(length) or length < 1:
            raise ValueError
        return x / length, y / length

    axes, radii = [], []
    for sample in samples:
        try:
            axes.append(unit(sample["south"], sample["north"]))
            radii.append(unit(sample["sun"], sample["earth"]))
            dx, dy = (a - b for a, b in zip(sample["earth"], sample["south"]))
            ux, uy = axes[-1]
            along = dx * ux + dy * uy
            if abs(dx * uy - dy * ux) > 2 or not 0 < along < math.dist(
                sample["south"], sample["north"]
            ):
                return ["地轴未穿过地球中心"]
        except (ValueError, TypeError, KeyError, OverflowError):
            return ["公转模型无法读取实际地轴、地球或太阳坐标"]
    if any(math.dist(axes[0], axis) > 0.018 for axis in axes[1:]):
        return ["公转过程中地轴方向发生变化"]
    if any(math.dist(radii[i], radii[(i + 1) % 4]) < 0.1 for i in range(4)) or any(
        math.dist(radii[i], radii[i + 2]) < 1.95 for i in range(2)
    ):
        return ["公转相位变化与日地连线方向不符"]
    return []


def _verify_scene_geometry_state(state: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    points = state.get("points") or {}
    lines = state.get("lines") or {}
    polygons = state.get("polygons") or {}
    readouts = state.get("readouts") or {}

    for g in state.get("gliders") or ():
        if not g.get("visible", True):
            continue
        line = lines.get(g.get("on"))
        if line and line.get("p1") and line.get("p2"):
            dist = _point_to_line_dist([g["x"], g["y"]], line["p1"], line["p2"])
            if dist > 0.05:
                issues.append(
                    f"路径动点 {g['id']} 脱离约束路径 {g['on']}（偏离 {dist:.3f}）"
                )

    for f in state.get("feet") or ():
        if not f.get("visible", True):
            continue
        src = points.get(f.get("from"))
        line = lines.get(f.get("to"))
        if src and line and line.get("p1") and line.get("p2"):
            h_pt = [f["x"], f["y"]]
            p1, p2 = line["p1"], line["p2"]
            on_line_err = _point_to_line_dist(h_pt, p1, p2)
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            length = math.hypot(dx, dy)
            dot_err = (
                abs((src["x"] - h_pt[0]) * dx + (src["y"] - h_pt[1]) * dy) / length
                if length > 1e-9
                else 0.0
            )
            if on_line_err > 0.05 or dot_err > 0.05:
                issues.append(
                    f"垂足 {f['id']} 未满足垂直约束（在线误差 {on_line_err:.3f}，垂直误差 {dot_err:.3f}）"
                )

    for rid, rd in readouts.items():
        poly_id = rd.get("areaOf")
        val = rd.get("value")
        if not poly_id or val is None:
            continue
        poly = polygons.get(poly_id)
        if not poly or not poly.get("visible", True):
            continue
        verts = poly.get("vertices") or []
        if len(verts) >= 3:
            rendered_area = _shoelace_area(verts)
            tol = max(0.15, 0.02 * rendered_area)
            if abs(rendered_area - float(val)) > tol:
                issues.append(
                    f"多边形 {poly_id} 渲染面积 ({rendered_area:.2f}) 与读数 {rid} ({float(val):.2f}) 不一致"
                )
    return issues


def _verify_scene_transition(
    initial_state: dict[str, Any],
    before_state: dict[str, Any],
    after_state: dict[str, Any],
    *,
    kind: str,
    cid: str,
) -> list[str]:
    issues = _verify_scene_geometry_state(after_state)
    before_pts = before_state.get("points") or {}
    after_pts = after_state.get("points") or {}
    if kind in {"slider", "drag_point", "drag_on_path"} and before_pts and not after_state.get("hasFunctions"):
        max_move = max(
            (
                math.hypot(after_pts[pid]["x"] - pt["x"], after_pts[pid]["y"] - pt["y"])
                for pid, pt in before_pts.items()
                if pid in after_pts
            ),
            default=0.0,
        )
        if max_move <= 1e-3:
            issues.append(f"操作 {cid} 后画板几何对象坐标未同步变化")
    elif kind == "reset_all":
        init_pts = initial_state.get("points") or {}
        for pid, pt in init_pts.items():
            if pid in after_pts:
                diff = math.hypot(after_pts[pid]["x"] - pt["x"], after_pts[pid]["y"] - pt["y"])
                if diff > 0.05:
                    issues.append(f"复位后几何点 {pid} 坐标未恢复初态（偏差 {diff:.2f}）")
                    break
    return issues


def _drag_control(
    page: Any, target: Any, cid: str, before: Any, destination_id: str | None = None
) -> None:
    box = target.bounding_box()
    if not box:
        target.scroll_into_view_if_needed(timeout=1200)
        box = target.bounding_box()
    if not box:
        raise ValueError("拖动目标不可见")
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        double_focus = target.get_attribute("data-double-focus")
        if destination_id:
            dest = _visible_element(page, destination_id).bounding_box()
            page.mouse.move(
                dest["x"] + dest["width"] / 2, dest["y"] + dest["height"] / 2, steps=8
            )
        elif double_focus and float(double_focus) != before:
            svg = target.locator("xpath=ancestor::*[local-name()='svg'][1]")
            mark = svg.get_by_text("2F", exact=True).first.bounding_box()
            if not mark:
                raise ValueError("缺少 2F 刻度")
            page.mouse.move(mark["x"] + mark["width"] / 2, y, steps=5)
            metrics = page.evaluate(
                "id => window.__MATHSTAGE_CONTROLS__.find(c => c.id === id).readDerivedMetrics()",
                cid,
            )
            if (
                metrics["objectDistance"] != float(double_focus)
                or metrics["imageDistance"] != float(double_focus)
                or not svg.get_by_text("像 (倒立等大实像)", exact=True).is_visible()
            ):
                raise ValueError("物体拖至 2F 后，像距或可见成像结果错误")
        else:
            page.mouse.move(x + 26, y + 18, steps=5)
        if not destination_id and page.evaluate(_READ_CONTROL, cid) == before:
            page.mouse.move(x - 26, y - 18, steps=8)
    finally:
        page.mouse.up()


def _visible_element(page: Any, element_id: str):
    escaped = page.evaluate("id => CSS.escape(id)", element_id)
    element = page.locator(f"#{escaped}")
    if element.count() != 1 or not element.is_visible():
        raise ValueError(f"缺少唯一可见的元素 {element_id}")
    return element


def _read_outcome(page: Any, element_id: str, *, optional: bool = False) -> str | None:
    escaped = page.evaluate("id => CSS.escape(id)", element_id)
    element = page.locator(f"#{escaped}")
    if element.count() == 0 or (element.count() == 1 and not element.is_visible()):
        if optional:
            return None
        raise ValueError(f"缺少可见教学读数 {element_id}")
    if element.count() != 1:
        raise ValueError(f"教学读数 ID 重复: {element_id}")
    if element.evaluate(
        "el => !!(el.closest('.ms-ctrl,[data-ms-control]') || el.querySelector('[data-ms-control]'))"
    ):
        raise ValueError(f"{element_id} 必须是独立于操作控件的教学读数")
    return element.inner_text(timeout=800).strip()


def _verify_click_path(page: Any) -> list[dict]:
    """Replay a bounded native path. Only the browser's visible readout is evidence."""
    bindings = page.locator("[data-dx-path]")
    if bindings.count() != 1:
        raise ValueError("须有唯一的 data-dx-path 声明")
    raw = bindings.get_attribute("data-dx-path", timeout=500)
    if raw is None or len(raw) > 4096:
        raise ValueError("data-dx-path 缺失或过长")
    steps = json.loads(raw)
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        raise ValueError("data-dx-path 须为 1–8 项数组")

    def element(key):
        if not isinstance(key, str) or not 1 <= len(key) <= 80:
            raise ValueError("路径元素 ID 无效")
        return page.locator("#" + page.evaluate("id => CSS.escape(id)", key))

    def read(output, target_id):
        if not output.count() or not output.is_visible():
            return ""
        return output.evaluate("""(el, id) => {
          const target = document.getElementById(id);
          if (el.contains(target) || target?.contains(el) ||
              el.closest('button,select,input,textarea,[role=button]') ||
              el.querySelector('button,select,input,textarea,[role=button]') ||
              !el.checkVisibility({opacityProperty:true,visibilityProperty:true})) return '';
          return (el.innerText || '').trim().slice(0, 512);
        }""", target_id)

    evidence = []
    for step in steps:
        if not isinstance(step, dict):
            raise TypeError("路径项须为对象")
        if set(step) == {"blocked"}:
            target = element(step["blocked"])
            if target.count() and target.is_visible() and target.is_enabled():
                raise ValueError(f"前置条件未满足时已可操作: {step['blocked']}")
            continue
        if set(step) not in ({"click", "output"}, {"click", "output", "expect"}):
            raise ValueError("路径项需要 click、output 和可选 expect")
        key = step["click"]
        target, output = element(key), element(step["output"])
        before = read(output, key)
        # An SVG group can contain disjoint shapes. Its bounding-box centre may
        # belong to another hotspot. Keep real pointer hit testing enabled.
        target.scroll_into_view_if_needed(timeout=800)
        position = target.evaluate("""el => {
          if (!(el instanceof SVGGraphicsElement)) return null;
          const box = el.getBoundingClientRect();
          const shapes = el.querySelectorAll('path,circle,ellipse,polygon,rect,text');
          for (const shape of [el, ...Array.from(shapes).slice(0, 32)]) {
            const r = shape.getBoundingClientRect();
            const x = r.left + r.width / 2, y = r.top + r.height / 2;
            if (el.contains(document.elementFromPoint(x, y)))
              return {x: x - box.left, y: y - box.top};
          }
          return null;
        }""", timeout=800)
        target.click(position=position, timeout=800)
        for _ in range(12):
            page.wait_for_timeout(40)
            after = read(output, key)
            if after and after != before and step.get("expect", after) == after:
                break
        else:
            if not after:
                raise ValueError(f"{key} 无法观测独立可见结果 {step['output']}")
            raise ValueError(f"{key} 反馈未变化或不符预期: {before!r} → {after!r}")
        evidence.append({"click": key, "output": step["output"], "before": before, "after": after})
    if not evidence:
        raise ValueError("路径至少需要一个有效点击")
    return evidence


def _position_native_slider(slider: Any) -> None:
    """Retry only idempotent positioning, never the actual key press."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    scroll = "el => el.scrollIntoView({block:'nearest', behavior:'instant'})"
    try:
        slider.evaluate(scroll, timeout=400)
    except PlaywrightTimeoutError:
        slider.evaluate(scroll, timeout=400)


def _exercise_native_controls(
    page: Any, errors: list[str], *, require_direct_interaction: bool = False
) -> int:
    """Smoke-test standard native HTML/SVG/Canvas controls when no private control registry is used."""
    from playwright.sync_api import Error as PlaywrightError

    tested = 0
    direct_tested = 0
    mask = [page.locator('input[type="range"]')]

    # 1. Native range sliders (up to 3): press End/Home and assert visual or text change.
    ranges = page.locator('input[type="range"]')
    range_count = min(ranges.count(), 3)
    for i in range(range_count):
        sl = ranges.nth(i)
        try:
            if not sl.is_visible() or sl.is_disabled():
                continue
            _position_native_slider(sl)
            page.evaluate("() => document.activeElement && document.activeElement.blur && document.activeElement.blur()")
            before_val = sl.input_value(timeout=800)
            before_text = page.evaluate("() => (document.body.innerText || '').trim()")
            before_shot = page.screenshot(mask=mask, animations="disabled", timeout=900)
            direction = sl.evaluate(
                "el => Number(el.value) < (Number(el.max || 100) + Number(el.min || 0)) / 2"
            )
            sl.press("End" if direction else "Home", timeout=800)
            page.evaluate(
                "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
            )
            page.evaluate("() => document.activeElement && document.activeElement.blur && document.activeElement.blur()")
            after_val = sl.input_value(timeout=800)
            after_text = page.evaluate("() => (document.body.innerText || '').trim()")
            after_shot = page.screenshot(mask=mask, animations="disabled", timeout=900)
            if after_val == before_val or (
                after_text == before_text and after_shot == before_shot
            ):
                label = sl.get_attribute("aria-label") or sl.get_attribute("id") or f"slider#{i + 1}"
                errors.append(f"交互控件未生效: {label} (native slider): 操作后未观察到变化")
                return tested
            tested += 1
            direct_tested += 1
        except PlaywrightError as exc:
            errors.append(f"滑块操作未能完成: slider#{i + 1}: {exc}")
            return tested

    # 2. Native draggable handles (up to 2): real pointer drag with zero JS error.
    drags = page.locator("[data-draggable], [data-ms-drag]")
    drag_count = min(drags.count(), 2)
    for i in range(drag_count):
        el = drags.nth(i)
        try:
            if not el.is_visible():
                continue
            box = el.bounding_box()
            if not box:
                continue
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(cx, cy)
            page.mouse.down()
            try:
                page.mouse.move(cx + 26, cy + 12, steps=5)
            finally:
                page.mouse.up()
            page.evaluate(
                "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
            )
            tested += 1
            direct_tested += 1
        except PlaywrightError as exc:
            errors.append(f"交互控件未生效: draggable#{i + 1}: {exc}")
            return tested

    # 3. Native checkboxes (up to 2)
    checks = page.locator('input[type="checkbox"]')
    for i in range(min(checks.count(), 2)):
        cb = checks.nth(i)
        try:
            if not cb.is_visible() or cb.is_disabled():
                continue
            cb.click(timeout=800)
            page.evaluate(
                "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
            )
            tested += 1
            direct_tested += 1
        except PlaywrightError:
            continue

    # 3b. Native selects (up to 2)
    selects = page.locator("select")
    for i in range(min(selects.count(), 2)):
        sel = selects.nth(i)
        try:
            if not sel.is_visible() or sel.is_disabled():
                continue
            opt_count = sel.locator("option").count()
            if opt_count >= 2:
                sel.select_option(index=1, timeout=800)
                page.evaluate(
                    "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
                )
                tested += 1
                direct_tested += 1
        except PlaywrightError:
            continue

    # 4. Native step/preset buttons (up to 3) + reset button (1)
    buttons = page.locator("button:enabled")
    reset_btn = None
    clicked_btns = 0
    for i in range(min(buttons.count(), 12)):
        btn = buttons.nth(i)
        try:
            if not btn.is_visible():
                continue
            txt = (btn.inner_text(timeout=400) or "").strip()
            if any(k in txt for k in ("重置", "复位", "重播", "Reset", "reset")):
                if reset_btn is None:
                    reset_btn = btn
                continue
            if clicked_btns < 3:
                btn.click(timeout=800)
                page.evaluate(
                    "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
                )
                clicked_btns += 1
                tested += 1
        except PlaywrightError:
            continue

    if reset_btn is not None:
        try:
            if reset_btn.is_visible() and reset_btn.is_enabled():
                reset_btn.click(timeout=800)
                page.evaluate(
                    "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
                )
                tested += 1
        except PlaywrightError:
            pass

    if require_direct_interaction and direct_tested == 0 and not errors:
        errors.append(
            "缺少直接操纵交互控件: 页面仅含静态内容或翻页按钮，请至少提供 1 个可实时联动画面的"
            "滑块（input[type=range]）、拖拽点（data-draggable）、开关（checkbox）或下拉选择（select）"
        )

    return tested


def _exercise_controls(
    page: Any,
    errors: list[str],
    learning_actions: list[dict],
    *,
    require_direct_interaction: bool = False,
) -> int:
    from playwright.sync_api import Error as PlaywrightError

    controls = page.evaluate("""() => (window.__MATHSTAGE_CONTROLS__ || [])
        .map(c => ({id: c.id, kind: c.kind, label: c.label, outputSelector: c.outputSelector, initial: c.readValue()}))""")
    required = page.evaluate("() => window.MathStageRequiredControls ?? []")
    if not isinstance(required, list) or not all(
        isinstance(cid, str) for cid in required
    ):
        errors.append("MathStageRequiredControls 须为控件 ID 数组")
        return 0
    missing = set(required) - {c["id"] for c in controls}
    if missing:
        errors.append("缺少课件声明的交互控件: " + ", ".join(sorted(missing)))
        return 0
    has_board_lib = page.locator('script[data-mathstage-lib="board-v1"]').count() > 0
    if has_board_lib:
        board_count = int(
            page.evaluate("() => Number(window.__MATHSTAGE_BOARD_COUNT__ || 0)")
        )
        if board_count < 1:
            errors.append(
                "声明了 board-v1 但未调用 window.MathStageBoard.create() 挂载动态几何画板，禁止手写静态 canvas/SVG 或 mock board 冒充"
            )
            return 0
    planned = {action["control_id"]: action for action in learning_actions}
    by_id = {c["id"]: c for c in controls}
    has_reactive_lib = page.locator('script[data-mathstage-lib="reactive"]').count() > 0
    if has_reactive_lib and not controls and not planned:
        errors.append(
            "声明了 reactive 但未调用 window.MathStageReactive 创建任何标准交互控件，禁止手写假 store 绕过"
        )
        return 0
    if not controls and not planned:
        return _exercise_native_controls(
            page, errors, require_direct_interaction=require_direct_interaction
        )
    additional = [
        c for c in controls if c["id"] not in planned and c["kind"] != "reset_all"
    ]
    # A later teaching step may mount a control only after an earlier action.
    primary = [
        by_id.get(
            cid,
            {"id": cid, "label": cid, "kind": action["kind"], "outputSelector": None},
        )
        for cid, action in planned.items()
    ] + [c for c in additional if c["id"] in required]
    secondary = [c for c in additional if c["id"] not in required]
    actions = primary + secondary[: max(0, 6 - len(primary))]
    resets = [c for c in controls if c["kind"] == "reset_all"]
    resets = [c for c in resets if c["id"] in required] or resets[:1]
    try:
        initial_outcomes = {
            key: _read_outcome(page, key, optional=True)
            for action in learning_actions
            for key in [action["output_id"], *action.get("unchanged_ids", [])]
        }
    except (ValueError, PlaywrightError) as exc:
        errors.append(str(exc))
        return 0
    initial_scene = _read_scene_state(page)
    if initial_scene is not None:
        init_geom_issues = _verify_scene_geometry_state(initial_scene)
        if init_geom_issues:
            errors.extend(init_geom_issues[:4])
            return 0
    tested = 0
    for ctrl in actions + resets:
        cid, kind = ctrl["id"], ctrl["kind"]
        try:
            action = planned.get(cid)
            if action:
                actual_kind = page.evaluate(
                    "id => window.__MATHSTAGE_CONTROLS__?.find(c => c.id === id)?.kind",
                    cid,
                )
                if actual_kind != action["kind"]:
                    raise ValueError(f"缺少服务端规划的 {action['kind']} 控件 {cid}")
            escaped = page.evaluate("id => CSS.escape(id)", cid)
            target = page.locator(f"[data-ms-control={escaped}]")
            if target.count() != 1:
                raise ValueError("缺少唯一的界面操作目标")
            if action:
                output_id = action["output_id"]
                initial_output = _read_outcome(page, output_id, optional=True)
                invariants = {
                    key: _read_outcome(page, key)
                    for key in action.get("unchanged_ids", [])
                }
            before = page.evaluate(_READ_CONTROL, cid)
            before_scene = _read_scene_state(page) if initial_scene is not None else None
            is_range = target.evaluate("el => el.type === 'range'")
            region = (
                page.locator(ctrl["outputSelector"]) if ctrl["outputSelector"] else page
            )
            mask = [page.locator(".ms-slider-wrap")]
            if is_range:
                target.scroll_into_view_if_needed(timeout=800)
            previous_output = (
                region.screenshot(mask=mask, timeout=900)
                if is_range and not action
                else None
            )
            if is_range:
                direction = target.evaluate(
                    "el => Number(el.value) < (Number(el.max)+Number(el.min))/2"
                )
                target.press("End" if direction else "Home", timeout=800)
            elif kind.startswith("drag_") or kind == "slider":
                _drag_control(
                    page,
                    target,
                    cid,
                    before,
                    action.get("destination_id") if action else None,
                )
            elif kind in {"stepper", "preset_state"}:
                target.locator("button:enabled").first.click(timeout=800)
            else:
                target.click(timeout=800)
            page.evaluate(
                "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
            )
            if action:
                observed = _read_outcome(page, output_id)
                if observed == initial_output or (
                    action.get("expected_text") is not None
                    and observed != action["expected_text"]
                ):
                    raise ValueError(
                        f"{output_id} 未达到规划的教学结果，操作前 {initial_output!r}，操作后 {observed!r}"
                    )
                for key, initial in invariants.items():
                    if _read_outcome(page, key) != initial:
                        raise ValueError(f"操作改变了应保持不变的读数 {key}")
            if kind == "reset_all":
                if any(
                    _read_outcome(page, key, optional=True) != value
                    for key, value in initial_outcomes.items()
                ):
                    raise ValueError("复位后教学读数未恢复")
                for other in actions:
                    if (
                        other["id"] in by_id
                        and page.evaluate(_READ_CONTROL, other["id"])
                        != other["initial"]
                    ):
                        raise ValueError("复位后仍有已修改的控件")
            elif page.evaluate(_READ_CONTROL, cid) == before or (
                previous_output is not None
                and region.screenshot(mask=mask, timeout=900) == previous_output
            ):
                raise ValueError("操作后未观察到变化")
            if initial_scene is not None and before_scene is not None:
                after_scene = _read_scene_state(page)
                if after_scene is not None:
                    geom_issues = _verify_scene_transition(
                        initial_scene, before_scene, after_scene, kind=kind, cid=cid
                    )
                    if geom_issues:
                        raise ValueError("；".join(geom_issues[:3]))
            tested += 1
        except (ValueError, PlaywrightError) as exc:
            errors.append(f"交互控件未生效: {ctrl['label']} ({kind}): {exc}")
            break
    return tested


def _browser_process(connection) -> None:
    """Own all Playwright/Chromium descendants in a separately killable session."""
    os.setsid()
    # Read before launching Playwright, so sending a large document cannot wait
    # behind browser startup. Untrusted execution starts only after this read.
    request = connection.recv()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = None
        try:
            while True:
                try:
                    if browser is None or not browser.is_connected():
                        browser = playwright.chromium.launch(
                            headless=True,
                            args=[
                                "--no-sandbox",
                                "--disable-dev-shm-usage",
                                "--use-gl=angle",
                                "--use-angle=swiftshader",
                                "--enable-unsafe-swiftshader",
                            ],
                        )
                    result = WarmChromiumWorker._execute_in_browser(browser, request)
                except Exception as exc:  # noqa: BLE001 - isolate every browser failure from the socket server
                    result = _error_response(
                        f"沙箱预运行异常: {exc}", stage="browser_prerun"
                    )
                    if browser is not None:
                        browser.close()
                        browser = None
                connection.send(result)
                request = connection.recv()
        except (EOFError, BrokenPipeError):
            pass
        finally:
            if browser is not None:
                browser.close()
            connection.close()


class WarmChromiumWorker:
    """Serialize work in a warm child process; kill its entire session on deadline."""

    def __init__(self, *, recycle_every: int = MAX_REQUESTS_BEFORE_RECYCLE) -> None:
        self._recycle_every = max(1, recycle_every)
        self._handled = 0
        self._process = None
        self._connection = None
        self._lock = threading.Lock()

    def start(self) -> None:
        # Lazy spawn avoids inheriting API threads, database handles and model clients.
        pass

    def _discard_process(self) -> None:
        process, self._process = self._process, None
        connection, self._connection = self._connection, None
        if connection is not None:
            connection.close()
        if process is not None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                if process.is_alive():
                    process.kill()
            process.join(timeout=1.0)
            process.close()
        self._handled = 0

    def stop(self) -> None:
        with self._lock:
            self._discard_process()

    def evaluate(
        self, request: dict[str, Any], *, timeout_seconds: float = 12.0
    ) -> dict[str, Any]:
        if not isinstance(request, dict):
            return _error_response("请求必须为对象", stage="invalid_input")
        try:
            timeout_ms = min(
                max(int(request.get("timeout_ms") or DEFAULT_TIMEOUT_MS), 1000), 15000
            )
        except (ValueError, TypeError):
            return _error_response("无效 timeout_ms", stage="invalid_input")
        # One end-to-end deadline covers queueing, cold start, evaluation, screenshot and cleanup.
        deadline = time.monotonic() + min(timeout_seconds, timeout_ms / 1000.0 + 2.0)
        if not self._lock.acquire(
            timeout=max(0, min(1.0, deadline - time.monotonic()))
        ):
            return _error_response("沙箱并发已满，请稍后重试", stage="resource_limit")
        try:
            if self._process is not None and (
                not self._process.is_alive() or self._handled >= self._recycle_every
            ):
                self._discard_process()
            if self._process is None:
                context = multiprocessing.get_context("spawn")
                parent, child = context.Pipe()
                process = context.Process(
                    target=_browser_process, args=(child,), daemon=True
                )
                process.start()
                child.close()
                self._process, self._connection = process, parent
            self._connection.send(request)
            if not self._connection.poll(max(0, deadline - time.monotonic())):
                self._discard_process()
                return _error_response(
                    "沙箱预运行超时，执行进程已回收", stage="timeout"
                )
            result = self._connection.recv()
            self._handled += 1
            return result
        except (EOFError, BrokenPipeError, OSError) as exc:
            self._discard_process()
            return _error_response(f"沙箱执行进程异常: {exc}", stage="browser_prerun")
        finally:
            self._lock.release()

    @staticmethod
    def _execute_in_browser(browser: Any, req: dict[str, Any]) -> dict[str, Any]:
        assembled_html = str(req.get("assembled_html") or "")
        if not assembled_html.strip():
            return _error_response("HTML 文档为空", stage="invalid_input")
        timeout_ms = min(
            max(int(req.get("timeout_ms") or DEFAULT_TIMEOUT_MS), 1000), 15000
        )
        capture_screenshot = bool(req.get("capture_screenshot", True))

        errors: list[str] = []
        screenshot_url: str | None = None
        text_preview = ""

        context = browser.new_context(
            viewport={"width": 1024, "height": 1440},
            java_script_enabled=True,
            offline=True,
        )
        try:
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            def _format_pageerror(exc: Any) -> str:
                stack = getattr(exc, "stack", None) or ""
                if stack:
                    lines = [ln.strip() for ln in stack.splitlines() if ln.strip()]
                    if lines and str(exc) in lines[0]:
                        return "JS 运行错误: " + " | ".join(lines[:4])
                    return f"JS 运行错误: {exc} | " + " | ".join(lines[:3])
                return f"JS 运行错误: {exc}"

            page.on("pageerror", lambda exc: errors.append(_format_pageerror(exc)))
            page.on(
                "console",
                lambda msg: (
                    errors.append(f"Console 错误: {msg.text}")
                    if msg.type == "error"
                    else None
                ),
            )
            page.set_content(assembled_html, wait_until="load", timeout=timeout_ms)
            page.wait_for_timeout(320)

            health = page.evaluate(
                """() => {
                  const body = document.body;
                  if (!body) return { ok: false, reason: '缺少 document.body', text: '' };
                  const text = (body.innerText || '').trim();
                  const rect = body.getBoundingClientRect();
                  const hasMedia = Array.from(document.querySelectorAll('canvas, svg')).some(el => {
                    const r = el.getBoundingClientRect();
                    return r.width > 8 && r.height > 8;
                  });
                  const ok = (rect.height > 20) && (text.length >= 6 || hasMedia);
                  return { ok, reason: ok ? '' : '页面疑似白屏或无可见内容', text: text.slice(0, 240) };
                }"""
            )
            text_preview = str(health.get("text") or "")
            if not health.get("ok"):
                errors.append(str(health.get("reason") or "页面渲染为空"))

            if not errors and 'data-dx-orbit-check' in assembled_html:
                errors.extend(_verify_orbit(page))

            if not errors and capture_screenshot:
                raw_jpg = page.screenshot(type="jpeg", quality=76, full_page=False)
                screenshot_url = "data:image/jpeg;base64," + base64.b64encode(
                    raw_jpg
                ).decode("ascii")
            interactions_tested = 0
            evidence = []
            if not errors and page.locator("[data-dx-path]").count():
                from playwright.sync_api import Error as PlaywrightError

                try:
                    evidence = _verify_click_path(page)
                except (ValueError, TypeError, PlaywrightError) as exc:
                    errors.append(f"data-dx-path 核验失败: {str(exc)[:600]}")
                if not errors:
                    page.goto("about:blank", timeout=timeout_ms)
                    page.set_content(assembled_html, wait_until="load", timeout=timeout_ms)
                    page.wait_for_timeout(320)
            if not errors:
                interactions_tested = len(evidence) + _exercise_controls(
                    page,
                    errors,
                    req.get("learning_actions", []),
                    require_direct_interaction=not evidence and bool(req.get("require_direct_interaction", False)),
                )
            if not errors and "data-dx-checks" in assembled_html.lower():
                # Smoke tests may have changed unrelated sliders or flipped a pole.
                # Start the comparisons from the authored defaults in the same offline context.
                page.goto("about:blank", timeout=timeout_ms)
                page.set_content(assembled_html, wait_until="load", timeout=timeout_ms)
                check_errors, samples = verify_checks(page, assembled_html)
                evidence.extend(samples)
                errors.extend(check_errors)
        finally:
            context.close()

        if errors:
            return {
                "passed": False,
                "errors": errors[:8],
                "screenshot_data_url": None,
                "text_preview": text_preview,
                "stage": "browser_prerun",
                "interactions_tested": interactions_tested,
            }
        return {
            "passed": True,
            "errors": [],
            "screenshot_data_url": screenshot_url,
            "text_preview": text_preview,
            "stage": "ok",
            "stage_checks": evidence,
            "click_path_supported": True,
            "verified_action_ids": [
                a["control_id"] for a in req.get("learning_actions", [])
            ],
            "interactions_tested": interactions_tested,
        }


class _SandboxHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(20.0)
        try:
            raw = self.rfile.readline(MAX_WIRE_BYTES + 1)
            if not raw:
                return
            if len(raw) > MAX_WIRE_BYTES or not raw.endswith(b"\n"):
                result = _error_response(
                    "请求超出长度限制或格式错误", stage="invalid_input"
                )
            else:
                req = json.loads(raw)
                result = self.server.worker.evaluate(req)  # type: ignore[attr-defined]
            self.wfile.write(
                json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n"
            )
        except (ValueError, OSError):
            return


class HtmlSandboxServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(
        self, address: str, *, worker: WarmChromiumWorker | None = None
    ) -> None:
        self.slots = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)
        self.worker = worker or WarmChromiumWorker()
        self.worker.start()
        super().__init__(address, _SandboxHandler)
        os.chmod(address, 0o666)

    def process_request(self, request, client_address) -> None:
        if not self.slots.acquire(blocking=False):
            try:
                request.settimeout(0.2)
                request.sendall(
                    json.dumps(
                        _error_response("沙箱并发已满", stage="resource_limit")
                    ).encode("utf-8")
                    + b"\n"
                )
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def server_close(self) -> None:
        try:
            self.worker.stop()
        finally:
            super().server_close()


if __name__ == "__main__":
    socket_path = os.environ.get(
        "HTML_SANDBOX_SOCKET", "/run/html-sandbox/sandbox.sock"
    )
    Path(socket_path).parent.mkdir(parents=True, exist_ok=True)
    Path(socket_path).unlink(missing_ok=True)
    with HtmlSandboxServer(socket_path) as server:
        server.serve_forever()
