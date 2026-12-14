from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.infrastructure.messaging import captcha


@pytest.mark.parametrize(
    ("vendor_code", "vendor_pass", "expected"),
    [
        ("T001", True, True),
        ("F008", False, False),
        ("F001", False, False),
        ("T002", True, False),
        ("T005", True, False),
    ],
)
def test_only_verified_formal_captcha_is_accepted(monkeypatch, vendor_code, vendor_pass, expected):
    result = SimpleNamespace(verify_result=vendor_pass, verify_code=vendor_code)
    client = Mock()
    client.verify_intelligent_captcha.return_value.body = SimpleNamespace(success=True, result=result)
    monkeypatch.setattr(captcha, "_client", lambda: client)
    monkeypatch.setenv("CAPTCHA_PROVIDER", "aliyun")
    monkeypatch.setenv("CAPTCHA_APP_SCENE_ID", "configured-app-scene")

    assert captcha.verify("app", "opaque-proof") is expected

    request = client.verify_intelligent_captcha.call_args.args[0]
    assert request.scene_id == "configured-app-scene"
    assert request.captcha_verify_param == "opaque-proof"
