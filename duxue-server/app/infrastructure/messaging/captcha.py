"""Server-side verification for Guardian email and SMS challenges.

Supports Aliyun Captcha 2.0 (``CAPTCHA_PROVIDER=aliyun``, default for CN) and
Cloudflare Turnstile (``CAPTCHA_PROVIDER=turnstile``, default for overseas when
``TURNSTILE_SECRET_KEY`` is configured).
"""
from __future__ import annotations

import os
from functools import lru_cache

import httpx

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def active_provider() -> str:
    explicit = os.getenv("CAPTCHA_PROVIDER", "").strip().lower()
    if explicit:
        return explicit
    region = os.getenv("DEPLOY_REGION", "cn").strip().lower() or "cn"
    if region != "cn" and os.getenv("TURNSTILE_SECRET_KEY", "").strip():
        return "turnstile"
    return "aliyun"


@lru_cache(maxsize=1)
def _aliyun_client():
    from alibabacloud_captcha20230305.client import Client
    from alibabacloud_tea_openapi.models import Config

    return Client(Config(
        access_key_id=os.environ["CAPTCHA_ACCESS_KEY_ID"],
        access_key_secret=os.environ["CAPTCHA_ACCESS_KEY_SECRET"],
        endpoint=os.getenv("CAPTCHA_ALIYUN_ENDPOINT", "captcha.cn-shanghai.aliyuncs.com"),
        connect_timeout=2000,
        read_timeout=3000,
    ))


def _verify_aliyun(scene: str, token: str) -> bool:
    from alibabacloud_captcha20230305.models import VerifyIntelligentCaptchaRequest

    name = {"web": "CAPTCHA_WEB_SCENE_ID", "app": "CAPTCHA_APP_SCENE_ID"}[scene]
    request = VerifyIntelligentCaptchaRequest(
        scene_id=os.environ[name], captcha_verify_param=token,
    )
    result = _aliyun_client().verify_intelligent_captcha(request).body
    # T002 is the vendor's overload pass-through and T005 is test mode.
    return bool(
        result.success and result.result and result.result.verify_result is True
        and result.result.verify_code == "T001"
    )


def _verify_turnstile(token: str) -> bool:
    secret = os.getenv("TURNSTILE_SECRET_KEY", "").strip()
    if not secret or not token or not token.strip():
        return False
    verify_url = os.getenv("TURNSTILE_VERIFY_URL", TURNSTILE_VERIFY_URL).strip() or TURNSTILE_VERIFY_URL
    try:
        response = httpx.post(
            verify_url,
            data={"secret": secret, "response": token.strip()},
            timeout=5.0,
            trust_env=False,
        )
        if response.status_code != 200:
            return False
        payload = response.json()
        return bool(isinstance(payload, dict) and payload.get("success") is True)
    except Exception:  # noqa: BLE001
        return False


def verify(scene: str, token: str) -> bool:
    provider = active_provider()
    if provider == "turnstile":
        return _verify_turnstile(token)
    if provider == "aliyun":
        return _verify_aliyun(scene, token)
    raise ValueError(f"Unsupported CAPTCHA_PROVIDER: {provider}")
