from .common import *

router = APIRouter(tags=["device-ingestion"])

@router.post("/wards/{ward_id}/devices/invite", status_code=201)
def invite_device(ward_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    owned_ward(db, principal.user_id, ward_id)
    code = make_invite_code(db)
    device = Device(
        ward_id=ward_id, invite_code=code,
        invite_code_expires_at=now() + timedelta(minutes=10),
        capture_interval_seconds=settings.capture_interval_seconds,
    )
    db.add(device)
    db.commit()
    return {"device_id": device.id, "invite_code": code, "qr_payload": f"duxue://bind?code={code}", "expires_at": device.invite_code_expires_at}


@router.get("/wards/{ward_id}/devices")
def list_devices(ward_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    owned_ward(db, principal.user_id, ward_id)
    cutoff = now() - timedelta(seconds=settings.heartbeat_timeout_seconds)
    devices = db.query(Device).filter(Device.ward_id == ward_id, Device.gateway_erased.is_(False)).all()
    result = []
    for device in devices:
        seen = device.last_heartbeat_at
        if seen and seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        status = "online" if device.gateway_enabled and seen and seen >= cutoff else "offline"
        if device.status != status:
            device.status = status
        result.append({
            "id": device.id, "ward_id": device.ward_id, "device_type": device.device_type,
            "status": status, "last_seen_at": device.last_heartbeat_at,
            "capture_interval_seconds": device.capture_interval_seconds,
        })
    db.commit()
    return result


@router.delete("/devices/{device_id}", status_code=204)
def unbind_device(device_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    device = db.query(Device).join(Ward, Ward.id == Device.ward_id).join(GuardianWard, GuardianWard.ward_id == Ward.id).filter(Device.id == device_id, GuardianWard.guardian_id == principal.user_id).one_or_none()
    if device is None:
        raise HTTPException(404, "device not found")
    device.device_token_hash = None
    was_enabled = device.gateway_enabled
    device.gateway_enabled = False
    if device.gateway_id and was_enabled:
        from app.infrastructure.persistence.models import CaptureAudit
        db.add(CaptureAudit(ward_id=device.ward_id, aggregate_id=device.id, event_type="CameraDisabled"))
    device.status = "offline"
    db.commit()
    return Response(status_code=204)


@router.put("/uploads/{key:path}", status_code=204)
async def local_upload(key: str, expires: int, signature: str, request: Request, immutable: bool = False):
    if not isinstance(storage, LocalStorage):
        raise HTTPException(404, "local upload endpoint disabled")
    storage.verify(key, expires, signature, immutable)
    data = await request.body()
    if not data or len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "image must be between 1 byte and 10 MB")
    storage.write_uploaded(key, data, immutable=immutable)
    return Response(status_code=204)


