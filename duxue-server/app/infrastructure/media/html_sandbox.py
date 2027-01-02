"""MathStage HTML sandbox: static security gate, offline asset assembly, Playwright prerun, and patcher."""

from __future__ import annotations

import json
import os
import re
import socket
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

from app.infrastructure.media.stage_state import validated_teaching

SUPPORTED_RUNTIME_LIBS: frozenset[str] = frozenset(
    {"katex", "three", "reactive", "board-v1", "arith", "geom", "physics", "chem", "kit", "shell"}
)
PRIMITIVE_CATALOG: tuple[dict[str, str], ...] = (
    {
        "id": "arith",
        "use_when": "小学/初中算术竖式（长除法厂字号、乘法竖式、加减进位退位竖式）、数轴、等分分数条",
    },
    {
        "id": "geom",
        "use_when": "纯静态 2D 几何/函数参考示意图（条件完全固定、无需拖动变形时选用；凡需拖动顶点、割补平移、旋转拼合或滑块实时变形的 2D 动态交互课件，无需选 geom，直接用标准原生 SVG/Canvas 2D + Pointer Events + 原生滑块实现）",
    },
    {
        "id": "physics",
        "use_when": "初中/高中物理受力分析图（水平/斜面/悬挂与正交分解）、串并联电路图与欧姆定律仪表读数、凸/凹透镜成像光路图（支持直接拖动物体）",
    },
    {
        "id": "chem",
        "use_when": "初中/高中化学实验发生与集气装置图、1–20号元素原子/离子结构示意图、酸碱中和滴定 pH 曲线与指示剂变色区间",
    },
    {
        "id": "katex",
        "use_when": "数学公式（分数、根号、向量、方程、微积分）与化学方程式/离子/反应条件（支持 \\ce{...}）",
    },
    {
        "id": "three",
        "use_when": "立体几何、3D 截面、空间向量或 3D 分子/天体交互模型",
    },
)
PRIMITIVE_DOCS: dict[str, str] = {
    "shell": (
        "统一离线交互壳 `shell`（声明 `runtime_libs: [\"kit\", \"shell\", ...]` 自动挂载 `window.MathStageShell`）：\n"
        "严禁手写整页 CSS 布局、顶栏 Tab、推导列表或重置按钮！直接调用 `window.MathStageShell.mount('#dx-app', config)`：\n"
        "- 互动探索模式：`{ composition: 'single_stage'|'continuous_scene', controlsTitle, stages: [{id,label,narration}], readouts: [{key,label,unit,outputKey,digits}], controls: [{id,kind:'slider'|'stepper'|'action'|'presets', ...}] }`；\n"
        "- 动态讲题模式：`{ teachingMode: 'problem_walkthrough', problem: {stem}, subquestions: [{id,label,prompt,steps:[{title,text,formula,caption?,waitForStudent?,progress?}]}], allowFullSolution, fullSolution?: [{title,body,formula?,answer?}], extension?: {enabled,label,title,readouts,controls}, onChange(snap), onExtensionAction(action) }`。\n"
        "  - 探索模式各阶段用 narration 简短引导观察和操作，单阶段也提供；随参数改变的数值只放读数，禁止写死在讲稿里。\n"
        "  - caption 为本步可直接朗读的简短讲稿，不提前透露后续推导；预测或需要学生操作时设 waitForStudent:true，时间轴定位 progress 取 0~1。\n"
        "  - `onChange(snap)` 回调字段严格为 `{ view, subquestionId, subquestionIndex, currentStep, revealedUntil, inExtension }`；必须在 `onChange` 中依据 `snap.subquestionId` 与 `snap.currentStep` 逐步增量绘制并高亮当前步的关键几何对象/辅助线/关注点（禁止所有步渲染同一张静止图）。\n"
        "  - `onExtensionAction(action)` 回调参数为 `{ type: 'set'|'reset_extension', key, value }`。\n"
        "自动接管响应式双视口布局、自上而下累积推导、切问进度保持、原题/拓展隔离与 `__DX_STAGE_STATE__`。"
    ),
    "kit": (
        "科学绘图与时间调度底座 `kit`（声明 `runtime_libs: [\"kit\", \"shell\", ...]` 自动挂载 `window.MathStageKit`）：\n"
        "- 世界坐标（x 向右、y 向上，消灭 SVG y 轴倒置）：`const world = kit.createWorld({ container: shell.stageRoot, width, height, xRange, yRange })`，提供 `clear/axes/line/rect/polygon/arrow/curve/point/label/toPx/toWorld/bindDrag` 与 `kit.COLORS`；\n"
        "- **高阶几何/物理确定性原语（严禁手算旋转/对称公式与手排多边形顶点）**：`kit.midpoint(a,b)`、`kit.rotatePoint(pt, center, rad)`、`kit.rotatePoints(pts, center, rad)`、`kit.reflectPoint(pt, lineA, lineB)`、`kit.reflectPoints(pts, lineA, lineB)`、`kit.translatePoints(pts, dx, dy)`、`kit.orderCCW(pts)`（防轮廓自交）、`kit.polygonArea(pts)`、`kit.lerp(a,b,t)`、`kit.clamp(v,lo,hi)` 与矢量 `kit.vecAdd/vecSub/vecScale/vecLen/vecNorm`；\n"
        "- **解析几何确定性原语（严禁手算椭圆交点二次方程、中垂线方程与夹角反余弦）**：`kit.ellipsePoint(cx,cy,a,b,theta)`、`kit.perpendicularBisector(a,b)`（返回 `{mid,p1,p2,slope}`）、`kit.intersectLineEllipse(lineA,lineB,cx,cy,a,b)`（返回 0/1/2 个交点数组）、`kit.angleDeg(a,vertex,b)`（返回 0–180° 夹角，精确判锐/直/钝角）；\n"
        "- 极简数值与故障区分：正常值直接返回有限 `number`，数学无定义用 `kit.undef('原因')`，未测量用 `kit.pending('待测')`（原生 `NaN`/`Infinity` 自动判故障阻断）；\n"
        "- 过程动画轻量时间轴：`const tl = kit.timeline({ duration, events: [{at:0.5, label:'碰撞接触', pauseMs:350}], onFrame(progress, ev) { ... } })`（自动支持播放/暂停/重播/倍速与沙箱 `seek` 中间帧采样）；\n"
        "- 单源驱动：`kit.run({ shell, initialState, update?, compute(state), draw(state, derived, dispatch) })`（`shell` 滑块会发出 `{ type:'set', key: c.stateKey||c.id, value: Number }`，省略 `update` 时自动更新 `state[action.key]`；自定义 `update(state, action, initial)` 须识别 `action.type==='set'`）。"
    ),
    "reactive": (
        "反应式交互基座 `reactive`（全局 `window.MathStageReactive`，含标准 UI 样式并自动登记至 `window.__MATHSTAGE_CONTROLS__` 供沙箱真实交互验收；严禁手写假 `store` 绕过）：\n"
        "- 状态读写：`const store = window.MathStageReactive.createStore({ a: 1, showAux: true, step: 0 })`；`store.get('a')`（单项）、`store.snapshot()`（全量快照）、`store.derived('delta', s => ...)`、`store.subscribe(snap => { ... })`、`store.set(k, v)` / `store.patch({...})` / `store.reset()`\n"
        "- **11 类标准 K12 交互选单（按教学需要选用，禁止发明右键/快捷键等非标交互）**：\n"
        "  1) `slider`（参数滑块，调底/高/系数/焦距/电阻）：`slider('#el', store, 'a', { id, label, min, max, step, unit, snapPoints, outputSelector })`\n"
        "  2) `toggle`（图层/辅助线/受力分解开关）：`toggle('#el', store, 'showAux', { id, label })`\n"
        "  3) `stepper`（分步推导，第 0 步不剧透）：`stepper('#el', store, 'step', { id, min, max, labels })`\n"
        "  4) `playback`（动画播放/暂停/时间步进，适合剪拼平移/旋转/动点）：`playback('#el', store, 't', { id, min, max, step })`\n"
        "  5) `drag_point`（平面自由拖点）：`board.point(x, y, { id, name })` 或 `bindDrag(el, { id, kind:'drag_point', ... })`\n"
        "  6) `drag_on_path`（沿线段/平行线/圆滑动的动点 Glider）：`board.glider(x, y, pathObj, { id, name })`\n"
        "  7) `drag_handle`（1D 滑片/物体/倾角拖动）：`bindDrag(svgEl, { id, kind:'drag_handle', axis:'x', bounds, snapPoints, toWorld, onDrag, readValue })`\n"
        "  8) `hotspot_select`（分层结构/仪器点击高亮）：`bindHotspots('#root', '[data-hotspot]', { id, onSelect })`\n"
        "  9) `predict_verify`（先猜后验课堂微交互，默认只反馈是否一致）：`predictVerify('#el', { id, getPrediction, getTruth, tolerance })`\n"
        "  10) `preset_state`（典型临界关键帧一键预设）：`presetButtons('#el', store, [{ label, values }], { id })`\n"
        "  11) `reset_all`（一键整页复位，标配）：`resetButton('#el', store, { id })`\n"
        "- 若用自定义原生交互元素，调用 `window.MathStageReactive.registerControl({ id, kind, element, label, readValue })`（`kind` 须为上述 11 项之一）即可自动接入真实交互验收与复位。"
    ),
    "arith": (
        "原语库 `arith`（已在 runtime_libs 声明 `\"arith\"` 后自动挂载为全局 `window.MathStageArith`）：\n"
        "严禁手写竖式除号 SVG 或硬编码中间乘积/余数，请直接调用以下确定性 API（自动计算每步数值并保证标准“厂”除号与数位对齐）：\n"
        "- `const st = window.MathStageArith.longDivision('#stage', { dividend: 85, divisor: 3, stepIndex })`\n"
        "  返回 `{ totalSteps, stepIndex, title, explanation, quotient, remainder, equation }`；第 0 步仅展示题面不剧透。\n"
        "- `const st = window.MathStageArith.verticalMul('#stage', { a: 23, b: 14, stepIndex })`\n"
        "  返回 `{ totalSteps, stepIndex, title, explanation, result, equation }`。\n"
        "- `const st = window.MathStageArith.verticalAddSub('#stage', { a: 46, b: 39, op: '+', stepIndex })`\n"
        "  返回 `{ totalSteps, stepIndex, title, explanation, result, equation }`。\n"
        "- `window.MathStageArith.fractionBar('#bar', { denominator: 4, numerator: 2, label: '2/4' })`\n"
        "- `window.MathStageArith.numberLine('#nl', { min: 0, max: 10, step: 1, marks: [{ value: 3, label: 'A' }] })`\n"
        "你只需编写清爽的页面布局、例题切换/数字输入框、上一步/下一步/播放/重播控制栏与口语化精讲条，并在状态变化时调用对应原语渲染即可。"
    ),
    "geom": (
        "原语库 `geom`（在 runtime_libs 声明 `\"geom\"` 后自动挂载为全局 `window.MathStageGeom`）：\n"
        "- `window.MathStageGeom.coordPlane('#stage', { xRange: [-6, 6], yRange: [-5, 5], functions: [{ type: 'quadratic', a: 1, b: -2, c: -3, label: 'y=x²-2x-3' }], points: [{ x: 1, y: -4, label: '顶点(1,-4)' }], segments: [{ from: [1,-5], to: [1,5], dashed: true }] })`\n"
        "- `window.MathStageGeom.triangle('#stage', { A: [0,0], B: [6,0], C: [2,4], showAltitude: true, showMedian: true })` 返回 `{ sides, angles, area, centroid }`。\n"
        "- `window.MathStageGeom.circleGeometry('#stage', { radius: 5, centralAngleDeg: 100, showInscribed: true })` 返回 `{ radius, chordLength, centralAngleDeg, inscribedAngleDeg }`。"
    ),
    "board-v1": (
        "动态几何与函数引擎 `board-v1`（已内置离线标准 JSXGraph `window.JXG` + 薄封装 `window.MathStageBoard` + 全局 `window.MathStageReactive`）：\n"
        "**必须通过 `window.MathStageBoard.create('#stage', ...)` 挂载真实 JSXGraph 画板（严禁手写静态 SVG/Canvas 或 mock `board` 冒充）**：\n"
        "- 标准用法（推荐，完全支持剪拼平移、旋转 180°、轨迹与自由动画）：\n"
        "  * `const b = window.MathStageBoard.create('#stage', { xRange: [-2, 12], yRange: [-2, 9], keepAspectRatio: true })`\n"
        "  * 自由拖点（自动注册 `drag_point`）与路径动点（自动注册 `drag_on_path`）：`const A = b.point(1, 1, { name: 'A', fixed: true })`、`const C = b.glider(4, 5, topLine, { id: 'slide_C', name: 'C' })`\n"
        "  * 派生几何约束（随拖点/滑块自动实时重算）：`b.segment(A, B)`、`b.line(A, B)`、`b.parallel(segAB, pt)`、`b.perpendicular(l, P)`、`b.foot(C, segAB)`、`b.midpoint(A, B)`、`b.intersection(l1, l2)`、`b.circle(O, r)`、`b.polygon([A, B, C])`、`b.angle(A, B, C)`、`b.functionGraph(x => store.get('a')*x*x)`、`b.text(x, y, () => ...)`\n"
        "  * 底层完整 JSXGraph 实例：`b.raw`（可直接调 `b.raw.create('point', [() => ..., () => ...], { fixed: true })` 实现平滑平移/旋转动画）；读点坐标用 `pt.X()` / `pt.Y()`，移动自由点用 `pt.setPosition(JXG.COORDS_BY_USER, [x, y])`，滑块/状态变动后调 `b.update()` 并用 `b.onUpdate(...)` 同步读数。\n"
        "- 控件与复位：直接用 `window.MathStageReactive` 的 11 类标准交互控件（`slider`/`toggle`/`stepper`/`playback`/`presetButtons`/`predictVerify`/`resetButton`）构建操作栏，自动支持真实交互验收与一键复位。\n"
        "- （可选快捷模式）纯参数型常规几何图也可直接调用 `window.MathStageBoard.mountSpec('#stage', spec)` 零胶水挂载。"
    ),
    "physics": (
        "原语库 `physics`（挂载 `window.MathStagePhysics`，配合原生 `<input type='range'>`/`<input type='checkbox'>`/`<button>` 与 Pointer Events 实现实时参数联动与一键重置，无需额外声明 `reactive`）：\n"
        "- `window.MathStagePhysics.forceDiagram('#stage', { surface: 'incline', inclineDeg: 30, showComponents: true, forces: [{ label: 'G', angleDeg: -90, magnitude: 10 }, { label: 'N', angleDeg: 60, magnitude: 8.66 }] })` 返回 `{ netFx, netFy, netMagnitude, netAngleDeg }`。\n"
        "- `window.MathStagePhysics.circuit('#stage', { mode: 'series', voltage: 6, switchClosed: true, resistors: [{ label: 'R1', ohms: 10 }, { label: 'R2', ohms: 20 }] })` 返回 `{ totalResistance, totalCurrent, branches }`。\n"
        "- `window.MathStagePhysics.optics('#stage', { lensType: 'convex', focalLength: 10, objectDistance: 25, objectHeight: 4, draggableObject: true, onObjectMove: u => updateState(u) })` 支持直接拖动物体改变物距并在 F/2F 处吸附，返回 `{ imageDistance, magnification, nature }`。"
    ),
    "chem": (
        "原语库 `chem`（在 runtime_libs 声明 `\"chem\"` 后自动挂载为全局 `window.MathStageChem`）：\n"
        "- `window.MathStageChem.apparatus('#stage', { generator: 'solid_heat', collector: 'water_displacement', heating: true, bubbling: true, gasLabel: 'O₂' })`\n"
        "- `window.MathStageChem.atomicShell('#stage', { atomicNumber: 11, charge: 1 })` 返回 `{ symbol, name, shells, totalElectrons }`。\n"
        "- `window.MathStageChem.titrationCurve('#stage', { acidConc: 0.1, acidVol: 20, baseConc: 0.1, currentBaseVol: 20, indicator: 'phenolphthalein' })` 返回 `{ equivalenceVol, currentBaseVol, currentPh }`。"
    ),
    "katex": (
        "公式库 `katex`（已内置 `mhchem` 化学扩展，在 runtime_libs 声明 `\"katex\"` 后自动渲染 `$...$` / `$$...$$`）：\n"
        "数学公式与化学方程式（如 `$\\ce{2H2O2 ->[MnO2] 2H2O + O2 ^}$`）一律用 LaTeX 书写，禁止手拼 HTML/SVG。"
    ),
    "three": (
        "3D 引擎 `three`（在 runtime_libs 声明 `\"three\"` 后自动挂载为全局 `window.THREE` 与 `window.MathStage3D`）：\n"
        "用于立体几何、截面与空间旋转交互演示，须在 canvas 内设置 `touch-action: none` 并支持 Pointer Events 拖拽旋转与视角重置；"
        "使用 `const r=MathStage3D.createRenderer(); const controls=MathStage3D.orbit(r,camera,()=>r.render(scene,camera))`，先将相机置于原点外，默认围绕原点。复位调用 controls.reset()，销毁调用 controls.dispose() 和 r.dispose()。默认开启 antialias 和 preserveDrawingBuffer 以支持沙箱异步采样，选项可显式覆盖。"
        "做正方体/长方体展开图折叠时，**严禁手算嵌套铰链旋转正负号**，必须直接调用 `const tree=MathStage3D.createFoldTree(root, [{id,gx,gy,parent,mesh}, ...], size)` 并用 `tree.setFold(t)`（`t∈[0,1]`）驱动所有面沿公共棱向 +y 精确闭合。"
        "做 3D 圆锥截面（圆/椭圆/抛物线/双曲线）时，**严禁手推交线符号与离心率**，必须调用 `MathStage3D.conicSection({ alphaRad, betaRad, h, halfHeight })` 获取精确贴合双叶圆锥与截平面（`plane.rotation.x = res.planeRotationX`）的 `branches` 点集、`type` 和 `eccentricity`（$e=\\sin\\beta/\\cos\\alpha$）。"
        "做 3D 地球公转/四季/晨昏线时，**严禁手算叉乘顺序与赤纬**，必须调用 `const f=MathStage3D.earthSunFrame({ obliquityDeg:23.44, lambdaDeg, orbitRadius })`（右手系 +y 北黄极逆时针公转，0°春分/90°夏至/180°秋分/270°冬至），直接取 `f.north`、`f.earthPos`、`f.sunDir`、`f.dawn`（晨线夜→昼，sunDir×north）、`f.dusk`（昏线昼→夜，north×sunDir）、`f.declinationDeg` 与 `f.dayLengthHours(latDeg)`。"
    ),
}


def primitive_docs_for(ids: Sequence[str] | None) -> list[dict[str, str]]:
    docs: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in ids or ():
        key = str(raw or "").strip().lower()
        if key in PRIMITIVE_DOCS and key not in seen:
            seen.add(key)
            docs.append({"id": key, "usage": PRIMITIVE_DOCS[key]})
    return docs
MAX_RAW_HTML_BYTES = 320_000
_VENDOR_DIR = Path(__file__).resolve().parent / "vendor"

_SANDBOX_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:;"
)

_STATIC_VIOLATION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "禁止加载外部脚本 (external <script src>)",
        re.compile(r"<\s*script\b[^>]*\bsrc\s*=", re.IGNORECASE),
    ),
    (
        "禁止加载外部样式或资源 (external <link href>)",
        re.compile(r"<\s*link\b[^>]*\bhref\s*=\s*['\"]?\s*(https?:|//)", re.IGNORECASE),
    ),
    (
        "禁止 CSS @import 外部地址",
        re.compile(r"@import\s+(?:url\s*\()?['\"]?\s*(https?:|//)", re.IGNORECASE),
    ),
    (
        "禁止网络请求 API (fetch / XMLHttpRequest / WebSocket / EventSource / sendBeacon)",
        re.compile(
            r"\b(?:fetch\s*\(|XMLHttpRequest\b|WebSocket\b|EventSource\b|navigator\.sendBeacon\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "禁止访问宿主窗口或跨框架通信 (window.parent / top / opener)",
        re.compile(r"\b(?:window\.(?:parent|top|opener)|parent\.postMessage|top\.postMessage)\b"),
    ),
    (
        "禁止篡改平台 StageShell 外壳或 StageKit 故障审计钩子",
        re.compile(
            r"\b(?:__MATHSTAGE_SHELL_INTACT__|__MATHSTAGE_KIT_FAULTS__|__MATHSTAGE_TIMELINE__)\s*=|data-dx-shell-(?:root|progress|stage|controls|reset)",
            re.IGNORECASE,
        ),
    ),
    (
        "禁止访问 Cookie 或浏览器持久化存储 (document.cookie / localStorage / sessionStorage / indexedDB)",
        re.compile(r"\b(?:document\.cookie|localStorage|sessionStorage|indexedDB)\b"),
    ),
    (
        "禁止嵌套 iframe / object / embed",
        re.compile(r"<\s*(?:iframe|object|embed)\b", re.IGNORECASE),
    ),
)

_KATEX_FONT_URL_RE = re.compile(r"url\([^)]*fonts/[^)]*\)", re.IGNORECASE)
_KATEX_AUTO_RENDER_INIT = """
(function(){
  if (window.katex && typeof window.renderMathInElement === 'function' && !window.katex.renderMathInElement) {
    window.katex.renderMathInElement = window.renderMathInElement;
  }
  function runKaTeX(){
    if (typeof window.renderMathInElement === 'function') {
      window.renderMathInElement(document.body, {
        delimiters: [
          {left: '$$', right: '$$', display: true},
          {left: '\\\\[', right: '\\\\]', display: true},
          {left: '$', right: '$', display: false},
          {left: '\\\\(', right: '\\\\)', display: false}
        ],
        throwOnError: false
      });
    }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', runKaTeX);
  } else {
    runKaTeX();
  }
})();
""".strip()


_MATHSTAGE_BRIDGE_SCRIPT = """
(function(){
  function post(payload){
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage(payload, '*');
      }
    } catch (_) {}
  }
  function emitSize(){
    var root = document.documentElement;
    var body = document.body;
    var h = Math.max(
      body ? body.scrollHeight : 0,
      root ? root.scrollHeight : 0
    );
    if (h > 40) post({ type: 'mathstage:size', height: Math.ceil(h) });
  }
  var toastTimer = null;
  function showToast(message){
    var text = String(message == null ? '' : message).trim();
    if (!text || !document.body) return;
    var box = document.getElementById('mathstage-sandbox-toast');
    if (!box) {
      box = document.createElement('div');
      box.id = 'mathstage-sandbox-toast';
      box.setAttribute('role', 'alert');
      box.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:99999;' +
        'max-width:min(520px,92vw);padding:10px 14px;border-radius:10px;' +
        'background:#fff7ed;border:1px solid #fb923c;color:#9a3412;' +
        'box-shadow:0 6px 20px rgba(15,23,42,0.14);font:600 14px/1.45 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;' +
        'display:flex;align-items:center;gap:12px;';
      var msgEl = document.createElement('span');
      msgEl.className = 'ms-toast-text';
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = '知道了';
      btn.style.cssText = 'border:none;background:#fed7aa;color:#9a3412;border-radius:6px;padding:4px 10px;cursor:pointer;font-size:12px;font-weight:600;flex-shrink:0;';
      btn.onclick = function(){ box.style.display = 'none'; };
      box.appendChild(msgEl);
      box.appendChild(btn);
      document.body.appendChild(box);
    }
    var span = box.querySelector('.ms-toast-text');
    if (span) span.textContent = text;
    box.style.display = 'flex';
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function(){ box.style.display = 'none'; }, 4000);
  }
  try { window.alert = showToast; } catch (_) {}
  window.MathStageBridge = Object.freeze({
    // Older immutable lessons may still call this method.
    ask: function(){},
    notice: showToast,
    resize: emitSize
  });
  window.addEventListener('error', function(e){
    post({ type: 'mathstage:error', message: String((e && e.message) || '脚本运行异常') });
  });
  window.addEventListener('unhandledrejection', function(e){
    var reason = e && e.reason ? (e.reason.message || String(e.reason)) : '异步脚本异常';
    post({ type: 'mathstage:error', message: String(reason) });
  });
  function hideLegacyQuestionActions(){
    var labels = ['追问老师', '追加问题', '问读学'];
    for (var control of document.querySelectorAll('button, a, [role="button"]')) {
      var label = (control.getAttribute('aria-label') || control.textContent || '').trim();
      if (label.startsWith('💬')) label = label.slice('💬'.length).trim();
      if (labels.includes(label)) control.style.setProperty('display', 'none', 'important');
    }
  }
  var pickerOn = false;
  var pickerBox = null;
  var pickerBadge = null;
  function ensurePickerBox(){
    if (pickerBox) return pickerBox;
    pickerBox = document.createElement('div');
    pickerBox.setAttribute('data-mathstage-picker-box', '1');
    pickerBox.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;border:2px solid #2563eb;background:rgba(37,99,235,0.10);border-radius:6px;display:none;transition:all 60ms ease;';
    pickerBadge = document.createElement('span');
    pickerBadge.style.cssText = 'position:absolute;top:-22px;left:0;background:#2563eb;color:#fff;font-size:11px;line-height:18px;padding:0 6px;border-radius:4px;white-space:nowrap;font-family:system-ui,sans-serif;';
    pickerBox.appendChild(pickerBadge);
    document.body && document.body.appendChild(pickerBox);
    return pickerBox;
  }
  function textTarget(el){
    var text = el.closest('h1,h2,h3,h4,h5,h6,[role="heading"],p,figcaption,caption,svg text');
    if (text) return text;
    return !el.childElementCount && (el.textContent || '').trim() ? el : null;
  }
  function classifyAnchor(el){
    var tag = (el.tagName || '').toLowerCase();
    var cls = typeof el.className === 'string' ? el.className : '';
    if (tag === 'canvas' || (tag === 'svg' && !el.closest('svg text'))) return 'stage';
    if (tag === 'text' && el.closest('svg')) return 'svg';
    if (el.hasAttribute('data-formula') || /formula|math|katex|equation|\\beq\\b/i.test(cls)) return 'formula';
    if (el.getAttribute('data-duxue-node-id') || textTarget(el) === el) return 'text';
    return 'block';
  }
  function anchorKindLabel(kind){
    if (kind === 'formula') return '公式';
    if (kind === 'svg') return '图中文字';
    if (kind === 'stage') return '互动图';
    if (kind === 'text') return '文字';
    return '区块';
  }
  function pickTarget(el){
    if (!el || !el.closest || el === document.body || el === document.documentElement ||
        el.closest('[data-mathstage-picker-box]')) return null;
    var text = textTarget(el);
    // A container ID describes context, not permission to edit the whole stage.
    // Keep an explicit target inside the heading or its own text node wrapper.
    if (text) {
      var anchored = el.closest('[data-duxue-node-id],[data-duxue-block-id]');
      if (anchored && (text.contains(anchored) ||
          (anchored.hasAttribute('data-duxue-node-id') &&
           anchored.textContent.trim() === text.textContent.trim()))) return anchored;
      return text;
    }
    var cur = el;
    while (cur && cur !== document.body && cur !== document.documentElement) {
      if (cur.getAttribute && cur.getAttribute('data-mathstage-picker-box')) return null;
      if (cur.getAttribute && cur.getAttribute('data-duxue-node-id')) return cur;
      cur = cur.parentElement;
    }
    cur = el;
    while (cur && cur !== document.body && cur !== document.documentElement) {
      if (cur.getAttribute && cur.getAttribute('data-mathstage-picker-box')) return null;
      if (cur.getAttribute && cur.getAttribute('data-duxue-block-id')) return cur;
      var tag = (cur.tagName || '').toLowerCase();
      if (['section','article','figure','table','svg','canvas','form','pre','blockquote','li'].includes(tag)
          || cur.id
          || (cur.className && typeof cur.className === 'string' && /step|card|stage|panel|solution|question|control|formula|block/i.test(cur.className))) {
        return cur;
      }
      cur = cur.parentElement;
    }
    return el && el !== document.body && el !== document.documentElement ? el : null;
  }
  function cssPath(el){
    var aid = el.getAttribute && (el.getAttribute('data-duxue-node-id') || el.getAttribute('data-duxue-block-id'));
    if (aid) return '#' + aid;
    if (el.id) return '#' + el.id;
    var parts = [];
    var cur = el;
    while (cur && cur.nodeType === 1 && parts.length < 4 && cur !== document.body) {
      var seg = cur.tagName.toLowerCase();
      if (cur.id) { parts.unshift('#' + cur.id); break; }
      var cls = typeof cur.className === 'string' ? cur.className.trim().split(/\\s+/).filter(Boolean)[0] : '';
      if (cls) seg += '.' + cls;
      parts.unshift(seg);
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  }
  function onPickerMove(e){
    if (!pickerOn) return;
    var t = pickTarget(e.target);
    var box = ensurePickerBox();
    if (!t) { box.style.display = 'none'; return; }
    var r = t.getBoundingClientRect();
    box.style.display = 'block';
    box.style.left = r.left + 'px';
    box.style.top = r.top + 'px';
    box.style.width = r.width + 'px';
    box.style.height = r.height + 'px';
    if (pickerBadge) {
      pickerBadge.textContent = anchorKindLabel(classifyAnchor(t));
    }
  }
  function onPickerClick(e){
    if (!pickerOn) return;
    e.preventDefault();
    e.stopPropagation();
    var t = pickTarget(e.target);
    if (!t) return;
    setPicker(false);
    var text = (t.innerText || t.textContent || '').replace(/\\s+/g, ' ').trim();
    var html = (t.outerHTML || '').slice(0, 600);
    var anchorId = t.getAttribute('data-duxue-node-id') || t.getAttribute('data-duxue-block-id') || '';
    var blkEl = t.closest && t.closest('[data-duxue-block-id]');
    var blockId = (blkEl && blkEl.getAttribute('data-duxue-block-id')) || '';
    var anchorKind = classifyAnchor(t);
    post({
      type: 'mathstage:selected',
      selector: cssPath(t),
      tag: (t.tagName || '').toLowerCase(),
      textExcerpt: text.slice(0, 160),
      htmlExcerpt: html,
      anchorId: anchorId,
      blockId: blockId,
      anchorKind: anchorKind
    });
  }
  function setPicker(enabled){
    pickerOn = !!enabled;
    if (document.body) document.body.style.cursor = pickerOn ? 'crosshair' : '';
    if (!pickerOn && pickerBox) pickerBox.style.display = 'none';
  }
  var activeDiffEl = null;
  function escHtml(s){
    return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }
  function inlineTextDiffHtml(oldStr, newStr){
    var a = Array.from(String(oldStr || ''));
    var b = Array.from(String(newStr || ''));
    if (a.length * b.length > 90000) {
      return '<del style="background:#fee2e2;color:#991b1b;text-decoration:line-through;padding:0 2px;border-radius:3px;">' + escHtml(oldStr) + '</del> <ins style="background:#dcfce7;color:#166534;text-decoration:none;padding:0 2px;border-radius:3px;">' + escHtml(newStr) + '</ins>';
    }
    var m = a.length, n = b.length;
    var dp = new Array(m + 1);
    for (var i = 0; i <= m; i++) dp[i] = new Int32Array(n + 1);
    for (var i = m - 1; i >= 0; i--) {
      for (var j = n - 1; j >= 0; j--) {
        dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    var out = '', i = 0, j = 0, delBuf = '', insBuf = '';
    function flush(){
      if (delBuf) { out += '<del style="background:#fee2e2;color:#991b1b;text-decoration:line-through;padding:0 2px;border-radius:3px;">' + escHtml(delBuf) + '</del>'; delBuf = ''; }
      if (insBuf) { out += '<ins style="background:#dcfce7;color:#166534;text-decoration:none;padding:0 2px;border-radius:3px;">' + escHtml(insBuf) + '</ins>'; insBuf = ''; }
    }
    while (i < m && j < n) {
      if (a[i] === b[j]) { flush(); out += escHtml(a[i]); i++; j++; }
      else if (dp[i + 1][j] >= dp[i][j + 1]) { delBuf += a[i++]; }
      else { insBuf += b[j++]; }
    }
    while (i < m) delBuf += a[i++];
    while (j < n) insBuf += b[j++];
    flush();
    return out;
  }
  var activeDiffBadge = null;
  function clearDiffOverlay(){
    if (activeDiffBadge && activeDiffBadge.parentNode) {
      activeDiffBadge.parentNode.removeChild(activeDiffBadge);
    }
    activeDiffBadge = null;
    if (!activeDiffEl) return;
    if (activeDiffEl.dataset && activeDiffEl.dataset.duxueOrigHtml !== undefined) {
      activeDiffEl.innerHTML = activeDiffEl.dataset.duxueOrigHtml;
      delete activeDiffEl.dataset.duxueOrigHtml;
    }
    activeDiffEl.style.outline = '';
    activeDiffEl.style.outlineOffset = '';
    activeDiffEl.style.backgroundColor = '';
    activeDiffEl.style.borderRadius = '';
    activeDiffEl = null;
  }
  function attachDiffBadge(targetEl, labelText){
    var badge = document.createElement('div');
    badge.setAttribute('data-duxue-diff-badge', '1');
    badge.textContent = labelText;
    badge.style.cssText = 'display:inline-block;background:#16a34a;color:#fff;font-size:11px;line-height:18px;padding:1px 8px;border-radius:999px;margin-bottom:6px;font-family:system-ui,sans-serif;font-weight:600;';
    targetEl.insertBefore(badge, targetEl.firstChild);
    activeDiffBadge = badge;
  }
  function applyDiffOverlay(active, diff){
    clearDiffOverlay();
    if (!active || !diff) return;
    if (diff.op === 'update_css') {
      if (document.body) {
        var b = document.createElement('div');
        b.setAttribute('data-duxue-diff-badge', '1');
        b.textContent = '已应用样式修订 · 可按住对比原样式';
        b.style.cssText = 'position:fixed;top:10px;right:10px;z-index:2147483646;background:#16a34a;color:#fff;font-size:12px;padding:4px 10px;border-radius:999px;box-shadow:0 2px 8px rgba(0,0,0,0.18);font-family:system-ui,sans-serif;';
        document.body.appendChild(b);
        activeDiffBadge = b;
      }
      return;
    }
    if (!diff.anchor_id) return;
    var aid = String(diff.anchor_id).replace(/"/g, '');
    var el = document.querySelector('[data-duxue-node-id="' + aid + '"]') || document.querySelector('[data-duxue-block-id="' + aid + '"]');
    if (!el) return;
    activeDiffEl = el;
    el.style.outline = '2px solid #16a34a';
    el.style.outlineOffset = '3px';
    el.style.backgroundColor = 'rgba(22,163,74,0.06)';
    el.style.borderRadius = '6px';
    try { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch(_) {}
    if (diff.op === 'insert_after_block') {
      attachDiffBadge(el, '本轮新增区域');
      return;
    }
    if (diff.op === 'replace_text' && typeof diff.old_text === 'string' && typeof diff.new_text === 'string') {
      el.dataset.duxueOrigHtml = el.innerHTML;
      el.innerHTML = inlineTextDiffHtml(diff.old_text, diff.new_text);
    } else if (diff.op === 'replace_formula' && typeof diff.old_formula === 'string' && typeof diff.new_formula === 'string') {
      el.dataset.duxueOrigHtml = el.innerHTML;
      var wrap = document.createElement('div');
      wrap.style.cssText = 'display:flex;flex-direction:column;gap:6px;padding:4px 0;';
      var oldRow = document.createElement('div');
      oldRow.style.cssText = 'background:#fef2f2;border-left:3px solid #dc2626;padding:4px 8px;border-radius:4px;';
      oldRow.innerHTML = '<span style="font-size:11px;color:#991b1b;margin-right:6px;">原公式</span><span class="duxue-f-old"></span>';
      var newRow = document.createElement('div');
      newRow.style.cssText = 'background:#f0fdf4;border-left:3px solid #16a34a;padding:4px 8px;border-radius:4px;';
      newRow.innerHTML = '<span style="font-size:11px;color:#166534;margin-right:6px;">新公式</span><span class="duxue-f-new"></span>';
      wrap.appendChild(oldRow);
      wrap.appendChild(newRow);
      el.innerHTML = '';
      el.appendChild(wrap);
      var fOld = oldRow.querySelector('.duxue-f-old');
      var fNew = newRow.querySelector('.duxue-f-new');
      var cleanF = function(s){ return String(s || '').replace(/^\\$\\$|\\$\\$$|^\\$|\\$$|^\\\\\\(|\\\\\\)$|^\\\\\\[|\\\\\\]$/g, '').trim(); };
      if (window.katex && typeof window.katex.render === 'function') {
        try { window.katex.render(cleanF(diff.old_formula), fOld, { throwOnError: false }); } catch(_) { fOld.textContent = diff.old_formula; }
        try { window.katex.render(cleanF(diff.new_formula), fNew, { throwOnError: false }); } catch(_) { fNew.textContent = diff.new_formula; }
      } else {
        fOld.textContent = diff.old_formula;
        fNew.textContent = diff.new_formula;
      }
    }
  }
  function setHoldCompareCss(holding){
    var overrideStyle = document.querySelector('style[data-duxue-theme-override="1"]');
    if (overrideStyle) overrideStyle.disabled = !!holding;
  }
  window.addEventListener('message', function(e){
    if (e.data && e.data.type === 'mathstage:picker') setPicker(e.data.enabled);
    if (e.data && e.data.type === 'mathstage:diff-overlay') applyDiffOverlay(!!e.data.active, e.data.diff || null);
    if (e.data && e.data.type === 'mathstage:hold-compare-css') setHoldCompareCss(!!e.data.holding);
  });
  document.addEventListener('mousemove', onPickerMove, true);
  document.addEventListener('click', onPickerClick, true);
  function boot(){
    hideLegacyQuestionActions();
    if (typeof MutationObserver === 'function' && document.body) {
      new MutationObserver(hideLegacyQuestionActions)
        .observe(document.body, { childList: true, characterData: true, subtree: true });
    }
    function userInput(e) {
      if (e.isTrusted) post({ type: 'mathstage:interaction' });
    }
    window.addEventListener('pointerdown', userInput, true);
    window.addEventListener('keydown', userInput, true);
    post({ type: 'mathstage:ready' });
    emitSize();
    setInterval(function(){ post({ type: 'mathstage:heartbeat' }); }, 1000);
    if (typeof ResizeObserver === 'function' && document.body) {
      new ResizeObserver(emitSize).observe(document.body);
    }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
""".strip()


@dataclass(frozen=True)
class SandboxPrerunResult:
    passed: bool
    errors: tuple[str, ...] = ()
    screenshot_data_url: str | None = None
    storyboard_data_url: str | None = None
    frame_labels: tuple[str, ...] = ()
    frame_observations: tuple[dict, ...] = ()
    runtime_inventory: dict | None = None
    text_preview: str = ""
    stage: str = "ok"
    interactions_tested: int = 0
    stage_checks: tuple[dict, ...] = ()
    teaching: dict | None = None


@lru_cache(maxsize=8)
def _load_vendor_text(filename: str) -> str:
    path = _VENDOR_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Offline vendor asset missing: {path}")
    return path.read_text(encoding="utf-8")


def _offline_katex_head_block() -> str:
    css = _KATEX_FONT_URL_RE.sub("local('Times New Roman')", _load_vendor_text("katex.min.css"))
    js = _load_vendor_text("katex.min.js")
    auto_render = _load_vendor_text("auto-render.min.js")
    parts = [
        f'<style data-mathstage-lib="katex">{css}</style>',
        f'<script data-mathstage-lib="katex">{js}</script>',
    ]
    if (_VENDOR_DIR / "mhchem.min.js").is_file():
        mhchem = _load_vendor_text("mhchem.min.js")
        parts.append(f'<script data-mathstage-lib="katex-mhchem">{mhchem}</script>')
    parts.append(f'<script data-mathstage-lib="katex-auto-render">{auto_render}</script>')
    parts.append(f'<script data-mathstage-lib="katex-init">{_KATEX_AUTO_RENDER_INIT}</script>')
    return "\n".join(parts)


def _offline_three_head_block() -> str:
    js = _load_vendor_text("three.min.js")
    controls = _load_vendor_text("mathstage-three.js")
    return "\n".join(
        [
            f'<script data-mathstage-lib="three">{js}</script>',
            f'<script data-mathstage-lib="three-init">{controls}</script>',
        ]
    )


def _offline_jsxgraph_head_block() -> str:
    css = _load_vendor_text("jsxgraph.css")
    js = _load_vendor_text("jsxgraphcore.js")
    return "\n".join(
        [
            f'<style data-mathstage-lib="jsxgraph">{css}</style>',
            f'<script data-mathstage-lib="jsxgraph">{js}</script>',
        ]
    )


def _offline_primitive_head_block(lib: str, *, guardian_view: bool = False) -> str:
    js = _load_vendor_text(f"mathstage-{lib}.js")
    audience = ' data-guardian-view="true"' if guardian_view else ""
    return f'<script data-mathstage-lib="{lib}"{audience}>{js}</script>'


def normalize_runtime_libs(libs: Sequence[str] | None) -> tuple[str, ...]:
    if not libs:
        return ()
    seen: list[str] = []
    for item in libs:
        name = str(item or "").strip().lower()
        if name in SUPPORTED_RUNTIME_LIBS and name not in seen:
            seen.append(name)
    return tuple(seen)


_SCRIPT_BLOCK_RE = re.compile(
    r"(<script\b([^>]*)>)(.*?)(</script>)", re.IGNORECASE | re.DOTALL
)
_SCRIPT_TYPE_RE = re.compile(
    r"""\btype\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE
)
_SCRIPT_SKIP_ATTR_RE = re.compile(r"\b(?:src|data-mathstage-lib)\s*=", re.IGNORECASE)
_JS_UNICODE_OR_HEX_RE = re.compile(r"(?:u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2})")
_LATEX_CMD_RE = re.compile(r"[A-Za-z]{2,}")
_LATEX_SINGLE_CHAR_ESCAPES = frozenset(",;:!{}| ")
_EXECUTABLE_JS_TYPES = frozenset(
    {"", "text/javascript", "application/javascript", "module"}
)


def _repair_math_segment(segment: str) -> str:
    """Double bare single-backslash LaTeX commands inside a JS string math span."""
    out: list[str] = []
    i = 0
    n = len(segment)
    while i < n:
        ch = segment[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            out.append(ch)
            break
        nxt = segment[i + 1]
        if nxt == "\\":
            # Already escaped for JS (e.g. \\vec or \\\\); keep idempotent.
            out.append("\\\\")
            i += 2
            continue
        rest = segment[i + 1 :]
        if _JS_UNICODE_OR_HEX_RE.match(rest):
            out.append("\\")
            out.append(nxt)
            i += 2
            continue
        cmd_match = _LATEX_CMD_RE.match(rest)
        if cmd_match:
            cmd = cmd_match.group(0)
            out.append("\\\\")
            out.append(cmd)
            i += 1 + len(cmd)
            continue
        if nxt in _LATEX_SINGLE_CHAR_ESCAPES:
            out.append("\\\\")
            out.append(nxt)
            i += 2
            continue
        out.append("\\")
        out.append(nxt)
        i += 2
    return "".join(out)


def _repair_js_string_latex(content: str) -> str:
    """Repair unescaped LaTeX backslashes inside $...$ / $$...$$ spans of a JS string."""
    if "\\" not in content or "$" not in content:
        return content
    out: list[str] = []
    i = 0
    n = len(content)
    while i < n:
        if content[i] != "$":
            out.append(content[i])
            i += 1
            continue
        # Count preceding backslashes to skip escaped \$
        bs = 0
        j = i - 1
        while j >= 0 and content[j] == "\\":
            bs += 1
            j -= 1
        if bs % 2 == 1:
            out.append("$")
            i += 1
            continue
        delim = "$$" if i + 1 < n and content[i + 1] == "$" else "$"
        start_body = i + len(delim)
        # Find matching unescaped closing delimiter
        k = start_body
        found = -1
        while k < n:
            if content.startswith(delim, k):
                cbs = 0
                m = k - 1
                while m >= start_body and content[m] == "\\":
                    cbs += 1
                    m -= 1
                if cbs % 2 == 0:
                    found = k
                    break
            k += 1
        if found == -1:
            out.append(content[i:])
            break
        body = content[start_body:found]
        out.append(delim)
        out.append(_repair_math_segment(body))
        out.append(delim)
        i = found + len(delim)
    return "".join(out)


def _repair_js_code_latex(js: str) -> str:
    """Lex JS code and repair single-backslash LaTeX inside non-raw string literals."""
    if "\\" not in js or "$" not in js:
        return js
    out: list[str] = []
    i = 0
    n = len(js)
    while i < n:
        ch = js[i]
        # Single-line comment
        if ch == "/" and i + 1 < n and js[i + 1] == "/":
            end = js.find("\n", i + 2)
            if end == -1:
                out.append(js[i:])
                break
            out.append(js[i : end + 1])
            i = end + 1
            continue
        # Multi-line comment
        if ch == "/" and i + 1 < n and js[i + 1] == "*":
            end = js.find("*/", i + 2)
            if end == -1:
                out.append(js[i:])
                break
            out.append(js[i : end + 2])
            i = end + 2
            continue
        # Single- or double-quoted string literal
        if ch in ("'", '"'):
            quote = ch
            j = i + 1
            while j < n:
                if js[j] == "\\":
                    j += 2
                    continue
                if js[j] == quote:
                    break
                if js[j] == "\n":
                    # Unterminated single-line string; bail out safely
                    j = n
                    break
                j += 1
            if j < n and js[j] == quote:
                out.append(quote)
                out.append(_repair_js_string_latex(js[i + 1 : j]))
                out.append(quote)
                i = j + 1
                continue
            out.append(ch)
            i += 1
            continue
        # Template literal (skip String.raw`...`)
        if ch == "`":
            prefix_tail = "".join(out[-20:]).rstrip()
            is_raw = prefix_tail.endswith("String.raw")
            out.append("`")
            i += 1
            seg_start = i
            while i < n:
                if js[i] == "\\":
                    i += 2
                    continue
                if js[i] == "`":
                    seg = js[seg_start:i]
                    out.append(seg if is_raw else _repair_js_string_latex(seg))
                    out.append("`")
                    i += 1
                    break
                if js[i] == "$" and i + 1 < n and js[i + 1] == "{":
                    seg = js[seg_start:i]
                    out.append(seg if is_raw else _repair_js_string_latex(seg))
                    # Balance braces for ${...} expression and keep raw
                    expr_start = i
                    i += 2
                    depth = 1
                    while i < n and depth > 0:
                        if js[i] == "\\":
                            i += 2
                            continue
                        if js[i] == "{":
                            depth += 1
                        elif js[i] == "}":
                            depth -= 1
                        i += 1
                    out.append(js[expr_start:i])
                    seg_start = i
                    continue
                i += 1
            else:
                out.append(js[seg_start:])
            continue
        out.append(ch)
        i += 1
    return "".join(out)


_REDUNDANT_CDN_SRC = re.compile(
    r"""\s+src\s*=\s*(["'])https://cdn\.jsdelivr\.net/npm/"""
    r"""(jsxgraph|katex)@\d+\.\d+\.\d+/([a-zA-Z0-9./-]+)\1\s*"""
)
_OFFLINE_EQUIVALENTS = {
    ("jsxgraph", "distrib/jsxgraphcore.js"): "board-v1",
    ("katex", "dist/katex.min.js"): "katex",
    ("katex", "dist/contrib/auto-render.min.js"): "katex",
}


def remove_redundant_runtime_scripts(html: str, libs: Sequence[str]) -> str:
    """Drop only empty CDN script tags whose exact asset is supplied offline."""
    def replace(match: re.Match[str]) -> str:
        src = _REDUNDANT_CDN_SRC.fullmatch(match.group(2))
        if src and not match.group(3).strip() and _OFFLINE_EQUIVALENTS.get(src.groups()[1:]) in libs:
            return ""
        return match.group(0)

    return _SCRIPT_BLOCK_RE.sub(replace, html)


def repair_script_latex_escapes(html_document: str) -> str:
    """Fix bare single-backslash LaTeX commands inside inline JS string literals.

    When LLMs emit HTML inside JSON, they often emit `\\vec` / `\\times` / `\\sqrt`
    which JSON decodes to single-backslash `\\vec` inside JS `'...'` literals; the
    JS engine then turns `\\v`/`\\t` into vertical/horizontal tabs and strips `\\`
    from `\\sqrt`/`\\cdot`/`\\dfrac`/`\\,`.
    """
    if not html_document or "<script" not in html_document.lower():
        return html_document

    def _replace(match: re.Match[str]) -> str:
        open_tag, attrs, body, close_tag = match.groups()
        if _SCRIPT_SKIP_ATTR_RE.search(attrs or ""):
            return match.group(0)
        type_match = _SCRIPT_TYPE_RE.search(attrs or "")
        if type_match:
            script_type = (
                type_match.group(1) or type_match.group(2) or type_match.group(3) or ""
            ).strip().lower()
            if script_type not in _EXECUTABLE_JS_TYPES:
                return match.group(0)
        return open_tag + _repair_js_code_latex(body) + close_tag

    return _SCRIPT_BLOCK_RE.sub(_replace, html_document)


def assemble_sandbox_html(
    html_document: str, runtime_libs: Sequence[str] | None = None, *, guardian_view: bool = False,
    stylesheet: str = "",
) -> str:
    """Inject strict offline CSP, MathStageBridge, and requested local libraries."""
    libs = normalize_runtime_libs(runtime_libs)
    head_parts = [
        f'<meta http-equiv="Content-Security-Policy" content="{_SANDBOX_CSP}">',
        f'<script data-mathstage-lib="bridge">{_MATHSTAGE_BRIDGE_SCRIPT}</script>',
    ]
    from app.infrastructure.media.stage_state import stage_manifest

    manifest = stage_manifest(html_document)
    if "shell" in libs or manifest.get("outputs") or manifest["controls"] or manifest["orbit"] or "__MATHSTAGE_SCENE_STATE__" in html_document:
        state_js = _load_vendor_text("mathstage-state.js").replace(
            "__DX_MANIFEST__", json.dumps(manifest, ensure_ascii=True)
        )
        marker = " data-dx-orbit-check" if manifest["orbit"] else ""
        head_parts.append(f'<script data-mathstage-lib="state"{marker}>{state_js}</script>')
    if stylesheet:
        # Only trusted, bundled CSS supplied by the caller. Keep CSP first.
        head_parts.insert(1, f'<style data-dx-theme>{stylesheet}</style>')
    # Early dynamic drafts used the old geom ID and implicit reactive global.
    uses_board = "board-v1" in libs or ("geom" in libs and "MathStageBoard" in html_document)
    if uses_board or "reactive" in libs or "MathStageReactive" in html_document or (
        "physics" in libs and "draggableObject" in html_document
    ):
        head_parts.append(_offline_primitive_head_block("reactive", guardian_view=guardian_view))
    if "katex" in libs or (
        "shell" in libs
        and any(tok in html_document for tok in ("$", "\\(", "\\["))
    ):
        head_parts.append(_offline_katex_head_block())
    if "three" in libs:
        head_parts.append(_offline_three_head_block())
    if uses_board:
        head_parts.append(_offline_jsxgraph_head_block())
        head_parts.append(_offline_primitive_head_block("board-v1"))
    for primitive in ("kit", "shell", "arith", "geom", "physics", "chem"):
        if primitive in libs:
            head_parts.append(_offline_primitive_head_block(primitive))
    injection = "\n".join(head_parts) + "\n"

    doc = repair_script_latex_escapes(html_document.strip())
    head_open = re.search(r"<head\b[^>]*>", doc, re.IGNORECASE)
    if head_open:
        idx = head_open.end()
        return doc[:idx] + "\n" + injection + doc[idx:]
    html_open = re.search(r"<html\b[^>]*>", doc, re.IGNORECASE)
    if html_open:
        idx = html_open.end()
        return doc[:idx] + f"\n<head>\n{injection}</head>\n" + doc[idx:]
    from app.infrastructure.i18n.locale_context import current_locale_context

    locale_ctx = current_locale_context()
    html_lang = locale_ctx.content_locale if locale_ctx is not None else "zh-CN"
    return f"<!DOCTYPE html>\n<html lang=\"{html_lang}\">\n<head>\n<meta charset=\"UTF-8\">\n{injection}</head>\n<body>\n{doc}\n</body>\n</html>"


def check_html_static_safety(html_document: str) -> list[str]:
    """Deterministic static safety gate before launching headless browser."""
    if not isinstance(html_document, str) or not html_document.strip():
        return ["HTML 文档为空"]
    encoded_size = len(html_document.encode("utf-8"))
    if encoded_size > MAX_RAW_HTML_BYTES:
        return [f"HTML 文档过大 ({encoded_size} bytes > {MAX_RAW_HTML_BYTES} bytes)"]
    violations: list[str] = []
    for message, pattern in _STATIC_VIOLATION_RULES:
        if pattern.search(html_document):
            violations.append(message)
    return violations


class _StageStructure(HTMLParser):
    """Locate broken start tags before the browser silently recovers the markup."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.errors: list[str] = []
        self.ids: dict[str, bool] = {}

    def handle_starttag(self, tag, attrs):
        line, column = self.getpos()
        location = f"第 {line} 行第 {column + 1} 列 <{tag}>"
        raw = self.get_starttag_text()
        # An encoded script example, a script string and a real start tag differ.
        # Only flag literal markup captured inside this element's own attribute.
        if "<script" in raw[1:].lower():
            for name, value in attrs:
                if value and re.search(r"</" + re.escape(tag) + r"\s*>.*?<script(?=[\s>])", value, re.IGNORECASE | re.DOTALL):
                    self.errors.append(
                        f"{location} 属性 {name} 吞入结束标签和脚本，检查属性闭合引号；"
                        "先恢复脚本执行，再核对事件绑定"
                    )
                    break
        props = dict(attrs)
        key = props.get("id")
        if key:
            control = tag in {"input", "select", "button", "output"} or any(
                attr in props for attr in ("data-dx-output", "data-dx-param", "data-draggable")
            )
            if key in self.ids and (control or self.ids[key]):
                self.errors.append(f"{location} 交互元素 ID 重复: {key[:80]}")
            self.ids[key] = control


def _structure_errors(source: str) -> list[str]:
    parser = _StageStructure()
    try:
        parser.feed(source)
        parser.close()
    except (ValueError, AssertionError):
        return ["HTML 结构解析失败，请检查标签和属性是否闭合"]
    return parser.errors[:3]


def _common_leading_spaces(lines: Sequence[str]) -> str:
    indents = [
        len(ln) - len(ln.lstrip(" \t"))
        for ln in lines
        if ln.strip()
    ]
    if not indents:
        return ""
    min_indent = min(indents)
    for ln in lines:
        if ln.strip():
            return ln[:min_indent]
    return ""


def _match_common_indent(document: str, search: str) -> tuple[int, int, str] | None:
    """Fallback unique match tolerating ONLY a uniform shared left-indent shift across the block.

    Preserves relative indentation, trailing spaces, blank lines, and <pre>/template literals.
    Returns (char_start, char_end, target_common_indent) on unique match, else None.
    """
    doc_lines = document.splitlines(keepends=True)
    search_lines = search.splitlines(keepends=False)
    if not search_lines or len(search_lines) > len(doc_lines):
        return None
    norm_search = textwrap.dedent("\n".join(search_lines))
    n = len(search_lines)
    matches: list[tuple[int, int, str]] = []
    for start in range(len(doc_lines) - n + 1):
        window_raw = doc_lines[start : start + n]
        window_no_nl = [ln.rstrip("\r\n") for ln in window_raw]
        if textwrap.dedent("\n".join(window_no_nl)) == norm_search:
            char_start = sum(len(x) for x in doc_lines[:start])
            char_end = char_start + sum(len(x) for x in window_raw)
            matches.append((char_start, char_end, _common_leading_spaces(window_no_nl)))
            if len(matches) > 1:
                return None
    return matches[0] if len(matches) == 1 else None


def extract_focus_hints(
    html_document: str,
    hint_text: str,
    *,
    radius: int = 15,
    max_hints: int = 3,
) -> list[str]:
    """Extract compact line-range focus hints without duplicating HTML source code."""
    if not html_document or not hint_text:
        return []
    lines = html_document.splitlines()
    if not lines:
        return []
    hits: list[tuple[int, str]] = []
    # Match :line:col (extracting ONLY line, never col), L123, or line 123.
    for m in re.finditer(r"(?::(\d{1,5}):\d{1,5}\b|\b(?:L|line\s*)(\d{1,5})\b)", hint_text, re.IGNORECASE):
        ln = int(m.group(1) or m.group(2))
        if 1 <= ln <= len(lines):
            hits.append((ln, f"行号 L{ln}"))
    for m in re.finditer(r"`([A-Za-z_][A-Za-z0-9_$-]{2,40})`", hint_text):
        ident = m.group(1)
        for idx, line in enumerate(lines, start=1):
            if ident in line:
                hits.append((idx, f"标识符 `{ident}`"))
                break
    if not hits:
        return []
    seen_ranges: list[tuple[int, int, str]] = []
    for ln, reason in sorted(hits, key=lambda x: x[0]):
        lo, hi = max(1, ln - radius), min(len(lines), ln + radius)
        if seen_ranges and lo <= seen_ranges[-1][1] + 4:
            prev_lo, prev_hi, prev_reason = seen_ranges[-1]
            merged_reason = prev_reason if reason in prev_reason else f"{prev_reason}、{reason}"
            seen_ranges[-1] = (prev_lo, max(prev_hi, hi), merged_reason)
        else:
            seen_ranges.append((lo, hi, reason))
    return [f"L{lo}-L{hi}（{reason}）" for lo, hi, reason in seen_ranges[:max_hints]]


def apply_html_patches(
    html_document: str,
    patches: Sequence[dict[str, str]],
) -> tuple[str, list[str]]:
    """Apply ordered search/replace patches atomically (exact unique match -> uniform common-indent unique match)."""
    if not patches:
        return html_document, ["补丁列表为空"]
    updated = html_document
    errors: list[str] = []
    for idx, patch in enumerate(patches, start=1):
        search = patch.get("search") if isinstance(patch, dict) else None
        replace = patch.get("replace") if isinstance(patch, dict) else None
        if not isinstance(search, str) or not search:
            errors.append(f"第 {idx} 条补丁缺少有效 search 片段")
            continue
        if not isinstance(replace, str):
            errors.append(f"第 {idx} 条补丁缺少有效 replace 字符串")
            continue
        matches = updated.count(search)
        if matches == 1:
            updated = updated.replace(search, replace, 1)
            continue
        if matches == 0:
            found = _match_common_indent(updated, search)
            if found is not None:
                start, end, target_indent = found
                dedented_rep = textwrap.dedent(replace)
                reindented = "\n".join(
                    (target_indent + ln if ln.strip() else ln)
                    for ln in dedented_rep.splitlines()
                )
                trailing_nl = "\n" if updated[start:end].endswith("\n") and not reindented.endswith("\n") else ""
                updated = updated[:start] + reindented + trailing_nl + updated[end:]
                continue
        snippet = search.strip().replace("\n", " ")[:60]
        errors.append(f"第 {idx} 条补丁必须唯一命中原文，实际 {matches} 处: {snippet!r}")
    if errors:
        return html_document, errors
    return updated, []


def _prerun_via_socket(
    socket_path: str,
    assembled_html: str,
    *,
    timeout_ms: int,
    capture_screenshot: bool,
    learning_actions: Sequence[dict] = (),
    require_direct_interaction: bool = False,
    teaching_mode: str | None = None,
) -> SandboxPrerunResult:
    """Dispatch prerun to the dedicated offline warm-Chromium container over Unix Domain Socket."""
    payload = (
        json.dumps(
            {
                "assembled_html": assembled_html,
                "learning_actions": list(learning_actions),
                "timeout_ms": timeout_ms,
                "capture_screenshot": capture_screenshot,
                "require_direct_interaction": require_direct_interaction,
                **({"teaching_mode": teaching_mode} if teaching_mode else {}),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        + b"\n"
    )
    timeout_sec = max(timeout_ms / 1000.0 + 4.0, 8.0)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout_sec)
            sock.connect(socket_path)
            sock.sendall(payload)
            chunks: list[bytes] = []
            while True:
                part = sock.recv(65536)
                if not part:
                    break
                chunks.append(part)
                if b"\n" in part:
                    break
        raw = b"".join(chunks).split(b"\n", 1)[0]
        data = json.loads(raw.decode("utf-8"))
        if "data-dx-checks" in assembled_html.lower() and data.get("passed") and "stage_checks" not in data:
            return SandboxPrerunResult(passed=False, errors=("执行器不支持画面对照检查",), stage="sandbox_transport")
        if learning_actions and data.get("passed") and data.get("verified_action_ids") != [
            a["control_id"] for a in learning_actions
        ]:
            return SandboxPrerunResult(passed=False, errors=("执行器未确认服务端规划动作",), stage="sandbox_transport")
        return SandboxPrerunResult(
            passed=data.get("passed") is True,
            errors=tuple(str(e) for e in (data.get("errors") or ())),
            screenshot_data_url=data.get("screenshot_data_url"),
            storyboard_data_url=data.get("storyboard_data_url"),
            frame_labels=tuple(str(x) for x in (data.get("frame_labels") or ())),
            frame_observations=tuple(data.get("frame_observations") or ()),
            runtime_inventory=data.get("runtime_inventory") if isinstance(data.get("runtime_inventory"), dict) else None,
            text_preview=str(data.get("text_preview") or ""),
            stage=str(data.get("stage") or ("ok" if data.get("passed") else "browser_prerun")),
            stage_checks=tuple(data.get("stage_checks") or ()),
            teaching=validated_teaching(data.get("teaching")),
            interactions_tested=int(data.get("interactions_tested") or 0),
        )
    except Exception as exc:  # noqa: BLE001
        return SandboxPrerunResult(
            passed=False,
            errors=(f"独立沙箱容器通信异常: {exc}",),
            stage="sandbox_transport",
        )


def prerun_html_sandbox(
    html_document: str,
    *,
    runtime_libs: Sequence[str] | None = None,
    guardian_view: bool = False,
    learning_actions: Sequence[dict] = (),
    timeout_ms: int = 8000,
    capture_screenshot: bool = True,
    socket_path: str | None = None,
    require_direct_interaction: bool = False,
    stylesheet: str = "",
    teaching_mode: str | None = None,
) -> SandboxPrerunResult:
    """Run static safety checks and offline headless Chromium verification (UDS container or local)."""
    violations = check_html_static_safety(html_document)
    if violations:
        return SandboxPrerunResult(passed=False, errors=tuple(violations), stage="static_safety")

    structure_errors = _structure_errors(html_document)
    if structure_errors:
        return SandboxPrerunResult(passed=False, errors=tuple(structure_errors), stage="html_structure")

    from app.infrastructure.media.scene_spec import (
        extract_embedded_scene_spec,
        validate_scene_spec,
    )

    embedded_spec, spec_parse_err = extract_embedded_scene_spec(html_document)
    if spec_parse_err:
        return SandboxPrerunResult(
            passed=False, errors=(spec_parse_err,), stage="scene_spec_validation"
        )
    if embedded_spec is not None:
        _, spec_errors = validate_scene_spec(
            embedded_spec, learning_actions=learning_actions
        )
        if spec_errors:
            return SandboxPrerunResult(
                passed=False,
                errors=tuple(spec_errors[:6]),
                stage="scene_spec_validation",
            )

    assembled = assemble_sandbox_html(
        html_document, runtime_libs, guardian_view=guardian_view, stylesheet=stylesheet
    )
    uds = socket_path if socket_path is not None else os.environ.get("HTML_SANDBOX_SOCKET", "").strip()
    if uds:
        return _prerun_via_socket(
            uds,
            assembled,
            learning_actions=learning_actions,
            timeout_ms=timeout_ms,
            capture_screenshot=capture_screenshot,
            require_direct_interaction=require_direct_interaction,
            teaching_mode=teaching_mode,
        )

    if os.getenv("APP_ENV", "").strip().lower() not in {"local", "test"}:
        return SandboxPrerunResult(
            passed=False, errors=("非本地环境缺少 HTML 沙箱连接",), stage="sandbox_transport"
        )

    # Local development uses the same process watchdog as the dedicated UDS container.
    from html_sandbox_executor.server import WarmChromiumWorker

    worker = WarmChromiumWorker()
    try:
        result = worker.evaluate({
            "assembled_html": assembled,
            "learning_actions": list(learning_actions),
            "timeout_ms": timeout_ms,
            "capture_screenshot": capture_screenshot,
            "require_direct_interaction": require_direct_interaction,
            **({"teaching_mode": teaching_mode} if teaching_mode else {}),
        }, timeout_seconds=max(timeout_ms / 1000.0 + 2.0, 3.0))
        return SandboxPrerunResult(
            passed=result.get("passed") is True,
            errors=tuple(result.get("errors") or ()),
            screenshot_data_url=result.get("screenshot_data_url"),
            storyboard_data_url=result.get("storyboard_data_url"),
            frame_labels=tuple(str(x) for x in (result.get("frame_labels") or ())),
            text_preview=result.get("text_preview", ""),
            stage=result.get("stage", "browser_prerun"),
            stage_checks=tuple(result.get("stage_checks") or ()),
            teaching=validated_teaching(result.get("teaching")),
            interactions_tested=int(result.get("interactions_tested") or 0),
        )
    finally:
        worker.stop()
