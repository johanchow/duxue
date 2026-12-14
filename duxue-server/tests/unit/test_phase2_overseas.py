from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.api.v1.identity import _sms_enabled
from app.application.capabilities.shared_tools.image_tools import (
    _resolve_image_provider_config,
)
from app.bootstrap.settings import Settings
from app.infrastructure.ai.aliyun_tts import (
    AliyunSpeechSynthesizer,
    SpeechSynthesisError,
)
from app.infrastructure.messaging import captcha


def test_turnstile_captcha_verify_success_failure_and_timeout(monkeypatch):
    monkeypatch.setenv("CAPTCHA_PROVIDER", "turnstile")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "0x4-secret")
    assert captcha.active_provider() == "turnstile"

    ok_resp = MagicMock(status_code=200)
    ok_resp.json.return_value = {"success": True}
    with patch("app.infrastructure.messaging.captcha.httpx.post", return_value=ok_resp) as mock_post:
        assert captcha.verify("web", "tok-ok") is True
        assert mock_post.call_args.kwargs["data"] == {"secret": "0x4-secret", "response": "tok-ok"}

    fail_resp = MagicMock(status_code=200)
    fail_resp.json.return_value = {"success": False, "error-codes": ["invalid-input-response"]}
    with patch("app.infrastructure.messaging.captcha.httpx.post", return_value=fail_resp):
        assert captcha.verify("web", "tok-bad") is False

    with patch("app.infrastructure.messaging.captcha.httpx.post", side_effect=RuntimeError("timeout")):
        assert captcha.verify("web", "tok-timeout") is False

    assert captcha.verify("web", "   ") is False


def test_captcha_provider_requires_explicit_env_var(monkeypatch):
    monkeypatch.delenv("CAPTCHA_PROVIDER", raising=False)
    monkeypatch.setenv("DEPLOY_REGION", "us")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "0x4-secret")
    assert captcha.active_provider() == ""
    with pytest.raises(ValueError, match="CAPTCHA_PROVIDER"):
        captcha.verify("web", "tok")

    monkeypatch.setenv("CAPTCHA_PROVIDER", "aliyun")
    assert captcha.active_provider() == "aliyun"


def test_sms_enabled_is_controlled_explicitly_by_sms_provider(monkeypatch):
    monkeypatch.delenv("SMS_PROVIDER", raising=False)
    monkeypatch.setenv("DEPLOY_REGION", "cn")
    assert _sms_enabled() is False

    monkeypatch.setenv("SMS_PROVIDER", "pnvs")
    assert _sms_enabled() is True

    monkeypatch.setenv("SMS_PROVIDER", "disabled")
    assert _sms_enabled() is False


def test_image_provider_does_not_misconstruct_dashscope_url_for_overseas(monkeypatch):
    monkeypatch.delenv("IMAGE_GENERATION_API_URL", raising=False)
    monkeypatch.delenv("IMAGE_GENERATION_API_KEY", raising=False)
    monkeypatch.delenv("VLM_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("IMAGE_PROVIDER", raising=False)
    monkeypatch.setenv("VLM_API_BASE_URL", "https://openrouter.ai/api/v1")

    url, key, _, is_native = _resolve_image_provider_config()
    assert url == ""
    assert key == ""
    assert is_native is False

    monkeypatch.setenv("IMAGE_PROVIDER", "disabled")
    monkeypatch.setenv("VLM_API_KEY", "sk-cn")
    url2, key2, _, _ = _resolve_image_provider_config()
    assert url2 == ""
    assert key2 == ""


def test_aliyun_tts_degrades_cleanly_without_oss_credentials(monkeypatch):
    monkeypatch.delenv("TTS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("TTS_ACCESS_KEY_SECRET", raising=False)
    synth = AliyunSpeechSynthesizer(appkey="", access_key_id="", access_key_secret="")
    with pytest.raises(SpeechSynthesisError) as exc:
        synth.synthesize(text="hello", locale="en-US", rate=1.0)
    assert exc.value.code == "not_configured"


def test_settings_accepts_us_production_rds_postgres_with_s3_and_bedrock():
    cfg = Settings(
        database_url="postgresql+psycopg://postgres:secret@duxue-us.ch84uecgegfh.us-west-2.rds.amazonaws.com:5432/postgres",
        secret_key="prod-secret",
        redis_url="redis://127.0.0.1:6379/0",
        app_env="production",
        deploy_region="us",
        storage_backend="s3",
        s3_region="us-west-2",
        s3_bucket="duxue-us-objects",
        s3_camera_bucket="duxue-us-camera",
        dashscope_api_key="",
        bedrock_enabled=True,
        bedrock_region="us-west-2",
        default_ai_provider="bedrock",
    )
    assert cfg.deploy_region == "us"
    assert cfg.default_ai_provider == "bedrock"
    assert cfg.storage_backend == "s3"
