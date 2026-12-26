"""Shared DashScope client.

Model calls connect directly. A shell HTTP proxy, including a stopped local
proxy, must not fail plan intake or other provider requests.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

import httpx
from openai import OpenAI

from app.infrastructure.ai.errors import ModelTimeBudgetExceeded

_model_deadline: ContextVar[float | None] = ContextVar("model_deadline", default=None)


_repair_deadline: ContextVar[float | None] = ContextVar("repair_deadline", default=None)


@contextmanager
def repair_budget(seconds: float):
    outer = _repair_deadline.get()
    deadline = monotonic() + seconds
    token = _repair_deadline.set(min(outer, deadline) if outer is not None else deadline)
    try:
        yield
    finally:
        _repair_deadline.reset(token)


def can_start_repair(reserve: float = 20) -> bool:
    now = monotonic()
    return all(d is None or d - now > reserve for d in (_repair_deadline.get(), _model_deadline.get()))


_transport: ContextVar[tuple[dict, float] | None] = ContextVar("model_transport", default=None)


@contextmanager
def observe_transport(observation: dict):
    token = _transport.set((observation, monotonic()))
    try:
        yield
    finally:
        _transport.reset(token)


def _request_started(request: httpx.Request) -> None:
    active = _transport.get()
    if active is None:
        return
    observation, _ = active
    observation["http_attempts"] = observation.get("http_attempts", 0) + 1
    observation["read_timeout_seconds"] = request.extensions.get("timeout", {}).get("read")
    deadline = _model_deadline.get()
    if deadline is not None:
        observation["remaining_budget_ms"] = max(0, round((deadline - monotonic()) * 1000))


def _headers_received(response: httpx.Response) -> None:
    active = _transport.get()
    if active is not None:
        observation, started = active
        observation["response_headers_ms"] = round((monotonic() - started) * 1000)


@contextmanager
def model_time_budget(seconds: float):
    deadline = monotonic() + seconds
    outer = _model_deadline.get()
    token = _model_deadline.set(min(deadline, outer) if outer is not None else deadline)
    try:
        yield
    finally:
        _model_deadline.reset(token)


def remaining_model_time() -> float | None:
    deadline = _model_deadline.get()
    if deadline is None:
        return None
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ModelTimeBudgetExceeded("model_time_budget_exhausted")
    return remaining


def dashscope_client(*, timeout: float | None = None) -> OpenAI:
    from app.bootstrap.settings import settings

    remaining = remaining_model_time()
    kwargs: dict = {"http_client": httpx.Client(trust_env=False, event_hooks={
        "request": [_request_started], "response": [_headers_received],
    })}
    if remaining is not None:
        timeout = min(timeout or remaining, remaining)
        kwargs["max_retries"] = 0
    if timeout is not None:
        kwargs["timeout"] = timeout
    return OpenAI(
        api_key=settings.dashscope_api_key,
        base_url=settings.dashscope_base_url,
        **kwargs,
    )


def bedrock_client(*, timeout: float | None = None, region: str | None = None):
    """Create a boto3 bedrock-runtime client respecting the active model time budget."""
    from app.bootstrap.settings import settings

    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:
        raise RuntimeError("boto3 is required for the bedrock AI provider") from exc

    remaining = remaining_model_time()
    effective_timeout = timeout
    if remaining is not None:
        effective_timeout = min(timeout or remaining, remaining)

    config_kwargs: dict = {"retries": {"max_attempts": 1 if remaining is not None else 2, "mode": "standard"}}
    if effective_timeout is not None and effective_timeout > 0:
        config_kwargs["read_timeout"] = max(1, int(effective_timeout))
        config_kwargs["connect_timeout"] = min(10, max(1, int(effective_timeout)))

    kwargs: dict = {
        "region_name": region or settings.bedrock_region or "ap-southeast-1",
        "config": Config(**config_kwargs),
    }
    if settings.bedrock_endpoint_url:
        kwargs["endpoint_url"] = settings.bedrock_endpoint_url
    if settings.bedrock_aws_access_key_id and settings.bedrock_aws_secret_access_key:
        kwargs["aws_access_key_id"] = settings.bedrock_aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.bedrock_aws_secret_access_key
    return boto3.client("bedrock-runtime", **kwargs)


def provider_configured(provider: str, runtime_settings=None) -> bool:
    """Return True when the requested AI provider has usable runtime credentials/config."""
    from app.bootstrap.settings import settings

    rt = runtime_settings or settings
    normalized = (provider or "dashscope").strip().lower()
    if normalized == "dashscope":
        return bool(getattr(rt, "dashscope_api_key", ""))
    if normalized == "bedrock":
        return bool(getattr(rt, "bedrock_enabled", False) or getattr(rt, "bedrock_region", ""))
    from app.infrastructure.ai.providers import PROVIDERS

    adapter = PROVIDERS.maybe_get(normalized)
    return adapter.is_configured(rt) if adapter is not None else False
