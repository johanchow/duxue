"""Read ambiguous Ward submissions before the original-page evidence gate."""
from collections import Counter

from app.agent_specs.worksheet_review import MixedPage, Position
from app.application.services.workspace import education_workspace as ws
from app.application.services.workspace.worksheet_regions import (
    in_primary_zone,
    map_crop_box,
    partition_boxes,
    reread,
)
from app.infrastructure.ai.client import model_time_budget, remaining_model_time
from app.infrastructure.ai.native_tools import ReadBatch


def submit_page(image, instruction):
    step = ws.proposal("edu.main-agent", {
        "actor_role": "ward", "message": instruction, "page_count": 1,
        "worksheet_submission": True, "worksheet_submission_required": True,
        "locked_skill": "edu.worksheet_review", "skills": [], "general_tools": [],
        "worksheet_guidance": "只提交原图中实际写出的作答和位置，不能补答或猜测。",
    }, [image])
    if not isinstance(step, ReadBatch) or len(step.calls) != 1 or step.calls[0].tool_id != "check_written_page":
        raise ValueError("worksheet submission missing")
    return MixedPage.model_validate(step.calls[0].arguments)


def refine_page(image, page, *, seconds):
    if seconds < 2 or not page.unreadable:
        return page
    numbers = Counter(page.unreadable + [q.number for q in [*page.written, *page.responses]])
    positions = Counter(pos.number for pos in page.positions)
    regions = [(pos.number, pos.bbox) for pos in page.positions
               if pos.number in page.unreadable and numbers[pos.number] == positions[pos.number] == 1
               and 1 <= pos.number <= page.total]
    if not regions:
        return page

    def read(number, crop):
        remaining_model_time()
        detail = submit_page(crop, f"仅转写原页第 {number} 题，保留该编号。")
        rows = [*detail.written, *detail.responses]
        if len(rows) == 1 and rows[0].number == number and not detail.unreadable:
            return detail

    result = page.model_copy(deep=True)
    with model_time_budget(seconds):
        details = reread(image, regions, read, timeout=seconds)
    for number, detail in details.items():
        if len(result.written) + len(detail.written) > 40 or len(result.responses) + len(detail.responses) > 40:
            continue
        result.unreadable.remove(number)
        result.written.extend(detail.written)
        result.responses.extend(detail.responses)
    return result


def read_page_partitioned(image, *, seconds=50):
    """Fallback for dense or double-A4 pages: split geometrically, read in parallel, merge & dedupe."""
    if seconds < 4:
        return None
    tiles = partition_boxes(image)

    def read_tile(index, crop):
        remaining_model_time()
        return submit_page(crop, "这是整页作业的一个局部区域，请逐题核对区域内完整可见的作答，提交题号和位置。")

    with model_time_budget(seconds):
        results = reread(image, [(i, crop) for i, (crop, _) in enumerate(tiles)], read_tile, timeout=seconds)
    if not results:
        return None

    written, responses, unreadable, positions = [], [], [], []
    seen_numbers: set[int] = set()
    next_reading_no = 1
    numbering = "printed" if all(p.numbering == "printed" for p in results.values()) else "reading_order"
    for idx in sorted(results):
        tile_page = results[idx]
        crop_box, primary_zone = tiles[idx]
        pos_by_num = {pos.number: pos for pos in tile_page.positions}
        num_map: dict[int, int] = {}

        def _accept(local_no: int) -> int | None:
            pos = pos_by_num.get(local_no)
            mapped_box = map_crop_box(crop_box, pos.bbox) if pos else None
            if mapped_box is not None and not in_primary_zone(mapped_box, primary_zone):
                return None
            if numbering == "printed":
                if local_no in seen_numbers or not (1 <= local_no <= 100):
                    return None
                target = local_no
            else:
                nonlocal next_reading_no
                if next_reading_no > 100:
                    return None
                target = next_reading_no
                next_reading_no += 1
            seen_numbers.add(target)
            num_map[local_no] = target
            if mapped_box is not None and len(positions) < 100:
                positions.append(Position(number=target, bbox=mapped_box, check=pos.check if pos else None))
            return target

        for row in tile_page.written:
            if len(written) >= 40:
                break
            target = _accept(row.number)
            if target is not None:
                written.append(row.model_copy(update={"number": target}))
        for row in tile_page.responses:
            if len(responses) >= 40:
                break
            target = _accept(row.number)
            if target is not None:
                responses.append(row.model_copy(update={"number": target}))
        for local_no in tile_page.unreadable:
            if len(unreadable) >= 40:
                break
            target = _accept(local_no)
            if target is not None:
                unreadable.append(target)

    if not (written or responses or unreadable):
        return None
    total = min(100, max(len(seen_numbers), max(seen_numbers, default=1)))
    return MixedPage(
        numbering=numbering,
        total=total,
        written=written,
        responses=responses,
        unreadable=unreadable,
        positions=positions,
    )
