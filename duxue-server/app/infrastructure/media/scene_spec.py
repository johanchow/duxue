"""Declarative GeoGebra-style BoardSceneSpec validator and deterministic HTML compiler.

Turns structured JSON scene declarations into zero-handwritten-JS MathStage HTML stages
backed by `window.MathStageBoard.mountSpec()` + `window.MathStageReactive`.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

_ALLOWED_MATH_FUNCS: frozenset[str] = frozenset(
    {
        "abs",
        "sqrt",
        "sin",
        "cos",
        "tan",
        "asin",
        "acos",
        "atan",
        "atan2",
        "min",
        "max",
        "round",
        "floor",
        "ceil",
        "pow",
        "hypot",
        "log",
        "exp",
        "sign",
        "dist",
    }
)
_ALLOWED_CONSTANTS: frozenset[str] = frozenset({"true", "false", "PI", "E"})
_ALLOWED_PROPS: frozenset[str] = frozenset(
    {"x", "X", "y", "Y", "length", "L", "area", "Area", "value", "Value"}
)
_TOKEN_RE = re.compile(
    r"\s*(?:"
    r'(?P<str>"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')'
    r"|(?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)"
    r"|(?P<id>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<op><=|>=|==|!=|&&|\|\||[+\-*/%^<>!().,?:])"
    r"|(?P<bad>.)"
    r")"
)
_TEMPLATE_EXPR_RE = re.compile(r"\{\{([^}]+)\}\}")
_EMBEDDED_SCENE_SPEC_RE = re.compile(
    r"""<\s*script\b(?P<attrs>[^>]*)>(?P<body>.*?)</\s*script\s*>""",
    re.IGNORECASE | re.DOTALL,
)
_SPEC_ID_ATTR_RE = re.compile(r"""\bid\s*=\s*["']mathstage-scene-spec["']""", re.IGNORECASE)
_SPEC_TYPE_ATTR_RE = re.compile(r"""\btype\s*=\s*["']application/json["']""", re.IGNORECASE)

CoordValue = int | float | str
RefOrPoint = str | list[CoordValue]


class BoardConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str | None = None
    xRange: list[float] = Field(default_factory=lambda: [-6, 6], min_length=2, max_length=2)
    yRange: list[float] = Field(default_factory=lambda: [-5, 5], min_length=2, max_length=2)
    keepAspectRatio: bool = True
    axis: bool = True
    grid: bool = True
    width: int = Field(default=560, ge=240, le=1200)
    height: int = Field(default=400, ge=200, le=900)


class ParamSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    init: int | float | bool
    min: int | float | None = None
    max: int | float | None = None
    step: int | float | None = None


class StepSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field(min_length=1, max_length=120)
    narration: str = Field(min_length=1, max_length=600)


class ReadoutSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(default="", max_length=80)
    expr: int | float | str | None = None
    template: str | None = Field(default=None, max_length=300)
    unit: str = Field(default="", max_length=30)
    precision: int = Field(default=1, ge=0, le=6)
    areaOf: str | None = Field(
        default=None,
        max_length=80,
        description="可选：声明该读数表示指定 polygon 对象的面积，供沙箱用渲染顶点独立交叉校验",
    )


class PresetItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    label: str = Field(min_length=1, max_length=80)
    values: dict[str, int | float | bool]


class ControlSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=80)
    kind: Literal["slider", "toggle", "stepper", "playback", "preset_state", "reset_all"]
    param: str | None = Field(default=None, max_length=80)
    label: str = Field(default="", max_length=80)
    min: int | float | None = None
    max: int | float | None = None
    step: int | float | None = None
    unit: str = Field(default="", max_length=30)
    snapPoints: list[int | float | dict[str, Any]] = Field(default_factory=list)
    presets: list[PresetItem] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    outputSelector: str | None = None
    intervalMs: int | None = Field(default=None, ge=50, le=5000)


class DestinationSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=80)
    x: CoordValue
    y: CoordValue
    label: str = Field(default="", max_length=60)


class SceneObjectSpec(BaseModel):
    # Core geometric semantics are strictly typed; unrecognized cosmetic style keys are ignored.
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    id: str = Field(min_length=1, max_length=80)
    type: Literal[
        "point",
        "glider",
        "segment",
        "line",
        "parallel",
        "perpendicular",
        "foot",
        "midpoint",
        "intersection",
        "circle",
        "polygon",
        "angle",
        "function",
        "text",
    ]
    # Common display/interaction attributes (with JSXGraph style aliases)
    name: str | None = None
    label: str | None = None
    control_id: str | None = None
    color: str | None = Field(default=None, validation_alias=AliasChoices("color", "strokeColor"))
    fill: str | None = Field(default=None, validation_alias=AliasChoices("fill", "fillColor"))
    fillOpacity: float | None = Field(default=None, ge=0.0, le=1.0)
    width: float | None = Field(
        default=None, gt=0.0, le=12.0, validation_alias=AliasChoices("width", "strokeWidth")
    )
    size: float | None = Field(default=None, gt=0.0, le=20.0)
    fontSize: int | None = Field(default=None, ge=8, le=40)
    dashed: bool | int | None = Field(default=None, validation_alias=AliasChoices("dashed", "dash"))
    fixed: bool | None = None
    trace: bool | None = None
    snapToGrid: bool | None = None
    snapStep: float | None = None
    register_control: bool | None = Field(default=None, alias="register")
    visibleWhen: bool | str | None = None
    # Geometry-specific fields
    x: CoordValue | None = None
    y: CoordValue | None = None
    on: str | None = None
    from_: RefOrPoint | None = Field(default=None, alias="from")
    to: RefOrPoint | None = None
    p1: RefOrPoint | None = None
    p2: RefOrPoint | None = None
    p3: RefOrPoint | None = None
    line: str | None = None
    through: RefOrPoint | None = None
    drawSegment: bool | None = None
    obj1: str | None = None
    obj2: str | None = None
    index: int | None = Field(default=None, ge=0, le=3)
    center: RefOrPoint | None = None
    radius: CoordValue | None = None
    vertices: list[RefOrPoint] | None = None
    expr: str | None = None
    domain: list[float] | None = Field(default=None, min_length=2, max_length=2)
    template: str | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _normalize_dashed(self):
        if isinstance(self.dashed, int) and not isinstance(self.dashed, bool):
            self.dashed = self.dashed > 0
        return self


class BoardSceneSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field(default="", max_length=140)
    subtitle: str = Field(default="", max_length=300)
    formula: str = Field(default="", max_length=300)
    board: BoardConfig = Field(default_factory=BoardConfig)
    params: dict[str, ParamSpec | int | float | bool] = Field(default_factory=dict)
    objects: list[SceneObjectSpec] = Field(min_length=1, max_length=80)
    controls: list[ControlSpec] = Field(default_factory=list, max_length=20)
    readouts: list[ReadoutSpec] = Field(default_factory=list, max_length=20)
    steps: list[StepSpec] = Field(default_factory=list, max_length=12)
    destinations: list[DestinationSpec] = Field(default_factory=list, max_length=10)
    showReset: bool = True
    resetId: str = Field(default="scene_reset", min_length=1, max_length=80)
    resetLabel: str = Field(default="重置", max_length=40)
    stepperId: str = Field(default="scene_stepper", min_length=1, max_length=80)
    narrationId: str = Field(default="step_narration", min_length=1, max_length=80)


def _validate_expression(
    expr: Any,
    *,
    location: str,
    known_vars: set[str],
    known_objects: set[str],
    allow_x: bool = False,
) -> list[str]:
    if isinstance(expr, (int, float, bool)) or expr is None:
        return []
    src = str(expr).strip()
    if not src:
        return [f"{location}: 表达式不能为空"]
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(src):
        m = _TOKEN_RE.match(src, pos)
        if not m:
            return [f"{location}: 无法解析表达式 {src!r}"]
        pos = m.end()
        kind = m.lastgroup
        val = m.group(kind) if kind else ""
        if kind == "bad":
            return [f"{location}: 表达式包含不支持的字符 {val!r}"]
        if kind:
            tokens.append((kind, val))
    if not tokens:
        return [f"{location}: 表达式不能为空"]

    errors: list[str] = []
    depth = 0
    i = 0
    n = len(tokens)
    while i < n:
        kind, val = tokens[i]
        if kind == "op" and val == "(":
            depth += 1
        elif kind == "op" and val == ")":
            depth -= 1
            if depth < 0:
                errors.append(f"{location}: 括号不匹配")
                break
        elif kind == "id":
            nxt = tokens[i + 1] if i + 1 < n else None
            if nxt == ("op", "("):
                if val not in _ALLOWED_MATH_FUNCS:
                    errors.append(f"{location}: 不支持的数学函数 {val!r}")
            elif nxt == ("op", "."):
                if val not in known_objects:
                    errors.append(f"{location}: 引用了未声明的几何对象 {val!r}")
                prop_tok = tokens[i + 2] if i + 2 < n else None
                if not prop_tok or prop_tok[0] != "id" or prop_tok[1] not in _ALLOWED_PROPS:
                    errors.append(f"{location}: 不支持的对象属性 {val}.{prop_tok[1] if prop_tok else ''}")
                i += 2
            elif (
                val not in _ALLOWED_CONSTANTS
                and val not in known_vars
                and val not in known_objects
                and not (allow_x and val == "x")
            ):
                errors.append(f"{location}: 引用了未声明的变量或对象 {val!r}")
        i += 1
    if depth != 0:
        errors.append(f"{location}: 括号未闭合")
    return errors


def _validate_template(
    tpl: str,
    *,
    location: str,
    known_vars: set[str],
    known_objects: set[str],
) -> list[str]:
    errors: list[str] = []
    for match in _TEMPLATE_EXPR_RE.finditer(tpl):
        inner = match.group(1).split("|", 1)[0].strip()
        errors.extend(
            _validate_expression(
                inner,
                location=location,
                known_vars=known_vars,
                known_objects=known_objects,
            )
        )
    return errors


def _collect_raw_action_gaps(
    raw_spec: dict[str, Any], learning_actions: Sequence[dict[str, Any]]
) -> list[str]:
    """Best-effort learning_actions diagnostics when strict Pydantic parsing fails (Collect-All)."""
    if not isinstance(raw_spec, dict) or not learning_actions:
        return []
    ctrl_ids: set[str] = set()
    for c in raw_spec.get("controls") or ():
        if isinstance(c, dict) and c.get("id"):
            ctrl_ids.add(str(c["id"]))
    for o in raw_spec.get("objects") or ():
        if isinstance(o, dict) and o.get("type") in {"point", "glider"}:
            cid = o.get("control_id") or o.get("id")
            if cid and o.get("fixed") is not True:
                ctrl_ids.add(str(cid))
    readout_ids = {
        str(r["id"])
        for r in (raw_spec.get("readouts") or ())
        if isinstance(r, dict) and r.get("id")
    }
    if raw_spec.get("steps"):
        readout_ids.add(str(raw_spec.get("narrationId") or "step_narration"))
    gaps: list[str] = []
    for idx, c in enumerate(raw_spec.get("controls") or ()):
        if isinstance(c, dict) and c.get("kind") in {"drag_point", "drag_on_path", "drag_handle"}:
            cid = c.get("id") or f"controls[{idx}]"
            gaps.append(
                f"controls[{idx}]({cid}): {c.get('kind')} 属于画板几何拖点，严禁放在 controls[] 中；"
                f"请移至 objects[] 定义自由 point（数字坐标且 fixed:false）或 glider，并设置 control_id={cid!r}"
            )
    for action in learning_actions:
        cid = action.get("control_id")
        if cid and cid not in ctrl_ids:
            kind = action.get("kind")
            hint = (
                "（须在 objects[] 中用自由 point 或 glider 设置同名 control_id，不可放进 controls[]）"
                if kind in {"drag_point", "drag_on_path"}
                else ""
            )
            gaps.append(f"learning_actions: 缺少规划控件 {cid!r} ({kind}){hint}")
        oid = action.get("output_id")
        if oid and oid not in readout_ids:
            gaps.append(f"learning_actions: 缺少可见读数元素 {oid!r}")
        for uid in action.get("unchanged_ids") or ():
            if uid not in readout_ids:
                gaps.append(f"learning_actions: 缺少不变量读数元素 {uid!r}")
    return gaps


def validate_scene_spec(
    raw_spec: dict[str, Any] | BoardSceneSpec,
    *,
    learning_actions: Sequence[dict[str, Any]] = (),
) -> tuple[BoardSceneSpec | None, list[str]]:
    """Validate BoardSceneSpec schema, DAG references, expressions, and learning_actions (Collect-All)."""
    if isinstance(raw_spec, BoardSceneSpec):
        spec = raw_spec
    else:
        try:
            spec = BoardSceneSpec.model_validate(raw_spec)
        except ValidationError as exc:
            schema_errs = list(
                dict.fromkeys(
                    f"scene_spec 协议校验失败: {err['loc']}: {err['msg']}"
                    for err in exc.errors()[:8]
                )
            )
            action_gaps = _collect_raw_action_gaps(raw_spec, learning_actions)
            return None, list(dict.fromkeys([*schema_errs, *action_gaps]))

    errors: list[str] = []
    known_vars: set[str] = set(spec.params.keys())
    if spec.steps:
        known_vars.add("step")

    known_objects: set[str] = set()
    registered_controls: dict[str, str] = {}

    def _check_ref(ref: RefOrPoint | None, loc: str, *, allow_point_pair: bool = True) -> None:
        if ref is None:
            errors.append(f"{loc}: 缺少必填引用")
            return
        if isinstance(ref, str):
            if ref not in known_objects:
                errors.append(f"{loc}: 引用了尚未声明的对象 {ref!r}（须按依赖顺序先声明）")
            return
        if allow_point_pair and isinstance(ref, list) and len(ref) == 2:
            errors.extend(
                _validate_expression(ref[0], location=f"{loc}[0]", known_vars=known_vars, known_objects=known_objects)
            )
            errors.extend(
                _validate_expression(ref[1], location=f"{loc}[1]", known_vars=known_vars, known_objects=known_objects)
            )
            return
        errors.append(f"{loc}: 无效的几何引用 {ref!r}")

    for idx, obj in enumerate(spec.objects):
        loc = f"objects[{idx}]({obj.id})"
        if obj.id in known_objects:
            errors.append(f"{loc}: 对象 ID 重复")
        if isinstance(obj.visibleWhen, str):
            errors.extend(
                _validate_expression(
                    obj.visibleWhen,
                    location=f"{loc}.visibleWhen",
                    known_vars=known_vars,
                    known_objects=known_objects,
                )
            )
        t = obj.type
        if t == "point":
            if obj.x is None or obj.y is None:
                errors.append(f"{loc}: point 必须提供 x 和 y")
            else:
                errors.extend(_validate_expression(obj.x, location=f"{loc}.x", known_vars=known_vars, known_objects=known_objects))
                errors.extend(_validate_expression(obj.y, location=f"{loc}.y", known_vars=known_vars, known_objects=known_objects))
                wants_drag = obj.fixed is False or bool(obj.control_id)
                is_dynamic = not wants_drag and (isinstance(obj.x, str) or isinstance(obj.y, str))
                if obj.control_id and obj.fixed is True:
                    errors.append(f"{loc}: 设置了 control_id={obj.control_id!r} 时不能同时设 fixed=true")
                elif not is_dynamic and obj.fixed is not True and obj.register_control is not False:
                    registered_controls[obj.control_id or obj.id] = "drag_point"
        elif t == "glider":
            _check_ref(obj.on, f"{loc}.on", allow_point_pair=False)
            if obj.register_control is not False:
                registered_controls[obj.control_id or obj.id] = "drag_on_path"
        elif t == "segment":
            _check_ref(obj.from_, f"{loc}.from")
            _check_ref(obj.to, f"{loc}.to")
        elif t == "line":
            _check_ref(obj.p1, f"{loc}.p1")
            _check_ref(obj.p2, f"{loc}.p2")
        elif t in {"parallel", "perpendicular"}:
            _check_ref(obj.line, f"{loc}.line", allow_point_pair=False)
            _check_ref(obj.through, f"{loc}.through")
        elif t == "foot":
            _check_ref(obj.from_, f"{loc}.from")
            _check_ref(obj.to, f"{loc}.to", allow_point_pair=False)
        elif t == "midpoint":
            _check_ref(obj.p1, f"{loc}.p1")
            _check_ref(obj.p2, f"{loc}.p2")
        elif t == "intersection":
            _check_ref(obj.obj1, f"{loc}.obj1", allow_point_pair=False)
            _check_ref(obj.obj2, f"{loc}.obj2", allow_point_pair=False)
        elif t == "circle":
            _check_ref(obj.center, f"{loc}.center")
            if obj.radius is None:
                errors.append(f"{loc}: circle 必须提供 radius")
            elif isinstance(obj.radius, str) and obj.radius in known_objects:
                pass
            else:
                errors.extend(_validate_expression(obj.radius, location=f"{loc}.radius", known_vars=known_vars, known_objects=known_objects))
        elif t == "polygon":
            if not obj.vertices or len(obj.vertices) < 3:
                errors.append(f"{loc}: polygon 至少需要 3 个顶点")
            else:
                for vi, vref in enumerate(obj.vertices):
                    _check_ref(vref, f"{loc}.vertices[{vi}]")
        elif t == "angle":
            _check_ref(obj.p1, f"{loc}.p1")
            _check_ref(obj.p2, f"{loc}.p2")
            _check_ref(obj.p3, f"{loc}.p3")
        elif t == "function":
            if not obj.expr:
                errors.append(f"{loc}: function 必须提供 expr")
            else:
                errors.extend(
                    _validate_expression(
                        obj.expr,
                        location=f"{loc}.expr",
                        known_vars=known_vars,
                        known_objects=known_objects,
                        allow_x=True,
                    )
                )
        elif t == "text":
            if obj.x is None or obj.y is None:
                errors.append(f"{loc}: text 必须提供 x 和 y")
            else:
                errors.extend(_validate_expression(obj.x, location=f"{loc}.x", known_vars=known_vars, known_objects=known_objects))
                errors.extend(_validate_expression(obj.y, location=f"{loc}.y", known_vars=known_vars, known_objects=known_objects))
            tpl = obj.template if obj.template is not None else obj.text
            if tpl:
                errors.extend(_validate_template(tpl, location=f"{loc}.template", known_vars=known_vars, known_objects=known_objects))

        known_objects.add(obj.id)

    for idx, ctrl in enumerate(spec.controls):
        loc = f"controls[{idx}]({ctrl.id})"
        if ctrl.kind in {"slider", "toggle", "playback"}:
            if not ctrl.param or ctrl.param not in known_vars:
                errors.append(f"{loc}: param {ctrl.param!r} 未在 params 中声明")
        elif ctrl.kind == "preset_state":
            for pi, preset in enumerate(ctrl.presets):
                for pk in preset.values:
                    if pk not in known_vars:
                        errors.append(f"{loc}.presets[{pi}]: 参数 {pk!r} 未在 params 中声明")
        registered_controls[ctrl.id] = ctrl.kind

    if spec.steps and "stepper" not in registered_controls.values():
        registered_controls[spec.stepperId] = "stepper"
    if spec.showReset and "reset_all" not in registered_controls.values():
        registered_controls[spec.resetId] = "reset_all"

    polygon_ids = {obj.id for obj in spec.objects if obj.type == "polygon"}
    output_ids: set[str] = set()
    for idx, rd in enumerate(spec.readouts):
        loc = f"readouts[{idx}]({rd.id})"
        if rd.id in output_ids:
            errors.append(f"{loc}: 读数 ID 重复")
        output_ids.add(rd.id)
        if rd.areaOf and rd.areaOf not in polygon_ids:
            errors.append(f"{loc}.areaOf: 引用了不存在的 polygon 对象 {rd.areaOf!r}")
        if rd.template:
            errors.extend(_validate_template(rd.template, location=f"{loc}.template", known_vars=known_vars, known_objects=known_objects))
        elif rd.expr is not None:
            errors.extend(_validate_expression(rd.expr, location=f"{loc}.expr", known_vars=known_vars, known_objects=known_objects))
        else:
            errors.append(f"{loc}: 读数必须提供 expr 或 template")

    if spec.steps:
        output_ids.add(spec.narrationId)

    dest_ids: set[str] = set()
    for idx, d in enumerate(spec.destinations):
        loc = f"destinations[{idx}]({d.id})"
        dest_ids.add(d.id)
        errors.extend(_validate_expression(d.x, location=f"{loc}.x", known_vars=known_vars, known_objects=known_objects))
        errors.extend(_validate_expression(d.y, location=f"{loc}.y", known_vars=known_vars, known_objects=known_objects))

    for action in learning_actions or ():
        cid = action.get("control_id")
        kind = action.get("kind")
        if cid not in registered_controls:
            hint = (
                "（须在 objects[] 中声明自由 point（数字坐标且非 fixed）或 glider 并设置 control_id，不能放在 controls[] 中）"
                if kind in {"drag_point", "drag_on_path"}
                else ""
            )
            errors.append(f"learning_actions: 缺少规划控件 {cid!r} ({kind}){hint}")
        elif registered_controls[cid] != kind:
            hint = (
                f"（请从 controls[] 删除 {cid!r}，改为在 objects[] 中用自由 point/glider 设置 control_id={cid!r}）"
                if kind in {"drag_point", "drag_on_path"}
                else ""
            )
            errors.append(
                f"learning_actions: 控件 {cid!r} 类型不匹配，规划为 {kind!r}，实际为 {registered_controls[cid]!r}{hint}"
            )
        oid = action.get("output_id")
        if oid and oid not in output_ids:
            errors.append(f"learning_actions: 缺少可见读数元素 {oid!r}")
        for uid in action.get("unchanged_ids") or ():
            if uid not in output_ids:
                errors.append(f"learning_actions: 缺少不变量读数元素 {uid!r}")
        did = action.get("destination_id")
        if did and str(kind or "").startswith("drag_") and did not in dest_ids:
            errors.append(f"learning_actions: 缺少拖动终点标记 {did!r}")

    if errors:
        return None, errors
    return spec, []


def extract_embedded_scene_spec(
    html_document: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Extract deterministic JSON from `<script type="application/json" id="mathstage-scene-spec">`."""
    if not html_document or "mathstage-scene-spec" not in html_document.lower():
        return None, None
    for match in _EMBEDDED_SCENE_SPEC_RE.finditer(html_document):
        attrs = match.group("attrs") or ""
        if _SPEC_ID_ATTR_RE.search(attrs) and _SPEC_TYPE_ATTR_RE.search(attrs):
            raw = (match.group("body") or "").strip().replace("<\\/", "</")
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                return None, f"内嵌 mathstage-scene-spec JSON 语法错误: {exc.msg} (line {exc.lineno})"
            if not isinstance(parsed, dict):
                return None, "内嵌 mathstage-scene-spec 必须为 JSON 对象"
            return parsed, None
    return None, None


def compile_scene_spec_to_html(spec: BoardSceneSpec) -> tuple[str, tuple[str, ...]]:
    """Deterministically compile a validated BoardSceneSpec into a zero-handwritten-JS HTML stage."""
    payload = spec.model_dump(by_alias=True, exclude_none=True)
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    title_text = html_lib.escape(spec.title or "MathStage 交互课件")
    uses_katex = bool(spec.formula) or ("$" in safe_json)
    libs: tuple[str, ...] = ("board-v1", "reactive", "katex") if uses_katex else ("board-v1", "reactive")

    from app.infrastructure.i18n.locale_context import current_locale_context

    locale_ctx = current_locale_context()
    html_lang = locale_ctx.content_locale if locale_ctx is not None else "zh-CN"
    html_doc = (
        "<!DOCTYPE html>\n"
        f'<html lang="{html_lang}">\n'
        "<head>\n"
        '<meta charset="UTF-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f"<title>{title_text}</title>\n"
        "<style>html,body{margin:0;padding:12px;background:#f1f5f9;box-sizing:border-box;}</style>\n"
        "</head>\n"
        "<body>\n"
        '<div id="mathstage-scene-root"></div>\n'
        f'<script type="application/json" id="mathstage-scene-spec">{safe_json}</script>\n'
        "<script>\n"
        "(function(){\n"
        "  var spec = JSON.parse(document.getElementById('mathstage-scene-spec').textContent);\n"
        "  window.MathStageBoard.mountSpec('#mathstage-scene-root', spec);\n"
        "})();\n"
        "</script>\n"
        "</body>\n"
        "</html>"
    )
    return html_doc, libs
