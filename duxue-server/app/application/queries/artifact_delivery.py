"""Read one immutable version and construct a fresh, audience-specific view."""

import base64
import json
from hashlib import sha256
from io import BytesIO
from typing import Literal

from fastapi import HTTPException
from PIL import Image
from sqlalchemy import or_

from app.application.capabilities.creative.creative_tools import (
    render_mermaid,
    verify_svg_diagram,
)
from app.application.capabilities.shared_tools.office_export import (
    _render_svg_to_png_bytes,
)
from app.application.commands.artifact_media_async import media_view
from app.application.queries.materials import _owned, _snapshot, unavailable
from app.infrastructure.persistence.models import InteractiveCourseware, now

Audience = Literal["teacher", "student"]
Mode = Literal["prepare", "present", "study", "print"]
POLICY = "delivery-1"


def _load(db, actor, artifact_id, version):
    # The courseware editor also permits the owner's committed temporary versions.
    if actor.role != "ward":
        row = (
            db.query(InteractiveCourseware)
            .filter_by(id=str(artifact_id), owner_id=actor.user_id)
            .filter(
                InteractiveCourseware.retention_status.in_(("temporary", "saved")),
                or_(
                    InteractiveCourseware.saved,
                    InteractiveCourseware.expires_at.is_(None),
                    InteractiveCourseware.expires_at > now(),
                ),
            )
            .populate_existing()
            .one_or_none()
        )
        if row is not None:
            if not row.branch:
                raise unavailable()
            snapshot = _snapshot(db, row, version)
            baseline = row.payload.get("baselines", {}).get(
                snapshot.get("baseline_hash"), {}
            )
            return row, {**snapshot, "baseline": baseline}
    row = _owned(db, actor.user_id, actor.role, artifact_id)
    return row, _snapshot(db, row, version)


def _picture(block, owner):
    """Strip metadata, active content, source URLs and alternate text before review."""
    if block["kind"] == "diagram":
        svg = block.get("source") or block.get("svg") or ""
        if block.get("format") == "mermaid":
            svg = render_mermaid(svg)
        if not verify_svg_diagram(svg)[0]:
            raise ValueError
        raw = _render_svg_to_png_bytes(svg)
    else:
        image = media_view([block], owner)[0].get("data_url") or ""
        header, _, data = image.partition(",")
        if header not in (
            "data:image/png;base64",
            "data:image/jpeg;base64",
            "data:image/webp;base64",
        ):
            raise ValueError
        raw = base64.b64decode(data, validate=True)
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise ValueError
    with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as img:
        if img.width * img.height > 16_000_000:
            raise ValueError
        img.thumbnail((1600, 1600))
        rgba = img.convert("RGBA")
        clean = Image.new("RGB", rgba.size, "white")
        clean.paste(rgba, mask=rgba.getchannel("A"))
        stream = BytesIO()
        clean.save(stream, "PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _segments(snapshot, owner):
    """Only these fields can be considered for distribution. Never copy whole blocks."""
    if isinstance(snapshot, list):
        for page in snapshot:
            yield "body", _text(page.get("text"))
        return
    if "steps" in snapshot:
        baseline = snapshot.get("baseline", {})
        yield "prompt", _text(baseline.get("stem_text"))
        for step in snapshot["steps"]:
            yield (
                "step",
                "\n".join(
                    filter(
                        None, (_text(step.get("title")), _text(step.get("action_what")))
                    )
                ),
            )
            yield "teacher", _text(step.get("thinking_why"))
        yield "teacher", _text(baseline.get("summary_answer"))
        for answer in baseline.get("final_answers", []):
            yield "teacher", _text(answer)
        return
    for block in snapshot.get("blocks", []):
        kind = block.get("kind")
        if block.get("required") and (
            kind in ("markdown", "text")
            and not _text(block.get("text") or block.get("content"))
            or kind in ("grading_item", "variant_question")
            and not _text(block.get("stem"))
        ):
            yield "missing", "缺少必要正文"
            continue
        if kind in ("markdown", "text"):
            for part in _text(block.get("text") or block.get("content")).split("\n\n"):
                yield "body", part.strip()
        elif kind in ("variant_question", "grading_item"):
            yield "prompt", _text(block.get("stem"))
            answers = block.get("reference_answers")
            if isinstance(answers, dict) and answers:
                yield (
                    "teacher",
                    "参考答案：" + "；".join(str(v) for v in answers.values()),
                )
            yield "teacher", _text(block.get("explanation"))
            yield "teacher", _text(block.get("rubric"))
            if block.get("needs_manual_review"):
                yield "teacher", "待人工复核"
        elif kind == "teaching_notes":
            yield "teacher", _text(block.get("text"))
        elif kind in ("diagram", "illustration", "image_asset") and not block.get(
            "source_op"
        ):
            try:
                yield "image", _picture(block, owner)
            except (OSError, ValueError, Image.DecompressionBombError, HTTPException):
                yield "missing", "图示暂不可用"
        else:
            yield (
                "missing" if block.get("required") else "omitted",
                "部分内容无法安全展示",
            )


def get_delivery(
    db, actor, artifact_id, version, audience, mode, approved="", reveal=0
):
    ward = actor.role == "ward"
    if ward and (audience != "student" or mode != "study" or approved or reveal):
        raise HTTPException(403, "没有该交付权限")
    if (
        mode == "prepare"
        and audience != "teacher"
        or mode in ("study", "present")
        and audience != "student"
        or audience == "teacher"
        and approved
        or reveal
        and mode != "present"
    ):
        raise HTTPException(422, "受众与用途不匹配")
    if not 1 <= version <= 2147483647:
        raise HTTPException(422, "无效版本")
    row, snapshot = _load(db, actor, artifact_id, version)
    teacher = audience == "teacher"
    selected = set(approved.split(",")) if approved else set()
    blocks, candidates, warnings = [], [], set()
    if isinstance(snapshot, dict) and snapshot.get("verification_status") in (
        "low_confidence",
        "needs_manual_review",
        "partial_needs_review",
    ):
        warnings.add("内容尚待复核")
    blocked = False
    steps = 0
    for index, (kind, value) in enumerate(_segments(snapshot, actor.user_id)):
        if not value:
            continue
        if kind in ("missing", "omitted"):
            warnings.add(value)
            blocked |= kind == "missing"
            continue
        if kind == "teacher" and not teacher:
            continue
        block = (
            {"kind": "image_asset", "data_url": value}
            if kind == "image"
            else {"kind": "text", "text": value}
        )
        if kind != "teacher":
            # Selection keys identify exact reviewed fields, never grant access.
            identity = [
                POLICY,
                actor.user_id,
                str(artifact_id),
                version,
                index,
                kind,
                value,
            ]
            key = sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[
                :24
            ]
            if mode == "prepare":
                candidates.append({"id": key, **block})
            if not teacher and not ward:
                if key not in selected:
                    continue
                selected.remove(key)
        if kind == "step" and mode == "present":
            steps += 1
            if steps > reveal:
                continue
        blocks.append(block)
        if not teacher and mode == "print" and kind == "prompt":
            blocks.append({"kind": "write_space"})
    if selected:
        raise HTTPException(409, "所选片段已变更，请重新复核")
    if reveal > steps:
        raise HTTPException(422, "没有对应的演示步骤")
    if not blocks and not steps:
        blocked = True
        warnings.add("暂无可交付内容，请先复核材料")
    if isinstance(row, InteractiveCourseware):
        warnings.add("仅展示复核后的静态步骤")
    if blocked:
        blocks = []
        candidates = []
    title = snapshot.get("title") if isinstance(snapshot, dict) else None
    if teacher and mode == "print":
        title = "教师用 · " + (title or row.title or "教学资源")
    return {
        "artifact_id": str(artifact_id),
        "version": version,
        "mode": mode,
        "audience": audience,
        "policy": POLICY,
        "title": (title or row.title) if teacher else "学习材料",
        "blocks": blocks,
        "warnings": sorted(warnings),
        "delivery_grade": "blocked" if blocked else "static" if warnings else "ready",
        "allowed_actions": []
        if blocked
        else (
            ["export_pdf", "export_png"]
            if mode == "print"
            else ["reveal_next"]
            if steps > reveal
            else []
        ),
        **({"candidates": candidates} if mode == "prepare" else {}),
    }
