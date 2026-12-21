import os

from fastapi import HTTPException

from app.infrastructure.media.ims import IMS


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


def get_provider() -> IMS:
    values = _credentials()
    if not all(values):
        raise HTTPException(503, "实时对谈尚未配置")
    return IMS.connect(
        *values,
        caption_board=values[1] == os.getenv("LIVE_TALK_BOARD_AGENT_ID", "").strip(),
    )
