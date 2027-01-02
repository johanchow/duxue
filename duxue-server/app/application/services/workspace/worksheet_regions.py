"""Local crops are advisory. Original page coordinates and numbering stay authoritative."""
import base64
from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import copy_context
from io import BytesIO

from PIL import Image

from app.agent_runtime.registry import ToolContext
from app.application.tools.atomic.image_tools import handle_image_inspect_crop
from app.infrastructure.ai.errors import ModelGatewayError


def valid_box(box):
    return (isinstance(box, (tuple, list)) and len(box) == 4
            and all(type(v) in (int, float) for v in box)
            and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)


def partition_boxes(image_data_url: str) -> list[tuple[list[float], tuple[float, float, float, float]]]:
    """Return (crop_box, primary_zone) tiles with 5% overlap for dense or double-A4 pages."""
    ratio = 1.0
    if isinstance(image_data_url, str) and "," in image_data_url:
        try:
            raw = base64.b64decode(image_data_url.split(",", 1)[1])
            with Image.open(BytesIO(raw)) as im:
                if im.height > 0:
                    ratio = im.width / im.height
        except Exception:
            ratio = 1.0
    if ratio > 1.35:
        return [
            ([0.0, 0.0, 0.525, 1.0], (0.0, 0.0, 0.5, 1.0)),
            ([0.475, 0.0, 1.0, 1.0], (0.5, 0.0, 1.0, 1.0)),
        ]
    return [
        ([0.0, 0.0, 0.525, 0.525], (0.0, 0.0, 0.5, 0.5)),
        ([0.475, 0.0, 1.0, 0.525], (0.5, 0.0, 1.0, 0.5)),
        ([0.0, 0.475, 0.525, 1.0], (0.0, 0.5, 0.5, 1.0)),
        ([0.475, 0.475, 1.0, 1.0], (0.5, 0.5, 1.0, 1.0)),
    ]


def map_crop_box(crop_box, local_box) -> list[float] | None:
    """Project a tile-local normalized bbox [x1,y1,x2,y2] back to original-page [0..1] coordinates."""
    if not (valid_box(crop_box) and valid_box(local_box)):
        return None
    cx1, cy1, cx2, cy2 = crop_box
    cw, ch = cx2 - cx1, cy2 - cy1
    mapped = [
        round(max(0.0, min(1.0, cx1 + local_box[0] * cw)), 4),
        round(max(0.0, min(1.0, cy1 + local_box[1] * ch)), 4),
        round(max(0.0, min(1.0, cx1 + local_box[2] * cw)), 4),
        round(max(0.0, min(1.0, cy1 + local_box[3] * ch)), 4),
    ]
    return mapped if valid_box(mapped) else None


def in_primary_zone(page_box, primary_zone) -> bool:
    """Center-point ownership rule to deduplicate questions across overlapping tile seams."""
    if not valid_box(page_box):
        return True
    mx = (page_box[0] + page_box[2]) / 2
    my = (page_box[1] + page_box[3]) / 2
    px1, py1, px2, py2 = primary_zone
    in_x = px1 <= mx < px2 or (px2 >= 1.0 and px1 <= mx <= 1.0)
    in_y = py1 <= my < py2 or (py2 >= 1.0 and py1 <= my <= 1.0)
    return in_x and in_y


_crop_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="worksheet-crop")


def reread(image, regions, read, *, timeout=None):
    """At most four ambiguous locations per pass, never a chain of model tool turns."""
    def inspect(key, box):
        try:
            ctx = ToolContext(actor_id="local", actor_role="ward", extras={"source_images": [image]})
            crop = handle_image_inspect_crop({"image_ref": 0, "box": box}, ctx)
            if crop.get("ok"):
                return read(key, crop["data_url"])
        except (ModelGatewayError, ValueError, TimeoutError, OSError):
            return None

    candidates = [(key, box) for key, box in regions if valid_box(box)][:4]
    jobs = [(key, _crop_pool.submit(copy_context().run, inspect, key, box)) for key, box in candidates]
    done, pending = wait([job for _, job in jobs], timeout=timeout)
    for job in pending:
        job.cancel()
    return {key: value for key, job in jobs if job in done and (value := job.result()) is not None}


def refine_questions(image, page, propose, request):
    def read(index, crop):
        original = page.questions[index]
        detail = propose("edu.worksheet-page", {
            **request, "region_instruction": "只转写这一个题块，保留原题号。未完整看清题面和作答时 legible=false。",
            "label": original.label,
        }, [crop])
        if detail and detail.complete and len(detail.questions) == 1:
            row = detail.questions[0]
            if row.label == original.label and row.legible and row.stem.strip() and row.student_answer.strip():
                return original.model_copy(update={"stem": row.stem, "student_answer": row.student_answer,
                                                   "legible": True})

    results = reread(
        image,
        ((i, getattr(q, "bbox", None)) for i, q in enumerate(page.questions) if not getattr(q, "legible", True)),
        read,
    )
    return [results.get(i, q) for i, q in enumerate(page.questions)]


def positioned(rows):
    """Page-local badge numbers. Keep a card without a pin if there is no clear space."""
    boxes = [r["bbox"] for r in rows if valid_box(r.get("bbox"))]
    used = []
    badge = 0
    result = []
    for row in rows:
        item = {**row, "mark_anchor": None}
        if row.get("status") != "correct":
            badge += 1
            item["badge_no"] = badge
        result.append(item)
        box = row.get("bbox")
        if not valid_box(box) or boxes.count(box) != 1:
            continue
        left, top, right, bottom = box
        mid = (top + bottom) / 2
        anchor = row.get("mark_anchor")
        candidates = []
        if (isinstance(anchor, list) and len(anchor) == 2 and all(type(v) in (int, float) for v in anchor)
                and left - .08 <= anchor[0] <= right + .08 and top - .06 <= anchor[1] <= bottom + .06):
            candidates.append(anchor)
        candidates.extend([(right + .032, mid), (left - .032, mid), (right - .032, top - .024),
                           (right - .032, bottom + .024), (right - .032, mid)])
        for x, y in candidates:
            if not (.03 <= x <= .97 and .02 <= y <= .98):
                continue
            if any(abs(x - a) < .064 and abs(y - b) < .044 for a, b in used):
                continue
            if any(l - .026 < x < r + .026 and t - .018 < y < b + .018
                   for l, t, r, b in boxes if [l, t, r, b] != list(box)):
                continue
            item["mark_anchor"] = [x, y]
            used.append((x, y))
            break
    return result


def position_blocks(blocks):
    result = list(blocks)
    pages = {}
    for i, block in enumerate(blocks):
        if block.get("kind") == "grading_item":
            pages.setdefault(block.get("page"), []).append(i)
    for indices in pages.values():
        for i, row in zip(indices, positioned([blocks[i] for i in indices]), strict=True):
            result[i] = row
    return result
