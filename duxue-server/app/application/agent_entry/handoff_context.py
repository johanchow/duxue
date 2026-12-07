"""Application-layer thread history projection and unified Skill Handoff Context.

Lives in ``app/application/agent_entry/`` (Application layer):
- Projects recent thread turns into a sanitized model-facing ``previous_context``
  (text window + anonymized ``image_refs`` such as ``hist_img_1``).
- Keeps a request-scoped whitelist mapping (``authorized_history_images``) from
  sanitized ref -> authorized OSS key for the current thread & owner.
- Resolves model-selected ``source_image_refs`` strictly against that whitelist.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.application.queries.run_transcript import select_recent_utterances

MAX_EFFECTIVE_ATTACHMENTS = 4


def build_adult_thread_context(
    recent: Sequence[Any],
    *,
    artifact_summary_loader: Callable[[str], dict[str, Any] | None] | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], dict[str, str]]:
    """Project delivered turns (reverse-chronological) into sanitized context + image whitelist."""
    if not recent:
        return None, [], {}

    visible: list[dict[str, Any]] = []
    domain: list[dict[str, Any]] = []
    for turn in reversed(recent):
        pair = [
            {
                "turn_id": turn.id,
                "author": "ward",
                "text": turn.content,
                "attachment_refs": list(turn.attachments or ()),
            },
            {
                "turn_id": turn.id,
                "author": "companion",
                "text": (turn.reply or {}).get("content", ""),
            },
        ]
        visible.extend(pair)
        saved = (
            (turn.continuation or {}).get("window")
            if (turn.reply or {}).get("state_token")
            else None
        )
        if saved and saved[-1].get("author") == "companion":
            domain = [*saved[:-1], {**saved[-1], "text": pair[-1]["text"]}]
        else:
            domain.extend(pair)

    transcript, _ = select_recent_utterances(visible, exclude_turn_id=None)
    window, _ = select_recent_utterances(domain, exclude_turn_id=None)

    authorized_history_images: dict[str, str] = {}
    key_to_ref: dict[str, str] = {}
    projected_window: list[dict[str, Any]] = []
    for row in transcript:
        entry: dict[str, Any] = {"author": row["author"], "text": row["text"]}
        refs: list[str] = []
        for key in row.get("attachment_refs") or ():
            if not isinstance(key, str) or not key:
                continue
            ref = key_to_ref.get(key)
            if ref is None:
                ref = f"hist_img_{len(authorized_history_images) + 1}"
                key_to_ref[key] = ref
                authorized_history_images[ref] = key
            refs.append(ref)
        if refs:
            entry["image_refs"] = refs
        projected_window.append(entry)

    previous = recent[0]
    prev_reply = previous.reply or {}
    previous_context: dict[str, Any] = {
        "window": projected_window,
        "request": previous.content,
        "reply": str(prev_reply.get("content") or "")[:2000],
    }
    if authorized_history_images:
        previous_context["available_history_image_refs"] = list(
            authorized_history_images.keys()
        )
    if prev_reply.get("artifact_type"):
        previous_context["artifact_type"] = prev_reply["artifact_type"]

    prev_artifact_id = prev_reply.get("artifact_id")
    if not prev_artifact_id and isinstance(prev_reply.get("artifacts"), list):
        for art in reversed(prev_reply["artifacts"]):
            if isinstance(art, dict) and art.get("artifact_id"):
                prev_artifact_id = art["artifact_id"]
                break
    if prev_artifact_id:
        previous_context["artifact_id"] = str(prev_artifact_id)
        if artifact_summary_loader is not None:
            summary = artifact_summary_loader(str(prev_artifact_id))
            if summary is not None:
                previous_context["artifact_summary"] = summary

    return previous_context, window, authorized_history_images


def resolve_authorized_history_images(
    refs: Sequence[str] | None,
    authorized_history_images: Mapping[str, str] | None,
    *,
    limit: int = MAX_EFFECTIVE_ATTACHMENTS,
) -> list[str]:
    """Translate model-selected sanitized image refs into authorized OSS keys."""
    if not refs or not authorized_history_images:
        return []
    resolved: list[str] = []
    seen: set[str] = set()
    for ref in refs:
        if not isinstance(ref, str):
            continue
        key = authorized_history_images.get(ref.strip())
        if key and key not in seen:
            seen.add(key)
            resolved.append(key)
            if len(resolved) >= limit:
                break
    return resolved


def effective_attachments_for_step(
    current_attachments: Sequence[str],
    source_image_refs: Sequence[str] | None,
    authorized_history_images: Mapping[str, str] | None,
    *,
    limit: int = MAX_EFFECTIVE_ATTACHMENTS,
) -> list[str]:
    """Assemble authorized attachments for a skill step without blindly dumping history."""
    merged: list[str] = []
    seen: set[str] = set()
    for key in current_attachments or ():
        if isinstance(key, str) and key and key not in seen:
            seen.add(key)
            merged.append(key)
            if len(merged) >= limit:
                return merged
    for key in resolve_authorized_history_images(
        source_image_refs, authorized_history_images, limit=limit
    ):
        if key not in seen:
            seen.add(key)
            merged.append(key)
            if len(merged) >= limit:
                break
    return merged
