from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path

from app.bootstrap.settings import settings
from app.infrastructure.observability.telemetry import (
    model_call_span,
    record_model_response,
    record_vlm_frames,
)
from app.infrastructure.persistence.models import Frame
from app.infrastructure.storage.object_storage import camera_storage, storage

STRUCTURED_PROMPT = """这张图片来自学生侧后方约45度且略高于头顶的摄像头。请仅依据可见的手部、桌面、头部朝向和身体姿态，用合法 JSON 描述行为，不要输出其他文字，也不要依赖正脸、眼睛或表情。输出字段必须是 hand_action、desk_objects、head_orientation、body_pos、seat_status、motion_state、desc_summary。"""


def _image_data(frame: Frame) -> str:
    raw = (camera_storage if frame.gateway_id else storage).read_bytes(frame.oss_key)
    suffix = Path(frame.oss_key).suffix.lower()
    mime = {".png": "image/png", ".webp": "image/webp"}.get(suffix, "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def _request(frame: Frame, extra_prompt: str = "") -> dict:
    return {
        "custom_id": frame.id, "method": "POST", "url": "/v1/chat/completions",
        "body": {"model": settings.vlm_model, "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": _image_data(frame)}},
            {"type": "text", "text": STRUCTURED_PROMPT + ("\n额外观察：" + extra_prompt if extra_prompt else "")},
        ]}], "max_tokens": 300, "temperature": 0, "enable_thinking": False},
    }


class DashscopeInference:
    """OpenAI-compatible Batch client; imports the SDK only in production calls."""

    def __init__(self):
        if not settings.dashscope_api_key:
            raise RuntimeError("DASHSCOPE_API_KEY is required")
        from app.infrastructure.ai.client import dashscope_client
        self.client = dashscope_client()

    def submit(self, frames: list[Frame], prompts: dict[str, str]) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8", delete=False) as handle:
            path = Path(handle.name)
            for frame in frames:
                handle.write(json.dumps(_request(frame, prompts.get(frame.ward_id, "")), ensure_ascii=False) + "\n")
        try:
            with model_call_span(operation="vlm_batch_submit", model=settings.vlm_model) as telemetry:
                uploaded = self.client.files.create(file=path, purpose="batch")
                # Retrying an ambiguous POST can create a second billable batch.
                batch = self.client.with_options(max_retries=0).batches.create(
                    input_file_id=uploaded.id, endpoint="/v1/chat/completions",
                    completion_window=settings.batch_completion_window,
                    metadata={"ds_name": f"duxue-{frames[0].batch_id}"},
                )
                telemetry["provider_request_id"] = getattr(batch, "id", None)
                record_vlm_frames(count=len(frames), mode="batch")
                return batch.id
        finally:
            path.unlink(missing_ok=True)

    def retrieve(self, batch_id: str) -> tuple[str, dict[str, dict]]:
        with model_call_span(operation="vlm_batch_poll", model=settings.vlm_model) as telemetry:
            batch = self.client.batches.retrieve(batch_id)
            telemetry["provider_request_id"] = getattr(batch, "id", None)
            if batch.status != "completed":
                return batch.status, {}
            content = self.client.files.content(batch.output_file_id).text
        results: dict[str, dict] = {}
        for line in content.splitlines():
            row = json.loads(line)
            if row.get("response", {}).get("status_code") != 200:
                continue
            message = row["response"]["body"]["choices"][0]["message"]["content"]
            message = message.strip().removeprefix("```json").removesuffix("```").strip()
            results[row["custom_id"]] = json.loads(message)
        return "completed", results

    def realtime(self, frame: Frame, extra_prompt: str = "") -> dict:
        body = _request(frame, extra_prompt)["body"]
        with model_call_span(operation="vlm_realtime", model=settings.vlm_model,
                             input_payload=body["messages"]) as telemetry:
            response = self.client.chat.completions.create(**body)
            usage = response.usage
            telemetry["provider_request_id"] = getattr(response, "id", None)
            telemetry["tokens_in"] = getattr(usage, "prompt_tokens", None)
            telemetry["tokens_out"] = getattr(usage, "completion_tokens", None)
            content = response.choices[0].message.content.strip().removeprefix("```json").removesuffix("```").strip()
            record_model_response(agent_type="supervision", model=settings.vlm_model,
                                  content=content, operation="vlm_realtime")
            record_vlm_frames(count=1, mode="realtime")
            return json.loads(content)
