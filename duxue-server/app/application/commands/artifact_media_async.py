"""Async Celery worker commit helpers preserving three-layer idempotency and CAS."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import Any

from sqlalchemy.orm import Session

from app.application.commands import artifact_workspace
from app.infrastructure.persistence.models import ArtifactCommand, EduArtifact


def publish_async_artifact_revision(
    db: Session,
    *,
    artifact_id: str,
    revision_id: str,
    frozen_base_version: int,
    frozen_state_revision: int,
    candidate_payload: dict[str, Any],
) -> dict[str, Any]:
    """Commit an async worker result using revision_id deduplication and frozen CAS.

    Three-layer separation:
    1. User command idempotency is handled at API entry by (owner_id/artifact_id, command_id).
    2. Worker redelivery deduplication uses (artifact_id, f"worker:{revision_id}").
    3. Write-back concurrency guard uses frozen (base_version_no, state_revision) CAS.
    """
    worker_key = f"worker:{revision_id}"

    row = (
        db.query(EduArtifact)
        .filter(EduArtifact.id == str(artifact_id))
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        return {"status": "missing"}

    existing = db.get(ArtifactCommand, (str(artifact_id), worker_key))
    if existing is not None:
        return {"status": "duplicate_skipped", "result": existing.result}

    current_version = row.branch[row.cursor]
    if current_version != frozen_base_version or row.revision != frozen_state_revision:
        return {
            "status": "stale_rejected",
            "current_version": current_version,
            "current_revision": row.revision,
        }

    result = artifact_workspace.apply(db, row, "revise", candidate_payload)
    if isinstance(candidate_payload, dict) and candidate_payload.get("title"):
        row.title = str(
            (row.payload or {}).get("library_title") or candidate_payload["title"]
        )[:80]
    digest = sha256(
        json.dumps(candidate_payload, ensure_ascii=False, sort_keys=True).encode(
            "utf-8"
        )
    ).hexdigest()
    db.add(
        ArtifactCommand(
            artifact_id=row.id,
            command_id=worker_key,
            digest=digest,
            result=result,
        )
    )
    db.commit()
    return {"status": "published", "result": result}


def queue_illustrations(db, row, payload, instruction, role):
    """Record the frozen request in the transaction that creates its version."""
    from time import time
    from uuid import uuid4

    from app.application.commands.problem_solving import schedule_after_commit
    from app.workers.celery_tasks import render_creative_illustrations

    if not any(
        b.get("kind") == "illustration" and b.get("prompt") and not b.get("asset_key")
        for b in payload["blocks"]
    ):
        return
    job_id = str(uuid4())
    row.payload = {
        **row.payload,
        "media_job": {
            "id": job_id,
            "status": "queued",
            "version": row.branch[row.cursor],
            "revision": row.revision,
            "instruction": instruction,
            "role": role,
            "at": time(),
        },
    }
    artifact_id = row.id
    schedule_after_commit(
        db, job_id, lambda: render_creative_illustrations.delay(artifact_id, job_id)
    )


def authorize_metadata_change(row, expected_revision):
    """Saving/renaming the identical source creates a fresh write-back authorization."""
    from uuid import uuid4

    job = row.payload.get("media_job")
    if (
        job
        and job["status"] in {"queued", "running"}
        and job["version"] == row.branch[row.cursor]
        and job["revision"] == expected_revision
        and expected_revision != row.revision
    ):
        row.payload = {
            **row.payload,
            "media_job": {
                **job,
                "revision": row.revision,
                "publication_id": str(uuid4()),
            },
        }


def lock_artifact(db, artifact_id):
    return (
        db.query(EduArtifact)
        .filter_by(id=artifact_id)
        .populate_existing()
        .with_for_update()
        .one_or_none()
    )


def _generate_asset(owner, role, prompt, job_key):
    import base64
    import io

    from PIL import Image

    from app.agent_runtime.registry import ToolContext, ToolExecutor
    from app.application.agent_entry.role_policy import evaluate_role_policy
    from app.application.capabilities.shared_tools.core_tools import build_default_registries
    from app.infrastructure.storage.object_storage import storage

    tools, skills = build_default_registries()
    policy = evaluate_role_policy(role=role)
    if "edu.creative_studio" not in {s["id"] for s in skills.visible_catalog(policy)}:
        raise ValueError("当前角色未启用插画创作")
    outcome = ToolExecutor(tools).execute(
        tool_id="media.generate_image",
        args={"prompt": prompt},
        ctx=ToolContext(
            actor_id=owner, actor_role=role, extras={"idempotency_key": job_key}
        ),
        policy=policy,
        active_tools=frozenset(skills.get("edu.creative_studio").tools),
    )
    data = outcome.data or {}
    if outcome.status != "ok" or data.get("status") != "ok":
        _ERROR_LABELS = {
            "tool_timeout": "生图服务响应超时",
            "tool_unavailable": "生图服务暂不可用",
            "tool_capacity_exhausted": "生图服务当前繁忙，请稍后重试",
        }
        detail = (
            data.get("message")
            or _ERROR_LABELS.get(str(outcome.error_code or ""), "")
            or "插画生成未完成"
        )
        raise ValueError(f"插画生成未完成（{detail}）" if detail != "插画生成未完成" else detail)
    raw = base64.b64decode(data["data_url"].split(",", 1)[1], validate=True)
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError("插画文件过大")
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != "PNG":
            raise ValueError("生图服务未返回 PNG")
        image.verify()
    key = f"guardian/{owner}/creative/{sha256(raw).hexdigest()}.png"
    storage.write_generated_png(key, raw)
    return key


def media_view(blocks, owner):
    import base64

    from app.infrastructure.storage.object_storage import storage

    result = []
    for block in blocks:
        key = block.get("asset_key")
        if (
            block.get("kind") in {"illustration", "photo", "image_asset"}
            and key
            and key.startswith(f"guardian/{owner}/creative/")
        ):
            raw = storage.read_limited(key, 10 * 1024 * 1024)
            mime = "image/jpeg" if block["kind"] == "photo" else "image/png"
            block = {
                **block,
                "data_url": f"data:{mime};base64," + base64.b64encode(raw).decode(),
            }
        result.append(block)
    return result


def render_illustrations(db, artifact_id, job_id):
    from time import time

    from app.application.capabilities.creative.creative_studio import review_delivery

    row = lock_artifact(db, artifact_id)
    job = row and row.payload.get("media_job")
    if not job or job["id"] != job_id or job["status"] != "queued":
        return "skipped"
    if row.revision != job["revision"] or row.branch[row.cursor] != job["version"]:
        row.payload = {
            **row.payload,
            "media_job": {
                **job,
                "status": "failed",
                "message": "版本已变更，旧插画任务已取消",
            },
        }
        db.commit()
        return "stale"
    from fastapi import HTTPException

    from app.application.commands.workspace_documents import owned

    try:
        owned(db, row.owner_id, row.id)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        row.payload = {
            **row.payload,
            "media_job": {**job, "status": "failed", "message": "来源资源已不可用"},
        }
        db.commit()
        return "stale"
    payload = artifact_workspace.view(db, row)["pages"]
    owner, photos = row.owner_id, tuple(row.photos or ())
    row.payload = {
        **row.payload,
        "media_job": {**job, "status": "running", "at": time()},
    }
    db.commit()  # Claim before external I/O. Redelivery must never repeat an uncertain provider call.
    try:
        blocks = []
        single_illustration = (
            len(payload["blocks"]) == 1
            and payload["blocks"][0].get("kind") == "illustration"
        )
        for block in payload["blocks"]:
            if (
                block.get("kind") == "illustration"
                and block.get("prompt")
                and not block.get("asset_key")
            ):
                key = _generate_asset(
                    owner,
                    job["role"],
                    block["prompt"],
                    job_id + ":" + block["block_id"],
                )
                block = {
                    **block,
                    "asset_key": key,
                    "note": "",
                    **({"direct_image_export": True} if single_illustration else {}),
                }
            blocks.append(block)
        reason = review_delivery(
            job["instruction"],
            payload.get("context", {}),
            payload["title"],
            media_view(blocks, owner),
            photos,
        )
        if reason:
            raise ValueError(reason)
        failure = None
    except ValueError as exc:
        failure = str(exc)[:300]
    except Exception:  # noqa: BLE001 - every claimed job must finish or report uncertainty
        failure = "插画生成或验收未完成，请重新发起修订"
    row = lock_artifact(db, artifact_id)
    current = row and row.payload.get("media_job", {})
    if not current or current.get("id") != job_id or current.get("status") != "running":
        return "stale"
    if row.revision != current["revision"] or row.branch[row.cursor] != job["version"]:
        failure = "版本已变更，旧插画未发布"
    row.payload = {
        **row.payload,
        "media_job": {
            **current,
            "status": "failed" if failure else "ready",
            "message": failure or "插画已生成",
        },
    }
    if failure:
        db.commit()
        return "failed"
    return publish_async_artifact_revision(
        db,
        artifact_id=artifact_id,
        revision_id=current.get("publication_id", job_id),
        frozen_base_version=job["version"],
        frozen_state_revision=current["revision"],
        candidate_payload={**payload, "blocks": blocks},
    )["status"]


def recover_media_jobs(db, dispatch, *, timestamp):
    """Recover missed post-commit sends; never replay an ambiguous provider charge."""
    from sqlalchemy import and_, or_

    job = EduArtifact.payload["media_job"]
    candidates = (
        db.query(EduArtifact)
        .filter(
            EduArtifact.artifact_type == "creative_work",
            or_(
                and_(
                    job["status"].as_string() == "queued",
                    job["at"].as_float() < timestamp - 60,
                ),
                and_(
                    job["status"].as_string() == "running",
                    job["at"].as_float() < timestamp - 600,
                ),
            ),
        )
        .order_by(job["at"].as_float())
        .limit(50)
        .with_for_update(skip_locked=True)
        .all()
    )
    pending = []
    for row in candidates:
        current = row.payload["media_job"]
        updated = {**current, "at": timestamp}
        if current["status"] == "running":
            updated.update(
                status="failed", message="未收到插画服务的完成回执，请检查后再重试"
            )
        else:
            pending.append((row.id, current["id"]))
        row.payload = {**row.payload, "media_job": updated}
    db.commit()
    for args in pending:
        dispatch(*args)
