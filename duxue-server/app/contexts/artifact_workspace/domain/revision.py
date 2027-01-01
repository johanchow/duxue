"""A revision can replace one addressed block without rewriting its neighbours."""

from collections import Counter


def block_anchor(block, index):
    return str(block.get("block_id") or f"block-{index + 1}")


def revision_anchors(blocks):
    anchors = [block_anchor(block, i) for i, block in enumerate(blocks)]
    counts = Counter(anchors)
    return [
        key
        if counts[key] == 1
        and len(key) <= 128
        and block.get("kind")
        in {
            "markdown",
            "diagram",
            "teaching_notes",
            "variant_question",
            "illustration",
            "photo",
            "video_ref",
        }
        else None
        for key, block in zip(anchors, blocks, strict=True)
    ]


def checked_replacement(snapshot, visible, proposed, index):
    """Compare the reviewed view, but keep persisted neighbours byte-for-byte."""
    if (
        not 0 <= index < len(snapshot)
        or len(snapshot) != len(visible)
        or len(proposed) != len(visible)
    ):
        raise ValueError("局部修订不能增删其他内容")
    for i, (old, new) in enumerate(zip(visible, proposed, strict=True)):
        if not old.get("block_id") and new.get("block_id") == f"legacy-{i}":
            new = {k: v for k, v in new.items() if k != "block_id"}
        # Display URLs can expire without any change to the referenced asset.
        if old.get("asset_key") and new.get("asset_key"):
            old = {k: v for k, v in old.items() if k != "data_url"}
            new = {k: v for k, v in new.items() if k != "data_url"}
        if i != index:
            if old != new:
                raise ValueError("修改涉及其他片段，请扩大复核范围")
            continue
        if (
            old.get("block_id") != new.get("block_id")
            or old["kind"] != new["kind"]
            or old == new
        ):
            raise ValueError("未能在所选位置完成修改")
        replacement = new
    return [replacement if i == index else block for i, block in enumerate(snapshot)]


def retained_metadata(snapshot, blocks):
    """Keep precise attribution only when both the anchor and content still match."""
    original = {block_anchor(b, i): b for i, b in enumerate(snapshot["blocks"])}
    unchanged = {
        block_anchor(b, i)
        for i, b in enumerate(blocks)
        if original.get(block_anchor(b, i)) == b
    }
    result = {}
    for field in ("block_sources", "fragment_origins"):
        kept = {k: v for k, v in snapshot.get(field, {}).items() if k in unchanged}
        if kept:
            result[field] = kept
    return result
