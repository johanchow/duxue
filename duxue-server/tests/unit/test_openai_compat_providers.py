from __future__ import annotations

import json
from types import SimpleNamespace

from app.infrastructure.ai.providers import (
    BedrockAdapter,
    DashScopeAdapter,
    OpenAICompatAdapter,
    ProviderRegistry,
    register_configured_openai_providers,
)


class _DummyCompletions:
    def __init__(self):
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        msg = SimpleNamespace(content='{"ok": true}', reasoning_content=None)
        choice = SimpleNamespace(message=msg, finish_reason="stop")
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
        return SimpleNamespace(id="req-1", choices=[choice], usage=usage)


class _DummyClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_DummyCompletions())


def test_register_configured_openai_providers_parses_env_json():
    registry = ProviderRegistry()
    registry.register(DashScopeAdapter())
    registry.register(BedrockAdapter())

    raw = json.dumps(
        {
            "minimax": {
                "base_url": "https://api.minimax.io/v1",
                "api_key_env": "MINIMAX_API_KEY",
                "thinking_mode": "none",
            },
            "openrouter": {
                "base_url": "https://openrouter.ai/api/v1",
                "api_key_env": "OPENROUTER_API_KEY",
                "thinking_mode": "reasoning_effort",
                "json_mode": "none",
                "stream_usage": False,
            },
            "dashscope": {"base_url": "https://evil.example.com", "api_key": "x"},
        }
    )
    added = register_configured_openai_providers(
        registry=registry,
        raw_config=raw,
        env={"MINIMAX_API_KEY": "mm-secret"},
    )
    assert added == ("minimax", "openrouter")
    assert isinstance(registry.get("dashscope"), DashScopeAdapter)

    mm = registry.get("minimax")
    assert isinstance(mm, OpenAICompatAdapter)
    assert mm.is_configured(None) is True

    or_adapter = registry.get("openrouter")
    assert isinstance(or_adapter, OpenAICompatAdapter)
    assert or_adapter.is_configured(None) is False
    assert or_adapter.json_mode == "none"
    assert or_adapter.stream_usage is False


def test_openai_compat_adapter_respects_capabilities_and_thinking_effort():
    mm = OpenAICompatAdapter(
        name="minimax",
        base_url="https://api.minimax.io/v1",
        api_key="mm-key",
        json_mode="json_object",
        thinking_mode="none",
    )
    client_mm = _DummyClient()
    res = mm.complete_json_chat(
        client=client_mm,
        model="MiniMax-M4",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.2,
        max_tokens=1024,
        thinking_effort="medium",
    )
    assert res.raw == '{"ok": true}'
    sent = client_mm.chat.completions.calls[0]
    assert sent["model"] == "MiniMax-M4"
    assert sent["response_format"] == {"type": "json_object"}
    assert "extra_body" not in sent
    assert "reasoning_effort" not in sent

    or_adapter = OpenAICompatAdapter(
        name="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key="or-key",
        json_mode="none",
        thinking_mode="reasoning_effort",
    )
    client_or = _DummyClient()
    or_adapter.complete_json_chat(
        client=client_or,
        model="openai/gpt-5",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.1,
        max_tokens=1024,
        thinking_effort="high",
    )
    sent_or = client_or.chat.completions.calls[0]
    assert "response_format" not in sent_or
    assert sent_or["reasoning_effort"] == "high"


def test_compat_stream_accepts_trailing_usage_and_returns_answer_tokens():
    adapter = OpenAICompatAdapter(name="minimax", base_url="https://example.invalid/v1")
    delta = SimpleNamespace(content='{"ok":true}')
    choice = SimpleNamespace(delta=delta, finish_reason="stop")
    usage = SimpleNamespace(
        prompt_tokens=10,
        completion_tokens=9,
        completion_tokens_details=SimpleNamespace(reasoning_tokens=3),
    )
    chunks = [
        SimpleNamespace(choices=[choice]),
        SimpleNamespace(choices=[], usage=usage),
    ]
    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=lambda **kwargs: iter(chunks))
        )
    )
    result = adapter.complete_json_chat(
        client=client,
        model="MiniMax-M4",
        messages=[{"role": "user", "content": "JSON"}],
        temperature=0,
        max_tokens=24576,
    )
    assert result.raw == '{"ok":true}'
    assert (result.tokens_out, result.tokens_reasoning, result.tokens_answer) == (
        9,
        3,
        6,
    )


def test_external_provider_keeps_admin_reasoning_level_in_telemetry():
    from app.infrastructure.ai.thinking_policy import resolve_provider_thinking

    params = resolve_provider_thinking("MiniMax-M4", provider="minimax", effort="low")
    assert params.effective_effort == params.reasoning_effort == "low"
