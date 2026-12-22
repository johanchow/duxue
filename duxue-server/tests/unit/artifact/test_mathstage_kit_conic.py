"""Verify MathStageKit conic & analytic geometry primitives against a real Gaokao ellipse problem."""

import json
import math
import subprocess
from pathlib import Path

KIT_JS = (
    Path(__file__).resolve().parents[3]
    / "app/infrastructure/media/vendor/mathstage-kit.js"
)


def _run_kit_js(expr: str) -> dict:
    script = f"""
const fs = require('fs');
const vm = require('vm');
const sandbox = {{ window: {{}}, console }};
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync({json.dumps(str(KIT_JS))}, 'utf8'), sandbox);
const kit = sandbox.MathStageKit;
const out = ({expr});
console.log(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout)


def test_gaokao_ellipse_bisector_intersection_and_obtuse_angle():
    """Ellipse x^2/a^2 + y^2/5 = 1 (a > sqrt(5)), A=(a,0), M=(0, a/2), AM bisector has slope 2."""
    res = _run_kit_js(
        """(() => {
            const b = Math.sqrt(5);
            const probe = (a) => {
                const A = [a, 0];
                const M = [0, a / 2];
                const bis = kit.perpendicularBisector(A, M);
                const pts = kit.intersectLineEllipse(bis.p1, bis.p2, 0, 0, a, b);
                const deg = pts.length === 2 ? kit.angleDeg(pts[0], M, pts[1]) : null;
                return { slope: bis.slope, count: pts.length, deg, pts };
            };
            return {
                samplePoint: kit.ellipsePoint(0, 0, 4, b, 0),
                a3: probe(3),
                a4: probe(4),
                a6: probe(6),
                degenBisector: kit.perpendicularBisector([1, 1], [1, 1]),
                degenAngle: kit.angleDeg([0, 0], [0, 0], [1, 0]),
            };
        })()"""
    )

    assert res["samplePoint"] == [4, 0]
    assert res["degenBisector"] is None
    assert res["degenAngle"] is None

    for key, a_val in (("a3", 3.0), ("a4", 4.0), ("a6", 6.0)):
        item = res[key]
        assert math.isclose(item["slope"], 2.0, abs_tol=1e-9)
        if item["count"] == 2:
            for x, y in item["pts"]:
                assert math.isclose((x * x) / (a_val * a_val) + (y * y) / 5.0, 1.0, abs_tol=1e-9)

    assert res["a3"]["count"] == 2 and res["a3"]["deg"] > 90.0
    assert res["a4"]["count"] == 2 and res["a4"]["deg"] < 90.0


def test_kit_primitive_docs_expose_conic_helpers_to_llm():
    from app.infrastructure.media.html_sandbox import PRIMITIVE_DOCS

    doc = PRIMITIVE_DOCS["kit"]
    for fn in (
        "kit.ellipsePoint",
        "kit.perpendicularBisector",
        "kit.intersectLineEllipse",
        "kit.angleDeg",
    ):
        assert fn in doc
