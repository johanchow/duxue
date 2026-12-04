"""Tests for MathStage secondary-school science primitives (geom / physics / chem)."""

from __future__ import annotations

import pytest

from app.agent_specs.mathstage import CoursewarePlan, HtmlDraft
from app.infrastructure.media.html_sandbox import (
    PRIMITIVE_CATALOG,
    SUPPORTED_RUNTIME_LIBS,
    assemble_sandbox_html,
    primitive_docs_for,
)


def test_science_primitives_registered_in_contracts_and_catalog():
    for lib in ("geom", "physics", "chem"):
        assert lib in SUPPORTED_RUNTIME_LIBS
    catalog_ids = {item["id"] for item in PRIMITIVE_CATALOG}
    assert {"arith", "geom", "physics", "chem", "katex", "three"}.issubset(catalog_ids)

    docs = primitive_docs_for(["geom", "physics", "chem"])
    assert [d["id"] for d in docs] == ["geom", "physics", "chem"]

    plan = CoursewarePlan(recommended_primitives=["geom", "physics", "chem"], complexity="standard")
    assert plan.recommended_primitives == ["geom", "physics", "chem"]

    draft = HtmlDraft(
        change_summary="数理化原语测试",
        runtime_libs=["geom", "physics", "chem"],
        fallback_summary="静态降级摘要",
        html_document="<html><body><div id='g'></div></body></html>",
    )
    assert set(draft.runtime_libs) == {"geom", "physics", "chem"}

    assembled = assemble_sandbox_html(draft.html_document, draft.runtime_libs)
    assert 'data-mathstage-lib="geom"' in assembled
    assert 'data-mathstage-lib="physics"' in assembled
    assert 'data-mathstage-lib="chem"' in assembled


def test_science_primitives_render_and_compute_deterministically_in_headless_chromium():
    playwright = pytest.importorskip("playwright.sync_api")

    raw_html = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Science Primitives</title></head>
<body>
  <div id="coord"></div>
  <div id="tri"></div>
  <div id="circ"></div>
  <div id="force"></div>
  <div id="circuit"></div>
  <div id="optics"></div>
  <div id="atom"></div>
  <div id="apparatus"></div>
  <div id="titration"></div>
  <script>
    window.__results = {
      coord: window.MathStageGeom.coordPlane('#coord', {
        xRange: [-4, 4], yRange: [-4, 4],
        functions: [{ type: 'quadratic', a: 1, b: -2, c: -3, label: 'y=x^2-2x-3' }],
        points: [{ x: 1, y: -4, label: 'V(1,-4)' }]
      }),
      tri: window.MathStageGeom.triangle('#tri', {
        A: [0, 0], B: [3, 0], C: [0, 4], showAltitude: true, showMedian: true
      }),
      circ: window.MathStageGeom.circleGeometry('#circ', {
        radius: 5, centralAngleDeg: 120, showInscribed: true
      }),
      force: window.MathStagePhysics.forceDiagram('#force', {
        surface: 'horizontal', showComponents: true,
        forces: [
          { label: 'F1', angleDeg: 0, magnitude: 6 },
          { label: 'F2', angleDeg: 90, magnitude: 8 }
        ]
      }),
      circuit: window.MathStagePhysics.circuit('#circuit', {
        mode: 'series', voltage: 6, switchClosed: true,
        resistors: [{ label: 'R1', ohms: 10 }, { label: 'R2', ohms: 20 }]
      }),
      optics: window.MathStagePhysics.optics('#optics', {
        lensType: 'convex', focalLength: 10, objectDistance: 25, objectHeight: 4
      }),
      atom: window.MathStageChem.atomicShell('#atom', { atomicNumber: 11, charge: 1 }),
      apparatus: window.MathStageChem.apparatus('#apparatus', {
        generator: 'solid_heat', collector: 'water_displacement', gasLabel: 'O₂'
      }),
      titration: window.MathStageChem.titrationCurve('#titration', {
        acidConc: 0.1, acidVol: 20, baseConc: 0.1, currentBaseVol: 20, indicator: 'phenolphthalein'
      })
    };
  </script>
</body>
</html>"""

    assembled = assemble_sandbox_html(raw_html, ["geom", "physics", "chem"])
    errors: list[str] = []

    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1024, "height": 1440})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "console",
                lambda msg: errors.append(msg.text) if msg.type == "error" else None,
            )
            page.route("**/*", lambda route: route.abort())
            page.set_content(assembled, wait_until="load", timeout=15000)

            res = page.evaluate("() => window.__results")
            svg_count = page.locator("svg").count()
        finally:
            browser.close()

    assert errors == []
    assert svg_count == 9

    # Deterministic geometry assertions (3-4-5 right triangle & circle theorem)
    assert res["tri"]["sides"] == {"AB": 3, "BC": 5, "CA": 4}
    assert res["tri"]["angles"]["A"] == 90
    assert res["tri"]["area"] == 6
    assert res["circ"]["inscribedAngleDeg"] == 60

    # Deterministic physics assertions (6N + 8N orthogonal = 10N; Ohm's law; thin lens)
    assert res["force"]["netMagnitude"] == 10
    assert res["circuit"]["totalResistance"] == 30
    assert res["circuit"]["totalCurrent"] == 0.2
    assert res["optics"]["imageDistance"] == 16.67
    assert res["optics"]["nature"] == "倒立缩小实像"

    # Deterministic chemistry assertions (Na+ shells [2, 8]; equivalence pH = 7)
    assert res["atom"]["symbol"] == "Na"
    assert res["atom"]["shells"] == [2, 8]
    assert res["atom"]["totalElectrons"] == 10
    assert res["titration"]["equivalenceVol"] == 20
    assert res["titration"]["currentPh"] == 7
