from __future__ import annotations

from dataclasses import dataclass
from string import hexdigits

from fastapi import Depends, Header, HTTPException, Request, Response
from opentelemetry import trace
from sqlalchemy.orm import Session

from app.infrastructure.persistence.database import get_db
from app.infrastructure.persistence.models import Device, Guardian, GuardianWard, Ward, WardCredential
from app.infrastructure.security.tokens import decode_access_token, token_hash


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    return authorization.split(" ", 1)[1]


def guardian_principal_for_token(token: str, db: Session) -> Principal:
    try:
        claims = decode_access_token(token)
    except ValueError:
        raise HTTPException(401, "invalid or expired access token")
    guardian = db.get(Guardian, claims.get("sub"))
    if guardian is None or claims.get("role") not in {"admin", "guardian"}:
        raise HTTPException(401, "guardian login required")
    return Principal(guardian.id, guardian.role)


def current_guardian(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> Principal:
    return guardian_principal_for_token(_bearer(authorization), db)


def owned_ward(db: Session, guardian_id: str, ward_id: str) -> Ward:
    """Single source of truth for guardian -> ward ownership checks."""
    ward = (
        db.query(Ward)
        .join(GuardianWard, GuardianWard.ward_id == Ward.id)
        .filter(Ward.id == ward_id, GuardianWard.guardian_id == guardian_id)
        .one_or_none()
    )
    if ward is None:
        raise HTTPException(404, "ward not found")
    return ward


def require_owned_ward(
    ward_id: str,
    principal: Principal = Depends(current_guardian),
    db: Session = Depends(get_db),
) -> Ward:
    """FastAPI dependency enforcing guardian ownership of path `ward_id`."""
    return owned_ward(db, principal.user_id, ward_id)

def current_ward(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> Principal:
    try:
        claims = decode_access_token(_bearer(authorization))
    except ValueError:
        raise HTTPException(401, "invalid or expired access token")
    credential = db.get(WardCredential, claims.get("sub"))
    if claims.get("role") != "ward" or db.get(Ward, claims.get("sub")) is None:
        raise HTTPException(403, "ward login required")
    if credential is None or claims.get("ward_session_version", 0) != credential.session_version:
        raise HTTPException(401, "ward session has been replaced")
    return Principal(claims["sub"], "ward")


def current_guardian_or_ward(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> Principal:
    token = _bearer(authorization)
    try:
        claims = decode_access_token(token)
    except ValueError:
        raise HTTPException(401, "invalid or expired access token")
    if claims.get("role") == "ward" and db.get(Ward, claims.get("sub")) is not None:
        credential = db.get(WardCredential, claims["sub"])
        if credential is None or claims.get("ward_session_version", 0) != credential.session_version:
            raise HTTPException(401, "ward session has been replaced")
        return Principal(claims["sub"], "ward")
    return guardian_principal_for_token(token, db)


def current_device(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> Device:
    digest = token_hash(_bearer(authorization))
    device = db.query(Device).filter(Device.device_token_hash == digest).one_or_none()
    if device is None:
        raise HTTPException(401, "invalid device token")
    return device


def expose_turn_trace(request: Request, response: Response) -> None:
    span = trace.get_current_span()
    turn_id = request.headers.get("X-Duxue-Turn-Id", "")
    if len(turn_id) == 32 and all(char in hexdigits for char in turn_id):
        span.set_attribute("app.conversation.turn_id", turn_id.lower())
    context = span.get_span_context()
    if context.is_valid and context.trace_flags.sampled:
        trace_hex = format(context.trace_id, "032x")
        span_hex = format(context.span_id, "016x")
        response.headers["X-Duxue-Trace-Id"] = trace_hex
        response.headers["X-Duxue-Traceparent"] = f"00-{trace_hex}-{span_hex}-01"
