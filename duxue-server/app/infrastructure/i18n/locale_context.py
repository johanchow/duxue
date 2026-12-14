"""Orthogonal 6-dimension localization context and LLM language-note helpers.

Dimensions (independent by design; deployment_region never locks language):
- ``deployment_region``: infrastructure / storage / AI provider selection (cn, us, sg, ...).
- ``ui_locale``: UI copy, error messages, and transactional emails.
- ``response_locale``: target language for conversational LLM turns & judges.
- ``content_locale``: target language for artifacts (courseware, reports, exports).
- ``timezone``: IANA timezone for local calendar day and evening report cutoffs.
- ``curriculum``: optional educational curriculum / standard (e.g. cn-k12, us-ccss, ib).
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal
from zoneinfo import ZoneInfo

from app.bootstrap.settings import settings

_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*$")

_DEFAULT_LOCALE_BY_REGION = {
    "cn": "zh-CN",
}

_DEFAULT_TZ_BY_REGION = {
    "cn": "Asia/Shanghai",
    "sg": "Asia/Singapore",
    "us": "America/Los_Angeles",
}


@dataclass(frozen=True)
class LocaleContext:
    deployment_region: str
    ui_locale: str
    response_locale: str
    content_locale: str
    timezone: str
    curriculum: str | None = None
    explicit: bool = False


_active_locale: ContextVar[LocaleContext | None] = ContextVar("active_locale_context", default=None)


def normalize_locale(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().replace("_", "-")
    if not cleaned or not _LOCALE_RE.match(cleaned):
        return None
    parts = cleaned.split("-")
    normalized = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 2:
            normalized.append(part.upper())
        elif len(part) == 4:
            normalized.append(part.capitalize())
        else:
            normalized.append(part)
    return "-".join(normalized)


def normalize_timezone(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    try:
        ZoneInfo(candidate)
    except Exception:  # noqa: BLE001
        return None
    return candidate


def default_locale_for_region(region: str | None = None) -> str:
    reg = (region or getattr(settings, "deploy_region", "cn") or "cn").strip().lower()
    return _DEFAULT_LOCALE_BY_REGION.get(reg, "en-US")


def default_timezone_for_region(region: str | None = None) -> str:
    reg = (region or getattr(settings, "deploy_region", "cn") or "cn").strip().lower()
    return _DEFAULT_TZ_BY_REGION.get(reg, "UTC")


def parse_accept_language(header: str | None) -> str | None:
    """Parse an HTTP Accept-Language header and return the highest-priority valid locale."""
    if not header or not isinstance(header, str):
        return None
    candidates: list[tuple[float, int, str]] = []
    for index, raw_item in enumerate(header.split(",")):
        item = raw_item.strip()
        if not item:
            continue
        parts = [p.strip() for p in item.split(";")]
        tag = parts[0]
        if tag == "*":
            continue
        q = 1.0
        for param in parts[1:]:
            if param.lower().startswith("q="):
                try:
                    q = float(param[2:])
                except ValueError:
                    q = 0.0
        locale = normalize_locale(tag)
        if locale and q > 0:
            candidates.append((q, -index, locale))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][2]


def resolve_request_locale_context(
    *,
    accept_language: str | None = None,
    x_timezone: str | None = None,
    x_response_locale: str | None = None,
    x_content_locale: str | None = None,
    user_ui_locale: str | None = None,
    user_timezone: str | None = None,
    user_curriculum: str | None = None,
    region: str | None = None,
) -> LocaleContext:
    reg = (region or getattr(settings, "deploy_region", "cn") or "cn").strip().lower()
    region_locale = default_locale_for_region(reg)
    region_tz = default_timezone_for_region(reg)

    header_locale = parse_accept_language(accept_language)
    ui_locale = normalize_locale(user_ui_locale) or header_locale or region_locale
    response_locale = normalize_locale(x_response_locale) or ui_locale
    content_locale = normalize_locale(x_content_locale) or response_locale
    tz = normalize_timezone(user_timezone) or normalize_timezone(x_timezone) or region_tz
    explicit = any(
        val is not None
        for val in (
            normalize_locale(user_ui_locale),
            header_locale,
            normalize_locale(x_response_locale),
            normalize_locale(x_content_locale),
        )
    )
    return LocaleContext(
        deployment_region=reg,
        ui_locale=ui_locale,
        response_locale=response_locale,
        content_locale=content_locale,
        timezone=tz,
        curriculum=(user_curriculum or "").strip() or None,
        explicit=explicit,
    )


def current_locale_context() -> LocaleContext | None:
    return _active_locale.get()


@contextmanager
def use_locale_context(ctx: LocaleContext | None):
    token = _active_locale.set(ctx)
    try:
        yield ctx
    finally:
        _active_locale.reset(token)


def build_language_note(
    ctx: LocaleContext,
    *,
    kind: Literal["response", "content"] = "response",
) -> str:
    """Build a concise user-side language note without touching the static System Prompt."""
    target = ctx.content_locale if kind == "content" else ctx.response_locale
    if kind == "content":
        note = (
            f"[Language Directive: Generate all user-visible labels, explanations, and text "
            f"strictly in {target}.]"
        )
    else:
        note = (
            f"[Language Directive: Default output language is {target}. "
            f"Respond in {target} unless the user explicitly asks for another language.]"
        )
    if ctx.curriculum:
        note = f"{note[:-1]} Curriculum context: {ctx.curriculum}.]"
    return note


def attach_language_note(user_payload: Any, note: str) -> Any:
    """Attach a language note to a user message payload without mutating the caller's object."""
    if not note:
        return user_payload
    if isinstance(user_payload, str):
        return f"{user_payload}\n\n{note}"
    if isinstance(user_payload, list):
        return [*user_payload, {"type": "text", "text": note}]
    return user_payload
