"""Adult creative studio workflow: structured diagrams, infographics, and knowledge cards."""

from __future__ import annotations

import base64
import json
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from app.agent_specs.creative_delivery import AUTHOR_INSTRUCTIONS, REVIEW_INSTRUCTIONS
from app.agent_specs.education_workspace import CreativeDraft, DeliveryReview
from app.application.tools.creative_tools import (
    compile_artifact_bytes,
    render_mermaid,
    verify_svg_diagram,
)
from app.application.workflows.creative_photos import materialize_photos
from app.infrastructure.ai.components import complete_json_chat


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
    from app.application.workflows.education_workspace import proposal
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
            "request": content,
            "previous": previous or {},
            "repair_feedback": repair_feedback,
        },
        images,
    )


def review_delivery(content, previous, title, blocks, images):
    """Judge the rendered candidate against the original request and source, independently."""
    from playwright.sync_api import Error as RenderError

    from app.infrastructure.ai.errors import ModelGatewayError

    try:
        preview, _ = compile_artifact_bytes(title=title, blocks=blocks, fmt="png")
        judge_blocks = [
            {k: v for k, v in block.items() if k != "data_url"} for block in blocks
        ]
        result = _model_json(
            "edu.creative-review",
            "edu.worksheet-page",
            REVIEW_INSTRUCTIONS,
            {"instruction": content, "context": previous, "candidate": judge_blocks},
            (*images, "data:image/png;base64," + base64.b64encode(preview).decode()),
        )
        review = DeliveryReview.model_validate(result)
    except ValueError:
        return "未收到有效的独立交付核验结果"
    except RenderError as exc:
        raise ModelGatewayError("creative_preview_unavailable") from exc
    if not review.passed:
        return review.reason or "交付验收未通过"
    if review.calculations:
        from app.application.workflows.guardian_mentor import _resolve_math_engine

        pairs = [(c.expression, c.displayed_answer) for c in review.calculations]
        if _resolve_math_engine().check_arithmetic(pairs, 3) != ["equal"] * len(pairs):
            return "产物显示的算术结果未通过独立核验"
    return None


def _validate_blocks(
    raw_blocks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    valid: list[dict[str, Any]] = []
    errors: list[str] = []
    for idx, block in enumerate(raw_blocks, 1):
        kind = str(block.get("kind") or "markdown")
        if kind == "diagram":
            fmt = str(block.get("format") or "svg").lower()
            src = str(block.get("source") or block.get("svg") or "").strip()
            if fmt == "mermaid":
                try:
                    src = render_mermaid(src)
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
        elif kind == "photo":
            valid.append(
                {
                    "kind": "photo",
                    "query": str(block.get("query") or "").strip()[:200],
                    "photo_ref": block.get("photo_ref"),
                    "caption": str(block.get("caption") or "")[:200],
                }
            )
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


def build_creative_document(
    *,
    content,
    previous=None,
    generator=None,
    owner=None,
    tool_context=None,
    images=(),
):
    from app.application.workflows.education_workspace import Document, evidence_digest

    previous = dict(previous or {})
    previous = {**previous.pop("delivery_context", {}), **previous}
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
    by_id = {b["block_id"]: b for b in prior}
    feedback = None
    for attempt in range(2):
        try:
            generate = generator or generate_creative_payload
            args = {
                "content": content,
                "previous": previous,
                "repair_feedback": feedback,
            }
            if images:
                args["images"] = images
            draft = CreativeDraft.model_validate(generate(**args))
        except (ValueError, TypeError) as exc:
            feedback = f"候选结构无效：{exc}"
            continue
        removed = set(draft.remove_ids)
        touched = set()
        updated = dict(by_id)
        errors = []
        photo_requests = set()
        if removed - by_id.keys():
            errors.append("删除目标已失效")
        for item in draft.blocks:
            raw = item.model_dump()
            key = raw.get("block_id")
            if prior and key is None and raw.get("operation") != "add":
                errors.append("修订需要目标 block_id；新增块应指定 operation=add")
                continue
            if key is not None and (
                not isinstance(key, str)
                or key not in by_id
                or key in touched
                or key in removed
            ):
                errors.append("修订块 ID 重复或无效")
                continue
            valid, issues = _validate_blocks([raw])
            errors.extend(issues)
            if valid:
                key = key or str(uuid4())
                candidate = valid[0]
                original = by_id.get(key, {})
                if candidate["kind"] == "photo":
                    if (
                        original.get("kind") == "photo"
                        and not candidate["query"]
                        and not candidate["photo_ref"]
                    ):
                        candidate = {**original, "caption": candidate["caption"]}
                    elif not candidate["query"]:
                        errors.append("替换实拍照片需要检索 query")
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
        blocks = [b for key, b in updated.items() if key not in removed]
        if not blocks or len(blocks) > 20:
            feedback = "；".join([*errors, "产物必须包含 1 至 20 个有效块"])
            continue
        if errors:
            feedback = "；".join(errors)
            if attempt == 0 or prior or not blocks:
                continue
        preview_blocks = [
            {**block, "data_url": prior_images[block["asset_key"]]}
            if block.get("asset_key") in prior_images
            else block
            for block in blocks
        ]
        if photo_requests:
            materialize_photos(
                blocks,
                preview_blocks,
                photo_requests,
                owner,
                tool_context,
                content=content,
                previous=previous,
                title=draft.title,
                images=images,
                review=review_delivery,
            )
        else:
            rejection = review_delivery(
                content, previous, draft.title, preview_blocks, images
            )
            if rejection:
                feedback = rejection
                continue
        note = "部分图形未通过校验：" + feedback if errors else None
        if note:
            blocks.append(
                {
                    "kind": "markdown",
                    "heading": "能力与校验说明",
                    "text": note,
                    "block_id": str(uuid4()),
                }
            )
        if any(b.get("prompt") and not b.get("asset_key") for b in blocks):
            note = "插画已排队，完成后可在资源中查看"
        context = {
            k: v
            for k, v in previous.items()
            if k in {"window", "original_request", "completed_steps", "tool_results"}
        }
        evidence = (
            evidence_digest(
                {"title": draft.title, "blocks": blocks, "instruction": content}
            ),
        )
        return Document(
            "creative_work",
            draft.title,
            blocks,
            tuple(images),
            evidence,
            note,
            content,
            context,
        )
    raise HTTPException(
        422, "未能按要求完成创作：" + (feedback or "交付验收未通过")[:300]
    )
