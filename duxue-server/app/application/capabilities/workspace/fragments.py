"""Turn-local handles for material already checked by the producing skill."""

from dataclasses import dataclass
from uuid import uuid4

from app.application.capabilities.creative.audio_tools import owns_audio


@dataclass(frozen=True)
class Fragment:
    block: dict
    origin: dict

    def describe(self, ref):
        return {
            "ref": ref,
            "kind": self.block["kind"],
            "preview": str(
                self.block.get("text")
                or self.block.get("caption")
                or self.block.get("title")
                or ""
            )[:300],
        }


def collect(doc, skill, step, owner):
    if doc.delivery_note:
        return {}
    result = {}
    for index, block in enumerate(doc.blocks):
        if block.get("kind") not in {
            "markdown",
            "diagram",
            "image_asset",
            "audio_asset",
        } or block.get("source_op"):
            continue
        key = block.get("asset_key")
        if block["kind"] == "audio_asset" and not owns_audio(owner, key):
            continue
        if block["kind"] == "image_asset" and (
            not isinstance(key, str)
            or not key.startswith(f"guardian/{owner}/creative/")
            or ".." in key
            or owns_audio(owner, key)
        ):
            continue
        result[f"step-{step}-block-{index + 1}"] = Fragment(
            dict(block), {"skill": skill, "step": step, "index": index}
        )
    return result


def reuse(raw, fragments):
    """Never merge model-supplied fields into the original payload."""
    ref = raw["fragment_ref"]
    fragment = fragments.get(ref) if isinstance(ref, str) else None
    if not fragment or raw["kind"] != fragment.block["kind"]:
        raise ValueError("引用的本轮片段不存在或类型不匹配")
    return {**fragment.block, "block_id": str(uuid4())}, fragment.origin
