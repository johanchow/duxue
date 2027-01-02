"""Adult creative studio workflow: structured diagrams, infographics, and knowledge cards."""

from __future__ import annotations

import base64
import json
from hashlib import sha256
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from app.agent_specs.creative_delivery import AUTHOR_INSTRUCTIONS, REVIEW_INSTRUCTIONS
from app.agent_specs.education_workspace import CreativeDraft, DeliveryReview
from app.application.services.creative.creative_photos import (
    PhotoUnavailable,
    materialize_photos,
)
from app.application.tools.atomic.audio_tools import (
    AUDIO_MIME,
    AUDIO_UNAVAILABLE,
    owns_audio,
)
from app.application.tools.atomic.creative_tools import (
    compile_artifact_bytes,
    render_mermaid,
    verify_svg_diagram,
)
from app.application.tools.atomic.image_tools import (
    handle_image_annotate_overlay,
    handle_image_crop_region,
    handle_media_edit_image,
)
from app.infrastructure.ai.components import complete_json_chat
from app.infrastructure.media.subject_diagram import PARAMETRIC_GUIDE, render_parametric


def _extract_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def _model_json(unit, legacy_unit, instruction, payload, images):
    from app.agent_specs.definitions import load_definitions
    from app.application.services.workspace.education_workspace import proposal
    from app.infrastructure.ai.errors import ModelGatewayError

    units = load_definitions().units
    if unit in units:
        return proposal(unit, payload, [img for img in images if img]).model_dump()
    if legacy_unit not in units:
        raise ModelGatewayError("creative_model_not_configured")
    model = units[legacy_unit].models[0]
    parts = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
    parts.extend(
        {"type": "image_url", "image_url": {"url": url}} for url in images if url
    )
    result = complete_json_chat(
        timeout=model.timeout_ms / 1000,
        model=model.name,
        messages=[
            {"role": "system", "content": instruction},
            {"role": "user", "content": parts},
        ],
        temperature=model.temperature,
        max_tokens=model.max_output_tokens,
        thinking_effort=model.thinking_effort,
    )
    return _extract_json(result.raw)


def generate_creative_payload(
    *, content, previous=None, repair_feedback=None, images=()
):
    return _model_json(
        "edu.creative-author",
        "edu.lesson-author",
        AUTHOR_INSTRUCTIONS,
        {
            "diagram_rules": PARAMETRIC_GUIDE + "diagram 块使用 format=parametric。",
            "request": content,
            "previous": previous or {},
            "repair_feedback": repair_feedback,
        },
        images,
    )


def _sanitize_block_for_review(block: dict[str, Any]) -> dict[str, Any]:
    """Strip raw rendering code/data URLs so review judges rendered visuals, not markup."""
    stripped_keys = {"data_url"}
    is_diagram = str(block.get("kind") or "") == "diagram"
    if is_diagram:
        stripped_keys.update({"source", "svg"})
    sanitized = {k: v for k, v in block.items() if k not in stripped_keys}
    if is_diagram:
        sanitized["rendered_in_preview"] = True
    return sanitized


def review_delivery(content, previous, title, blocks, images):
    """Judge the rendered candidate against the original request and source, independently."""
    from playwright.sync_api import Error as RenderError

    from app.infrastructure.ai.errors import ModelGatewayError

    is_worksheet_annotation = (
        len(blocks) == 1 and blocks[0].get("source_op") == "image_annotate"
    )
    payload = {"instruction": content, "context": previous}
    if previous.get("revision_target"):
        payload["review_scope"] = "复核整份修改后的内容。如果新条件或来源令未改的结论、图示或依据失效，或无法确认一致性，拒绝并说明需扩大修改的范围。"
    if is_worksheet_annotation:
        payload["review_scope"] = (
            "这是原图红笔批注。对照原图审查是否只在留白叠加红色勾叉，"
            "正确题只画勾，只有错题可以加红字说明。"
            "题目的对错已有批改结果，原图学生写错的算式必须保留。"
            "本次 JSON 严格只返回 passed、reason、calculations，"
            "calculations 必须为空数组 []。不要转录任何算式。"
        )
    try:
        preview, _ = compile_artifact_bytes(title=title, blocks=blocks, fmt="png")
        judge_blocks = [_sanitize_block_for_review(block) for block in blocks]
        result = _model_json(
            "edu.creative-review",
            "edu.worksheet-page",
            REVIEW_INSTRUCTIONS,
            {**payload, "candidate": judge_blocks},
            (*images, "data:image/png;base64," + base64.b64encode(preview).decode()),
        )
        review = DeliveryReview.model_validate(result)
    except ValueError:
        return "未收到有效的独立交付核验结果"
    except ModelGatewayError as exc:
        if str(exc) == "invalid_model_candidate":
            return "未收到有效的独立交付核验结果"
        raise
    except RenderError as exc:
        raise ModelGatewayError("creative_preview_unavailable") from exc
    if (
        not review.passed
        and previous.get("photo_review_target")
        and review.photo_repair
    ):
        return review.photo_repair
    if not review.passed:
        return review.reason or "交付验收未通过"
    if review.calculations and not is_worksheet_annotation:
        from app.application.services.workspace.guardian_mentor import (
            _resolve_math_engine,
        )

        pairs = [(c.expression, c.displayed_answer) for c in review.calculations]
        if _resolve_math_engine().check_arithmetic(pairs, 3) != ["equal"] * len(pairs):
            return "产物显示的算术结果未通过独立核验"
    return None


def _validate_blocks(
    raw_blocks: list[dict[str, Any]],
    *, searcher=None,
) -> tuple[list[dict[str, Any]], list[str]]:
    valid: list[dict[str, Any]] = []
    errors: list[str] = []
    for idx, block in enumerate(raw_blocks, 1):
        kind = str(block.get("kind") or "markdown")
        if kind == "diagram":
            fmt = str(block.get("format") or "svg").lower()
            src = str(block.get("source") or block.get("svg") or "").strip()
            if fmt in {"mermaid", "parametric"}:
                try:
                    src = render_mermaid(src) if fmt == "mermaid" else render_parametric(src)
                    fmt = "svg"
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
            ok, err = (
                verify_svg_diagram(src) if fmt == "svg" else (False, "不支持的图表格式")
            )
            if ok:
                valid.append(
                    {
                        "kind": "diagram",
                        "format": fmt,
                        "title": str(block.get("title") or "")[:80],
                        "caption": str(block.get("caption") or "")[:200],
                        "source": src,
                    }
                )
            else:
                errors.append(f"第 {idx} 个图表块校验失败：{err}")
        elif kind == "illustration":
            prompt = str(block.get("prompt") or "").strip()
            if not prompt or len(prompt) > 2400:
                errors.append("插画块需要有效的生成提示")
                continue
            valid.append(
                {
                    "kind": "illustration",
                    "prompt": prompt,
                    "caption": str(block.get("caption") or "")[:200],
                    "note": "插画待生成",
                }
            )
        elif kind == "image_crop":
            box = block.get("box")
            if not isinstance(box, list) or len(box) != 4:
                errors.append(f"第 {idx} 个裁图块缺少有效归一化坐标 box")
                continue
            valid.append(
                {
                    "kind": "image_crop",
                    "image_ref": block.get("image_ref", block.get("image_index", 0)),
                    "box": box,
                    "padding_px": int(block.get("padding_px", 0) or 0),
                    "caption": str(block.get("caption") or "")[:200],
                }
            )
        elif kind == "image_annotate":
            annotations = block.get("annotations")
            if not isinstance(annotations, list) or not annotations:
                errors.append(f"第 {idx} 个原图批注块缺少有效 annotations")
                continue
            valid.append(
                {
                    "kind": "image_annotate",
                    "image_ref": block.get("image_ref", block.get("image_index", 0)),
                    "avoid_boxes": list(block.get("avoid_boxes") or []),
                    "annotations": annotations,
                    "caption": str(block.get("caption") or "")[:200],
                }
            )
        elif kind == "image_edit":
            instruction = str(block.get("instruction") or block.get("prompt") or "").strip()
            if not instruction or len(instruction) > 2400:
                errors.append(f"第 {idx} 个改图块需要有效的修改指令")
                continue
            valid.append(
                {
                    "kind": "image_edit",
                    "image_ref": block.get("image_ref", block.get("image_index", 0)),
                    "instruction": instruction,
                    "mask_box": block.get("mask_box"),
                    "preserve_style": bool(block.get("preserve_style", True)),
                    "caption": str(block.get("caption") or "")[:200],
                }
            )
        elif kind == "audio_asset":
            key = block.get("asset_key")
            if not isinstance(key, str) or not key:
                errors.append(f"第 {idx} 个音频资产块缺少音频引用")
                continue
            valid.append(
                {
                    "kind": kind,
                    "asset_key": key,
                    "title": str(block.get("title") or "朗读音频")[:80],
                    "caption": str(block.get("caption") or "")[:200],
                    "mime_type": AUDIO_MIME,
                }
            )
        elif kind == "image_asset":
            if not block.get("asset_key") and not block.get("data_url"):
                errors.append(f"第 {idx} 个图片资产块缺少图片引用")
                continue
            valid.append(
                {
                    "kind": "image_asset",
                    "asset_key": block.get("asset_key"),
                    "data_url": block.get("data_url"),
                    "caption": str(block.get("caption") or "")[:200],
                    "direct_image_export": bool(block.get("direct_image_export", True)),
                }
            )
        elif kind == "photo":
            valid.append(
                {
                    "kind": "photo",
                    "query": str(block.get("query") or "").strip()[:200],
                    "photo_ref": block.get("photo_ref"),
                    "caption": str(block.get("caption") or "")[:200],
                }
            )
        elif kind == "video_ref":
            ref = block.get("video_ref")
            if searcher is None or not isinstance(ref, str):
                errors.append(f"第 {idx} 块需要本轮视频检索返回的 video_ref")
                continue
            try:
                url, title, domain = searcher.video(ref)
                meta = searcher.video_meta(ref) if hasattr(searcher, "video_meta") else {}
            except ValueError:
                errors.append(f"第 {idx} 块视频引用无效，请重新检索")
                continue
            vblock: dict[str, Any] = {
                "kind": "video_ref",
                "video_ref": ref,
                "title": title[:120],
                "source_url": url,
                "source_domain": domain,
                "watch_guide": str(block.get("watch_guide") or "")[:400],
                "playable_inline": bool(meta.get("playable_inline", False)),
            }
            if isinstance(meta.get("thumbnail_url"), str) and meta["thumbnail_url"].startswith("https://"):
                vblock["thumbnail_url"] = meta["thumbnail_url"]
            if isinstance(meta.get("embed_url"), str) and meta["embed_url"].startswith("https://"):
                vblock["embed_url"] = meta["embed_url"]
            valid.append(vblock)
        else:
            text = str(block.get("text") or block.get("content") or "").strip()
            if text:
                valid.append(
                    {
                        "kind": "markdown",
                        "heading": str(
                            block.get("heading") or block.get("title") or ""
                        )[:80],
                        "text": text[:6000],
                    }
                )
    return valid, errors


def _materialize_image_ops(
    blocks: list[dict[str, Any]],
    preview_blocks: list[dict[str, Any]],
    *,
    owner: str | None,
    tool_context: Any,
    images: tuple[str, ...],
) -> tuple[list[str], dict[str, bytes]]:
    """Synchronously execute deterministic crop/annotate and image-edit blocks."""
    from app.agent_runtime.registry import ToolContext

    base_extras = dict(getattr(tool_context, "extras", None) or {})
    base_extras.setdefault("source_images", list(images))
    ctx = ToolContext(
        actor_id=owner or getattr(tool_context, "actor_id", "guardian"),
        actor_role=getattr(tool_context, "actor_role", "guardian"),
        thread_id=getattr(tool_context, "thread_id", None),
        extras=base_extras,
    )
    errors: list[str] = []
    assets: dict[str, bytes] = {}
    single_image = len(blocks) == 1

    for idx, block in enumerate(blocks):
        kind = block.get("kind")
        if kind not in {"image_crop", "image_annotate", "image_edit"}:
            continue
        if kind == "image_crop":
            res = handle_image_crop_region(
                {
                    "image_ref": block.get("image_ref", 0),
                    "box": block["box"],
                    "padding_px": block.get("padding_px", 0),
                    "output_format": "png",
                },
                ctx,
            )
            ok = bool(res.get("ok"))
            err = str(res.get("error") or "裁图失败")
        elif kind == "image_annotate":
            res = handle_image_annotate_overlay(
                {
                    "image_ref": block.get("image_ref", 0),
                    "avoid_boxes": block.get("avoid_boxes") or [],
                    "annotations": block["annotations"],
                },
                ctx,
            )
            ok = bool(res.get("ok"))
            err = str(res.get("error") or "原图批注失败")
        else:
            res = handle_media_edit_image(
                {
                    "image_ref": block.get("image_ref", 0),
                    "instruction": block["instruction"],
                    "mask_box": block.get("mask_box"),
                    "preserve_style": block.get("preserve_style", True),
                },
                ctx,
            )
            ok = res.get("status") == "ok"
            err = str(res.get("message") or "语义改图暂不可用")
            if res.get("status") == "unavailable":
                raise HTTPException(422, err)

        if not ok or not str(res.get("data_url") or "").startswith("data:image/"):
            errors.append(err)
            continue

        data_url = str(res["data_url"])
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        digest = str(res.get("content_hash") or "")
        asset_block: dict[str, Any] = {
            "kind": "image_asset",
            "block_id": block["block_id"],
            "source_op": kind,
            "caption": block.get("caption") or "",
            "width": res.get("width"),
            "height": res.get("height"),
            "direct_image_export": single_image,
        }
        if owner and digest:
            key = f"guardian/{owner}/creative/{digest}.png"
            asset_block["asset_key"] = key
            assets[key] = raw
        else:
            asset_block["data_url"] = data_url
        blocks[idx] = asset_block
        preview_blocks[idx] = {**asset_block, "data_url": data_url}

    return errors, assets


def build_creative_document(
    *,
    content,
    previous=None,
    generator=None,
    owner=None,
    tool_context=None,
    images=(),
):
    from app.agent_runtime.registry import ToolContext, ToolExecutor
    from app.application.agent_entry.role_policy import (
        ADULT_ROLES,
        evaluate_role_policy,
    )
    from app.application.gates.catalog import policy_runner
    from app.application.services.workspace.education_workspace import (
        Document,
        evidence_digest,
    )
    from app.application.tools.registry import (
        build_default_registries,
    )

    previous = dict(previous or {})
    previous = {**previous.pop("delivery_context", {}), **previous}
    if prior_results := previous.pop("loop_tool_results", None):
        previous["prior_tool_results"] = prior_results
    prior_images = {
        b["asset_key"]: b["data_url"]
        for b in previous.get("blocks", [])
        if b.get("asset_key") and b.get("data_url")
    }
    prior = [
        {k: v for k, v in b.items() if k != "data_url" or not b.get("asset_key")}
        for b in previous.get("blocks", [])
    ]
    for idx, block in enumerate(prior):
        block.setdefault("block_id", f"legacy-{idx}")
    if prior:
        previous["blocks"] = prior
        previous["visible_visual_ids"] = [
            b["block_id"]
            for b in prior
            if (b.get("kind") == "diagram" and b.get("source"))
            or (
                b.get("kind") in {"photo", "illustration", "image_asset"}
                and (b.get("asset_key") in prior_images or b.get("data_url"))
            )
        ]
        previous["placeholder_ids"] = [
            b["block_id"]
            for b in prior
            if b.get("kind") == "illustration"
            and b["block_id"] not in previous["visible_visual_ids"]
        ]
    by_id = {b["block_id"]: b for b in prior}
    prior_audio = {
        b["asset_key"] for b in prior
        if b.get("kind") == "audio_asset" and owns_audio(owner, b.get("asset_key"))
    }

    base_extras = dict(getattr(tool_context, "extras", None) or {})
    fragments = base_extras.pop("turn_fragments", {})
    if fragments:
        previous["fragment_format"] = "需要原样组合本轮素材时，在 blocks 的相应位置写入 kind 和 fragment_ref（available_fragments 的 ref）。不需要复用时省略。"
    loop_generated_assets: dict[str, bytes] = dict(
        base_extras.get("generated_assets") or {}
    )
    loop_generated_data_urls: dict[str, str] = dict(
        base_extras.get("generated_data_urls") or {}
    )
    loop_extras: dict[str, Any] = {
        **base_extras,
        "persist_asset": True,
        "generated_assets": loop_generated_assets,
        "generated_data_urls": loop_generated_data_urls,
        "source_images": list(images),
    }
    actor_role = getattr(tool_context, "actor_role", "guardian")
    loop_ctx = ToolContext(
        actor_id=owner or getattr(tool_context, "actor_id", "guardian"),
        actor_role=actor_role,
        thread_id=getattr(tool_context, "thread_id", None),
        extras=loop_extras,
    )

    generate = generator or generate_creative_payload
    feedback: str | None = None
    last_candidate: tuple[str, list[dict], dict[str, bytes], list[str]] | None = None
    respond_attempts = 0
    revision_targets_missing = False
    holder: dict[str, Any] = {"doc": None, "error": None}

    def persist_assets(blocks, assets):
        from app.infrastructure.storage.object_storage import storage

        failed_audio = set()
        for key, raw in assets.items():
            if owns_audio(owner, key):
                try:
                    storage.write_generated_audio(key, raw)
                except (OSError, HTTPException):
                    failed_audio.add(key)
            else:
                storage.write_generated_png(key, raw)
        if failed_audio:
            blocks[:] = [b for b in blocks if b.get("asset_key") not in failed_audio]
        return bool(failed_audio)

    def audio_failed(tool_results, blocks):
        attempts = [r for r in tool_results if r.get("tool_id") == "media.generate_audio"]
        return bool(attempts) and not any(
            b["kind"] == "audio_asset" and b.get("asset_key") in loop_generated_assets
            for b in blocks
        )

    def _build_draft_document(
        draft: CreativeDraft,
        loop_tool_results: list[dict[str, Any]],
        *,
        is_last_attempt: bool,
    ) -> tuple[Document | None, str | None]:
        nonlocal last_candidate, revision_targets_missing
        revision_targets_missing = False
        if not draft.title.strip():
            return None, "产物标题不能为空"
        removed = set(draft.remove_ids)
        touched = set()
        updated = dict(by_id)
        origins = {}
        errors: list[str] = []
        photo_requests = set()
        explicit_placeholders = set()
        wrong_visual = False
        unaddressed_blocks = []
        if removed - by_id.keys():
            errors.append("删除目标已失效")
        for position, item in enumerate(draft.blocks, 1):
            raw = item.model_dump()
            if raw.get("fragment_ref") is not None:
                from app.application.services.workspace.fragments import reuse

                if prior:
                    raise HTTPException(422, "本轮组合不能覆盖原稿")
                try:
                    copied, origin = reuse(raw, fragments)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if copied["kind"] == "image_asset":
                    from app.application.commands.artifact_media_async import media_view

                    image = media_view([copied], owner)[0].get("data_url")
                    if not image:
                        raise HTTPException(422, "引用图示不可用")
                    prior_images[copied["asset_key"]] = image
                updated[copied["block_id"]] = copied
                origins[copied["block_id"]] = origin
                continue
            key = raw.get("target_block_id") or raw.get("block_id")
            if (
                len(draft.blocks) == 1
                and len(removed) == 1
                and raw["kind"] == "photo"
                and raw.get("operation") == "add"
                and key is None
            ):
                legacy_target = next(iter(removed))
                if by_id.get(legacy_target, {}).get("kind") in {
                    "photo",
                    "diagram",
                    "illustration",
                    "image_asset",
                }:
                    key = legacy_target
                    removed.clear()
            if raw["kind"] == "photo" and raw.get("operation") == "clarify":
                raise PhotoUnavailable.clarification()
            if prior and key is None and raw.get("operation") != "add":
                unaddressed_blocks.append(f"第 {position} 块（{raw['kind']}）")
                continue
            if key is not None and (
                not isinstance(key, str)
                or key not in by_id
                or key in touched
                or key in removed
            ):
                errors.append("修订块 ID 重复或无效")
                continue
            valid, issues = _validate_blocks([raw], searcher=loop_extras.get("web_search"))
            errors.extend(issues)
            if valid:
                key = key or str(uuid4())
                candidate = valid[0]
                original = by_id.get(key, {})
                if candidate["kind"] == "audio_asset":
                    akey = candidate["asset_key"]
                    if not owns_audio(owner, akey) or (
                        akey not in loop_generated_assets and akey not in prior_audio
                    ):
                        errors.append("音频资产引用无效：只能引用本轮工具生成或已有版本的音频")
                        continue
                if candidate["kind"] == "image_asset":
                    akey = candidate.get("asset_key")
                    if akey and (
                        (akey not in loop_generated_assets and akey not in prior_images)
                        or owns_audio(owner, akey)
                    ):
                        errors.append("图片资产引用无效：只能引用本轮工具生成或已有版本的 asset_key")
                        continue
                if candidate["kind"] == "photo":
                    if raw.get("target_basis") == "explicit_placeholder":
                        explicit_placeholders.add(key)
                    elif key in previous.get("placeholder_ids", ()) and previous.get(
                        "visible_visual_ids"
                    ):
                        wrong_visual = True
                        continue
                    reuse_id = raw.get("reuse_photo_block_id")
                    if reuse_id is not None:
                        source = (
                            by_id.get(reuse_id) if isinstance(reuse_id, str) else None
                        )
                        if (
                            not source
                            or source.get("kind") != "photo"
                            or source.get("asset_key") not in prior_images
                            or not source.get("source_url")
                            or not source.get("source_title")
                        ):
                            errors.append("只能复用此版本中可显示且有来源的照片")
                            continue
                        candidate = {
                            **source,
                            "caption": candidate["caption"]
                            or source.get("caption", ""),
                        }
                    elif (
                        original.get("kind") == "photo"
                        and not candidate["query"]
                        and not candidate["photo_ref"]
                    ):
                        candidate = {**original, "caption": candidate["caption"]}
                    elif not candidate["query"] and not candidate["photo_ref"]:
                        errors.append("替换实拍照片需要检索 query 或 photo_ref")
                        continue
                    else:
                        photo_requests.add(key)
                if (
                    candidate["kind"] == "illustration"
                    and original.get("asset_key")
                    and original.get("prompt") == candidate["prompt"]
                    and raw.get("regenerate") is not True
                ):
                    candidate = {
                        **candidate,
                        "asset_key": original["asset_key"],
                        "note": "",
                    }
                touched.add(key)
                updated[key] = {**candidate, "block_id": key}
        revision_targets_missing = bool(unaddressed_blocks)
        if revision_targets_missing:
            targets = "、".join(f"{key}（{block['kind']}）" for key, block in by_id.items())
            errors.append(
                "、".join(unaddressed_blocks)
                + "缺少修订目标。替换时填写原稿的 block_id，新增时填写 operation=add。"
                + f"原稿块 ID：{targets}。未修改的块无需输出。"
            )
        blocks = [b for key, b in updated.items() if key not in removed]
        target = previous.get("revision_target")
        if target:
            if removed or touched != {target["block_id"]} or errors:
                return None, "只允许原位替换所选片段，不能增删或修改其他内容"
            if any(
                b.get("kind") == "illustration"
                and b.get("prompt")
                and not b.get("asset_key")
                for b in blocks
            ):
                return None, "局部修订需要可立即复核的图示，请先完成插画或改用整稿修订"
            draft = draft.model_copy(update={"title": previous["title"]})
        if wrong_visual:
            if is_last_attempt:
                raise PhotoUnavailable.clarification()
            return (
                None,
                "所选目标是占位符。请根据用户指代选择目标块；无法确定时请用户说明位置。",
            )
        if not blocks or len(blocks) > 20:
            return None, "；".join([*errors, "产物必须包含 1 至 20 个有效块"])
        if errors and (not is_last_attempt or prior or not blocks or origins):
            return None, "；".join(errors)

        available_data_urls = {**prior_images, **loop_generated_data_urls}
        preview_blocks = [
            {**block, "data_url": available_data_urls[block["asset_key"]]}
            if block.get("asset_key") in available_data_urls
            else block
            for block in blocks
        ]
        image_op_errors, generated_assets = _materialize_image_ops(
            blocks,
            preview_blocks,
            owner=owner,
            tool_context=loop_ctx,
            images=images,
        )
        if image_op_errors:
            return None, "；".join(image_op_errors)

        # Only persist tool assets referenced by the accepted draft.
        for block in blocks:
            akey = block.get("asset_key")
            if akey and akey in loop_generated_assets:
                generated_assets[akey] = loop_generated_assets[akey]

        photo_drop_notes: list[str] = []
        video_refs = {b.get("video_ref") for b in blocks if b["kind"] == "video_ref"}
        if photo_requests:
            photo_drop_notes = materialize_photos(
                blocks,
                preview_blocks,
                photo_requests,
                owner,
                loop_ctx,
                content=content,
                previous={
                    **previous,
                    "explicit_placeholder_ids": sorted(explicit_placeholders),
                },
                title=draft.title,
                images=images,
                review=review_delivery,
                prior_images=prior_images,
            ) or []
        if not photo_requests or video_refs:
            pending_illustrations = [
                b["block_id"]
                for b in blocks
                if b.get("kind") == "illustration"
                and b.get("prompt")
                and not b.get("asset_key")
            ]
            has_materialized_visual = any(
                b.get("kind") in {"diagram", "photo", "image_asset"}
                or (b.get("kind") == "illustration" and b.get("asset_key"))
                for b in blocks
            )
            if video_refs or not pending_illustrations or has_materialized_visual:
                review_context = (
                    {**previous, "pending_illustration_ids": pending_illustrations}
                    if pending_illustrations
                    else previous
                )
                if video_refs:
                    review_context = {
                        **review_context,
                        "video_review": "仅据标题与检索摘要核对教学相关性和导读依据。拒绝无关引用、虚构画面或时间点。",
                        "video_candidates": [
                            hit for result in loop_tool_results if result.get("tool_id") == "web.search"
                            for hit in result["data"].get("results", [])
                            if hit.get("video_ref") in video_refs and hit.get("video_ref")
                        ],
                    }
                rejection = review_delivery(
                    content, review_context, draft.title, preview_blocks, images
                )
                if rejection:
                    if target or origins or video_refs:
                        return None, rejection
                    last_candidate = (
                        draft.title,
                        blocks,
                        generated_assets,
                        list(errors),
                    )
                    return None, rejection

        audio_write_failed = persist_assets(blocks, generated_assets)
        audio_delivery_failed = audio_write_failed or audio_failed(loop_tool_results, blocks)
        note_parts: list[str] = []
        if audio_delivery_failed:
            note_parts.append(AUDIO_UNAVAILABLE)
        if errors:
            note_parts.append("部分内容未通过校验：" + (feedback or ""))
        if photo_drop_notes:
            note_parts.append("部分照片已移除：" + "；".join(photo_drop_notes))
        note = "；".join(note_parts) if note_parts else None
        if note:
            blocks.append(
                {
                    "kind": "markdown",
                    "heading": "能力与校验说明",
                    "text": note,
                    "block_id": str(uuid4()),
                }
            )
        if not note and any(b.get("prompt") and not b.get("asset_key") for b in blocks):
            note = "插画已排队，完成后可在资源中查看"
        context = {
            k: v
            for k, v in previous.items()
            if k in {"window", "original_request", "completed_steps", "tool_results"}
        }
        if audio_delivery_failed:
            context["audio_delivery_failed"] = True
        if loop_tool_results:
            context["loop_tool_results"] = [
                {
                    "tool_id": r["tool_id"],
                    "status": r["status"],
                    "error_code": r.get("error_code"),
                }
                for r in loop_tool_results
                if r.get("tool_id") != "agent.load_skill"
            ]
        evidence = (
            evidence_digest(
                {"title": draft.title, "blocks": blocks, "instruction": content}
            ),
        )
        return (
            Document(
                "creative_work",
                draft.title,
                blocks,
                tuple(images),
                evidence,
                note,
                content,
                context,
                fragment_origins=origins or None,
            ),
            None,
        )

    def draft_step(loop_tool_results, *, force_respond):
        nonlocal feedback, respond_attempts, revision_targets_missing
        # Allow up to 2 respond validation/review attempts within a respond turn
        # (preserving existing 2-attempt repair semantics for both direct drafts
        # and post-tool-call delivery).
        for _ in range(2):
            step_previous = dict(previous)
            if loop_tool_results:
                step_previous["loop_tool_results"] = loop_tool_results
            step_previous["active_tools"] = sorted(active_tools)
            if force_respond:
                step_previous["force_respond"] = True
            args = {
                "content": content,
                "previous": step_previous,
                "repair_feedback": feedback,
            }
            if images:
                args["images"] = images
            try:
                draft = CreativeDraft.model_validate(generate(**args))
            except (ValueError, TypeError) as exc:
                revision_targets_missing = False
                feedback = f"候选结构无效：{exc}"
                respond_attempts += 1
                if respond_attempts >= 2 or force_respond:
                    break
                continue

            if (
                draft.action == "call_tool"
                and draft.tool_call is not None
                and not force_respond
            ):
                if step_id := loop_extras.get("step_id"):
                    identity = [step_id, draft.tool_call.tool_id, draft.tool_call.args]
                    loop_extras["idempotency_key"] = sha256(
                        json.dumps(identity, sort_keys=True).encode()
                    ).hexdigest()
                return draft.tool_call

            is_last = respond_attempts >= 1 or force_respond
            try:
                doc, reject_reason = _build_draft_document(
                    draft, loop_tool_results, is_last_attempt=is_last
                )
            except HTTPException as exc:
                holder["error"] = exc
                return None
            if doc is not None:
                holder["doc"] = doc
                return None
            feedback = reject_reason
            respond_attempts += 1
            if respond_attempts >= 2 or force_respond:
                break

        if revision_targets_missing:
            holder["error"] = HTTPException(
                422, "这次修改未能定位到原稿中的段落，原稿已保留。请指出要修改的段落，或说明要新增的内容。"
            )
            return None

        if last_candidate is not None and not previous.get("revision_target"):
            draft_title, draft_blocks, draft_assets, _draft_errors = last_candidate
            audio_write_failed = persist_assets(draft_blocks, draft_assets)
            review_note = (feedback or "交付验收提出修改建议，请查看后继续修订")[:300]
            audio_delivery_failed = audio_write_failed or audio_failed(loop_tool_results, draft_blocks)
            if audio_delivery_failed:
                review_note = f"{AUDIO_UNAVAILABLE} {review_note}"
            draft_blocks = [
                *draft_blocks,
                {
                    "kind": "markdown",
                    "heading": "能力与校验说明",
                    "text": f"草稿待核对：{review_note}",
                    "block_id": str(uuid4()),
                },
            ]
            context = {
                k: v
                for k, v in previous.items()
                if k in {"window", "original_request", "completed_steps", "tool_results"}
            }
            if audio_delivery_failed:
                context["audio_delivery_failed"] = True
            evidence = (
                evidence_digest(
                    {"title": draft_title, "blocks": draft_blocks, "instruction": content}
                ),
            )
            holder["doc"] = Document(
                "creative_work",
                draft_title,
                draft_blocks,
                tuple(images),
                evidence,
                f"草稿待核对：{review_note}",
                content,
                context,
            )
            return None

        holder["error"] = HTTPException(
            422, "未能按要求完成创作：" + (feedback or "交付验收未通过")[:300]
        )
        return None

    tools, skills = build_default_registries()
    # This capability is already inside the authorized document command.
    # It can read media, never dispatch another write or re-enter routing.
    policy = evaluate_role_policy(role=actor_role)
    skill = skills.get("edu.creative_studio")
    if (actor_role not in ADULT_ROLES or not skill or actor_role not in skill.allowed_roles
            or skill.id not in policy.allowed_skills):
        raise HTTPException(403, "creative document not permitted")
    active_tools = frozenset(
        name for name in (set(skill.tools) | policy.base_tools) & policy.all_permitted_tools
        if (spec := tools.get_spec(name)) and spec.access == "read" and actor_role in spec.allowed_roles
    )
    executor = ToolExecutor(tools)
    results = []
    max_reads = 7
    for attempt in range(max_reads + 1):
        request = draft_step(list(results), force_respond=attempt == max_reads)
        if request is None:
            break
        result = executor.execute(tool_id=request.tool_id, args=request.args, ctx=loop_ctx,
                                  policy=policy, active_tools=active_tools)
        results.append({"tool_id":result.tool_id, "status":result.status,
                        "data":result.data,"error_code":result.error_code})
    checks = policy_runner({"ward.anti_ghostwriting": lambda _phase, _candidate: actor_role in ADULT_ROLES})
    if not checks.allows(set(skill.required_gates) | policy.mandatory_gates, phase="respond", candidate=holder["doc"]):
        raise HTTPException(403, "creative delivery denied")
    if holder["error"] is not None:
        raise holder["error"]
    if holder["doc"] is not None:
        return holder["doc"]
    raise HTTPException(
        422, "未能按要求完成创作：" + (feedback or "交付验收未通过")[:300]
    )
