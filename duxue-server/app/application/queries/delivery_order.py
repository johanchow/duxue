"""Read-only ordering suggestion for a teacher's explicit selection."""

import json

from fastapi import HTTPException

from app.agent_specs.release_runtime import configured_call
from app.application.capabilities.workspace import education_workspace
from app.application.queries.materials import _owned, _snapshot, unavailable


@configured_call
def suggest_order(db, actor, items, instruction):
    if len({(item["id"], item["version"]) for item in items}) != len(items):
        raise HTTPException(422, "请勿重复选择同一版本")
    summaries = []
    for index, item in enumerate(items, 1):
        row = _owned(db, actor.user_id, actor.role, item["id"])
        if not row.saved or item["version"] not in row.branch:
            raise unavailable()
        data = _snapshot(db, row, item["version"])
        snapshot = data if isinstance(data, dict) else {}
        blocks = snapshot.get("steps") or snapshot.get("blocks") or []
        summaries.append(
            {
                "number": index,
                "title": (snapshot.get("title") or row.title or "")[:160],
                "type": row.artifact_type,
                "outline": [
                    str(b.get("title") or b.get("heading") or "")[:80]
                    for b in blocks[:8]
                ],
            }
        )
    db.close()
    # The main agent proposes a permutation. No tool or skill is dispatched.
    try:
        step = education_workspace.run_main_step(
            role=actor.role,
            owner=actor.user_id,
            content="按要求排列所选材料的讲解顺序。仅在 respond.answer 返回全部编号组成的 JSON 数组，每个编号一次。"
            + instruction,
            previous={"materials": summaries},
            remaining_skill_budget=0,
        )
        order = json.loads(step.answer) if step.action == "respond" else None
        if (
            isinstance(order, list)
            and all(type(n) is int for n in order)
            and sorted(order) == list(range(1, len(items) + 1))
        ):
            return [items[n - 1] for n in order]
    except (ValueError, TypeError, RuntimeError):
        pass
    raise HTTPException(502, "暂时无法建议顺序，请保留原顺序或手动调整")
