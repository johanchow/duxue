"""Pluggable AI model provider registry and adapters (DashScope + AWS Bedrock).

Future providers (e.g. OpenRouter) register via ``PROVIDERS.register(...)``
implementing the same ``ProviderAdapter`` protocol without altering callers.
"""

from __future__ import annotations

import base64
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.infrastructure.ai.client import (
    bedrock_client,
    dashscope_client,
    remaining_model_time,
)
from app.infrastructure.ai.thinking_policy import (
    ThinkingEffort,
    resolve_provider_thinking,
)

_DATA_IMAGE_URL_RE = re.compile(
    r"^data:image/(?P<fmt>png|jpeg|jpg|gif|webp);base64,(?P<data>.+)$",
    re.IGNORECASE | re.DOTALL,
)

_LONG_OUTPUT_STREAM_THRESHOLD = 8192


class ProviderAdapter(Protocol):
    name: str

    def is_configured(self, runtime_settings: Any) -> bool: ...

    def complete_json_chat(
        self,
        *,
        client: Any = None,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
        timeout: float | None = None,
        enable_thinking: bool = False,
        thinking_budget: int | None = None,
        reasoning_effort: str | None = None,
        thinking_effort: ThinkingEffort | None = None,
        telemetry: dict[str, Any] | None = None,
        native_tools: tuple = (),
        native_tool_choice: str | dict | None = None,
    ) -> Any: ...


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    first_newline = stripped.find("\n")
    if first_newline == -1:
        return stripped
    body = stripped[first_newline + 1 :]
    if body.rstrip().endswith("```"):
        body = body.rstrip()[:-3]
    return body.strip()


def _normalize_bedrock_stop_reason(stop_reason: str | None) -> str | None:
    if stop_reason is None:
        return None
    mapping = {
        "end_turn": "stop",
        "stop_sequence": "stop",
        "max_tokens": "length",
        "content_filtered": "content_filter",
        "guardrail_intervened": "content_filter",
        "tool_use": "tool_calls",
    }
    return mapping.get(stop_reason, stop_reason)


def _to_bedrock_content_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"text": content}] if content else [{"text": " "}]
    if not isinstance(content, list):
        return [{"text": str(content)}]
    blocks: list[dict[str, Any]] = []
    for part in content:
        if isinstance(part, str):
            if part:
                blocks.append({"text": part})
            continue
        if not isinstance(part, dict):
            blocks.append({"text": str(part)})
            continue
        part_type = part.get("type")
        if part_type == "text":
            text = part.get("text", "")
            if text:
                blocks.append({"text": str(text)})
        elif part_type == "image_url":
            image_obj = part.get("image_url") or {}
            url = image_obj.get("url") if isinstance(image_obj, dict) else str(image_obj)
            match = _DATA_IMAGE_URL_RE.match((url or "").strip())
            if match:
                fmt = match.group("fmt").lower()
                if fmt == "jpg":
                    fmt = "jpeg"
                raw_bytes = base64.b64decode(match.group("data"))
                blocks.append({"image": {"format": fmt, "source": {"bytes": raw_bytes}}})
            elif url:
                blocks.append({"text": f"[image: {url}]"})
    return blocks or [{"text": " "}]


def _convert_messages_for_bedrock(messages: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    system_blocks: list[dict[str, str]] = []
    converse_messages: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if role == "system":
            if isinstance(content, str) and content.strip():
                system_blocks.append({"text": content})
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                        system_blocks.append({"text": str(part["text"])})
            continue
        bedrock_role = "assistant" if role == "assistant" else "user"
        converse_messages.append({
            "role": bedrock_role,
            "content": _to_bedrock_content_blocks(content),
        })
    return system_blocks, converse_messages


class DashScopeAdapter:
    name: str = "dashscope"

    def is_configured(self, runtime_settings: Any) -> bool:
        return bool(getattr(runtime_settings, "dashscope_api_key", ""))

    def complete_json_chat(
        self,
        *,
        client: Any = None,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
        timeout: float | None = None,
        enable_thinking: bool = False,
        thinking_budget: int | None = None,
        reasoning_effort: str | None = None,
        thinking_effort: ThinkingEffort | None = None,
        telemetry: dict[str, Any] | None = None,
        native_tools: tuple = (),
        native_tool_choice: str | dict | None = None,
    ) -> Any:
        from app.infrastructure.ai import components as _components
        from app.infrastructure.ai.components import (
            ChatCompletionResult,
            _answer_tokens,
            _extract_choice_result,
            _reasoning_tokens,
            _unwrap_json_fence,
        )

        resolved_thinking = resolve_provider_thinking(
            model,
            provider=self.name,
            effort=thinking_effort,
            enable_thinking=enable_thinking,
            thinking_budget=thinking_budget,
            reasoning_effort=reasoning_effort,
        )
        enable_thinking = resolved_thinking.enable_thinking
        thinking_budget = resolved_thinking.thinking_budget
        reasoning_effort = resolved_thinking.reasoning_effort

        if client is None:
            with dashscope_client(timeout=timeout) as owned_client:
                return self.complete_json_chat(
                    client=owned_client,
                    model=model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    enable_thinking=enable_thinking,
                    thinking_budget=thinking_budget,
                    reasoning_effort=reasoning_effort,
                    thinking_effort=None,
                    telemetry=telemetry, native_tools=native_tools,
                    native_tool_choice=native_tool_choice,
                )

        if native_tools:
            req_kwargs: dict[str, Any] = dict(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=list(native_tools),
                extra_body={"enable_thinking": False},
            )
            if native_tool_choice is not None:
                req_kwargs["tool_choice"] = native_tool_choice
            return _execute_openai_chat(
                client=client, timeout=timeout, unwrap_fence=True, telemetry=telemetry,
                request_kwargs=req_kwargs,
            )
        use_stream = enable_thinking or max_tokens >= _LONG_OUTPUT_STREAM_THRESHOLD
        if not use_stream:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
                extra_body={"enable_thinking": False},
            )
            result = _extract_choice_result(response, unwrap_fence=False)
            if telemetry is not None:
                telemetry.update(
                    provider_request_id=result.provider_request_id,
                    finish_reason=result.finish_reason,
                    stream_completed=result.stream_completed,
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    tokens_reasoning=result.tokens_reasoning,
                    tokens_answer=result.tokens_answer,
                )
            return result

        extra_body: dict[str, Any] = {"enable_thinking": enable_thinking}
        if enable_thinking:
            if reasoning_effort is not None:
                extra_body["reasoning_effort"] = reasoning_effort
            if thinking_budget is not None:
                extra_body["thinking_budget"] = thinking_budget
        request_kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "extra_body": extra_body,
        }
        if not enable_thinking or resolved_thinking.supports_json_object_with_thinking:
            request_kwargs["response_format"] = {"type": "json_object"}
        started = _components.perf_counter()
        deadline = started + timeout if timeout is not None and timeout > 0 else None
        response = client.chat.completions.create(**request_kwargs)
        if hasattr(response, "choices"):
            result = _extract_choice_result(response, unwrap_fence=enable_thinking)
            if telemetry is not None:
                telemetry.update(
                    provider_request_id=result.provider_request_id,
                    finish_reason=result.finish_reason,
                    stream_completed=result.stream_completed,
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    tokens_reasoning=result.tokens_reasoning,
                    tokens_answer=result.tokens_answer,
                )
            return result

        parts: list[str] = []
        request_id: str | None = None
        finish_reason: str | None = None
        usage: Any = None
        try:
            for chunk in response:
                remaining_model_time()
                if deadline is not None and _components.perf_counter() > deadline:
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()
                    raise TimeoutError(f"stream_total_timeout_exceeded ({timeout:g}s)")
                request_id = getattr(chunk, "id", None) or request_id
                chunk_usage = getattr(chunk, "usage", None)
                if chunk_usage is not None:
                    usage = chunk_usage
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                choice = choices[0]
                finish_reason = getattr(choice, "finish_reason", None) or finish_reason
                delta = getattr(choice, "delta", None) or getattr(choice, "message", None)
                if delta is not None:
                    piece = getattr(delta, "content", None)
                    if (
                        telemetry is not None
                        and "first_token_ms" not in telemetry
                        and (piece or getattr(delta, "reasoning_content", None))
                    ):
                        telemetry["first_token_ms"] = round((_components.perf_counter() - started) * 1000)
                    if piece:
                        if telemetry is not None and not parts:
                            telemetry["first_content_ms"] = round((_components.perf_counter() - started) * 1000)
                        parts.append(piece)
        finally:
            tokens_in = getattr(usage, "prompt_tokens", None)
            tokens_out = getattr(usage, "completion_tokens", None)
            tokens_reasoning = _reasoning_tokens(usage)
            tokens_answer = _answer_tokens(tokens_out, tokens_reasoning)
            if telemetry is not None:
                telemetry.update(
                    provider_request_id=request_id,
                    finish_reason=finish_reason,
                    stream_completed=finish_reason is not None,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    tokens_reasoning=tokens_reasoning,
                    tokens_answer=tokens_answer,
                )
        raw_wire = "".join(parts)
        return ChatCompletionResult(
            raw=_unwrap_json_fence(raw_wire),
            raw_wire=raw_wire,
            provider_request_id=request_id,
            finish_reason=finish_reason,
            stream_completed=finish_reason is not None,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            tokens_reasoning=tokens_reasoning,
            tokens_answer=tokens_answer,
        )


class BedrockAdapter:
    """AWS Bedrock Converse API adapter (supports Claude thinking & multimodal blocks)."""

    name: str = "bedrock"

    def is_configured(self, runtime_settings: Any) -> bool:
        return bool(getattr(runtime_settings, "bedrock_enabled", False) or getattr(runtime_settings, "bedrock_region", ""))

    def complete_json_chat(
        self,
        *,
        client: Any = None,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
        timeout: float | None = None,
        enable_thinking: bool = False,
        thinking_budget: int | None = None,
        reasoning_effort: str | None = None,
        thinking_effort: ThinkingEffort | None = None,
        telemetry: dict[str, Any] | None = None,
        native_tools: tuple = (),
        native_tool_choice: str | dict | None = None,
    ) -> Any:
        from app.infrastructure.ai import components as _components
        from app.infrastructure.ai.components import ChatCompletionResult

        if native_tools:
            raise ValueError("native tools not supported by this adapter")
        resolved_thinking = resolve_provider_thinking(
            model,
            provider=self.name,
            effort=thinking_effort,
            enable_thinking=enable_thinking,
            thinking_budget=thinking_budget,
            reasoning_effort=reasoning_effort,
        )
        enable_thinking = resolved_thinking.enable_thinking
        thinking_budget = resolved_thinking.thinking_budget

        if client is None:
            client = bedrock_client(timeout=timeout)

        system_blocks, converse_messages = _convert_messages_for_bedrock(messages)
        inference_config: dict[str, Any] = {"maxTokens": max_tokens}
        # Bedrock Claude requires temperature=1 (or omitted) when extended thinking is enabled.
        if not enable_thinking:
            inference_config["temperature"] = temperature

        request_kwargs: dict[str, Any] = {
            "modelId": model,
            "messages": converse_messages,
            "inferenceConfig": inference_config,
        }
        if system_blocks:
            request_kwargs["system"] = system_blocks
        if enable_thinking and thinking_budget:
            if max_tokens <= thinking_budget:
                request_kwargs["inferenceConfig"]["maxTokens"] = thinking_budget + max(1024, max_tokens)
            request_kwargs["additionalModelRequestFields"] = {
                "thinking": {"type": "enabled", "budget_tokens": thinking_budget},
            }

        use_stream = enable_thinking or max_tokens >= _LONG_OUTPUT_STREAM_THRESHOLD
        started = _components.perf_counter()
        deadline = started + timeout if timeout is not None and timeout > 0 else None

        if not use_stream:
            response = client.converse(**request_kwargs)
            request_id = (response.get("ResponseMetadata") or {}).get("RequestId")
            finish_reason = _normalize_bedrock_stop_reason(response.get("stopReason"))
            content_blocks = ((response.get("output") or {}).get("message") or {}).get("content") or []
            raw_wire = "".join(
                block.get("text", "")
                for block in content_blocks
                if isinstance(block, dict) and "text" in block
            )
            usage = response.get("usage") or {}
            tokens_in = usage.get("inputTokens")
            tokens_out = usage.get("outputTokens")
            result = ChatCompletionResult(
                raw=_strip_code_fence(raw_wire),
                raw_wire=raw_wire,
                provider_request_id=request_id,
                finish_reason=finish_reason,
                stream_completed=True,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                tokens_reasoning=None,
                tokens_answer=tokens_out,
            )
            if telemetry is not None:
                telemetry.update(
                    provider_request_id=result.provider_request_id,
                    finish_reason=result.finish_reason,
                    stream_completed=result.stream_completed,
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    tokens_reasoning=result.tokens_reasoning,
                    tokens_answer=result.tokens_answer,
                )
            return result

        response = client.converse_stream(**request_kwargs)
        request_id = (response.get("ResponseMetadata") or {}).get("RequestId")
        stream = response.get("stream") or []
        parts: list[str] = []
        finish_reason: str | None = None
        tokens_in: int | None = None
        tokens_out: int | None = None
        try:
            for event in stream:
                remaining_model_time()
                if deadline is not None and _components.perf_counter() > deadline:
                    raise TimeoutError(f"stream_total_timeout_exceeded ({timeout:g}s)")
                delta_event = event.get("contentBlockDelta")
                if isinstance(delta_event, dict):
                    delta = delta_event.get("delta") or {}
                    text_piece = delta.get("text")
                    reasoning_piece = delta.get("reasoningContent")
                    if (
                        telemetry is not None
                        and "first_token_ms" not in telemetry
                        and (text_piece or reasoning_piece)
                    ):
                        telemetry["first_token_ms"] = round((_components.perf_counter() - started) * 1000)
                    if text_piece:
                        if telemetry is not None and not parts:
                            telemetry["first_content_ms"] = round((_components.perf_counter() - started) * 1000)
                        parts.append(text_piece)
                msg_stop = event.get("messageStop")
                if isinstance(msg_stop, dict):
                    finish_reason = _normalize_bedrock_stop_reason(msg_stop.get("stopReason")) or finish_reason
                metadata = event.get("metadata")
                if isinstance(metadata, dict):
                    usage = metadata.get("usage") or {}
                    if "inputTokens" in usage:
                        tokens_in = usage.get("inputTokens")
                    if "outputTokens" in usage:
                        tokens_out = usage.get("outputTokens")
        finally:
            if telemetry is not None:
                telemetry.update(
                    provider_request_id=request_id,
                    finish_reason=finish_reason,
                    stream_completed=finish_reason is not None,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    tokens_reasoning=None,
                    tokens_answer=tokens_out,
                )
        raw_wire = "".join(parts)
        return ChatCompletionResult(
            raw=_strip_code_fence(raw_wire),
            raw_wire=raw_wire,
            provider_request_id=request_id,
            finish_reason=finish_reason,
            stream_completed=finish_reason is not None,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            tokens_reasoning=None,
            tokens_answer=tokens_out,
        )


def _record_completion_telemetry(telemetry: dict[str, Any] | None, result: Any) -> None:
    if telemetry is None:
        return
    telemetry.update(
        provider_request_id=result.provider_request_id,
        finish_reason=result.finish_reason,
        stream_completed=result.stream_completed,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        tokens_reasoning=result.tokens_reasoning,
        tokens_answer=result.tokens_answer,
    )


def _execute_openai_chat(
    *,
    client: Any,
    request_kwargs: dict[str, Any],
    unwrap_fence: bool,
    timeout: float | None,
    telemetry: dict[str, Any] | None,
) -> Any:
    from app.infrastructure.ai import components as _components
    from app.infrastructure.ai.components import (
        ChatCompletionResult,
        _answer_tokens,
        _extract_choice_result,
        _reasoning_tokens,
        _unwrap_json_fence,
    )

    started = _components.perf_counter()
    deadline = started + timeout if timeout is not None and timeout > 0 else None
    response = client.chat.completions.create(**request_kwargs)
    if hasattr(response, "choices"):
        result = _extract_choice_result(response, unwrap_fence=unwrap_fence)
        _record_completion_telemetry(telemetry, result)
        return result

    parts: list[str] = []
    request_id: str | None = None
    finish_reason: str | None = None
    usage: Any = None
    try:
        for chunk in response:
            remaining_model_time()
            if deadline is not None and _components.perf_counter() > deadline:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
                raise TimeoutError(f"stream_total_timeout_exceeded ({timeout:g}s)")
            request_id = getattr(chunk, "id", None) or request_id
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = chunk_usage
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            choice = choices[0]
            finish_reason = getattr(choice, "finish_reason", None) or finish_reason
            delta = getattr(choice, "delta", None) or getattr(choice, "message", None)
            if delta is not None:
                piece = getattr(delta, "content", None)
                if (
                    telemetry is not None
                    and "first_token_ms" not in telemetry
                    and (piece or getattr(delta, "reasoning_content", None))
                ):
                    telemetry["first_token_ms"] = round((_components.perf_counter() - started) * 1000)
                if piece:
                    parts.append(piece)
    except Exception:
        close = getattr(response, "close", None)
        if callable(close):
            close()
        raise

    raw = "".join(parts)
    if unwrap_fence:
        raw = _unwrap_json_fence(raw)
    tokens_out = getattr(usage, "completion_tokens", None)
    tokens_reasoning = _reasoning_tokens(usage)
    result = ChatCompletionResult(
        raw=raw,
        finish_reason=finish_reason,
        stream_completed=finish_reason is not None,
        provider_request_id=request_id,
        tokens_in=getattr(usage, "prompt_tokens", None),
        tokens_out=tokens_out,
        tokens_reasoning=tokens_reasoning,
        tokens_answer=_answer_tokens(tokens_out, tokens_reasoning),
    )
    _record_completion_telemetry(telemetry, result)
    return result


@dataclass(frozen=True)
class OpenAICompatAdapter:
    """Generic OpenAI-compatible provider configured via env JSON without per-vendor code."""

    name: str
    base_url: str
    api_key: str = ""
    json_mode: Literal["json_object", "none"] = "json_object"
    thinking_mode: Literal["none", "reasoning_effort", "dashscope"] = "none"
    stream_usage: bool = True
    supports_vision: bool = True

    def is_configured(self, runtime_settings: Any) -> bool:
        return bool(self.base_url and self.api_key)

    def complete_json_chat(
        self,
        *,
        client: Any = None,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
        timeout: float | None = None,
        enable_thinking: bool = False,
        thinking_budget: int | None = None,
        reasoning_effort: str | None = None,
        thinking_effort: ThinkingEffort | None = None,
        telemetry: dict[str, Any] | None = None,
        native_tools: tuple = (),
        native_tool_choice: str | dict | None = None,
    ) -> Any:
        from openai import OpenAI

        resolved_thinking = resolve_provider_thinking(
            model,
            provider=self.name,
            effort=thinking_effort,
            enable_thinking=enable_thinking,
            thinking_budget=thinking_budget,
            reasoning_effort=reasoning_effort,
        )
        enable_thinking = resolved_thinking.enable_thinking
        thinking_budget = resolved_thinking.thinking_budget
        reasoning_effort = resolved_thinking.reasoning_effort

        if client is None:
            client_kwargs: dict[str, Any] = {
                "api_key": self.api_key,
                "base_url": self.base_url,
            }
            if timeout is not None and timeout > 0:
                client_kwargs["timeout"] = timeout
            with OpenAI(**client_kwargs) as owned_client:
                return self.complete_json_chat(
                    client=owned_client,
                    model=model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    enable_thinking=enable_thinking,
                    thinking_budget=thinking_budget,
                    reasoning_effort=reasoning_effort,
                    thinking_effort=None,
                    telemetry=telemetry, native_tools=native_tools,
                    native_tool_choice=native_tool_choice,
                )

        use_stream = max_tokens >= _LONG_OUTPUT_STREAM_THRESHOLD or (
            self.thinking_mode != "none" and enable_thinking
        )
        request_kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if native_tools:
            request_kwargs["tools"] = list(native_tools)
            if native_tool_choice is not None:
                request_kwargs["tool_choice"] = native_tool_choice
            use_stream = False
        elif self.json_mode == "json_object":
            request_kwargs["response_format"] = {"type": "json_object"}
        if use_stream:
            request_kwargs["stream"] = True
            if self.stream_usage:
                request_kwargs["stream_options"] = {"include_usage": True}

        if self.thinking_mode == "reasoning_effort" and enable_thinking and reasoning_effort:
            request_kwargs["reasoning_effort"] = reasoning_effort
        elif self.thinking_mode == "dashscope":
            extra_body: dict[str, Any] = {"enable_thinking": enable_thinking}
            if enable_thinking:
                if reasoning_effort is not None:
                    extra_body["reasoning_effort"] = reasoning_effort
                if thinking_budget is not None:
                    extra_body["thinking_budget"] = thinking_budget
            request_kwargs["extra_body"] = extra_body

        return _execute_openai_chat(
            client=client,
            request_kwargs=request_kwargs,
            unwrap_fence=True,
            timeout=timeout,
            telemetry=telemetry,
        )


def register_configured_openai_providers(
    *,
    registry: ProviderRegistry | None = None,
    raw_config: str | None = None,
    env: Any = None,
) -> tuple[str, ...]:
    """Parse ``AI_OPENAI_PROVIDERS`` JSON and register OpenAI-compatible adapters."""
    target = registry or PROVIDERS
    source_env = os.environ if env is None else env
    raw = raw_config
    if raw is None:
        from app.bootstrap.settings import settings

        raw = getattr(settings, "ai_openai_providers", "") or source_env.get("AI_OPENAI_PROVIDERS", "")
    text = (raw or "").strip()
    if not text:
        return ()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise TypeError("AI_OPENAI_PROVIDERS must be a JSON object mapping provider names to config")

    registered: list[str] = []
    for raw_name, item in data.items():
        name = str(raw_name).strip().lower()
        if not name or name in {"dashscope", "bedrock"} or not isinstance(item, dict):
            continue
        base_url = str(item.get("base_url") or "").strip()
        if not base_url:
            continue
        key_env = str(item.get("api_key_env") or "").strip()
        api_key = str(item.get("api_key") or (source_env.get(key_env, "") if key_env else "")).strip()
        json_mode = "none" if item.get("json_mode") == "none" else "json_object"
        thinking_mode = item.get("thinking_mode", "none")
        if thinking_mode not in {"none", "reasoning_effort", "dashscope"}:
            thinking_mode = "none"
        target.register(
            OpenAICompatAdapter(
                name=name,
                base_url=base_url,
                api_key=api_key,
                json_mode=json_mode,
                thinking_mode=thinking_mode,
                stream_usage=item.get("stream_usage", True) is not False,
                supports_vision=item.get("supports_vision", True) is not False,
            )
        )
        registered.append(name)
    return tuple(registered)


class ProviderRegistry:
    """Extensible registry of AI model provider adapters."""

    def __init__(self) -> None:
        self._adapters: dict[str, ProviderAdapter] = {}

    def register(self, adapter: ProviderAdapter) -> None:
        self._adapters[adapter.name.strip().lower()] = adapter

    def maybe_get(self, provider: str | None) -> ProviderAdapter | None:
        key = (provider or "dashscope").strip().lower()
        return self._adapters.get(key)

    def get(self, provider: str | None) -> ProviderAdapter:
        key = (provider or "dashscope").strip().lower()
        adapter = self._adapters.get(key)
        if adapter is None:
            raise ValueError(f"Unsupported AI provider: {key}")
        return adapter

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))

    def list_adapters(self) -> tuple[ProviderAdapter, ...]:
        return tuple(self._adapters[name] for name in self.names())


PROVIDERS = ProviderRegistry()
PROVIDERS.register(DashScopeAdapter())
PROVIDERS.register(BedrockAdapter())
register_configured_openai_providers(registry=PROVIDERS)
