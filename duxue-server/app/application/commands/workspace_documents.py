"""Authorized, versioned commands for adult grading reports and lesson packs."""

from copy import deepcopy
from hashlib import sha256

from fastapi import HTTPException

from app.agent_specs.execution_trace import private_materials
from app.application.commands import artifact_media_async, artifact_workspace
from app.application.gates.catalog import policy_runner
from app.application.services.workspace import education_workspace as workspace
from app.application.tools.atomic.creative_tools import (
    render_mermaid,
    verify_mermaid_diagram,
    verify_svg_diagram,
)
from app.contexts.artifact_workspace.domain.revision import (
    checked_replacement,
    retained_metadata,
    revision_anchors,
)
from app.infrastructure.persistence.models import (
    ArtifactCommand,
    ArtifactVersion,
    ConversationThread,
    CreativeWork,
    EduArtifact,
    GradingReport,
    LessonPack,
    now,
)


def honest(phase, doc):
    if not isinstance(doc, workspace.Document):
        return False
    if doc.kind == "creative_work":
        if not doc.blocks:
            return False
        for block in doc.blocks:
            if block.get("kind") == "diagram":
                fmt = str(block.get("format") or "svg").lower()
                src = str(block.get("source") or block.get("svg") or "")
                ok, _ = (
                    verify_svg_diagram(src)
                    if fmt == "svg"
                    else verify_mermaid_diagram(src)
                    if fmt == "mermaid"
                    else (False, "unsupported")
                )
                if not ok:
                    return False
        return doc.verified_items == (
            workspace.evidence_digest(
                {
                    "title": doc.title,
                    "blocks": doc.blocks,
                    "instruction": doc.instruction,
                }
            ),
        )
    kind = "variant_question" if doc.kind == "lesson_pack" else "grading_item"
    items = [block for block in doc.blocks if block["kind"] == kind]
    evidence = tuple(
        workspace.evidence_digest(block)
        for block in items
        if not block["needs_manual_review"]
    )
    has_teaching_notes = kind == "variant_question" and any(
        block.get("kind") == "teaching_notes" and str(block.get("text") or "").strip()
        for block in doc.blocks
    )
    return (
        evidence == doc.verified_items
        and (bool(items) or has_teaching_notes)
        and all(
            (b["status"] == "needs_manual_review" and b["needs_manual_review"])
            or (
                kind == "variant_question"
                and b["status"] == "not_applicable"
                and not b["needs_manual_review"]
                and (b.get("profile") or {}).get("verifiability") == "open_rubric"
            )
            or (
                not b["needs_manual_review"]
                and b.get("reference_answers")
                and b["status"]
                in (
                    {"verified"}
                    if kind == "variant_question"
                    else {"correct", "partial", "incorrect"}
                )
            )
            for b in items
        )
    )


def require_review(doc, phase):
    runner = policy_runner({"artifact.verification_honesty": honest})
    if not runner.allows({"artifact.verification_honesty"}, phase=phase, candidate=doc):
        raise HTTPException(422, "无法交付尚未核验的产物")


def _audio_url(row, block, version):
    from app.application.tools.atomic.audio_tools import owns_audio

    if block.get("kind") == "audio_asset" and owns_audio(row.owner_id, block.get("asset_key")):
        return f"/api/v1/artifacts/{row.id}/audio/{block['block_id']}?version={version}"
    return None


def audio_items(row, blocks, version):
    from app.application.tools.atomic.audio_tools import AUDIO_MIME

    return [
        {"kind": "audio", "url": url, "title": block["title"], "mime_type": AUDIO_MIME}
        for block in blocks
        if (url := _audio_url(row, block, version))
    ]


def read_audio(db, row, block_id, version):
    from app.application.tools.atomic.audio_tools import MAX_AUDIO_BYTES
    from app.infrastructure.storage.object_storage import storage

    snapshot = artifact_workspace.view(db, row, version_no=version)["pages"]
    for block in snapshot["blocks"]:
        if block.get("block_id") == str(block_id) and _audio_url(row, block, version):
            try:
                return storage.read_limited(block["asset_key"], MAX_AUDIO_BYTES), block["title"]
            except FileNotFoundError:
                break
    raise HTTPException(404, "音频不可用")


def _enforce_task_contract(doc, task_contract=None):
    """Hard-block safety/answer leaks; honestly downgrade completeness gaps to draft_needs_review instead of dropping drafts."""
    from app.contexts.artifact_workspace.domain.v2_contract import (
        TaskContract,
        apply_deterministic_repairs,
        plan_doc_repairs,
        validate_blocks_against_contract,
    )

    raw = task_contract or (doc.context or {}).get("task_contract")
    if not raw:
        return None
    contract = raw if isinstance(raw, TaskContract) else TaskContract.model_validate(raw)
    actions = plan_doc_repairs(contract, doc.blocks)
    repaired_blocks = apply_deterministic_repairs(doc.blocks, actions)
    result = validate_blocks_against_contract(contract, repaired_blocks)
    if result.hard_blocked:
        raise HTTPException(
            422,
            f"触碰交付硬红线: {', '.join(result.violations)}",
        )
    remaining_actions = [a.model_dump() for a in plan_doc_repairs(contract, repaired_blocks)]
    return {
        "contract": contract.model_dump(),
        "blocks": repaired_blocks,
        "delivery_grade": result.delivery_grade,
        "review_warnings": result.review_warnings,
        "repair_actions": remaining_actions,
    }


def create(
    db,
    doc,
    owner,
    thread,
    keys,
    role="guardian",
    *,
    material_refs=(),
    task_contract=None,
):
    require_review(doc, "write")
    contract_outcome = _enforce_task_contract(doc, task_contract)
    effective_blocks = contract_outcome["blocks"] if contract_outcome else doc.blocks
    cls = (
        LessonPack
        if doc.kind == "lesson_pack"
        else CreativeWork
        if doc.kind == "creative_work"
        else GradingReport
    )
    payload = {"source_keys": keys, "generation": thread.history_generation}
    if doc.kind == "creative_work":
        payload["owner_role"] = role
    root = cls(
        owner_id=owner,
        owner_role="ward" if role == "ward" else "guardian",
        container_kind="block_doc",
        title=doc.title,
        source_thread_id=thread.id,
        expires_at=None,
        photos=list(doc.source_images),
        payload=payload,
    )
    db.add(root)
    db.flush()
    version = {"title": doc.title, "blocks": effective_blocks, "context": doc.context or {}}
    if contract_outcome:
        version["task_contract"] = contract_outcome["contract"]
        version["delivery_grade"] = contract_outcome["delivery_grade"]
        if contract_outcome["review_warnings"]:
            version["review_warnings"] = contract_outcome["review_warnings"]
        if contract_outcome["repair_actions"]:
            version["repair_actions"] = contract_outcome["repair_actions"]
    if doc.fragment_origins:
        version["fragment_origins"] = doc.fragment_origins
    if material_refs:
        version["material_refs"] = list(material_refs)
    db.add(
        ArtifactVersion(
            artifact_id=root.id,
            version_no=1,
            payload=version,
        )
    )
    artifact_media_async.queue_illustrations(db, root, version, doc.instruction, role)
    require_review(doc, "respond")
    media = audio_items(root, doc.blocks, 1)
    return {
        **({"media": media} if media else {}),
        "artifact_id": root.id,
        "artifact_type": doc.kind,
        "content": workspace.delivery_summary(doc),
        "title": doc.title,
        "version": 1,
        "verification_status": "creative" if doc.kind == "creative_work" else (
            "partial_needs_review" if any(block.get("needs_manual_review") for block in doc.blocks) else "verified"
        ),
        "act": "artifact",
        "mode": "guardian_explain",
    }


def revise_from_document(
    db, doc, owner, artifact_id, *, material_refs=(), task_contract=None
):
    """Publish a new version (v2+) on an existing owned document artifact."""
    require_review(doc, "write")
    row = owned(db, owner, artifact_id, lock=True)
    if row.artifact_type != doc.kind:
        raise HTTPException(409, "修订目标与产物类型不一致")
    current_view = artifact_workspace.view(db, row)
    prev_version = current_view["version"]
    snapshot = deepcopy(current_view["pages"])
    contract_outcome = _enforce_task_contract(
        doc, task_contract or snapshot.get("task_contract")
    )
    effective_blocks = contract_outcome["blocks"] if contract_outcome else doc.blocks
    metadata = retained_metadata(snapshot, effective_blocks)
    refs = list(snapshot.get("material_refs", []))
    for ref in material_refs:
        if ref not in refs:
            refs.append(ref)
    blocks = {
        **metadata,
        "title": doc.title,
        "blocks": effective_blocks,
        "context": doc.context or {},
        "change_summary": workspace.delivery_summary(doc),
        **(
            {
                "task_contract": contract_outcome["contract"],
                "delivery_grade": contract_outcome["delivery_grade"],
                **(
                    {"review_warnings": contract_outcome["review_warnings"]}
                    if contract_outcome["review_warnings"]
                    else {}
                ),
                **(
                    {"repair_actions": contract_outcome["repair_actions"]}
                    if contract_outcome["repair_actions"]
                    else {}
                ),
            }
            if contract_outcome
            else {}
        ),
        **({"material_refs": refs} if refs else {}),
    }
    artifact_workspace.apply(db, row, "revise", blocks)
    row.expires_at = None
    artifact_media_async.queue_illustrations(
        db, row, blocks, doc.instruction, row.payload.get("owner_role", "guardian")
    )
    result = view(db, row)
    row.title = result["title"]
    media = audio_items(row, doc.blocks, result["version"])
    return {
        **({"media": media} if media else {}),
        "artifact_id": str(row.id),
        "artifact_type": row.artifact_type,
        "content": f"已从 v{prev_version} 修订至 v{result['version']}。{blocks['change_summary']}",
        "title": result["title"],
        "version": result["version"],
        "verification_status": result["verification_status"],
        "act": "artifact",
        "mode": "guardian_explain",
    }


def owned(db, owner, artifact_id, lock=False):
    from sqlalchemy import or_

    from app.infrastructure.persistence.models import ConversationThread

    q = db.query(EduArtifact).filter(
        EduArtifact.id == str(artifact_id),
        EduArtifact.owner_id == owner,
        EduArtifact.artifact_type.in_(
            ("grading_report", "lesson_pack", "creative_work")
        ),
        or_(EduArtifact.saved, EduArtifact.expires_at.is_(None), EduArtifact.expires_at > now()),
    )
    row = (q.with_for_update() if lock else q).populate_existing().one_or_none()
    if row and row.artifact_type == "creative_work" and row.payload.get("owner_role","ward") == "ward":
        raise HTTPException(404,"资源不可用")
    if row and not row.saved:
        thread = db.get(ConversationThread, row.source_thread_id)
        if (
            not thread
            or thread.deleted
            or thread.history_generation != row.payload["generation"]
        ):
            row = None
    if not row:
        raise HTTPException(404, "资源不存在或已过期")
    return row


def _hydrate_references(db, owner_id, blocks):
    """Safely resolve exact-version content_ref and stage_ref without leaking across owners."""
    from app.application.commands.edu_contents import resolve_content
    from app.contexts.artifact_workspace.domain.v2_contract import ContentRef

    hydrated = []
    for block in blocks:
        item = block
        cref = item.get("content_ref")
        if isinstance(cref, dict) and cref.get("content_id") and cref.get("version"):
            try:
                parsed = ContentRef.model_validate(cref)
                resolved = resolve_content(db, owner_id=owner_id, ref=parsed)
                item = {**item, "resolved_content": resolved, "content_available": True}
            except (HTTPException, ValueError):
                item = {**item, "content_available": False}

        if item.get("kind") == "stage_ref":
            stage_id = str(item.get("artifact_id") or "")
            stage_ver = item.get("version")
            summary = {"artifact_id": stage_id, "version": stage_ver, "available": False}
            if stage_id and isinstance(stage_ver, int) and stage_ver >= 1:
                stage_row = (
                    db.query(EduArtifact)
                    .filter(
                        EduArtifact.id == stage_id,
                        EduArtifact.owner_id == str(owner_id),
                        EduArtifact.container_kind == "interactive_stage",
                    )
                    .one_or_none()
                )
                if stage_row is not None and db.get(ArtifactVersion, (stage_row.id, stage_ver)) is not None:
                    summary = {
                        "artifact_id": stage_row.id,
                        "version": stage_ver,
                        "title": stage_row.title,
                        "container_kind": "interactive_stage",
                        "available": True,
                    }
            item = {**item, "stage_summary": summary}
        hydrated.append(item)
    return hydrated


def view(db, row, *, for_revision=False, version_no=None):
    data = artifact_workspace.view(db, row, version_no=version_no)
    version = data.pop("pages")
    blocks = _hydrate_references(
        db, row.owner_id, artifact_media_async.media_view(version["blocks"], row.owner_id)
    )
    for idx, block in enumerate(blocks):
        if url := _audio_url(row, block, data["version"]):
            blocks[idx] = {**block, "data_url": url}
        if block.get("kind") == "diagram" and block.get("format") == "mermaid":
            try:
                blocks[idx] = {
                    **block,
                    "format": "svg",
                    "source": render_mermaid(block["source"]),
                }
            except ValueError:
                blocks[idx] = {
                    "kind": "markdown",
                    "heading": "旧版图表未能渲染",
                    "text": "请修订此图表后再使用。",
                }
    job = (row.payload or {}).get("media_job") or {}
    media_status = job.get("status") if job.get("version") == data["version"] else None
    media_message = job.get("message") if media_status else None
    if any(
        b.get("kind") == "illustration" and b.get("prompt") and not b.get("data_url")
        for b in blocks
    ):
        if media_status not in {"queued", "running", "failed"}:
            media_status, media_message = "incomplete", "此历史版本未包含已完成的插画"

    elif media_status is None and any(b.get("asset_key") for b in blocks):
        media_status = "ready"
    if row.artifact_type == "grading_report" and not for_revision:
        from app.application.services.workspace.worksheet_regions import position_blocks
        blocks = position_blocks(blocks)
    data["title"] = row.payload.get("library_title") or version["title"]
    return {
        **data,
        "blocks": blocks,
        "revision_anchors": revision_anchors(version["blocks"]),
        **{
            k: version[k]
            for k in ("block_sources", "fragment_origins")
            if version.get(k)
        },
        **(
            {"material_refs": version["material_refs"]}
            if version.get("material_refs")
            else {}
        ),
        "page_count": len(row.photos or []),
        "change_summary": version.get("change_summary"),
        "media_status": media_status,
        "media_message": media_message,
        "artifact_type": row.artifact_type,
        "container_kind": row.container_kind,
        "layout_mode": version.get("layout_mode") or "scroll",
        "delivery_grade": version.get("delivery_grade") or "verified",
        **(
            {"review_warnings": version["review_warnings"]}
            if version.get("review_warnings")
            else {}
        ),
        **(
            {"repair_actions": version["repair_actions"]}
            if version.get("repair_actions")
            else {}
        ),
        **(
            {"task_contract": version["task_contract"]}
            if version.get("task_contract")
            else {}
        ),
        **({"delivery_context": version.get("context", {})} if for_revision else {}),
        "verification_status": "creative"
        if row.artifact_type == "creative_work"
        else "partial_needs_review"
        if any(b.get("needs_manual_review") for b in blocks)
        else "verified",
    }


def _revision_thread(db, row, owner, origin_thread):
    if not origin_thread or (not row.saved and str(origin_thread) != str(row.source_thread_id)):
        return None
    return db.query(ConversationThread).filter_by(
        id=str(origin_thread), guardian_id=owner, deleted=False
    )


def _record_revision_reply(db, row, owner, body, reply, origin_thread, generation):
    """Append the receipt only to the conversation generation that requested it."""
    from uuid import uuid4

    from app.infrastructure.persistence.models import GuardianConversationTurn

    query = _revision_thread(db, row, owner, origin_thread)
    if query is None or generation is None:
        return
    thread = query.filter_by(history_generation=generation).with_for_update().populate_existing().one_or_none()
    if thread is None:
        return
    thread.version += 1
    message_id = str(uuid4())
    db.add(
        GuardianConversationTurn(
            id=message_id,
            thread_id=thread.id,
            generation=thread.history_generation,
            position=thread.version,
            command_id=message_id,
            mode="guardian_explain",
            content=body.instruction,
            attachments=[],
            reply={**reply, "message_id": message_id},
            continuation={},
        )
    )
    return message_id


def change(db, owner, artifact_id, body, *, origin_thread=None):
    from app.application.queries.materials import resolve

    # Preserve pre-selection command receipts exactly.
    exclude = set() if body.target else {"target", "material_refs"}
    digest = sha256(body.model_dump_json(exclude=exclude).encode()).hexdigest()

    def checked(*, lock=True):
        row = owned(db, owner, artifact_id, lock=lock)
        receipt = db.get(ArtifactCommand, (row.id, body.command_id))
        if (
            receipt
            and receipt.digest != digest
            or not receipt
            and row.revision != body.expected_revision
        ):
            raise HTTPException(409, "资源已更新，请刷新")
        return row, receipt

    # Revision reads may load media. Recheck the revision and receipt under lock at publication.
    row, receipt = checked(lock=body.action != "revise")
    if receipt:
        return receipt.result
    blocks = None
    if body.action == "revise":
        query = _revision_thread(db, row, owner, origin_thread)
        origin_generation = (
            query.with_entities(ConversationThread.history_generation).scalar()
            if query is not None
            else None
        )
        original = view(db, row, for_revision=True)
        snapshot = deepcopy(artifact_workspace.view(db, row)["pages"])
        selected = body.target
        instruction = body.instruction
        keys = row.payload["source_keys"]
        images = list(row.photos)
        thread_id = row.source_thread_id
        role = row.payload.get("owner_role", "guardian")
        if selected:
            if str(selected.ref_id) != row.id:
                raise HTTPException(422, "修订目标不属于当前产物")
            if selected.version != original["version"]:
                raise HTTPException(409, "请重新选择当前版本的片段")
            anchors = original["revision_anchors"]
            if selected.anchor_id not in anchors:
                raise HTTPException(422, "无法唯一定位可修订片段")
            index = anchors.index(selected.anchor_id)
            if original["media_status"] in ("queued", "running"):
                raise HTTPException(409, "请等待素材生成完成再修改")
            materials = resolve(db, owner, role, body.material_refs)
            instruction = materials.include(instruction)
            images.extend(materials.images.values())
            original["revision_target"] = {
                "index": index,
                "anchor_id": selected.anchor_id,
                "block_id": original["blocks"][index].get("block_id")
                or f"legacy-{index}",
            }
        db.commit()
        from app.application.agent_entry.adult_turn import prepare_adult_document
        from app.application.services.creative.creative_photos import (
            PhotoUnavailable,
        )

        try:
            with private_materials(body.material_refs):
                doc = prepare_adult_document(
                    owner=owner,
                    content=instruction,
                    keys=keys,
                    skill="edu.lesson_pack"
                    if original["artifact_type"] == "lesson_pack"
                    else "edu.creative_studio"
                    if original["artifact_type"] == "creative_work"
                    else "edu.worksheet_review",
                    previous=deepcopy(original),
                    source_images=images,
                    thread_id=thread_id,
                    role=role,
                )
        except PhotoUnavailable as error:
            row, receipt = checked()
            if receipt:
                return receipt.result
            reply = error.reply(revision=True)
            message_id = _record_revision_reply(
                db, row, owner, body, reply, origin_thread, origin_generation
            )
            result = {**view(db, row), **reply}
            if message_id:
                result["message_id"] = message_id
            db.add(
                ArtifactCommand(
                    artifact_id=row.id,
                    command_id=body.command_id,
                    digest=digest,
                    result=result,
                )
            )
            db.commit()
            return result
        require_review(doc, "write")
        row, receipt = checked()
        if receipt:
            return receipt.result
        proposed = doc.blocks
        if selected:
            resolve(db, owner, role, body.material_refs, pinned=materials)
            try:
                proposed = checked_replacement(
                    snapshot["blocks"], original["blocks"], doc.blocks, index
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        metadata = retained_metadata(snapshot, proposed)
        refs = list(snapshot.get("material_refs", []))
        if selected:
            sources = []
            for ref in body.material_refs:
                if ref.wire() not in refs:
                    refs.append(ref.wire())
                if ref.wire() not in sources:
                    sources.append(ref.wire())
            if sources:
                metadata.setdefault("block_sources", {})[selected.anchor_id] = sources
        blocks = {
            **metadata,
            "title": snapshot["title"] if selected else doc.title,
            "blocks": proposed,
            "context": doc.context or {},
            "change_summary": workspace.delivery_summary(doc),
            **({"material_refs": refs} if refs else {}),
        }
    if body.action == "rename":
        artifact_workspace.rename_saved(db, row, body.instruction)
        row.payload = {**row.payload, "library_title": row.title}
    else:
        artifact_workspace.apply(db, row, body.action, blocks)
    row.expires_at = None
    if body.action in {"save", "rename"}:
        artifact_media_async.authorize_metadata_change(row, body.expected_revision)
    if blocks:
        artifact_media_async.queue_illustrations(
            db, row, blocks, doc.instruction, row.payload.get("owner_role", "guardian")
        )
    result = view(db, row)
    row.title = result["title"]
    if blocks:
        media = audio_items(row, doc.blocks, result["version"])
        reply = {
            **({"media": media} if media else {}),
            "content": f"已从 v{original['version']} 修订至 v{result['version']}。{blocks['change_summary']}",
            "artifacts": [{
                "artifact_id": str(row.id),
                "artifact_type": row.artifact_type,
                "title": result["title"],
                "version": result["version"],
                "verification_status": result["verification_status"],
            }],
        }
        message_id = _record_revision_reply(db, row, owner, body, reply, origin_thread, origin_generation)
        if message_id:
            result["message_id"] = message_id
    db.add(
        ArtifactCommand(
            artifact_id=row.id, command_id=body.command_id, digest=digest, result=result
        )
    )
    db.commit()
    return result


def delete_saved(db, owner, artifact_id, expected_revision):
    try:
        row = owned(db, owner, artifact_id, lock=True)
    except HTTPException as error:
        if error.status_code == 404:
            return
        raise
    if row.revision != expected_revision:
        raise HTTPException(409, "资源版本已更新")
    artifact_workspace.delete_saved(db, row)
    db.commit()
