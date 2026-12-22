import os

from fastapi import HTTPException

from app.infrastructure.media.ims import IMS
from app.infrastructure.storage.object_storage import OssStorage


def _credentials() -> list[str]:
    # Explicitly provision a non-recording template. Do not inherit OSS credentials.
    return [
        os.getenv("LIVE_TALK_" + key, "").strip()
        for key in (
            "REGION",
            "UNRECORDED_AGENT_ID",
            "ACCESS_KEY_ID",
            "ACCESS_KEY_SECRET",
        )
    ]


def configured() -> bool:
    return all(_credentials())


def recording_configured() -> bool:
    return configured() and all(
        os.getenv("LIVE_TALK_" + key, "").strip()
        for key in ("RECORDED_AGENT_ID", "OSS_BUCKET", "OSS_ENDPOINT")
    )


def allowed_agent_ids() -> set[str]:
    return {
        value
        for key in ("LIVE_TALK_UNRECORDED_AGENT_ID", "LIVE_TALK_RECORDED_AGENT_ID")
        if (value := os.getenv(key, "").strip())
    }


def get_provider() -> IMS:
    values = _credentials()
    if not all(values):
        raise HTTPException(503, "实时对谈尚未配置")
    return IMS.connect(
        *values,
        recorded_agent_id=os.getenv("LIVE_TALK_RECORDED_AGENT_ID", "").strip(),
        caption_board=values[1] == os.getenv("LIVE_TALK_BOARD_AGENT_ID", "").strip(),
    )


def get_recording_storage() -> OssStorage:
    bucket = os.getenv("LIVE_TALK_OSS_BUCKET", "").strip()
    endpoint = os.getenv("LIVE_TALK_OSS_ENDPOINT", "").strip()
    if not bucket or not endpoint:
        raise HTTPException(503, "录音存储尚未配置")
    # The LiveTalk recording bucket lives in cn-shanghai; always use its HTTPS endpoint.
    return OssStorage(bucket, public_endpoint=endpoint, internal_endpoint=endpoint)
