from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from fastapi import HTTPException, Request
from sqlalchemy.orm import sessionmaker

from app.api.schemas import CaptchaProof, RegisterRequest
from app.api.v1.identity import _send, register
from app.infrastructure.persistence.models import Guardian
from tests.integration.test_gateway_postgres import (  # noqa: F401
    migrated_engine,
    postgres_url,
)


@pytest.mark.usefixtures("enable_pnvs")
def test_concurrent_phone_registration_redeems_code_once(
    migrated_engine,  # noqa: F811 - imported pytest fixture
):
    sessions = sessionmaker(bind=migrated_engine)
    request = Request({"type": "http", "client": ("127.0.0.1", 1234)})
    body = RegisterRequest(phone="13800138000", name="Parent", code="123456")
    start = Barrier(2)

    def redeem(_):
        with sessions() as db:
            start.wait(timeout=10)
            try:
                register(body, request, db)
            except HTTPException as error:
                return error.status_code
            return 201

    with sessions() as db, patch("app.api.v1.identity.pnvs.send"), patch(
        "app.api.v1.identity.captcha.verify", return_value=True
    ) as captcha:
        proof = CaptchaProof(captcha_scene="web", captcha_token="test-proof")
        _send("+8613800138000", proof, request, db)
        captcha.assert_called_once_with("web", "test-proof")
    with patch("app.api.v1.identity.pnvs.verify", return_value=True) as verify:
        with ThreadPoolExecutor(max_workers=2) as workers:
            assert sorted(workers.map(redeem, range(2))) == [201, 400]
        verify.assert_called_once()
    with sessions() as db:
        assert db.query(Guardian).filter_by(phone="+8613800138000").count() == 1
