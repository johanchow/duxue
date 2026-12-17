"""Student-owned artifact commands. No raw interactive source crosses the API."""

from hashlib import sha256

from fastapi import HTTPException
from pydantic import ValidationError

from app.agent_specs.release_runtime import configured_call
from app.application.commands import artifact_workspace as workspace
from app.application.commands import creative_works, ward_stage
from app.application.queries.materials import unavailable, ward_work
from app.application.queries.stage_observation import owned_stage
from app.infrastructure.ai.errors import ModelGatewayError, ModelTimeBudgetExceeded
from app.infrastructure.persistence.models import (
    ArtifactCommand,
    InteractiveCourseware,
)


def owned(db, owner, identifier, *, lock=False, version=None):
    kind = (
        db.query(InteractiveCourseware.id)
        .filter_by(id=str(identifier), owner_id=owner)
        .first()
    )
    if kind:
        return owned_stage(db, owner, "ward", identifier, version, lock=lock)[0]
    work = ward_work(db, owner, identifier, lock)
    if version is not None and version not in work.branch:
        raise unavailable()
    return work


def project(work, view):
    if isinstance(work, InteractiveCourseware):
        view.pop("pages", None)
        view["source_thread_id"] = work.source_thread_id
    return {**view, "artifact_type": work.artifact_type}


def detail(db, owner, identifier, version=None):
    work = owned(db, owner, identifier, version=version)
    return project(work, workspace.view(db, work, version_no=version))


def revise_page(snapshot, block_id, instruction):
    pages = list(snapshot["pages"])
    index = next(
        (i for i, page in enumerate(pages) if page["block_id"] == str(block_id)), None
    )
    if index is None or not instruction.strip():
        raise HTTPException(422, "请选择页面并说明修改要求")
    try:
        candidate = creative_works.generate(
            {
                "instruction": instruction,
                "selected_page": index + 1,
                "title": snapshot["title"],
                "pages": pages,
            }
        )
    except (ModelGatewayError, ModelTimeBudgetExceeded, ValidationError) as error:
        raise HTTPException(503, "绘本修改暂时未完成，请重试") from error
    if candidate is None:
        raise HTTPException(422, "这次修改需要你先说出自己的创作想法")
    if len(candidate.pages) != 1:
        raise HTTPException(503, "未生成单页修改，请重试")
    pages[index] = dict(candidate.pages[0].model_dump(), block_id=str(block_id))
    return pages


@configured_call
def change(db, owner, identifier, body):
    digest = sha256(body.model_dump_json().encode()).hexdigest()

    def checked():
        work = owned(db, owner, identifier, lock=True)
        prior = db.get(
            ArtifactCommand, (work.id, body.command_id), populate_existing=True
        )
        if prior and prior.digest == digest:
            return work, prior.result
        if prior or work.revision != body.expected_revision:
            raise HTTPException(409, "作品已更新，请刷新后重试")
        return work, None

    work, cached = checked()
    if cached is not None:
        return cached
    if body.material_refs:
        raise HTTPException(422, "当前修改不支持附加材料")
    pages = None
    if body.action == "revise":
        snapshot = workspace.view(db, work)
        target = body.target
        if target and (
            str(target.ref_id) != work.id or target.version != snapshot["version"]
        ):
            raise HTTPException(409, "选中的版本已变化")
        stage = isinstance(work, InteractiveCourseware)
        if stage:
            if target or len(body.instruction) > 1200:
                raise HTTPException(422, "请用简短语音说明互动修改要求")
            if ward_stage.protected_thread(db, owner, work.source_thread_id):
                raise HTTPException(422, "请先回到对话完成当前的探索步骤")
            prompt = work.payload["prompt_text"]
        db.commit()
        if stage:
            try:
                reviewed = ward_stage.generate(
                    str(identifier),
                    prompt,
                    source=snapshot["pages"],
                    instruction=body.instruction,
                )
            except Exception as exc:
                raise HTTPException(503, "修改未通过检查，已保留原版本") from exc
            if reviewed is None:
                raise HTTPException(422, "本次修改未生效，已保留原版本")
            pages = reviewed[1]
        else:
            pages = revise_page(
                snapshot, target.anchor_id if target else None, body.instruction
            )
        work, cached = checked()
        if cached is not None:
            return cached
        if stage and ward_stage.protected_thread(db, owner, work.source_thread_id):
            raise HTTPException(409, "对话状态已变化，未发布本次修改")
    if body.action == "rename":
        result = workspace.rename_saved(db, work, body.instruction)
    else:
        result = workspace.apply(db, work, body.action, pages)
    if isinstance(work, InteractiveCourseware):
        owned_stage(db, owner, "ward", work.id, result["version"])
    result = project(work, result)
    db.add(
        ArtifactCommand(
            artifact_id=work.id,
            command_id=body.command_id,
            digest=digest,
            result=result,
        )
    )
    db.commit()
    return result


def delete(db, owner, identifier, revision):
    work = owned(db, owner, identifier, lock=True)
    if work.revision != revision:
        raise HTTPException(409, "作品已更新，请刷新后重试")
    workspace.delete_saved(db, work)
    db.commit()
