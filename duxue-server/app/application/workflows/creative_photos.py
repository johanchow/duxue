"""Acquire only turn-local search results through the authorized image search tool."""

import base64
from hashlib import sha256

from fastapi import HTTPException

from app.application.agent.registry import ToolContext, ToolExecutor
from app.application.agent.role_policy import evaluate_role_policy
from app.application.tools.core_tools import build_default_registries


def photo_failure(reason):
    return HTTPException(422, reason + "。可上传实拍照片，或改用示意图。")


def photo_candidates(block, ctx):
    tools, skills = build_default_registries()
    skill = skills.get("edu.creative_studio")
    spec = tools.get_spec("web.search")
    if (
        not skill
        or ctx.actor_role not in skill.allowed_roles
        or "web.search" not in skill.tools
        or not spec
        or ctx.actor_role not in spec.allowed_roles
    ):
        raise photo_failure("当前无法使用图片检索")
    searcher = ctx.extras.get("web_search")
    ref = block.get("photo_ref")
    if searcher and isinstance(ref, str) and ref in searcher.photos:
        refs = [
            ref,
            *(other for other in searcher.photo_groups.get(ref, ()) if other != ref),
        ]
    else:
        result = ToolExecutor(tools).execute(
            tool_id="web.search",
            args={
                "query": block["query"],
                "mode": "image",
                "learning_purpose": "查找创作所需的实拍照片",
            },
            ctx=ctx,
            policy=evaluate_role_policy(role=ctx.actor_role),
            active_tools=frozenset(skill.tools),
        )
        status = (
            result.data.get("status") if result.status == "ok" else result.error_code
        )
        if status != "found":
            reasons = {
                "timeout": "图片检索超时",
                "tool_timeout": "图片检索超时",
                "budget_exhausted": "本轮图片检索预算已用尽",
                "no_match": "未检索到匹配的实拍照片",
            }
            raise photo_failure(reasons.get(status, "图片检索服务暂不可用"))
        refs = [
            row.get("photo_ref")
            for row in result.data.get("results", [])
            if isinstance(row, dict)
        ]
        searcher = ctx.extras.get("web_search")
        if not searcher or not refs:
            raise photo_failure("检索结果未包含可验证的照片")

    downloaded = False
    for ref in refs[:3]:
        try:
            candidate = searcher.photo(ref)
        except ValueError:
            continue
        downloaded = True
        yield candidate
    if not downloaded:
        raise photo_failure("候选照片未能下载或未通过图片校验")


def materialize_photos(
    blocks,
    preview_blocks,
    requested,
    owner,
    ctx,
    *,
    content,
    previous,
    title,
    images,
    review,
):
    """Verify candidate pixels in the merged page before storing accepted assets."""
    from app.infrastructure.storage.object_storage import storage

    if not owner:
        raise photo_failure("缺少照片资产归属")
    ctx = ctx or ToolContext(actor_id=owner, actor_role="guardian")
    assets = {}
    for index, block in enumerate(blocks):
        if block["block_id"] not in requested:
            continue
        for source, source_title, jpeg in photo_candidates(block, ctx):
            key = f"guardian/{owner}/creative/{sha256(jpeg).hexdigest()}.jpg"
            photo = {
                "kind": "photo",
                "block_id": block["block_id"],
                "asset_key": key,
                "caption": block["caption"],
                "source_title": source_title,
                "source_url": source,
            }
            visible = {
                **photo,
                "data_url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
            }
            preview_blocks[index] = visible
            if len(requested) == 1:
                rejection = review(content, previous, title, preview_blocks, images)
            else:
                rejection = review(block["query"], {}, source_title, [visible], ())
            if not rejection:
                blocks[index] = photo
                assets[key] = jpeg
                break
        else:
            raise photo_failure("候选照片均未通过来源与画面核对")
    if len(requested) > 1 and review(content, previous, title, preview_blocks, images):
        raise photo_failure("包含照片的作品未通过交付核验")
    for key, jpeg in assets.items():
        storage.write_reviewed_photo(key, jpeg)
