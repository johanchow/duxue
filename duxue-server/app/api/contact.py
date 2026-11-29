"""Canonical lookup keys for verified Guardian contacts."""
import re

from fastapi import HTTPException

from app.api.schemas import ContactRequest


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 255 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(422, "invalid email")
    return email


def contact(body: ContactRequest) -> tuple[str, str]:
    if body.email is not None:
        return "email", normalize_email(body.email)
    match = re.fullmatch(r"(?:\+86)?(1[3-9][0-9]{9})", body.phone.strip())
    if not match:
        raise HTTPException(422, "invalid phone")
    return "phone", "+86" + match[1]
