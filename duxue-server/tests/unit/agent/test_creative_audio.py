from uuid import uuid4

import pytest

from app.agent_runtime.registry import ToolContext, ToolExecutor
from app.application.agent_entry.role_policy import evaluate_role_policy
from app.application.agent_entry.turn_reads import _collect_inline_media
from app.application.services.creative.creative_studio import build_creative_document
from app.application.tools.atomic import audio_tools
from app.application.tools.atomic.creative_tools import render_artifact_html
from app.application.tools.registry import build_default_registries
from app.infrastructure.storage.object_storage import storage

TOOL = "media.generate_audio"


@pytest.mark.parametrize("error, expected", [
    (None, None), (TimeoutError, "tool_timeout"), (ValueError, "tool_unavailable"),
])
def test_audio_tool_stages_only_complete_synthesis(monkeypatch, error, expected):
    async def synth(text, *, instruction):
        assert text == "Read aloud."
        assert "English" in instruction
        if error:
            raise error()
        return b"mp3"

    monkeypatch.setattr("app.infrastructure.ai.speech_task.creative_audio", synth)
    tools, _ = build_default_registries()
    executor = ToolExecutor(tools)
    ctx = ToolContext(actor_role="teacher", actor_id=str(uuid4()), extras={"persist_asset": True})
    options = {
        "tool_id": TOOL, "ctx": ctx, "policy": evaluate_role_policy(role="teacher"),
        "active_tools": frozenset({TOOL}),
    }
    rejected = executor.execute(args={"text": "x" * 1501}, **options)
    assert rejected.status == "invalid_input"
    result = executor.execute(args={"text": "Read aloud.", "style": "English"}, **options)
    assert result.error_code == expected
    if expected:
        assert "generated_assets" not in ctx.extras
    else:
        assert result.data["mime_type"] == "audio/mpeg"
        assert ctx.extras["generated_assets"] == {result.data["asset_key"]: b"mp3"}
        assert audio_tools.owns_audio(ctx.actor_id, result.data["asset_key"])


def test_audio_document_validates_keys_and_preserves_unedited_audio(monkeypatch):
    owner = str(uuid4())
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.review_delivery", lambda *_: None
    )
    stored = {}
    monkeypatch.setattr(storage, "write_generated_audio", stored.__setitem__)

    async def synth(text, **_):
        return text.encode()

    monkeypatch.setattr("app.infrastructure.ai.speech_task.creative_audio", synth)

    def author(*, previous, **_):
        results = previous.get("loop_tool_results")
        if not results:
            return {"action": "call_tool", "tool_call": {"tool_id": TOOL, "args": {"text": "Hello"}}}
        asset = results[-1]["data"]["asset_key"]
        return {"title": "英语跟读", "blocks": [
            {"kind": "markdown", "text": "Hello"},
            {"kind": "audio_asset", "asset_key": asset, "title": "跟读", "caption": "清晰慢读"},
        ]}

    doc = build_creative_document(content="配音", owner=owner, generator=author)
    text, audio = doc.blocks
    assert stored == {audio["asset_key"]: b"Hello"}
    assert "data_url" not in audio
    html = render_artifact_html(title=doc.title, blocks=doc.blocks)
    assert "清晰慢读" in html
    assert "<audio" not in html

    revised = build_creative_document(
        content="加个练习说明", owner=owner, previous={"blocks": doc.blocks},
        generator=lambda **_: {"title": doc.title, "blocks": [
            {"kind": "markdown", "text": "练习说明", "operation": "add"}
        ]},
    )
    assert revised.blocks[:2] == [text, audio]

    forged = build_creative_document(
        content="配音", owner=owner, generator=lambda **_: {
            "title": doc.title,
            "blocks": [
                {"kind": "markdown", "text": "Hello"},
                {"kind": "audio_asset", "asset_key": audio["asset_key"], "data_url": "https://example.org/x.mp3"},
            ],
        },
    )
    assert all(b["kind"] != "audio_asset" for b in forged.blocks)


def test_audio_failure_preserves_text(monkeypatch):
    monkeypatch.setattr(
        "app.application.services.creative.creative_studio.review_delivery", lambda *_: None
    )

    async def synth(*_, **__):
        raise TimeoutError

    monkeypatch.setattr("app.infrastructure.ai.speech_task.creative_audio", synth)

    def author(*, previous, **_):
        if not previous.get("loop_tool_results"):
            return {"action": "call_tool", "tool_call": {"tool_id": TOOL, "args": {"text": "春分来了"}}}
        assert previous["loop_tool_results"][-1]["error_code"] == "tool_timeout"
        return {"title": "春分", "blocks": [{"kind": "markdown", "text": "春分来了"}]}

    doc = build_creative_document(content="朗读春分", owner=str(uuid4()), generator=author)
    assert doc.blocks[0]["text"] == "春分来了"
    assert doc.delivery_note == audio_tools.AUDIO_UNAVAILABLE


def test_collect_audio_tool_results():
    audio = {"kind": "audio", "title": "朗读", "url": "/api/v1/artifacts/reading.mp3", "mime_type": "audio/mpeg"}
    assert _collect_inline_media([{"status": "ok", "data": {"results": [audio]}}], None) == [
        {**audio, "source_title": "", "source_url": ""},
    ]
