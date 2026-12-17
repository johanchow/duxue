from copy import deepcopy

from app.application.capabilities.creative.creative_tools import (
    compile_artifact_bytes,
    compute_export_cache_key,
)
from app.infrastructure.media.html_sandbox import assemble_sandbox_html
from app.presentation.artifact import present_document, render_stage, resolve_svg

SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
<circle r="10" fill="var(--dx-primary)" style="stroke:var(--dx-accent)"/>
<text>var(--dx-primary)</text></svg>"""


def test_legacy_stage_and_author_overrides():
    legacy = "<html><body><button>Play</button></body></html>"
    assert render_stage(legacy, [], guardian_view=True) == assemble_sandbox_html(
        legacy, [], guardian_view=True
    )
    themed = '<html><head><style>body{padding:2rem}</style></head><body class="dx-stage"></body></html>'
    html = render_stage(themed, [], guardian_view=True)
    assert (
        html.index("Content-Security-Policy")
        < html.index("data-dx-theme")
        < html.index("padding:2rem")
    )
    assert html.count("data-dx-theme") == 1


def test_prerun_and_preview_ship_identical_styles(monkeypatch):
    from app.infrastructure.ai.mentor_courseware_adapters import (
        ComponentSceneMediaRenderer,
    )
    from app.infrastructure.media import html_sandbox

    source = '<html><body><div class="dx-card">Observe</div></body></html>'
    captured = []

    def record(socket, assembled, *args, **kwargs):
        captured.append(assembled)
        return html_sandbox.SandboxPrerunResult(passed=True)

    monkeypatch.setenv("HTML_SANDBOX_SOCKET", "/unused")
    monkeypatch.setattr(html_sandbox, "_prerun_via_socket", record)
    ComponentSceneMediaRenderer().verify_html_stage(source)
    assert captured == [render_stage(source, [], guardian_view=True)]


def test_svg_preview_and_export_are_copies_and_preserve_labels():
    doc = {
        "blocks": [
            {"kind": "diagram", "source": SVG},
            {"kind": "markdown", "text": SVG},
        ]
    }
    before = deepcopy(doc)
    view = present_document(doc)
    svg = view["blocks"][0]["source"]
    assert 'fill="#' in svg and "stroke:#" in svg
    assert "<text>var(--dx-primary)</text>" in svg
    assert view["blocks"][1] == doc["blocks"][1]
    args = {"title": "Test", "fmt": "svg"}
    assert compile_artifact_bytes(blocks=doc["blocks"], **args)[0].decode() == svg
    assert compute_export_cache_key(
        blocks=doc["blocks"], **args
    ) == compute_export_cache_key(blocks=view["blocks"], **args)
    assert doc == before
    assert resolve_svg('<path fill="var(--other)"/>') == '<path fill="var(--other)"/>'
