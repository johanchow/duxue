"""Read-tool observations and public media shared by both role planners."""

from hashlib import sha256
from typing import Any

from app.agent_runtime.loop import OrchestratorStep


def _read_step(choice):
    if choice.inspect_crop:
        args = choice.inspect_crop.model_dump()
        args["image_ref"] = str(args["image_ref"])
        return OrchestratorStep(action="call_tool", tool_id="image.inspect_crop", tool_args=args)
    if choice.search:
        return OrchestratorStep(
            action="call_tool", tool_id="web.search", tool_args=choice.search.model_dump()
        )
    return None


def _read_observations(state, preloaded_images):
    observations, images = [], list(preloaded_images)
    for result in state["tool_results"]:
        data = dict(result["data"])
        if result["tool_id"] == "image.inspect_crop" and (crop := data.pop("data_url", None)):
            images.append(crop)
        observations.append({**result, "data": data})
    return observations, images


def _strip_internal_photo_refs(text: str) -> str:
    """Remove internal `![alt](photo_ref:...)` markdown links when inline media[] is attached."""
    import re

    cleaned = re.sub(r"!\[[^\]]*\]\(\s*photo_ref:[^)]+\)", "", text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _collect_inline_media(
    tool_results: list[dict[str, Any]],
    searcher: Any,
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Materialize validated inline ChatMediaItem[] (image/audio/video) from tool results."""
    import base64

    items: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for entry in tool_results:
        if entry.get("status") != "ok":
            continue
        data = entry.get("data") or {}
        if not isinstance(data, dict):
            continue
        for row in data.get("results") or ():
            if len(items) >= limit:
                return items
            if not isinstance(row, dict):
                continue
            ref = row.get("photo_ref")
            if isinstance(ref, str) and ref and searcher is not None:
                try:
                    source_url, source_title, jpeg = searcher.photo(ref)
                except Exception:  # noqa: BLE001, S112 - drop unreachable/invalid candidate
                    continue
                digest = sha256(jpeg).hexdigest()[:16]
                if digest in seen_keys:
                    continue
                seen_keys.add(digest)
                items.append(
                    {
                        "kind": "image",
                        "url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
                        "title": str(row.get("title") or source_title or "参考图片"),
                        "source_title": str(source_title or ""),
                        "source_url": str(source_url or ""),
                        "mime_type": "image/jpeg",
                    }
                )
                continue
            kind = row.get("kind")
            url = row.get("url")
            if (
                isinstance(kind, str)
                and kind in {"image", "audio", "video"}
                and isinstance(url, str)
                and url.startswith(("https://", "data:", "/api/"))
            ):
                if url in seen_keys:
                    continue
                seen_keys.add(url)
                item: dict[str, Any] = {
                    "kind": kind,
                    "url": url,
                    "title": str(row.get("title") or ""),
                    "source_title": str(row.get("source_title") or ""),
                    "source_url": str(row.get("source_url") or ""),
                }
                for opt in ("poster_url", "duration_ms", "mime_type"):
                    if row.get(opt) is not None:
                        item[opt] = row[opt]
                items.append(item)
    return items
