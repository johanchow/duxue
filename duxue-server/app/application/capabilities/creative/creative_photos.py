"""Acquire only turn-local search results through the authorized image search tool."""

import base64
from hashlib import sha256

from fastapi import HTTPException

from app.agent_specs.education_workspace import PhotoRepair
from app.agent_runtime.registry import ToolContext, ToolExecutor
from app.application.agent_entry.role_policy import evaluate_role_policy
from app.application.capabilities.shared_tools.core_tools import build_default_registries
from app.infrastructure.ai.errors import ModelTimeBudgetExceeded


class PhotoUnavailable(HTTPException):
    """A completed interaction with no publishable photo."""

    @classmethod
    def clarification(cls):
        return cls(422, "请指出要替换哪张图，例如所在位置或原图标题。")

    def reply(self, revision=False):
        prefix = "这次没有换图，已保留原版本。" if revision else "这次未完成照片交付。"
        return {
            "content": prefix + self.detail,
            "delivery_status": "not_completed",
            "act": "answer",
        }


def photo_failure(reason):
    return PhotoUnavailable(422, reason + "。可上传实拍照片，或改用示意图。")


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
    if searcher is None:
        from app.infrastructure.ai.learning_search import LearningSearch

        searcher = LearningSearch()
        ctx.extras["web_search"] = searcher
    searcher.exclude_review_time = True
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


def _retarget(blocks, preview, old_id, target, previous, images):
    """Reconstruct a single visual replacement from its immutable baseline."""
    prior = previous.get("blocks", [])
    originals = {b["block_id"]: b for b in prior}
    if (
        target in previous.get("placeholder_ids", ())
        and previous.get("visible_visual_ids")
        and target not in previous.get("explicit_placeholder_ids", ())
    ):
        raise PhotoUnavailable.clarification()
    if originals.get(target, {}).get("kind") not in {
        "diagram",
        "illustration",
        "photo",
    }:
        raise PhotoUnavailable.clarification()
    siblings = [b for b in blocks if b["block_id"] != old_id]
    if siblings != [b for b in prior if b["block_id"] != old_id]:
        raise PhotoUnavailable.clarification()
    blocks[:] = prior
    preview[:] = [
        {**b, "data_url": images[b["asset_key"]]} if b.get("asset_key") in images else b
        for b in prior
    ]
    return next(i for i, b in enumerate(prior) if b["block_id"] == target)


def _select_photo(block, ctx, assess):
    """One alternate query and at most one repair of each field per candidate."""
    query = block["query"]
    seen = set()
    reviews = 0
    failure = "候选照片未通过来源与画面核对"
    for search_round in range(2):
        request = (
            block if search_round == 0 else {**block, "query": query, "photo_ref": None}
        )
        another_query = None
        for source, source_title, jpeg in photo_candidates(request, ctx):
            digest = sha256(jpeg).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            repair = None
            repaired = set()
            while True:
                if reviews >= 6:
                    raise photo_failure(failure)
                reviews += 1
                try:
                    rejection = assess(source, source_title, jpeg, digest, repair)
                except ModelTimeBudgetExceeded as error:
                    raise photo_failure("本轮照片核验已达到时限") from error
                if not rejection:
                    return
                if not isinstance(rejection, PhotoRepair):
                    break
                if rejection.action == "clarify":
                    raise PhotoUnavailable.clarification()
                if rejection.action == "new_source":
                    failure = "现有来源不足以确认照片的地点或主体"
                    if (
                        rejection.value.strip()
                        and rejection.value.strip() != query
                        and not search_round
                    ):
                        another_query = rejection.value.strip()
                    break
                if rejection.action == "next_photo":
                    failure = "候选照片与所需画面不符"
                    break
                if rejection.action in repaired or not rejection.value.strip():
                    raise photo_failure("候选照片的图注或替换位置未能通过核验")
                repaired.add(rejection.action)
                repair = rejection
            if another_query:
                break
        if not another_query:
            break
        query = another_query
    raise photo_failure(failure)


def _lookup_requested_source(block, ctx, previous):
    ref = block.get("photo_ref")
    if not isinstance(ref, str) or not ref:
        return None, None
    searcher = ctx.extras.get("web_search") if ctx else None
    if searcher and ref in getattr(searcher, "photos", {}):
        _, orig_source, orig_title = searcher.photos[ref]
        return orig_source, orig_title
    for entry in (previous or {}).get("tool_results") or ():
        data = entry.get("data") if isinstance(entry, dict) else None
        rows = (data or {}).get("results") if isinstance(data, dict) else None
        for row in rows or ():
            if isinstance(row, dict) and row.get("photo_ref") == ref:
                return row.get("source"), row.get("title")
    return None, None


def _rebind_source_text(text, orig_source, orig_title, new_source, new_title):
    updated = str(text or "")
    if orig_source and new_source and orig_source != new_source:
        updated = updated.replace(orig_source, new_source)
    if orig_title and new_title and orig_title != new_title:
        updated = updated.replace(orig_title, new_title)
    return updated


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
    prior_images,
):
    from app.infrastructure.storage.object_storage import storage

    if not owner:
        raise RuntimeError("缺少照片资产归属")
    ctx = ctx or ToolContext(actor_id=owner, actor_role="guardian")
    assets = {}
    requests = [b for b in blocks if b["block_id"] in requested]
    base_markdown = {
        i: dict(b) for i, b in enumerate(blocks) if b.get("kind") == "markdown"
    }
    dropped_notes: list[str] = []
    dropped_ids: set[str] = set()
    last_error: PhotoUnavailable | None = None
    clarification_detail = PhotoUnavailable.clarification().detail

    for block in requests:
        index = blocks.index(block)
        target = block["block_id"]
        caption = block["caption"]
        orig_source, orig_title = _lookup_requested_source(block, ctx, previous)

        def assess(source, source_title, jpeg, digest, repair, block=block):
            nonlocal index, target, caption
            if repair and repair.action == "target":
                if len(requests) != 1:
                    raise PhotoUnavailable.clarification()
                index = _retarget(
                    blocks, preview_blocks, target, repair.value, previous, prior_images
                )
                target = repair.value
            fallback = bool(
                (orig_source and source != orig_source)
                or (orig_title and source_title != orig_title)
            )
            if repair and repair.action == "caption":
                caption = _rebind_source_text(
                    repair.value, orig_source, orig_title, source, source_title
                )
            elif not repair:
                caption = (
                    _rebind_source_text(
                        block["caption"], orig_source, orig_title, source, source_title
                    )
                    if fallback
                    else block["caption"]
                )
            key = f"guardian/{owner}/creative/{digest}.jpg"
            photo = {
                "kind": "photo",
                "block_id": target,
                "asset_key": key,
                "caption": caption,
                "source_title": source_title,
                "source_url": source,
            }
            visible = {
                **photo,
                "data_url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
            }
            preview_blocks[index] = visible
            rebound_markdown: dict[int, dict] = {}
            for md_idx, orig_md in base_markdown.items():
                if md_idx < len(preview_blocks):
                    if fallback:
                        rebound = {
                            **orig_md,
                            "text": _rebind_source_text(
                                orig_md.get("text", ""),
                                orig_source,
                                orig_title,
                                source,
                                source_title,
                            ),
                        }
                        preview_blocks[md_idx] = rebound
                        rebound_markdown[md_idx] = rebound
                    else:
                        preview_blocks[md_idx] = dict(orig_md)
            context = {
                **previous,
                "photo_review_target": target,
                **(
                    {
                        "resolved_photo_source": {
                            "source_url": source,
                            "source_title": source_title,
                        }
                    }
                    if fallback
                    else {}
                ),
            }
            if len(requests) == 1:
                rejection = review(content, context, title, preview_blocks, images)
            else:
                rejection = review(
                    block["query"],
                    {"photo_review_target": target},
                    source_title,
                    [visible],
                    (),
                )
            if not rejection:
                blocks[index] = photo
                for md_idx, rebound in rebound_markdown.items():
                    blocks[md_idx] = rebound
                    base_markdown[md_idx] = rebound
                assets[key] = jpeg
            return rejection

        try:
            _select_photo(block, ctx, assess)
        except PhotoUnavailable as err:
            # Ambiguous replacement target requires user clarification immediately.
            if err.detail == clarification_detail:
                raise
            # Partial media drop (ReviewWarningCode: partial_media_dropped):
            # drop only this failed photo block and preserve surviving blocks/photos.
            last_error = err
            dropped_ids.add(target)
            dropped_notes.append(f"「{block.get('query') or caption or '照片'}」：{err.detail}")

    if dropped_ids:
        blocks[:] = [b for b in blocks if b.get("block_id") not in dropped_ids]
        preview_blocks[:] = [
            b for b in preview_blocks if b.get("block_id") not in dropped_ids
        ]

    # When zero deliverable blocks remain (e.g. a single-photo request with no text),
    # surface the actionable photo failure; otherwise deliver surviving content honestly.
    if not blocks:
        if last_error is not None:
            raise last_error
        raise photo_failure("未检索到可交付的实拍照片")

    for key, jpeg in assets.items():
        storage.write_reviewed_photo(key, jpeg)
    return dropped_notes
