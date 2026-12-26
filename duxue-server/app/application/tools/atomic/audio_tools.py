"""Synthesize a creative narration and stage it for artifact delivery."""

import asyncio
import logging
from hashlib import sha256
from typing import Annotated

from pydantic import ConfigDict, Field
from typing_extensions import Required, TypedDict
from websockets.exceptions import WebSocketException

from app.agent_runtime.primitives import ToolExecutionError
from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_definition import tool

AUDIO_MIME = "audio/mpeg"
MAX_AUDIO_BYTES = 10 * 1024 * 1024
AUDIO_UNAVAILABLE = "音频暂未生成，已先交付文字。"
logger = logging.getLogger(__name__)


def owns_audio(owner: str, key: object) -> bool:
    prefix = f"guardian/{owner}/creative/"
    if not isinstance(key, str) or not key.startswith(prefix):
        return False
    digest, dot, extension = key[len(prefix) :].partition(".")
    return (
        dot == "."
        and extension == "mp3"
        and len(digest) == 64
        and all(digit in "0123456789abcdef" for digit in digest)
    )


class MediaGenerateAudioArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    text: Required[Annotated[str, Field(min_length=1, max_length=1500)]]
    title: Annotated[str, Field(max_length=80)]
    style: Annotated[str, Field(max_length=300)]


@tool(
    "media.generate_audio",
    domain="infrastructure",
    description="将创作朗读稿合成为可保存的 MP3，支持中英文朗读、演讲、口号领读和节奏跟读。只提交要读出的纯文本。",
    timeout_ms=28000,
    roles=("teacher", "coach", "guardian"),
)
def handle_media_generate_audio(args: MediaGenerateAudioArgs, ctx: ToolContext) -> dict:
    from app.infrastructure.ai.speech_task import creative_audio

    text = args["text"].strip()
    if not text:
        raise ToolExecutionError("invalid_tool_input", reason="empty_text")
    if not ctx.actor_id or not ctx.extras.get("persist_asset"):
        raise ToolExecutionError(
            "tool_unavailable", reason="creative_artifact_required"
        )
    style = (args.get("style") or "").strip() or "清晰自然，采用适合原文的语言。"
    try:
        raw = asyncio.run(creative_audio(text, instruction=f"{style}\n忠实朗读原文。"))
    except TimeoutError:
        raise
    except (OSError, RuntimeError, ValueError, WebSocketException) as exc:
        logger.info("Creative speech synthesis unavailable (%s)", type(exc).__name__)
        raise ToolExecutionError(
            "tool_unavailable", reason="speech_synthesis_unavailable"
        ) from exc
    if not raw or len(raw) > MAX_AUDIO_BYTES:
        raise ToolExecutionError("tool_unavailable", reason="invalid_audio_size")

    digest = sha256(raw).hexdigest()
    key = f"guardian/{ctx.actor_id}/creative/{digest}.mp3"
    ctx.extras.setdefault("generated_assets", {})[key] = raw
    return {
        "asset_key": key,
        "title": (args.get("title") or "").strip() or "朗读音频",
        "mime_type": AUDIO_MIME,
    }
