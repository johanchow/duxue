from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest

from app.infrastructure.persistence.models import EmailAuthChallenge, Guardian, now


@pytest.fixture(autouse=True)
def captcha_verifier():
    with patch("app.api.v1.identity.captcha.verify", return_value=True) as verifier:
        yield verifier


def _proof(contact, scene="web", token="test-captcha-proof"):
    return {**contact, "captcha_scene": scene, "captcha_token": token}


def _send(client, mail, email="parent@example.com"):
    response = client.post("/auth/email-code/send", json=_proof({"email": email}))
    assert response.status_code == 202, response.text
    assert "code" not in response.text.lower()
    assert len(mail.call_args_list) > 0
    return mail.call_args.kwargs["code"]


def test_registration_and_login_require_single_use_email_code(client, db):
    with patch("app.api.v1.identity.send_email_code") as mail:
        code = _send(client, mail)
        assert client.post("/auth/register", json={"name": "Parent", "email": "parent@example.com", "code": "000000"}).status_code == 400
        registered = client.post("/auth/register", json={"name": "Parent", "email": "PARENT@example.com", "code": code})
        assert registered.status_code == 201, registered.text
        assert registered.json()["access_token"]
        assert db.query(Guardian).count() == 1
        assert client.post("/auth/login", json={"email": "parent@example.com", "code": code}).status_code == 400

        db.query(EmailAuthChallenge).order_by(EmailAuthChallenge.created_at.desc()).first().created_at = now() - timedelta(seconds=61)
        db.commit()
        next_code = _send(client, mail)
        logged_in = client.post("/auth/login", json={"email": "parent@example.com", "code": next_code})
        assert logged_in.status_code == 200, logged_in.text
        refresh = {"refresh_token": logged_in.json()["refresh_token"]}
        assert client.post("/auth/logout", json=refresh).status_code == 204
        assert client.post("/auth/logout", json=refresh).status_code == 204
        assert client.post("/auth/refresh", json=refresh).status_code == 401
        assert client.post("/auth/login", json={"email": "parent@example.com", "code": next_code}).status_code == 400


def test_unknown_guardian_login_returns_404_and_code_can_register(client, db):
    with patch("app.api.v1.identity.send_email_code") as mail:
        code = _send(client, mail, "new@example.com")
        login = client.post("/auth/login", json={"email": "new@example.com", "code": code})
        assert login.status_code == 404
        assert login.json() == {"detail": "account not found"}
        assert db.query(Guardian).count() == 0

        registered = client.post("/auth/register", json={"name": "Parent", "email": "new@example.com", "code": code})
        assert registered.status_code == 201, registered.text


def test_expired_code_and_password_cannot_authenticate(client, db):
    with patch("app.api.v1.identity.send_email_code") as mail:
        code = _send(client, mail)
        challenge = db.query(EmailAuthChallenge).one()
        challenge.expires_at = now() - timedelta(seconds=1)
        db.commit()
        assert client.post("/auth/register", json={"name": "Parent", "email": "parent@example.com", "code": code}).status_code == 400
        assert client.post("/auth/register", json={"name": "Parent", "email": "parent@example.com", "password": "password123"}).status_code == 422
        assert client.post("/auth/login", json={"email": "parent@example.com", "password": "password123"}).status_code == 422
        assert db.query(Guardian).count() == 0


def test_send_failure_does_not_leave_usable_code(client, db):
    with patch("app.api.v1.identity.send_email_code", side_effect=OSError("smtp unavailable")):
        response = client.post("/auth/email-code/send", json=_proof({"email": "parent@example.com"}))
        assert response.status_code == 503
        assert "smtp unavailable" not in response.text
        assert db.query(EmailAuthChallenge).count() == 0


def test_resend_invalidates_old_code_and_limits_attempts(client, db):
    with patch("app.api.v1.identity.send_email_code") as mail:
        old_code = _send(client, mail)
        assert client.post("/auth/email-code/send", json=_proof({"email": "parent@example.com"})).status_code == 429
        db.query(EmailAuthChallenge).one().created_at = now() - timedelta(seconds=61)
        db.commit()
        new_code = _send(client, mail)
        assert client.post("/auth/register", json={"name": "Parent", "email": "parent@example.com", "code": old_code}).status_code == 400
        wrong_code = next(code for code in ("111111", "222222", "333333") if code not in {old_code, new_code})
        for _ in range(4):
            assert client.post("/auth/register", json={"name": "Parent", "email": "parent@example.com", "code": wrong_code}).status_code == 400
        assert client.post("/auth/register", json={"name": "Parent", "email": "parent@example.com", "code": new_code}).status_code == 400
        assert db.query(Guardian).count() == 0


def test_hourly_email_limit_applies_after_cooldown(client, db):
    with patch("app.api.v1.identity.send_email_code") as mail:
        for _ in range(5):
            _send(client, mail)
            db.query(EmailAuthChallenge).order_by(EmailAuthChallenge.created_at.desc()).first().created_at = now() - timedelta(seconds=61)
            db.commit()
        rejected = client.post("/auth/email-code/send", json=_proof({"email": "parent@example.com"}))
        assert rejected.status_code == 429
        assert mail.call_count == 5


def test_verification_failures_are_limited_across_challenges(client):
    for _ in range(20):
        response = client.post("/auth/login", json={"email": "unknown@example.com", "code": "123456"})
        assert response.status_code == 400
    assert client.post("/auth/login", json={"email": "unknown@example.com", "code": "123456"}).status_code == 429


@pytest.mark.usefixtures("enable_pnvs")
def test_phone_registration_binding_and_addressed_invitation(client, db):
    phone = {"phone": "13800138000"}
    proof = {**phone, "code": "123456"}
    with patch("app.api.v1.identity.pnvs.send") as sms, patch(
        "app.api.v1.identity.pnvs.verify", return_value=True
    ) as verify, patch("app.api.v1.identity.send_email_code") as mail:
        assert client.post("/auth/sms-code/send", json=_proof(phone, "app")).status_code == 202
        sms.assert_called_once_with("+8613800138000")
        assert client.post("/auth/sms-code/send", json=_proof(phone, "app")).status_code == 429
        assert client.post("/auth/login", json=proof).status_code == 404
        registered = client.post("/auth/register", json={**proof, "name": "Parent"})
        assert registered.status_code == 201, registered.text
        verify.assert_called_once_with("+8613800138000", "123456")
        assert client.post("/auth/login", json=proof).status_code == 400
        account = db.query(Guardian).one()
        assert account.email is None and account.phone == "+8613800138000"
        headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
        assert client.get("/wards", headers=headers).json() == []
        email = "second@example.com"
        code = _send(client, mail, email)
        assert client.post("/auth/contact/bind", headers=headers, json={"email": email, "code": code}).status_code == 204
        db.refresh(account)
        assert account.email == email and db.query(Guardian).count() == 1
        owner = "owner@example.com"
        owner_token = client.post("/auth/register", json={"email": owner, "code": _send(client, mail, owner), "name": "Owner"}).json()["access_token"]
        owner_headers = {"Authorization": "Bearer " + owner_token}
        ward = client.post("/wards", headers=owner_headers, json={"display_name": "Child", "grade_stage": "primary"}).json()
        invite = client.post(f"/wards/{ward['id']}/guardian-invites", headers=owner_headers, json=phone).json()
        path = f"/guardian-invites/{invite['id']}/accept"
        assert client.post(path, headers=owner_headers).status_code == 404
        assert client.get("/guardian-members", headers=headers).json()["incoming"][0]["phone"] == account.phone
        assert client.post(path, headers=headers).status_code == 204
        assert client.get("/wards", headers=headers).json()[0]["id"] == ward["id"]
        db.query(EmailAuthChallenge).filter_by(email=account.phone).one().created_at = now() - timedelta(seconds=61)
        db.commit()
        assert client.post("/auth/sms-code/send", json=_proof(phone, "app")).status_code == 202
        assert client.post("/auth/contact/bind", headers=owner_headers, json=proof).status_code == 409


@pytest.mark.usefixtures("enable_pnvs")
def test_phone_requires_exactly_one_identifier_and_live_verification(client, db):
    phone = {"phone": "13900139000"}
    proof = {**phone, "code": "654321"}
    assert client.post("/auth/login", json={**proof, "email": "other@example.com"}).status_code == 422
    assert client.post("/auth/sms-code/send", json=_proof({"phone": "123"}, "app")).status_code == 422
    with patch("app.api.v1.identity.pnvs.send", side_effect=OSError):
        assert client.post("/auth/sms-code/send", json=_proof(phone, "app")).status_code == 503
        assert db.query(EmailAuthChallenge).count() == 0
    with patch("app.api.v1.identity.pnvs.send"):
        assert client.post("/auth/sms-code/send", json=_proof(phone, "app")).status_code == 202
    with patch("app.api.v1.identity.pnvs.verify", side_effect=OSError):
        assert client.post("/auth/login", json=proof).status_code == 503
    with patch("app.api.v1.identity.pnvs.verify", return_value=False) as verify:
        for _ in range(6):
            assert client.post("/auth/register", json={**proof, "name": "Parent"}).status_code == 400
        assert verify.call_count == 5
    assert db.query(Guardian).count() == 0


@pytest.mark.usefixtures("enable_pnvs")
@pytest.mark.parametrize(
    ("path", "contact", "scene", "sender"),
    [
        ("/auth/email-code/send", {"email": "new@example.com"}, "web", "send_email_code"),
        ("/auth/sms-code/send", {"phone": "13800138000"}, "app", "pnvs.send"),
    ],
)
def test_captcha_rejection_precedes_delivery(client, db, captcha_verifier, path, contact, scene, sender):
    with patch("app.api.v1.identity." + sender) as deliver:
        assert client.post(path, json=contact).status_code == 422
        assert client.post(path, json=_proof(contact, "unknown")).status_code == 422
        captcha_verifier.assert_not_called()
        captcha_verifier.return_value = False
        assert client.post(path, json=_proof(contact, scene, "invalid")).status_code == 403
        captcha_verifier.assert_called_once_with(scene, "invalid")
        captcha_verifier.side_effect = TimeoutError
        assert client.post(path, json=_proof(contact, scene)).status_code == 503
        deliver.assert_not_called()
        assert db.query(EmailAuthChallenge).count() == 0
