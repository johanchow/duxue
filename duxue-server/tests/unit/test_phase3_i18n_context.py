from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.agent_specs.definitions import base_definitions, use_definitions
from app.contexts.study.domain.calendar import local_day
from app.infrastructure.ai.components import COMPONENTS, invoke_json_component
from app.infrastructure.i18n.locale_context import (
    attach_language_note,
    build_language_note,
    parse_accept_language,
    resolve_request_locale_context,
    use_locale_context,
)
from app.infrastructure.messaging.email import render_email_code
from app.infrastructure.persistence.models import User, Ward


class _CapturingOpenAIClient:
    def __init__(self, reply_json: str) -> None:
        self.reply_json = reply_json
        self.captured_kwargs: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.captured_kwargs.append(kwargs)
        message = SimpleNamespace(content=self.reply_json)
        choice = SimpleNamespace(message=message, finish_reason="stop")
        usage = SimpleNamespace(prompt_tokens=20, completion_tokens=10)
        return SimpleNamespace(id="req-i18n", choices=[choice], usage=usage)


def test_accept_language_parsing_and_orthogonal_6d_resolution():
    assert parse_accept_language("en-US,en;q=0.9,zh-CN;q=0.8") == "en-US"
    assert parse_accept_language("fr-FR;q=0.4, zh_cn;q=0.9") == "zh-CN"
    assert parse_accept_language("*;q=0.5") is None

    # Overseas user in us region can still prefer Chinese UI and English content!
    ctx = resolve_request_locale_context(
        accept_language="en-US,en;q=0.9",
        x_timezone="America/Los_Angeles",
        x_content_locale="en-US",
        user_ui_locale="zh-CN",
        user_curriculum="us-ccss",
        region="us",
    )
    assert ctx.deployment_region == "us"
    assert ctx.ui_locale == "zh-CN"
    assert ctx.response_locale == "zh-CN"
    assert ctx.content_locale == "en-US"
    assert ctx.timezone == "America/Los_Angeles"
    assert ctx.curriculum == "us-ccss"
    assert ctx.explicit is True


def test_invoke_json_component_attaches_language_note_without_mutating_system_prompt():
    defs = base_definitions()
    with use_definitions(defs):
        spec = COMPONENTS.get("companion.intent")
        original_system = spec.prompt.text
        client = _CapturingOpenAIClient('{"intent": "unclear"}')
        ctx = resolve_request_locale_context(
            accept_language="en-US",
            user_curriculum="ib",
            region="us",
        )
        runtime_settings = SimpleNamespace(
            ai_model_overrides="",
            agent_model_enabled=True,
            dashscope_api_key="sk-test",
            agent_model_timeout_seconds=10,
        )
        with use_locale_context(ctx):
            invoke_json_component(
                spec=spec,
                user="How do I factor x^2 - 9?",
                client=client,
                settings_obj=runtime_settings,
            )

        sent_messages = client.captured_kwargs[0]["messages"]
        assert sent_messages[0]["role"] == "system"
        # System prompt must remain byte-for-byte identical to preserve KV cache!
        assert sent_messages[0]["content"] == original_system
        assert sent_messages[1]["role"] == "user"
        assert "How do I factor x^2 - 9?" in sent_messages[1]["content"]
        assert "en-US" in sent_messages[1]["content"]
        assert "Curriculum context: ib" in sent_messages[1]["content"]


def test_attach_language_note_handles_multimodal_list_without_mutating_input():
    original = [
        {"type": "text", "text": "Solve this"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    ctx = resolve_request_locale_context(accept_language="en-US", region="us")
    note = build_language_note(ctx, kind="content")
    attached = attach_language_note(original, note)

    assert len(original) == 2
    assert len(attached) == 3
    assert attached[-1]["type"] == "text"
    assert "en-US" in attached[-1]["text"]


def test_calendar_local_day_respects_active_timezone():
    # 2026-12-14 02:30 UTC is Dec 14 in Shanghai (+8) but still Dec 13 in Los Angeles (-8).
    moment = datetime(2026, 12, 14, 2, 30, tzinfo=timezone.utc)
    assert str(local_day(moment, tz_name="Asia/Shanghai")) == "2026-12-14"
    assert str(local_day(moment, tz_name="America/Los_Angeles")) == "2026-12-13"

    ctx_la = resolve_request_locale_context(x_timezone="America/Los_Angeles", region="us")
    with use_locale_context(ctx_la):
        assert str(local_day(moment)) == "2026-12-13"


def test_render_email_code_supports_zh_and_en():
    zh_subject, zh_body = render_email_code("123456", locale="zh-CN")
    assert "验证码" in zh_subject
    assert "123456" in zh_body

    en_subject, en_body = render_email_code("654321", locale="en-US")
    assert "Verification Code" in en_subject
    assert "654321" in en_body

    ctx_en = resolve_request_locale_context(accept_language="en-US", region="us")
    with use_locale_context(ctx_en):
        ctx_subject, _ = render_email_code("999999")
        assert "Verification Code" in ctx_subject


def test_user_and_ward_orm_models_expose_nullable_i18n_columns():
    assert "ui_locale" in User.__table__.columns
    assert "timezone" in User.__table__.columns
    assert "curriculum" in Ward.__table__.columns
    assert User.__table__.columns["ui_locale"].nullable is True
    assert User.__table__.columns["timezone"].nullable is True
    assert Ward.__table__.columns["curriculum"].nullable is True
