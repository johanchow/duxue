"""Compute diagram geometry from bounded numeric data, with no executable input."""

from math import cos, radians, sin, sqrt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

PARAMETRIC_GUIDE = "   - 定量图优先交付 parametric。source 为 JSON 字符串，kind 为 triangle（三边 a,b,c 对应 BC,CA,AB）、quadratic（y=ax²+bx+c，传 a,b,c,xmin,xmax）、projectile（等高无阻力，speed 米/秒、angle 度、gravity 米/秒²）或 solution（完全溶解，solute 和 solvent 克）。参数只取题设和已核实量，禁止猜测。\n"

Positive = Annotated[float, Field(ge=0.001, le=100000)]


class Parameters(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False, extra="forbid")


class Triangle(Parameters):
    kind: Literal["triangle"]
    a: Positive
    b: Positive
    c: Positive


Coefficient = Annotated[float, Field(ge=-10000, le=10000)]


class Quadratic(Parameters):
    kind: Literal["quadratic"]
    a: Coefficient
    b: Coefficient
    c: Coefficient
    xmin: Coefficient
    xmax: Coefficient


def _quadratic(spec):
    a, b, c = spec.a, spec.b, spec.c
    left, right = spec.xmin, spec.xmax
    if abs(a) < 1e-6 or right - left < 1e-5:
        raise ValueError("二次项系数过小或区间无效")

    def f(x):
        return (a * x + b) * x + c

    vx = -b / (2 * a)
    values = [f(left), f(right), 0]
    if left < vx < right:
        values.append(f(vx))
    bottom, top = min(values), max(values)
    if top - bottom < 1e-8:
        raise ValueError("纵轴范围太小")

    def point(x, y):
        return (
            48 + 384 * (x - left) / (right - left),
            232 - 198 * (y - bottom) / (top - bottom),
        )

    def coords(x, y):
        px, py = point(x, y)
        return f"{px:.5f},{py:.5f}"

    axes = f"M{coords(left, 0)} H432"
    if left <= 0 <= right:
        axes += f" M{coords(0, bottom)} V34"
    # A quadratic Bezier with this tangent intersection is exact for a parabola.
    control_y = f(left) + (2 * a * left + b) * (right - left) / 2
    curve = f"M{coords(left, f(left))} Q{coords((left + right) / 2, control_y)} {coords(right, f(right))}"
    body = (
        f'<path d="{axes}" stroke="#71859a"/>'
        f'<path d="{curve}" fill="none" stroke="#17678c" stroke-width="2"/>'
        f'<text x="48" y="254">{left:g}</text><text x="432" y="254">{right:g}</text>'
        f'<text x="48" y="22">{top:.5g}</text><text x="48" y="231" text-anchor="end">{bottom:.5g}</text>'
    )
    return body, f"y = {a:g}x² {b:+g}x {c:+g}（横纵轴分别缩放）"


class Projectile(Parameters):
    kind: Literal["projectile"]
    speed: Positive
    angle: float = Field(ge=1, le=89)
    gravity: Positive = 9.8


class Solution(Parameters):
    kind: Literal["solution"]
    solute: Positive
    solvent: Positive


_SPEC = TypeAdapter(
    Annotated[Triangle | Quadratic | Projectile | Solution, Field(discriminator="kind")]
)


def render_parametric(source: str) -> str:
    if len(source) > 1024:
        raise ValueError("图示参数过长")
    spec = _SPEC.validate_json(source)
    if isinstance(spec, Quadratic):
        body, label = _quadratic(spec)
    elif isinstance(spec, Solution):
        fraction = spec.solute / (spec.solute + spec.solvent)
        width = 400 * fraction
        if min(width, 400 - width) < 1:
            raise ValueError("质量占比过小，无法按比例显示")
        body = (
            '<rect x="40" y="100" width="400" height="60" fill="#b9dcfa"/>'
            f'<rect x="40" y="100" width="{width:.4f}" height="60" fill="#17678c"/>'
        )
        label = f"深色为溶质 {spec.solute:g} g，溶剂 {spec.solvent:g} g，质量分数 {fraction:.4%}"
    else:
        if isinstance(spec, Triangle):
            a, b, c = spec.a, spec.b, spec.c
            if not abs(a - b) < c < a + b:
                raise ValueError("三边无法构成三角形")
            x = (b * b + c * c - a * a) / (2 * c)
            points = [(0, 0), (c, 0), (x, sqrt(max(0, b * b - x * x))), (0, 0)]
            label = f"AB = {c:g}，BC = {a:g}，CA = {b:g}"
        else:
            angle = radians(spec.angle)
            vx, vy = spec.speed * cos(angle), spec.speed * sin(angle)
            distance, height = 2 * vx * vy / spec.gravity, vy * vy / (2 * spec.gravity)
            points = [
                (distance * i / 100, 4 * height * i * (100 - i) / 10000)
                for i in range(101)
            ]
            label = f"无阻力、等高落地，射程 {distance:.5g} m，最大高度 {height:.5g} m"
        low = min(x for x, y in points)
        width = max(x for x, y in points) - low
        height = max(y for x, y in points)
        scale = min(400 / width, 200 / height) if height else 0
        if min(width, height) * scale < 3:
            raise ValueError("比例过于悬殊，无法清晰显示")
        coords = [
            (240 + (x - low - width / 2) * scale, 236 - y * scale) for x, y in points
        ]
        path = " ".join(f"{x:.4f},{y:.4f}" for x, y in coords)
        body = (
            f'<polyline points="{path}" fill="none" stroke="#17678c" stroke-width="2"/>'
        )
        if isinstance(spec, Triangle):
            body += "".join(
                f'<text x="{x:.4f}" y="{y + 18 if y == 236 else y - 8:.4f}">{name}</text>'
                for name, (x, y) in zip("ABC", coords)
            )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 300" '
        'font-size="14" text-anchor="middle" fill="#18364c">'
        f'{body}<text x="240" y="284">{label}</text></svg>'
    )
