from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest

from app.infrastructure.ai.client import provider_configured
from app.infrastructure.ai.components import complete_json_chat
from app.infrastructure.ai.providers import BedrockAdapter, ProviderRegistry
from app.infrastructure.ai.thinking_policy import resolve_provider_thinking


class _FakeBedrockClient:
    def __init__(self, *, response: dict | None = None, events: list[dict] | None = None) -> None:
        self.response = response
        self.events = events or []
        self.converse_calls: list[dict] = []
        self.stream_calls: list[dict] = []

    def converse(self, **kwargs):
        self.converse_calls.append(kwargs)
        return self.response

    def converse_stream(self, **kwargs):
        self.stream_calls.append(kwargs)
        return {
            "ResponseMetadata": {"RequestId": "bedrock-req-stream"},
            "stream": iter(self.events),
        }


def test_bedrock_converse_non_streaming_with_image_block():
    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
    fake = _FakeBedrockClient(
        response={
            "ResponseMetadata": {"RequestId": "bedrock-req-1"},
            "stopReason": "end_turn",
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [{"text": '```json\n{"answer": 42}\n```'}],
                }
            },
            "usage": {"inputTokens": 120, "outputTokens": 15},
        }
    )
    telemetry: dict = {}
    result = complete_json_chat(
        client=fake,
        provider="bedrock",
        model="apac.amazon.nova-pro-v1:0",
        messages=[
            {"role": "system", "content": "Return JSON only."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Read this problem"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png_b64}"}},
                ],
            },
        ],
        temperature=0.2,
        max_tokens=1024,
        thinking_effort="off",
        telemetry=telemetry,
    )

    assert result.raw == '{"answer": 42}'
    assert result.finish_reason == "stop"
    assert result.tokens_in == 120
    assert result.tokens_out == 15
    assert telemetry["provider_request_id"] == "bedrock-req-1"
    call = fake.converse_calls[0]
    assert call["modelId"] == "apac.amazon.nova-pro-v1:0"
    assert call["system"] == [{"text": "Return JSON only."}]
    assert call["inferenceConfig"] == {"maxTokens": 1024, "temperature": 0.2}
    image_block = call["messages"][0]["content"][1]["image"]
    assert image_block["format"] == "png"
    assert image_block["source"]["bytes"] == b"\x89PNG\r\n\x1a\n"


def test_bedrock_claude_thinking_stream_filters_reasoning_and_omits_temperature():
    events = [
        {"contentBlockDelta": {"delta": {"reasoningContent": {"text": "let me think..."}}}},
        {"contentBlockDelta": {"delta": {"text": '{"step": '}}},
        {"contentBlockDelta": {"delta": {"text": '"ok"}'}}},
        {"messageStop": {"stopReason": "end_turn"}},
        {"metadata": {"usage": {"inputTokens": 300, "outputTokens": 90}}},
    ]
    fake = _FakeBedrockClient(events=events)
    telemetry: dict = {}
    result = complete_json_chat(
        client=fake,
        provider="bedrock",
        model="apac.anthropic.claude-sonnet-4-20250514-v1:0",
        messages=[{"role": "user", "content": "Solve x+1=2"}],
        temperature=0.3,
        max_tokens=2048,
        thinking_effort="medium",
        telemetry=telemetry,
    )

    assert result.raw == '{"step": "ok"}'
    assert result.finish_reason == "stop"
    assert result.stream_completed is True
    assert result.tokens_in == 300
    assert result.tokens_out == 90
    assert "first_token_ms" in telemetry
    assert "first_content_ms" in telemetry

    call = fake.stream_calls[0]
    # Claude thinking requires omitting temperature and ensures maxTokens > budget_tokens
    assert "temperature" not in call["inferenceConfig"]
    assert call["additionalModelRequestFields"] == {
        "thinking": {"type": "enabled", "budget_tokens": 4096}
    }
    assert call["inferenceConfig"]["maxTokens"] > 4096


def test_thinking_policy_bedrock_claude_vs_non_claude():
    claude_medium = resolve_provider_thinking(
        "apac.anthropic.claude-sonnet-4-20250514-v1:0",
        provider="bedrock",
        effort="medium",
    )
    assert claude_medium.enable_thinking is True
    assert claude_medium.thinking_budget == 4096

    nova_medium = resolve_provider_thinking(
        "apac.amazon.nova-pro-v1:0",
        provider="bedrock",
        effort="medium",
    )
    assert nova_medium.enable_thinking is False
    assert nova_medium.thinking_budget is None


def test_provider_registry_supports_future_provider_extension():
    registry = ProviderRegistry()
    registry.register(BedrockAdapter())

    class _DummyOpenRouter:
        name = "openrouter"

        def is_configured(self, runtime_settings):
            return True

        def complete_json_chat(self, **kwargs):
            return "ok"

    registry.register(_DummyOpenRouter())
    assert registry.names() == ("bedrock", "openrouter")
    assert registry.get("openrouter").complete_json_chat() == "ok"
    with pytest.raises(ValueError, match="Unsupported AI provider"):
        registry.get("unknown-vendor")


def test_provider_configured_checks_dashscope_and_bedrock_independently():
    cn_only = SimpleNamespace(dashscope_api_key="sk-cn", bedrock_enabled=False, bedrock_region="")
    sg_only = SimpleNamespace(dashscope_api_key="", bedrock_enabled=True, bedrock_region="ap-southeast-1")

    assert provider_configured("dashscope", cn_only) is True
    assert provider_configured("bedrock", cn_only) is False
    assert provider_configured("dashscope", sg_only) is False
    assert provider_configured("bedrock", sg_only) is True
