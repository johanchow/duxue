"""Read one immutable version and construct a fresh, audience-specific view."""

import base64
import json
from hashlib import sha256
from io import BytesIO
from typing import Literal

from fastapi import HTTPException
from PIL import Image
from sqlalchemy import or_

from app.application.commands.artifact_media_async import media_view
from app.application.queries.materials import _owned, _snapshot, unavailable
from app.application.queries.stage_observation import approved_for_study, owned_stage
from app.application.tools.atomic.creative_tools import (
    render_mermaid,
    verify_svg_diagram,
)
from app.application.tools.atomic.office_export import (
    _render_svg_to_png_bytes,
)
from app.infrastructure.media.diagram_cache import raster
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
            if (row.payload or {}).get("owner_role") == "ward":
                raise unavailable()
            if not row.branch:
                raise unavailable()
            snapshot = _snapshot(db, row, version)
            baseline = row.payload.get("baselines", {}).get(
                snapshot.get("baseline_hash"), {}
            )
            return row, {**snapshot, "baseline": baseline}
    row = _owned(db, actor.user_id, actor.role, artifact_id)
    return row, _snapshot(db, row, version)


def _picture(block, owner, resolve_svg):
    """Strip metadata, active content, source URLs and alternate text before review."""
    if block["kind"] == "diagram":
        svg = block.get("source") or block.get("svg") or ""
        mermaid = block.get("format") == "mermaid"

        if not mermaid:
            svg = resolve_svg(svg)

        def render():
            source = render_mermaid(svg) if mermaid else svg
            if not verify_svg_diagram(source)[0]:
                raise ValueError
            return _render_svg_to_png_bytes(source)

        raw = raster(sha256(json.dumps([mermaid, svg]).encode()).hexdigest(), render)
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


def _has_static_steps(snapshot):
    return isinstance(snapshot, dict) and any(
        _text(step.get("title")) or _text(step.get("action_what"))
        for step in snapshot.get("steps") or ()
    )


def _segments(snapshot):
    """Only these fields can be considered for distribution. Never copy whole blocks."""
    if isinstance(snapshot, list):
        for page in snapshot:
            yield "body", _text(page.get("text"))
        return
    if "steps" in snapshot:
        # HTML-only versions can store the author request as the baseline stem.
        if not _has_static_steps(snapshot):
            return
        baseline = snapshot.get("baseline", {})
        if "principle_demo" not in (
            baseline.get("subject"), snapshot.get("verification_scope")
        ):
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
    for block_index, block in enumerate(snapshot.get("blocks", [])):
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
            # A paragraph may be approved on its own. Bind its heading to
            # the same reviewed text (including the selection digest).
            heading = _text(block.get("heading"))
            for part in _text(block.get("text") or block.get("content")).split("\n\n"):
                text = part.strip()
                if heading and text:
                    yield "paragraph", (block_index, heading, text)
                else:
                    yield "body", text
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
            yield "image", block
        else:
            yield (
                "missing" if block.get("required") else "omitted",
                "部分内容无法安全展示",
            )


def _verified_stage(snapshot, version):
    if not _text(snapshot.get("html_document")):
        return False
    status = snapshot.get("verification_status")
    if "delivery_grade" in snapshot:
        return snapshot["delivery_grade"] == "verified" and status in (
            "verified", "low_confidence"
        )
    # Pre-grade CoursewareVersion snapshots: require the original verification
    # and linked baseline, never default a malformed modern grade to verified.
    return (
        status == "verified"
        and snapshot.get("version_no") == version
        and isinstance(snapshot.get("steps"), list)
        and bool(_text(snapshot.get("baseline_hash")))
        and snapshot["baseline_hash"] == snapshot.get("baseline", {}).get("baseline_hash")
        and "review_warnings" not in snapshot
        and "review_notes" not in snapshot
    )


def _stage_error(snapshot, reason):
    hint = "请改用静态步骤" if _has_static_steps(snapshot) else "此版本没有可展示的静态步骤"
    return HTTPException(409, f"{reason}，{hint}")


def _project_stage(actor, artifact_id, version, audience, mode, snapshot, stage, render_stage):
    from app.infrastructure.media.html_sandbox import check_html_static_safety

    source = snapshot["html_document"]
    if check_html_static_safety(source):
        raise _stage_error(snapshot, "互动内容未通过检查")
    try:
        html = render_stage(
            source, snapshot.get("runtime_libs"), guardian_view=False
        )
    except (ValueError, OSError, TypeError) as exc:
        raise _stage_error(snapshot, "互动资源不可用") from exc
    teaching = snapshot.get("teaching") if snapshot.get("delivery_grade") == "verified" else None
    # Approve the actual student runtime, including the CSP and bundled libraries.
    key = sha256(
        json.dumps(
            [POLICY, str(actor.user_id), str(artifact_id), version, "stage", html, *([teaching] if teaching else [])],
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    if mode == "present" and key != stage:
        raise HTTPException(409, "互动内容已变化，请重新复核")
    return {
        "artifact_id": str(artifact_id),
        "version": version,
        "mode": mode,
        "audience": audience,
        "policy": POLICY,
        "title": "原理示意模型" if snapshot.get("verification_scope") == "principle_demo" else "互动演示",
        "stage": {"id": key, "html": html, **({"teaching": teaching} if teaching else {})},
        "blocks": [],
        "warnings": [],
        "delivery_grade": "ready",
        "allowed_actions": [],
        **({"candidates": []} if mode == "prepare" else {}),
    }


def get_delivery(
    db, actor, artifact_id, version, audience, mode, approved="", reveal=0, stage="",
    *, render_stage, resolve_svg,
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
    if stage and (
        approved
        or reveal
        or not (
            (ward and mode == "study" and stage == "study")
            or (mode == "prepare" and stage == "preview")
            or (mode == "present" and len(stage) == 64)
        )
    ):
        raise HTTPException(422, "请单独复核整份互动内容")
    if not 1 <= version <= 2147483647:
        raise HTTPException(422, "无效版本")
    if ward and stage == "study":
        row, snapshot = owned_stage(db, actor.user_id, actor.role, artifact_id, version)
    else:
        row, snapshot = _load(db, actor, artifact_id, version)
    title_fallback = row.title
    interactive = isinstance(row, InteractiveCourseware)
    # Read-only HTTP projection. Copy the last ORM fields before returning the connection.
    db.close()
    can_preview = interactive and (
        approved_for_study(snapshot) if ward else _verified_stage(snapshot, version)
    )
    if stage:
        if not can_preview:
            raise _stage_error(snapshot, "互动版本不可用")
        return _project_stage(
            actor, artifact_id, version, audience, mode, snapshot, stage, render_stage
        )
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
    last_section = None
    for index, (kind, value) in enumerate(_segments(snapshot)):
        if not value:
            continue
        if kind in ("missing", "omitted"):
            warnings.add(value)
            blocked |= kind == "missing"
            continue
        if kind == "teacher" and not teacher:
            continue
        prefix = ""
        if kind == "paragraph":
            section, heading, text = value
            value = text if text.splitlines()[0] == heading else f"{heading}\n{text}"
        if kind == "image":
            if value["kind"] == "diagram":
                # Preselect by source, then require the exact reviewed pixels as well.
                prefix = sha256(
                    json.dumps([index, value], sort_keys=True).encode()
                ).hexdigest()[:4]
                if (
                    not teacher
                    and not ward
                    and not any(k.startswith(prefix) for k in selected)
                ):
                    continue
            try:
                value = _picture(value, actor.user_id, resolve_svg)
            except (OSError, ValueError, Image.DecompressionBombError, HTTPException):
                warnings.add("图示暂不可用")
                blocked = True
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
                str(actor.user_id),
                str(artifact_id),
                version,
                index,
                kind,
                value,
            ]
            key = sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[
                :24
            ]
            if prefix:
                key = prefix + key[len(prefix) :]
            if mode == "prepare":
                candidates.append({"id": key, **block})
            if not teacher and not ward:
                if key not in selected:
                    continue
                selected.remove(key)
        if kind == "paragraph":
            # Show the heading on the first selected paragraph only. Each
            # candidate still carries the full context when reviewed alone.
            if section == last_section:
                block = {"kind": "text", "text": text}
            last_section = section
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
    if interactive and not _has_static_steps(snapshot):
        blocked = True
        warnings.add("此版本没有可展示的静态步骤")
    elif not blocks and not steps:
        blocked = True
        warnings.add("暂无可交付内容，请先复核材料")
    elif interactive:
        warnings.add("仅展示复核后的静态步骤")
    if blocked:
        blocks = []
        candidates = []
    title = snapshot.get("title") if isinstance(snapshot, dict) else None
    if teacher and mode == "print":
        title = "教师用 · " + (title or title_fallback or "教学资源")
    return {
        "artifact_id": str(artifact_id),
        "version": version,
        "mode": mode,
        "audience": audience,
        "policy": POLICY,
        "title": (title or title_fallback) if teacher else "学习材料",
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
        **({"stage_available": True} if can_preview and mode == "prepare" else {}),
        **({"candidates": candidates} if mode == "prepare" else {}),
    }
