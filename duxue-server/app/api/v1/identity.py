from .common import *
from .common import _tokens, _ward_tokens
import hashlib
import hmac
from app.api.contact import contact, normalize_email

from sqlalchemy import text

from app.infrastructure.messaging.email import send_email_code
from app.api.schemas import CaptchaProof, SmsCodeRequest
from app.infrastructure.messaging import captcha, pnvs
from .guardian_members import require_ward_creator

router = APIRouter(tags=["identity"])

@router.post("/wards/{ward_id}/login-invite", status_code=201)
def ward_login_invite(ward_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    owned_ward(db, principal.user_id, ward_id)
    code = None
    for _ in range(10):
        candidate = f"{secrets.randbelow(1_000_000):06d}"
        if db.query(WardInvite).filter_by(code=candidate).one_or_none() is None:
            code = candidate
            break
    if code is None:
        raise HTTPException(503, "unable to generate a binding code")
    row = WardInvite(ward_id=ward_id, code=code, expires_at=now() + timedelta(minutes=10))
    db.add(row); db.commit()
    return {"ward_id": ward_id, "invite_code": code, "expires_at": row.expires_at}

@router.post("/ward-auth/bind")
def ward_bind(body: WardBindRequest, db: Session = Depends(get_db)):
    invite = db.query(WardInvite).filter(WardInvite.code == body.invite_code.upper(), WardInvite.consumed_at.is_(None)).one_or_none()
    if invite is None or invite.expires_at.replace(tzinfo=timezone.utc) < now():
        raise HTTPException(400, "invite code is invalid or expired")
    credential = db.get(WardCredential, invite.ward_id)
    if credential is None:
        credential = WardCredential(ward_id=invite.ward_id); db.add(credential)
        db.flush()
    else:
        credential.session_version += 1
    db.query(WardRefreshToken).filter(
        WardRefreshToken.ward_id == invite.ward_id,
        WardRefreshToken.revoked.is_(False),
    ).update({WardRefreshToken.revoked: True}, synchronize_session=False)
    invite.consumed_at = now()
    token_pair = _ward_tokens(db, credential)
    return {"ward_id": invite.ward_id, **token_pair.model_dump()}

@router.get("/ward/profile")
def ward_profile(principal: Principal = Depends(current_ward), db: Session = Depends(get_db)):
    ward = db.get(Ward, principal.user_id)
    guardians = db.query(Guardian).join(GuardianWard, GuardianWard.guardian_id == Guardian.id).filter(GuardianWard.ward_id == principal.user_id).order_by(Guardian.name).all()
    return {"id": ward.id, "display_name": ward.display_name, "guardians": [{"id": guardian.id, "name": guardian.name} for guardian in guardians]}


def _code_hash(email: str, code: str) -> str:
    return hmac.new(settings.secret_key.encode(), f"email-code:{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _contact_lock(db: Session, email: str) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        key = int.from_bytes(hashlib.sha256(email.encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def _ip_hash(request: Request) -> str:
    # Use the socket peer, never an untrusted X-Forwarded-For header.
    host = request.client.host if request.client else "unknown"
    return hmac.new(settings.secret_key.encode(), host.encode(), hashlib.sha256).hexdigest()


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


@router.post("/auth/email-code/send", status_code=202)
def send_code(body: EmailCodeRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    email = normalize_email(body.email)
    return _send(email, body, request, db)


@router.post("/auth/sms-code/send", status_code=202)
def send_sms(body: SmsCodeRequest, request: Request, db: Session = Depends(get_db)):
    kind, value = contact(body)
    if kind != "phone":
        raise HTTPException(422, "phone required")
    return _send(value, body, request, db)


def _sms_enabled() -> bool:
    import os

    provider = os.getenv("SMS_PROVIDER", "").strip().lower()
    if provider in {"disabled", "none", "off", "false"}:
        return False
    if provider:
        return True
    region = os.getenv("DEPLOY_REGION", "cn").strip().lower() or "cn"
    return region == "cn"


def _send(value: str, proof: CaptchaProof, request: Request, db: Session):
    if "@" not in value and not _sms_enabled():
        raise HTTPException(400, "当前区域仅支持邮箱验证码登录")
    current = now()
    ip_hash = _ip_hash(request)
    try:
        _contact_lock(db, ip_hash)
        _contact_lock(db, value)
        db.query(EmailAuthChallenge).filter(EmailAuthChallenge.created_at < current - timedelta(days=1)).delete(synchronize_session=False)
        latest = db.query(EmailAuthChallenge).filter_by(email=value).order_by(EmailAuthChallenge.created_at.desc()).first()
        if latest and _utc(latest.created_at) > current - timedelta(seconds=60):
            raise HTTPException(429, "请稍后再获取验证码")
        contact_count = db.query(EmailAuthChallenge).filter(EmailAuthChallenge.email == value, EmailAuthChallenge.created_at >= current - timedelta(hours=1)).count()
        ip_count = db.query(EmailAuthChallenge).filter(EmailAuthChallenge.request_ip_hash == ip_hash, EmailAuthChallenge.created_at >= current - timedelta(hours=1)).count()
        if contact_count >= 5 or ip_count >= 20:
            raise HTTPException(429, "验证码请求过于频繁，请稍后再试")
        try:
            passed = captcha.verify(proof.captcha_scene, proof.captcha_token)
        except Exception:
            raise HTTPException(503, "人机验证服务暂不可用，请稍后重试") from None
        if not passed:
            raise HTTPException(403, "人机验证未通过，请重新验证")
        if latest and latest.consumed_at is None:
            latest.consumed_at = current
        code = f"{secrets.randbelow(1_000_000):06d}" if "@" in value else None
        db.add(EmailAuthChallenge(email=value, code_hash=_code_hash(value, code) if code else "pnvs", request_ip_hash=ip_hash, created_at=current, expires_at=current + timedelta(minutes=10), attempts=0))
        db.flush()
        if code is None:
            pnvs.send(value)
        else:
            send_email_code(recipient=value, code=code)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(503, "短信发送失败，请稍后重试" if "@" not in value else "邮件发送失败，请稍后重试") from None
    return {"message": "验证码已发送"}


def _verified_challenge(db: Session, value: str, code: str, request: Request) -> EmailAuthChallenge:
    _contact_lock(db, value)
    current = now()
    ip_hash = _ip_hash(request)
    db.query(EmailAuthFailure).filter(EmailAuthFailure.created_at < current - timedelta(days=1)).delete(synchronize_session=False)
    failed_contact = db.query(EmailAuthFailure).filter(EmailAuthFailure.email == value, EmailAuthFailure.created_at >= current - timedelta(hours=1)).count()
    failed_ip = db.query(EmailAuthFailure).filter(EmailAuthFailure.request_ip_hash == ip_hash, EmailAuthFailure.created_at >= current - timedelta(hours=1)).count()
    if failed_contact >= 20 or failed_ip >= 100:
        db.rollback()
        raise HTTPException(429, "验证码尝试过于频繁，请稍后重试")
    challenge = db.query(EmailAuthChallenge).filter(EmailAuthChallenge.email == value, EmailAuthChallenge.consumed_at.is_(None)).order_by(EmailAuthChallenge.created_at.desc()).with_for_update().first()
    if challenge is None or _utc(challenge.expires_at) <= current or challenge.attempts >= 5:
        db.add(EmailAuthFailure(email=value, request_ip_hash=ip_hash, created_at=current))
        db.commit()
        raise HTTPException(400, "验证码无效或已过期")
    if challenge.code_hash != "pnvs":
        valid = hmac.compare_digest(challenge.code_hash, _code_hash(value, code))
    else:
        try:
            valid = pnvs.verify(value, code)
            if valid:
                challenge.code_hash = _code_hash(value, code)
        except Exception:
            raise HTTPException(503, "短信验证服务暂不可用") from None
    if not valid:
        challenge.attempts += 1
        db.add(EmailAuthFailure(email=value, request_ip_hash=ip_hash, created_at=current))
        db.commit()
        raise HTTPException(400, "验证码无效或已过期")
    return challenge


@router.post("/auth/register", response_model=TokenPair, status_code=201)
def register(body: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> TokenPair:
    kind, value = contact(body)
    challenge = _verified_challenge(db, value, body.code, request)
    if db.query(Guardian).filter(getattr(Guardian, kind) == value).count():
        db.commit()
        raise HTTPException(409, f"{kind} already registered")
    challenge.consumed_at = now()
    user = User(type="guardian")
    db.add(user)
    db.flush()
    guardian = Guardian(id=user.id, name=body.name, **{kind: value}, role="admin")
    db.add(guardian)
    db.commit()
    return _tokens(db, guardian)


@router.post("/auth/login", response_model=TokenPair)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenPair:
    kind, value = contact(body)
    challenge = _verified_challenge(db, value, body.code, request)
    guardian = db.query(Guardian).filter(getattr(Guardian, kind) == value).one_or_none()
    if guardian is None:
        # Preserve verified proof for registration within the original expiry.
        db.commit()
        raise HTTPException(404, "account not found")
    challenge.consumed_at = now()
    db.commit()
    return _tokens(db, guardian)


@router.post("/auth/contact/bind", status_code=204)
def bind_contact(body: LoginRequest, request: Request, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    kind, value = contact(body)
    guardian = db.query(Guardian).filter_by(id=principal.user_id).with_for_update().one()
    if getattr(guardian, kind) not in (None, value):
        raise HTTPException(409, "该账号已绑定此类登录方式")
    challenge = _verified_challenge(db, value, body.code, request)
    if db.query(Guardian).filter(getattr(Guardian, kind) == value, Guardian.id != guardian.id).first():
        raise HTTPException(409, "该联系方式已绑定其他账号")
    challenge.consumed_at = now()
    setattr(guardian, kind, value)
    db.commit()
    return Response(status_code=204)


@router.post("/auth/refresh", response_model=TokenPair)
def refresh(body: RefreshRequest, db: Session = Depends(get_db)) -> TokenPair:
    row = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash(body.refresh_token)).one_or_none()
    expires = row.expires_at.replace(tzinfo=timezone.utc) if row and row.expires_at.tzinfo is None else (row.expires_at if row else None)
    if row is None or row.revoked or expires < now():
        raise HTTPException(401, "invalid or expired refresh token")
    guardian = db.get(Guardian, row.guardian_id)
    row.revoked = True
    db.commit()
    return _tokens(db, guardian)


@router.post("/auth/logout", status_code=204)
def logout_guardian(body: RefreshRequest, db: Session = Depends(get_db)):
    db.query(RefreshToken).filter_by(token_hash=token_hash(body.refresh_token)).update(
        {RefreshToken.revoked: True}, synchronize_session=False
    )
    db.commit()
    return Response(status_code=204)


@router.post("/ward-auth/refresh", response_model=TokenPair)
def refresh_ward(body: RefreshRequest, db: Session = Depends(get_db)) -> TokenPair:
    row = db.query(WardRefreshToken).filter(
        WardRefreshToken.token_hash == token_hash(body.refresh_token),
    ).one_or_none()
    expires = row.expires_at.replace(tzinfo=timezone.utc) if row and row.expires_at.tzinfo is None else (row.expires_at if row else None)
    credential = db.get(WardCredential, row.ward_id) if row else None
    if (
        row is None
        or row.revoked
        or expires < now()
        or credential is None
        or row.session_version != credential.session_version
    ):
        raise HTTPException(401, "invalid or expired refresh token")
    row.revoked = True
    db.commit()
    return _ward_tokens(db, credential)


@router.get("/wards", response_model=list[WardOut])
def list_wards(principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    return db.query(Ward).join(GuardianWard, GuardianWard.ward_id == Ward.id).filter(
        GuardianWard.guardian_id == principal.user_id,
    ).order_by(Ward.display_name).all()


@router.post("/wards", response_model=WardOut, status_code=201)
def create_ward(body: WardCreate, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    user = User(type="ward")
    db.add(user)
    db.flush()
    ward = Ward(id=user.id, owner_guardian_id=principal.user_id, **body.model_dump())
    db.add(ward)
    # PostgreSQL validates this FK immediately; persist user_wards before
    # adding guardian_ward_relations rather than relying on ORM insert order.
    db.flush()
    db.add(GuardianWard(guardian_id=principal.user_id, ward_id=user.id))
    db.commit()
    db.refresh(ward)
    return ward


@router.patch("/wards/{ward_id}", response_model=WardOut)
def patch_ward(ward_id: str, body: WardPatch, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    ward = owned_ward(db, principal.user_id, ward_id)
    changes = body.model_dump(exclude_unset=True)
    if "display_name" in changes:
        name = (changes["display_name"] or "").strip()
        if not 1 <= len(name) <= 100:
            raise HTTPException(422, "invalid ward display name")
        changes["display_name"] = name
    if "grade_stage" in changes and changes["grade_stage"] is None:
        raise HTTPException(422, "invalid grade stage")
    profile_id = changes.get("analysis_profile_id")
    if profile_id and db.query(AnalysisProfile).filter(
        AnalysisProfile.id == profile_id, AnalysisProfile.created_by == principal.user_id,
    ).count() == 0:
        raise HTTPException(404, "analysis profile not found")
    for key, value in changes.items():
        setattr(ward, key, value)
    if "analysis_profile_id" in changes:
        db.query(Report).filter(Report.ward_id == ward_id).update(
            {Report.profile_changed: True}, synchronize_session=False,
        )
    db.commit()
    db.refresh(ward)
    return ward


@router.delete("/wards/{ward_id}/data", status_code=204)
def delete_ward_data(ward_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    require_ward_creator(db, principal.user_id, ward_id)
    # Serialize erasure with in-flight frame commits before removing evidence.
    db.query(Device).filter_by(ward_id=ward_id).order_by(Device.id).with_for_update().all()
    from app.application.commands.erase_observation import erase_observation
    erase_observation(db, ward_id)
    # Stop derived/runtime state first.  The database deliberately uses NO
    # ACTION FKs, so erasure is explicit and cannot accidentally leave a
    # replayable summary or trace behind.
    thread_ids = [row[0] for row in db.query(ConversationThread.id).filter_by(ward_id=ward_id).all()]
    run_ids = [row[0] for row in db.query(AgentRun.id).filter(AgentRun.ward_id == ward_id).all()]
    if run_ids:
        db.query(AgentStreamEvent).filter(AgentStreamEvent.run_id.in_(run_ids)).delete(synchronize_session=False)
        db.query(AgentCheckpoint).filter(AgentCheckpoint.run_id.in_(run_ids)).delete(synchronize_session=False)
        db.query(AgentTrace).filter(AgentTrace.run_id.in_(run_ids)).delete(synchronize_session=False)
    if thread_ids:
        attachment_rows = db.query(CompanionMessage.attachment_refs).filter(
            CompanionMessage.thread_id.in_(thread_ids)
        ).all()
        for (refs,) in attachment_rows:
            for key in refs or []:
                storage.delete(key)
        db.query(AgentTrace).filter(AgentTrace.thread_id.in_(thread_ids)).delete(synchronize_session=False)
        db.query(CompanionMessage).filter(CompanionMessage.thread_id.in_(thread_ids)).delete(synchronize_session=False)
        db.query(CompanionCommand).filter(CompanionCommand.thread_id.in_(thread_ids)).delete(synchronize_session=False)
    db.query(AgentRun).filter(AgentRun.ward_id == ward_id).delete(synchronize_session=False)
    db.query(CompanionCommand).filter(CompanionCommand.ward_id == ward_id).delete(synchronize_session=False)
    db.query(ConversationThread).filter(ConversationThread.ward_id == ward_id).delete(synchronize_session=False)

    memory_ids = [row[0] for row in db.query(EpisodicMemory.id).filter_by(ward_id=ward_id).all()]
    signal_ids = [row[0] for row in db.query(DerivedSignal.id).filter_by(ward_id=ward_id).all()]
    if memory_ids:
        db.query(EpisodicMemoryEvent).filter(EpisodicMemoryEvent.episodic_memory_id.in_(memory_ids)).delete(synchronize_session=False)
    if signal_ids:
        db.query(DerivedSignalEvent).filter(DerivedSignalEvent.derived_signal_id.in_(signal_ids)).delete(synchronize_session=False)
    db.query(EpisodicMemory).filter(EpisodicMemory.ward_id == ward_id).delete(synchronize_session=False)
    db.query(DerivedSignal).filter(DerivedSignal.ward_id == ward_id).delete(synchronize_session=False)
    db.query(LongTermProfile).filter(LongTermProfile.ward_id == ward_id).delete(synchronize_session=False)
    db.query(LearningEvent).filter(LearningEvent.ward_id == ward_id).delete(synchronize_session=False)
    # Outbox has no Ward FK by design.  Its self-contained envelope is the
    # authoritative routing field for erasure before a worker can replay it.
    for event in db.query(OutboxEvent).all():
        if (event.payload or {}).get("ward_id") == ward_id:
            db.delete(event)

    frames = db.query(Frame).filter(Frame.ward_id == ward_id).all()
    for frame in frames:
        (camera_storage if frame.gateway_id else storage).delete(frame.oss_key)
    frame_ids = [frame.id for frame in frames]
    if frame_ids:
        db.query(FramePrediction).filter(FramePrediction.frame_id.in_(frame_ids)).delete(synchronize_session=False)
    db.query(BehaviorSegment).filter(BehaviorSegment.ward_id == ward_id).delete(synchronize_session=False)
    db.query(Report).filter(Report.ward_id == ward_id).delete(synchronize_session=False)
    tutor_ids = [row[0] for row in db.query(TutoringSession.id).filter_by(ward_id=ward_id).all()]
    if tutor_ids:
        from app.infrastructure.persistence.models import TutoringProblem
        db.query(TutoringMessage).filter(TutoringMessage.tutoring_session_id.in_(tutor_ids)).delete(synchronize_session=False)
        db.query(TutoringProblem).filter(TutoringProblem.tutoring_session_id.in_(tutor_ids)).delete(synchronize_session=False)
    from app.infrastructure.persistence.models import ProblemDossierRecord
    db.query(ProblemDossierRecord).filter(
        ProblemDossierRecord.scope == "ward",
        ProblemDossierRecord.owner_ward_id == ward_id,
    ).delete(synchronize_session=False)
    db.query(TutoringSession).filter(TutoringSession.ward_id == ward_id).delete(synchronize_session=False)
    db.query(PronunciationLesson).filter(PronunciationLesson.ward_id == ward_id).delete(synchronize_session=False)
    db.query(Frame).filter(Frame.ward_id == ward_id).delete(synchronize_session=False)
    from app.infrastructure.persistence.models import Sprint, SprintCommand
    db.query(SprintCommand).filter_by(ward_id=ward_id).delete(synchronize_session=False)
    db.query(Sprint).filter_by(ward_id=ward_id).delete(synchronize_session=False)
    session_ids = [row[0] for row in db.query(StudySession.id).filter_by(ward_id=ward_id).all()]
    if session_ids:
        db.query(StudySessionInterval).filter(StudySessionInterval.study_session_id.in_(session_ids)).delete(synchronize_session=False)
    db.query(StudySession).filter(StudySession.ward_id == ward_id).delete(synchronize_session=False)
    db.query(Task).filter(Task.ward_id == ward_id).delete(synchronize_session=False)
    db.query(DailySchedule).filter(DailySchedule.ward_id == ward_id).delete(synchronize_session=False)
    db.query(WardInvite).filter(WardInvite.ward_id == ward_id).delete(synchronize_session=False)
    db.query(WardRefreshToken).filter(WardRefreshToken.ward_id == ward_id).delete(synchronize_session=False)
    db.query(WardCredential).filter(WardCredential.ward_id == ward_id).delete(synchronize_session=False)
    from app.infrastructure.persistence.models import GatewayUploadReservation, CaptureAudit
    device_ids = [row[0] for row in db.query(Device.id).filter_by(ward_id=ward_id).all()]
    if device_ids:
        for reservation in db.query(GatewayUploadReservation).filter(GatewayUploadReservation.device_id.in_(device_ids)).all():
            camera_storage.delete(reservation.oss_key)
            # An already signed PUT may finish after erasure. Keep its deletion
            # tracker until the orphan job runs beyond the short signature TTL.
            reservation.purging = True
    db.query(CaptureAudit).filter_by(ward_id=ward_id).delete(synchronize_session=False)
    from app.infrastructure.persistence.models import GatewayHealth
    for device in db.query(Device).filter(Device.ward_id == ward_id, Device.gateway_id.is_not(None)).all():
        device.gateway_enabled = False
        device.gateway_erased = True
        device.device_token_hash = None
        device.last_heartbeat_at = None
        device.status = "offline"
        health = db.query(GatewayHealth).filter_by(gateway_id=device.gateway_id).with_for_update().populate_existing().one_or_none()
        if health:
            health.cameras = [status for status in health.cameras if status.get("camera_id") != device.camera_id]
    # Retain only a permission tombstone; never images or learning facts.
    db.query(Device).filter(Device.ward_id == ward_id, Device.gateway_id.is_(None)).delete(synchronize_session=False)
    db.commit()
    return Response(status_code=204)
