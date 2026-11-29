"""Guardian SMS verification through Aliyun PNVS."""
import os

from alibabacloud_dypnsapi20170525 import models
from alibabacloud_dypnsapi20170525.client import Client
from alibabacloud_tea_openapi.models import Config


def _client():
    return Client(Config(
        access_key_id=os.environ["PNVS_ACCESS_KEY_ID"],
        access_key_secret=os.environ["PNVS_ACCESS_KEY_SECRET"],
        endpoint="dypnsapi.aliyuncs.com",
        connect_timeout=3000,
        read_timeout=5000,
    ))


def send(phone: str) -> None:
    request = models.SendSmsVerifyCodeRequest(
        country_code="86", phone_number=phone[3:], code_length=6, code_type=1, return_verify_code=False,
        valid_time=600, interval=60, duplicate_policy=1,
        sign_name=os.environ["PNVS_SIGN_NAME"],
        template_code=os.environ["PNVS_TEMPLATE_CODE"],
        template_param='{"code":"##code##","min":"10"}',
    )
    result = _client().send_sms_verify_code(request).body
    if not result.success or result.code != "OK":
        raise RuntimeError("SMS delivery failed")


def verify(phone: str, code: str) -> bool:
    result = _client().check_sms_verify_code(models.CheckSmsVerifyCodeRequest(
        country_code="86", phone_number=phone[3:], verify_code=code,
    )).body
    if not result.success or result.code != "OK":
        raise RuntimeError("SMS verification unavailable")
    return result.model is not None and result.model.verify_result == "PASS"
