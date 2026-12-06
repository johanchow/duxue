"""Server-side verification for Guardian email and SMS challenges."""
import os
from functools import lru_cache

from alibabacloud_captcha20230305.client import Client
from alibabacloud_captcha20230305.models import VerifyIntelligentCaptchaRequest
from alibabacloud_tea_openapi.models import Config


@lru_cache(maxsize=1)
def _client() -> Client:
    return Client(Config(
        access_key_id=os.environ["CAPTCHA_ACCESS_KEY_ID"],
        access_key_secret=os.environ["CAPTCHA_ACCESS_KEY_SECRET"],
        endpoint="captcha.cn-shanghai.aliyuncs.com",
        connect_timeout=2000,
        read_timeout=3000,
    ))


def verify(scene: str, token: str) -> bool:
    name = {"web": "CAPTCHA_WEB_SCENE_ID", "app": "CAPTCHA_APP_SCENE_ID"}[scene]
    request = VerifyIntelligentCaptchaRequest(
        scene_id=os.environ[name], captcha_verify_param=token,
    )
    result = _client().verify_intelligent_captcha(request).body
    # T002 is the vendor's overload pass-through and T005 is test mode.
    return bool(
        result.success and result.result and result.result.verify_result is True
        and result.result.verify_code == "T001"
    )
