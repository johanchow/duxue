"""Adult creative studio workflow: structured diagrams, infographics, and knowledge cards."""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.application.tools.creative_tools import (
    verify_mermaid_diagram,
    verify_svg_diagram,
)
from app.infrastructure.ai.client import dashscope_client
from app.infrastructure.ai.components import complete_json_chat
from app.infrastructure.ai.errors import ModelGatewayError

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "你是读学教育通用 Agent 的多模态可视化与知识卡片创作专家。"
    "请严格按用户需求（以及提供的检索资料 tool_results、前序步骤 completed_steps 和既有版本 previous），"
    "生成结构化 JSON 产物，用于右侧工作区展示和 PDF/PNG 导出。\n"
    "硬性要求：\n"
    "1. 只输出单个合法 JSON 对象，不要包含 Markdown 代码块或任何额外解释。\n"
    "2. 字段形状：{\"title\": \"<=40字标题\", \"summary\": \"简短说明\", \"blocks\": [...]}\n"
    "3. blocks 至少包含 1 个元素，元素支持两种 kind：\n"
    "   - 图表块：{\"kind\": \"diagram\", \"format\": \"svg\", \"title\": \"图标题\", \"caption\": \"图注\", "
    "\"source\": \"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 960 600'>...</svg>\"}\n"
    "     要求：SVG 必须结构清晰、布局宽松无重叠、中文标注清晰、配色柔和专业；严禁使用 <script>、<foreignObject>、事件属性或外部 URL。\n"
    "   - 文本说明块：{\"kind\": \"markdown\", \"heading\": \"小节标题\", \"text\": \"要点说明正文\"}\n"
    "4. 若用户要求画图/结构图/分布图/思维导图，必须至少包含 1 个高质量 SVG diagram 块，再配 1-2 个精炼的 markdown 说明块。\n"
    "5. 若 previous 中已有 blocks，按用户的局部修改要求保留未改动部分，仅修改目标元素。\n"
    "6. 事实信息优先依据 tool_results 中的检索结果；无法核实的细节如实说明，不得编造。"
)


class _CreativeBlock(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str = Field(min_length=1, max_length=40)


class _CreativeDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field(min_length=1, max_length=80)
    summary: str = Field(default="", max_length=600)
    blocks: list[_CreativeBlock] = Field(min_length=1, max_length=20)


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


def _resolve_creative_model() -> str:
    try:
        from app.agent_specs.definitions import load_definitions

        units = load_definitions().units
        for uid in ("edu.lesson-author", "tutoring.mentor-explain", "edu.skill-planner"):
            unit = units.get(uid)
            models = getattr(unit, "models", None) or []
            if models and getattr(models[0], "name", None):
                return str(models[0].name)
    except Exception:  # noqa: BLE001
        pass
    return "qwen3.7-flash"


def generate_creative_payload(
    *,
    content: str,
    previous: dict[str, Any] | None = None,
    repair_feedback: str | None = None,
) -> dict[str, Any]:
    """Call model gateway to generate or repair structured creative_work JSON."""
    client = dashscope_client(timeout=60.0)
    model = _resolve_creative_model()
    user_payload: dict[str, Any] = {
        "request": content,
        "previous": previous or {},
    }
    if repair_feedback:
        user_payload["repair_feedback"] = repair_feedback
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]
    result = complete_json_chat(
        client=client,
        model=model,
        messages=messages,
        temperature=0.3,
        max_tokens=8192,
        enable_thinking=False,
    )
    return _extract_json(result.raw)


def _validate_blocks(raw_blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    valid: list[dict[str, Any]] = []
    errors: list[str] = []
    for idx, block in enumerate(raw_blocks, 1):
        kind = str(block.get("kind") or "markdown")
        if kind == "diagram":
            fmt = str(block.get("format") or "svg").lower()
            src = str(block.get("source") or block.get("svg") or "").strip()
            ok, err = (
                verify_svg_diagram(src)
                if fmt == "svg"
                else verify_mermaid_diagram(src)
                if fmt == "mermaid"
                else (False, f"不支持的图表格式: {fmt}")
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
            valid.append(
                {
                    "kind": "illustration",
                    "caption": str(block.get("caption") or "")[:200],
                    "data_url": str(block.get("data_url") or ""),
                    "note": str(block.get("note") or ""),
                }
            )
        else:
            text = str(block.get("text") or block.get("content") or "").strip()
            if text:
                valid.append(
                    {
                        "kind": "markdown",
                        "heading": str(block.get("heading") or block.get("title") or "")[:80],
                        "text": text[:6000],
                    }
                )
    return valid, errors


def build_creative_document(
    *,
    content: str,
    previous: dict[str, Any] | None = None,
    generator=None,
):
    """Build a verified creative_work Document with bounded repair and honest fallback."""
    from app.application.workflows.education_workspace import Document

    fn = generator or generate_creative_payload
    repair_feedback: str | None = None
    last_title = (content.strip()[:40] or "可视化图解")
    valid_blocks: list[dict[str, Any]] = []
    errors: list[str] = []

    for attempt in range(2):
        try:
            raw = fn(content=content, previous=previous, repair_feedback=repair_feedback)
            draft = _CreativeDraft.model_validate(raw)
        except Exception as exc:  # noqa: BLE001
            if attempt == 0:
                repair_feedback = f"上次输出无法解析为合法结构化 JSON（{type(exc).__name__}: {exc}），请严格返回合法 JSON。"
                continue
            raise ModelGatewayError("creative_studio_invalid_output") from exc

        last_title = draft.title.strip()[:80]
        raw_blocks = [b.model_dump() for b in draft.blocks]
        valid_blocks, errors = _validate_blocks(raw_blocks)
        if not errors and valid_blocks:
            break
        if attempt == 0:
            repair_feedback = "；".join(errors) or "请至少提供 1 个有效的图表或说明块"
            continue

    if errors:
        logger.warning("creative_studio degraded after bounded repair: %s", "; ".join(errors))
        valid_blocks.append(
            {
                "kind": "markdown",
                "heading": "能力与校验说明",
                "text": "部分图形未通过安全或渲染校验，已仅保留通过校验的内容：" + "；".join(errors),
            }
        )

    if not valid_blocks:
        raise ModelGatewayError("creative_studio_empty_output")

    return Document(
        kind="creative_work",
        title=last_title,
        blocks=valid_blocks,
        source_images=(),
        verified_items=(),
    )
