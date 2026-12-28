"""Deterministic Pillow image inspection, cropping, annotation, and edit tools."""

from __future__ import annotations

import base64
import io
import os
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal

from PIL import Image, ImageDraw, ImageFont
from pydantic import Field
from typing_extensions import Required, TypedDict

from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_definition import tool

_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_IMAGE_PIXELS = 20_000_000
_MAX_INSPECT_SIDE = 2048

_FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_COLOR_MAP: dict[str, tuple[int, int, int, int]] = {
    "red": (220, 38, 38, 255),
    "green": (22, 163, 74, 255),
    "blue": (37, 99, 235, 255),
    "orange": (234, 88, 12, 255),
    "black": (17, 24, 39, 255),
}


def _parse_color(color: str | None) -> tuple[int, int, int, int]:
    raw = str(color or "red").strip().lower()
    if raw in _COLOR_MAP:
        return _COLOR_MAP[raw]
    if raw.startswith("#") and len(raw) in {7, 9}:
        try:
            r = int(raw[1:3], 16)
            g = int(raw[3:5], 16)
            b = int(raw[5:7], 16)
            a = int(raw[7:9], 16) if len(raw) == 9 else 255
            return (r, g, b, a)
        except ValueError:
            pass
    return _COLOR_MAP["red"]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    clamped = max(10, min(int(size), 72))
    for path in _FONT_CANDIDATES:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, clamped)
            except OSError:
                continue
    return ImageFont.load_default()


def _decode_data_url(data_url: str) -> bytes:
    header, sep, encoded = data_url.partition(",")
    if not sep or not header.startswith("data:image/"):
        raise ValueError("无效的图片数据地址")
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > _MAX_IMAGE_BYTES:
        raise ValueError("图片体积超过 10MB 上限")
    return raw


def _resolve_source_image(image_ref: Any, ctx: ToolContext) -> Image.Image:
    raw: bytes | None = None
    sources = ctx.extras.get("source_images")
    if isinstance(image_ref, int) and isinstance(sources, (list, tuple)):
        if 0 <= image_ref < len(sources) and sources[image_ref]:
            raw = _decode_data_url(str(sources[image_ref]))
    elif isinstance(image_ref, str):
        ref = image_ref.strip()
        if ref.startswith("data:image/"):
            raw = _decode_data_url(ref)
        elif ref.isdigit() and isinstance(sources, (list, tuple)):
            idx = int(ref)
            if 0 <= idx < len(sources) and sources[idx]:
                raw = _decode_data_url(str(sources[idx]))
        elif (
            ref.startswith("page_")
            and ref[5:].isdigit()
            and isinstance(sources, (list, tuple))
        ):
            idx = int(ref[5:]) - 1
            if 0 <= idx < len(sources) and sources[idx]:
                raw = _decode_data_url(str(sources[idx]))
        elif isinstance(sources, dict) and ref in sources:
            raw = _decode_data_url(str(sources[ref]))
        elif ref and ctx.actor_id and ref.startswith(f"guardian/{ctx.actor_id}/"):
            from app.infrastructure.storage.object_storage import storage

            raw = storage.read_limited(ref, _MAX_IMAGE_BYTES)
    elif (
        image_ref is None
        and isinstance(sources, (list, tuple))
        and sources
        and sources[0]
    ):
        raw = _decode_data_url(str(sources[0]))

    if raw is None and isinstance(ctx.extras.get("attachment_keys"), (list, tuple)):
        keys = ctx.extras["attachment_keys"]
        idx: int | None = None
        if isinstance(image_ref, int):
            idx = image_ref
        elif isinstance(image_ref, str) and image_ref.strip().isdigit():
            idx = int(image_ref.strip())
        elif (
            isinstance(image_ref, str)
            and image_ref.strip().startswith("page_")
            and image_ref.strip()[5:].isdigit()
        ):
            idx = int(image_ref.strip()[5:]) - 1
        elif image_ref is None:
            idx = 0
        if idx is not None and 0 <= idx < len(keys) and ctx.actor_id:
            from app.application.services.workspace.guardian_experience import _image

            resolved = _image(ctx.actor_id, keys[idx])
            if resolved:
                raw = _decode_data_url(resolved)

    if raw is None:
        raise ValueError("无法定位授权原图，请提供有效的 image_ref")

    image = Image.open(io.BytesIO(raw))
    image.load()
    if image.width * image.height > _MAX_IMAGE_PIXELS:
        raise ValueError("原图像素超过安全上限")
    return image


def _normalize_box(
    box: Any,
    width: int,
    height: int,
    *,
    padding_px: int = 0,
) -> tuple[int, int, int, int]:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        raise ValueError("box 必须为包含 4 个归一化坐标 [x1, y1, x2, y2] 的数组")
    try:
        x1, y1, x2, y2 = (float(v) for v in box)
    except (TypeError, ValueError) as exc:
        raise ValueError("box 坐标必须为数值") from exc
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
        raise ValueError("box 坐标必须在 [0, 1] 范围内且满足 x1 < x2, y1 < y2")
    pad = max(0, min(int(padding_px), 64))
    left = max(0, round(x1 * width) - pad)
    top = max(0, round(y1 * height) - pad)
    right = min(width, round(x2 * width) + pad)
    bottom = min(height, round(y2 * height) + pad)
    if right - left < 2 or bottom - top < 2:
        raise ValueError("裁剪区域过小")
    return (left, top, right, bottom)


def _encode_image(image: Image.Image, fmt: str = "png") -> tuple[bytes, str]:
    normalized = fmt.lower()
    buf = io.BytesIO()
    if normalized in {"jpg", "jpeg"}:
        image.convert("RGB").save(buf, format="JPEG", quality=92)
        return buf.getvalue(), "image/jpeg"
    image.save(buf, format="PNG")
    return buf.getvalue(), "image/png"


class ImageInspectCropArgs(TypedDict, total=False):
    image_ref: str
    box: Required[Annotated[list[float], Field(min_length=4, max_length=4)]]
    zoom: float
    reason: str


@tool(
    "image.inspect_crop",
    domain="infrastructure",
    description="对授权图片按归一化坐标进行只读裁剪与放大核查，供模型二次看清微小编号或模糊字迹，不直接作为最终交付产物。",
    timeout_ms=10000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_image_inspect_crop(
    args: ImageInspectCropArgs, ctx: ToolContext
) -> dict[str, Any]:
    """Read-only crop & zoom on an authorized image for closer visual inspection."""
    try:
        image = _resolve_source_image(args.get("image_ref", 0), ctx)
        pixel_box = _normalize_box(args.get("box"), image.width, image.height)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    crop = image.crop(pixel_box)
    try:
        zoom = float(args.get("zoom", 2.0))
    except (TypeError, ValueError):
        zoom = 2.0
    zoom = max(1.0, min(zoom, 4.0))
    if zoom > 1.0:
        new_w = min(_MAX_INSPECT_SIDE, max(1, round(crop.width * zoom)))
        new_h = min(_MAX_INSPECT_SIDE, max(1, round(crop.height * zoom)))
        crop = crop.resize((new_w, new_h), Image.Resampling.LANCZOS)

    raw, mime = _encode_image(crop, "png")
    return {
        "ok": True,
        "width": crop.width,
        "height": crop.height,
        "box": list(args["box"]),
        "pixel_box": list(pixel_box),
        "reason": str(args.get("reason") or "")[:200],
        "content_hash": sha256(raw).hexdigest(),
        "byte_size": len(raw),
        "data_url": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"),
    }


class ImageCropRegionArgs(TypedDict, total=False):
    image_ref: str
    box: Required[Annotated[list[float], Field(min_length=4, max_length=4)]]
    padding_px: int
    output_format: Literal["png", "jpeg"]


@tool(
    "image.crop_region",
    domain="infrastructure",
    description="对授权原图按归一化坐标 [x1, y1, x2, y2] 进行确定性无损裁剪，产出独立可交付图片资产，不重绘或改动裁片内容。",
    timeout_ms=10000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_image_crop_region(
    args: ImageCropRegionArgs, ctx: ToolContext
) -> dict[str, Any]:
    """Deterministic lossless crop of an authorized image for deliverable output."""
    try:
        image = _resolve_source_image(args.get("image_ref", 0), ctx)
        padding_px = int(args.get("padding_px", 0) or 0)
        pixel_box = _normalize_box(
            args.get("box"), image.width, image.height, padding_px=padding_px
        )
    except (ValueError, TypeError) as exc:
        return {"ok": False, "error": str(exc)}

    crop = image.crop(pixel_box)
    fmt = str(args.get("output_format") or "png").lower()
    if fmt not in {"png", "jpeg", "jpg"}:
        fmt = "png"
    raw, mime = _encode_image(crop, fmt)
    return {
        "ok": True,
        "width": crop.width,
        "height": crop.height,
        "box": list(args["box"]),
        "pixel_box": list(pixel_box),
        "media_type": mime,
        "content_hash": sha256(raw).hexdigest(),
        "byte_size": len(raw),
        "data_url": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"),
    }


def _boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _shift_clear_of_avoid_boxes(
    rect: tuple[int, int, int, int],
    avoid_rects: list[tuple[int, int, int, int]],
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    """Shift an annotation rightward on the same row if it overlaps any protected box."""
    x1, y1, x2, y2 = rect
    w = x2 - x1
    h = y2 - y1
    for _ in range(len(avoid_rects) + 1):
        hit = next(
            (ab for ab in avoid_rects if _boxes_overlap((x1, y1, x2, y2), ab)), None
        )
        if hit is None:
            break
        shifted_x1 = hit[2] + 8
        if shifted_x1 + w <= width - 4:
            x1, x2 = shifted_x1, shifted_x1 + w
        else:
            break
    x1 = max(2, min(x1, max(2, width - w - 2)))
    y1 = max(2, min(y1, max(2, height - h - 2)))
    return (x1, y1, min(width - 2, x1 + w), min(height - 2, y1 + h))


def _draw_check(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    color: tuple[int, int, int, int],
    stroke: int,
) -> None:
    x1, y1, x2, y2 = rect
    w = max(8, x2 - x1)
    h = max(8, y2 - y1)
    p1 = (x1 + int(w * 0.12), y1 + int(h * 0.55))
    p2 = (x1 + int(w * 0.40), y1 + int(h * 0.85))
    p3 = (x1 + int(w * 0.90), y1 + int(h * 0.15))
    draw.line([p1, p2, p3], fill=color, width=stroke, joint="curve")


def _draw_cross(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    color: tuple[int, int, int, int],
    stroke: int,
) -> None:
    x1, y1, x2, y2 = rect
    inset = max(2, int(min(x2 - x1, y2 - y1) * 0.15))
    draw.line(
        [(x1 + inset, y1 + inset), (x2 - inset, y2 - inset)], fill=color, width=stroke
    )
    draw.line(
        [(x2 - inset, y1 + inset), (x1 + inset, y2 - inset)], fill=color, width=stroke
    )


def _draw_partial(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    color: tuple[int, int, int, int],
    stroke: int,
) -> None:
    """Draw a K-12 half-check mark (check with a short slash across its rising arm)."""
    _draw_check(draw, rect, color, stroke)
    x1, y1, x2, y2 = rect
    w = max(8, x2 - x1)
    h = max(8, y2 - y1)
    s1 = (x1 + int(w * 0.48), y1 + int(h * 0.25))
    s2 = (x1 + int(w * 0.86), y1 + int(h * 0.62))
    draw.line([s1, s2], fill=color, width=stroke)


class ImageAnnotateOverlayArgs(TypedDict, total=False):
    image_ref: str
    avoid_boxes: list[list[float]]
    annotations: Required[list[dict[str, Any]]]


@tool(
    "image.annotate_overlay",
    domain="infrastructure",
    description="在授权原图副本上确定性叠加红笔勾（check）、半勾（partial/half_check，表示部分正确）、叉（cross）、框选或留白短评，保持原图尺寸不变且标注外像素 100% 一致，并在代码侧做防重叠校验。",
    timeout_ms=15000,
    roles=("teacher", "coach", "guardian"),
)
def handle_image_annotate_overlay(
    args: ImageAnnotateOverlayArgs, ctx: ToolContext
) -> dict[str, Any]:
    """Deterministically overlay marks/text onto a copy of the original image.

    Preserves exact (width, height) and 100% identical pixels outside drawn marks.
    """
    try:
        base = _resolve_source_image(args.get("image_ref", 0), ctx)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    annotations = args.get("annotations")
    if not isinstance(annotations, list) or not annotations:
        return {"ok": False, "error": "annotations 必须为非空数组"}

    width, height = base.size
    avoid_rects: list[tuple[int, int, int, int]] = []
    for raw_box in args.get("avoid_boxes") or ():
        try:
            avoid_rects.append(_normalize_box(raw_box, width, height, padding_px=2))
        except ValueError:
            continue

    base_rgba = base.convert("RGBA")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    drawn = 0

    for item in annotations[:40]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").strip().lower()
        anchor = item.get("anchor")
        color = _parse_color(item.get("color"))
        size = int(item.get("size") or max(20, min(36, int(height * 0.14))))
        stroke = max(2, min(6, size // 7))

        if kind in {"check", "cross", "partial", "half_check"}:
            if not isinstance(anchor, (list, tuple)) or len(anchor) not in {2, 4}:
                return {
                    "ok": False,
                    "error": f"{kind} 的 anchor 必须为 [x, y] 或 [x1, y1, x2, y2]",
                }
            if len(anchor) == 2:
                cx = round(float(anchor[0]) * width)
                cy = round(float(anchor[1]) * height)
                half = size // 2
                rect = (cx - half, cy - half, cx + half, cy + half)
            else:
                rect = _normalize_box(anchor, width, height)
            rect = _shift_clear_of_avoid_boxes(rect, avoid_rects, width, height)
            if kind == "check":
                _draw_check(draw, rect, color, stroke)
            elif kind == "cross":
                _draw_cross(draw, rect, color, stroke)
            else:
                _draw_partial(draw, rect, color, stroke)
            avoid_rects.append(rect)
            drawn += 1
        elif kind in {"rect", "circle"}:
            try:
                rect = _normalize_box(anchor, width, height)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            if kind == "rect":
                draw.rectangle(rect, outline=color, width=stroke)
            else:
                draw.ellipse(rect, outline=color, width=stroke)
            drawn += 1
        elif kind == "text":
            text = str(item.get("text") or "").strip()[:80]
            if not text:
                continue
            if not isinstance(anchor, (list, tuple)) or len(anchor) < 2:
                return {"ok": False, "error": "text 的 anchor 必须为 [x, y]"}
            font = _load_font(
                int(item.get("size") or max(14, min(24, int(height * 0.10))))
            )
            tx = round(float(anchor[0]) * width)
            ty = round(float(anchor[1]) * height)
            bbox = draw.textbbox((tx, ty), text, font=font)
            rect = _shift_clear_of_avoid_boxes(
                (bbox[0], bbox[1], bbox[2], bbox[3]), avoid_rects, width, height
            )
            draw.text((rect[0], rect[1]), text, fill=color, font=font)
            avoid_rects.append(rect)
            drawn += 1
        else:
            return {"ok": False, "error": f"不支持的标注类型: {kind}"}

    if drawn == 0:
        return {"ok": False, "error": "未生成任何有效标注"}

    merged = Image.alpha_composite(base_rgba, overlay)
    if base.mode != "RGBA":
        merged = merged.convert(base.mode)
    raw, mime = _encode_image(merged, "png")
    return {
        "ok": True,
        "width": merged.width,
        "height": merged.height,
        "annotation_count": drawn,
        "media_type": mime,
        "content_hash": sha256(raw).hexdigest(),
        "byte_size": len(raw),
        "data_url": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"),
    }


def build_grading_overlay_annotations(
    items: list[dict[str, Any]],
    *,
    include_wrong_reason: bool = True,
) -> tuple[list[list[float]], list[dict[str, Any]]]:
    """Build deterministic red-pen annotations from verified grading items.

    Rule: correct items receive ONLY a red check mark (no explanation text);
    incorrect items receive a red cross and optional short red note in whitespace.
    """
    avoid_boxes: list[list[float]] = []
    annotations: list[dict[str, Any]] = []
    total = max(1, len(items))
    for idx, item in enumerate(items):
        status = str(item.get("status") or "").lower()
        if status not in {"correct", "incorrect"}:
            continue
        bbox = item.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            avoid_boxes.append([float(v) for v in bbox])
        anchor = item.get("mark_anchor")
        if isinstance(anchor, (list, tuple)) and len(anchor) == 2:
            ax, ay = float(anchor[0]), float(anchor[1])
        elif isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            ax = min(0.92, float(bbox[2]) + 0.05)
            ay = (float(bbox[1]) + float(bbox[3])) / 2.0
        else:
            ax = 0.60
            ay = (idx + 0.5) / total

        mark_type = "check" if status == "correct" else "cross"
        annotations.append({"type": mark_type, "anchor": [ax, ay], "color": "red"})

        if status == "incorrect" and include_wrong_reason:
            ref = item.get("reference_answers") or {}
            if isinstance(ref, dict) and ref:
                ans = "；".join(str(v) for v in ref.values())
                note = f"应为 {ans}"[:40]
            else:
                note = str(item.get("explanation") or "").strip()[:24]
            if note:
                annotations.append(
                    {
                        "type": "text",
                        "anchor": [min(0.95, ax + 0.06), max(0.05, ay - 0.04)],
                        "text": note,
                        "color": "red",
                    }
                )
    return avoid_boxes, annotations


_DEFAULT_BAILIAN_IMAGE_MODEL = "qwen-image-3.0-pro"


def _resolve_image_provider_config(
    *,
    url_env: str = "IMAGE_GENERATION_API_URL",
    key_env: str = "IMAGE_GENERATION_API_KEY",
    model_env: str = "IMAGE_GENERATION_MODEL",
) -> tuple[str, str, str, bool]:
    """Resolve (api_url, api_key, model, is_dashscope_native).

    Reuses Bailian/DashScope VLM_API_KEY + VLM_API_BASE_URL host by default so no
    separate URL or key is required when using Bailian models like qwen-image-3.0.
    """
    from urllib.parse import urlparse

    provider = os.getenv("IMAGE_PROVIDER", "").strip().lower()
    if provider in {"disabled", "none", "off"}:
        return "", "", _DEFAULT_BAILIAN_IMAGE_MODEL, False

    api_url = (
        os.getenv(url_env, "").strip()
        or os.getenv("IMAGE_GENERATION_API_URL", "").strip()
    )
    api_key = (
        os.getenv(key_env, "").strip()
        or os.getenv("IMAGE_GENERATION_API_KEY", "").strip()
        or os.getenv("VLM_API_KEY", "").strip()
        or os.getenv("DASHSCOPE_API_KEY", "").strip()
    )
    model = (
        os.getenv(model_env, "").strip()
        or os.getenv("IMAGE_GENERATION_MODEL", "").strip()
        or _DEFAULT_BAILIAN_IMAGE_MODEL
    )
    if api_url:
        is_native = "/services/aigc/multimodal-generation/" in api_url
        return api_url, api_key, model, is_native

    if provider and provider != "dashscope":
        return "", "", model, False

    base_url = (
        os.getenv("VLM_API_BASE_URL", "").strip()
        or os.getenv("DASHSCOPE_BASE_URL", "").strip()
        or "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    parsed = urlparse(base_url)
    host = (parsed.netloc or "dashscope.aliyuncs.com").lower()
    if not api_key or ("dashscope" not in host and "aliyuncs.com" not in host):
        return "", "", model, False
    scheme = parsed.scheme or "https"
    native_url = (
        f"{scheme}://{host}/api/v1/services/aigc/multimodal-generation/generation"
    )
    return native_url, api_key, model, True


def call_image_model(
    *,
    prompt: str,
    image_data_url: str | None = None,
    size: str = "1024*1024",
    idempotency_key: str | None = None,
    url_env: str = "IMAGE_GENERATION_API_URL",
    key_env: str = "IMAGE_GENERATION_API_KEY",
    model_env: str = "IMAGE_GENERATION_MODEL",
    unavailable_reason: str = "image_provider_not_configured",
    unavailable_message: str = "当前环境未配置百炼/外部生图密钥，无法生成位图图片。",
) -> dict[str, Any]:
    """Invoke Bailian DashScope qwen-image (native) or OpenAI-compatible image API."""
    import httpx

    api_url, api_key, model, is_native = _resolve_image_provider_config(
        url_env=url_env, key_env=key_env, model_env=model_env
    )
    if not (api_url and api_key and model):
        return {
            "status": "unavailable",
            "reason": unavailable_reason,
            "message": unavailable_message,
        }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    if is_native:
        content: list[dict[str, Any]] = []
        if image_data_url:
            content.append({"image": image_data_url})
        content.append({"text": prompt})
        body_payload: dict[str, Any] = {
            "model": model,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": {
                "n": 1,
                **({"size": size.replace("x", "*")} if not image_data_url else {}),
            },
        }
    else:
        body_payload = {
            "model": model,
            "prompt": prompt,
            "size": size.replace("*", "x"),
            "response_format": "b64_json",
        }
        if image_data_url:
            body_payload["image"] = image_data_url

    from app.agent_runtime.primitives import ToolExecutionError
    from app.infrastructure.ai.client import remaining_model_time

    budget = remaining_model_time()
    request_timeout = min(200.0, budget) if budget is not None else 200.0

    try:
        with httpx.Client(trust_env=False, timeout=request_timeout) as client:
            resp = client.post(api_url, headers=headers, json=body_payload)
            resp.raise_for_status()
            body = resp.json()

            raw: bytes | None = None
            if is_native:
                choices = (body.get("output") or {}).get("choices") or []
                parts = (
                    ((choices[0].get("message") or {}).get("content") or [])
                    if choices
                    else []
                )
                img_url = next(
                    (
                        p.get("image")
                        for p in parts
                        if isinstance(p, dict) and p.get("image")
                    ),
                    None,
                )
                if img_url:
                    if img_url.startswith("data:image/"):
                        raw = _decode_data_url(img_url)
                    else:
                        dl_budget = remaining_model_time()
                        dl_timeout = (
                            min(25.0, dl_budget) if dl_budget is not None else 25.0
                        )
                        dl = client.get(img_url, timeout=dl_timeout)
                        dl.raise_for_status()
                        raw = dl.content
            else:
                item = (body.get("data") or [{}])[0]
                if item.get("b64_json"):
                    raw = base64.b64decode(item["b64_json"])
                elif item.get("url"):
                    dl_budget = remaining_model_time()
                    dl_timeout = min(25.0, dl_budget) if dl_budget is not None else 25.0
                    dl = client.get(item["url"], timeout=dl_timeout)
                    dl.raise_for_status()
                    raw = dl.content
    except httpx.TimeoutException as exc:
        raise ToolExecutionError(
            "tool_timeout",
            reason="image_provider_timeout",
            message="生图服务响应超时",
        ) from exc
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code if exc.response is not None else 0
        if status_code == 429:
            raise ToolExecutionError(
                "tool_unavailable",
                reason="image_provider_rate_limited",
                message="生图服务当前繁忙，请稍后重试",
            ) from exc
        if status_code >= 500:
            raise ToolExecutionError(
                "tool_unavailable",
                reason="image_provider_http_error",
                message="生图服务暂时不可用",
            ) from exc
        raise ToolExecutionError(
            "tool_unavailable",
            reason="image_provider_rejected",
            message="生图请求未被上游服务接受",
        ) from exc
    except httpx.RequestError as exc:
        raise ToolExecutionError(
            "tool_unavailable",
            reason="image_provider_network_error",
            message="生图服务网络连接异常",
        ) from exc

    if not raw:
        return {
            "status": "unavailable",
            "reason": "image_provider_empty_response",
            "message": "生图服务未返回有效图片数据",
        }

    # Normalize to PNG so downstream PNG checks and direct exports always match.
    with Image.open(io.BytesIO(raw)) as img:
        png_bytes, _ = _encode_image(img, "png")

    b64 = base64.b64encode(png_bytes).decode("ascii")
    return {
        "status": "ok",
        "model": model,
        "content_hash": sha256(png_bytes).hexdigest(),
        "data_url": f"data:image/png;base64,{b64}",
        "byte_size": len(png_bytes),
    }


class MediaEditImageArgs(TypedDict, total=False):
    image_ref: str
    instruction: Required[str]
    mask_box: list[float]
    preserve_style: bool


@tool(
    "media.edit_image",
    domain="infrastructure",
    description="调用图像编辑模型基于授权原图进行语义级重绘（改色、换画风、增删画面元素），仅用于允许像素重绘的创意改图，不用于裁图或保真批改。",
    timeout_ms=205000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_media_edit_image(
    args: MediaEditImageArgs, ctx: ToolContext
) -> dict[str, Any]:
    """Semantic image-to-image editing via Bailian qwen-image or configured edit API."""
    instruction = str(args.get("instruction") or "").strip()
    if not instruction:
        return {
            "status": "invalid",
            "reason": "empty_instruction",
            "message": "改图指令不能为空",
        }
    try:
        source = _resolve_source_image(args.get("image_ref", 0), ctx)
    except ValueError as exc:
        return {
            "status": "invalid",
            "reason": "invalid_image_ref",
            "message": str(exc),
        }

    delegate = ctx.extras.get("image_editor")
    if callable(delegate):
        result = delegate(args, ctx)
    else:
        src_bytes, _ = _encode_image(source, "png")
        src_data_url = "data:image/png;base64," + base64.b64encode(src_bytes).decode(
            "ascii"
        )
        result = call_image_model(
            prompt=instruction,
            image_data_url=src_data_url,
            idempotency_key=ctx.extras.get("idempotency_key"),
            url_env="IMAGE_EDIT_API_URL",
            key_env="IMAGE_EDIT_API_KEY",
            model_env="IMAGE_EDIT_MODEL",
            unavailable_reason="image_edit_provider_not_configured",
            unavailable_message="当前环境未配置百炼/外部改图密钥，无法进行语义级图片重绘；如需裁剪或红笔批注请使用确定性原图工具。",
        )

    if (
        isinstance(result, dict)
        and result.get("status") == "ok"
        and ctx.extras.get("persist_asset") is True
        and isinstance(result.get("data_url"), str)
        and result["data_url"].startswith("data:image/")
    ):
        raw = base64.b64decode(result["data_url"].split(",", 1)[1], validate=True)
        digest = str(result.get("content_hash") or sha256(raw).hexdigest())
        owner = ctx.actor_id or "guardian"
        asset_key = f"guardian/{owner}/creative/{digest}.png"
        ctx.extras.setdefault("generated_assets", {})[asset_key] = raw
        ctx.extras.setdefault("generated_data_urls", {})[asset_key] = result["data_url"]
        return {
            "status": "ok",
            "asset_key": asset_key,
            "content_hash": digest,
            "byte_size": len(raw),
            "model": result.get("model"),
        }
    return result
