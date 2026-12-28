"""K12 context loading and lightweight post-ASR transcript correction."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.bootstrap.settings import settings
from app.infrastructure.ai import components
from app.infrastructure.persistence.models import (
    CompanionMessage,
    ConversationThread,
    GuardianWard,
    Ward,
)

_logger = logging.getLogger("duxue.asr.context")

_CORRECTION_SYSTEM_PROMPT = """你是 K12 教育语音识别（ASR）后置纠偏器。
你的唯一职责是：结合“当前对话上下文”和“K12 全学科常识（数学/物理/化学/生物/地理/英语/语文）”，修正学生语音识别文本中明显的同音错字、中英混读误识别、以及口语化数理化符号表达。

严格红线：
1. 只还原学生已经说出的意思，绝不替学生解答题目、绝不补全或猜测学生没说出来的数字、坐标、图形名称（如不要凭空添加“四边形ABCD”等原文未提及的概念）或结论。
2. 常见还原示例：
   - 同音错词：“勾股定里”->“勾股定理”，“地轴倾写”->“地轴倾斜”，“光和作用”->“光合作用”
   - 坐标与公式（仅在语境明确时）：“A负3逗号0”->“A(-3, 0)”，“x的平方减2x减3”->“x² - 2x - 3”，“二分之一”->“1/2”
   - 语境误识：若上文正在求抛物线交点坐标，且识别出明显违和的“16号”“12位”等无意义碎片，仅当能从语音谐音安全推断时才修正；若无法确定，必须原样保留，宁可不改也不要编造。
3. 只输出合法 JSON：{"corrected": "<修正后的文本>"}，不要输出任何解释或多余字段。"""


def _truncate(text: str, limit: int = 180) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1] + "…"


def load_thread_asr_context(
    db: Session,
    *,
    principal,
    thread_id: str | None,
) -> tuple[str, str]:
    """Load safe, authorized conversation context and grade stage for ASR biasing.

    Returns ``(context_summary, grade_stage)``. Returns empty strings if the
    thread does not exist or is not accessible to ``principal``.
    """
    if not thread_id or not isinstance(thread_id, str):
        return "", ""
    try:
        normalized_id = str(UUID(thread_id.strip()))
    except ValueError:
        return "", ""

    thread = db.get(ConversationThread, normalized_id)
    if thread is None:
        return "", ""

    role = getattr(principal, "role", None)
    user_id = getattr(principal, "user_id", None)
    if role == "ward":
        if str(thread.ward_id) != str(user_id):
            return "", ""
    elif role == "guardian":
        if str(getattr(thread, "guardian_id", "")) != str(user_id):
            link = (
                db.query(GuardianWard)
                .filter(
                    GuardianWard.guardian_id == user_id,
                    GuardianWard.ward_id == thread.ward_id,
                )
                .first()
            )
            if link is None:
                return "", ""
    else:
        return "", ""

    grade_stage = ""
    if thread.ward_id:
        ward = db.get(Ward, thread.ward_id)
        if ward is not None:
            grade_stage = str(getattr(ward, "grade_stage", "") or "")

    recent = (
        db.query(CompanionMessage)
        .filter(CompanionMessage.thread_id == normalized_id)
        .order_by(desc(CompanionMessage.thread_version))
        .limit(3)
        .all()
    )
    if not recent:
        return "", grade_stage

    # Keep the earliest assistant/ward turn (often contains the original problem)
    # together with the latest turns so long follow-ups do not lose problem context.
    earliest = (
        db.query(CompanionMessage)
        .filter(CompanionMessage.thread_id == normalized_id)
        .order_by(CompanionMessage.thread_version.asc())
        .limit(2)
        .all()
    )
    seen_ids: set[str] = set()
    rows: list[CompanionMessage] = []
    for item in [*earliest, *reversed(recent)]:
        if item.id not in seen_ids:
            seen_ids.add(item.id)
            rows.append(item)

    lines: list[str] = []
    total_len = 0
    for row in rows:
        content = _truncate(row.content or "", 180)
        if not content:
            continue
        speaker = "学生" if row.author_type == "ward" else "老师"
        line = f"{speaker}: {content}"
        if total_len + len(line) > 750:
            break
        lines.append(line)
        total_len += len(line)
    return "\n".join(lines), grade_stage


def _resolve_correction_model(explicit_model: str | None = None) -> str:
    if explicit_model:
        return explicit_model
    if settings.asr_correction_model:
        return settings.asr_correction_model
    try:
        from app.agent_specs.catalog import load_catalog

        spec = load_catalog().component("companion", "intent_route")
        if getattr(spec, "model", None):
            return str(spec.model)
    except (ImportError, KeyError, RuntimeError, ValueError) as error:
        _logger.debug("asr.correction_model.fallback: %s", error)
    return "qwen3.8-flash"


def correct_k12_transcript(
    *,
    raw_text: str,
    context_summary: str = "",
    grade_stage: str = "",
    model_name: str | None = None,
    timeout: float | None = None,
    completer: Callable[..., object] | None = None,
) -> str:
    """Correct homophones and spoken K12 math/science phrasing safely.

    Always falls back to ``raw_text`` on timeout, transport failure, or
    suspicious output length so voice input never fails due to post-processing.
    """
    text = (raw_text or "").strip()
    if len(text) < 2:
        return raw_text

    user_parts = []
    if grade_stage:
        user_parts.append(f"学段：{grade_stage}")
    if context_summary:
        user_parts.append(f"当前对话上下文：\n{context_summary}")
    user_parts.append(f"待纠偏的语音识别原文：\n{text}")
    user_prompt = "\n\n".join(user_parts)

    resolved_model = _resolve_correction_model(model_name)
    resolved_timeout = timeout if timeout is not None else settings.asr_correction_timeout_seconds
    fn = completer or components.complete_json_chat

    try:
        result = fn(
            model=resolved_model,
            messages=[
                {"role": "system", "content": _CORRECTION_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            max_tokens=300,
            enable_thinking=False,
            timeout=resolved_timeout,
        )
        raw_reply = getattr(result, "raw", result) if not isinstance(result, str) else result
        payload = json.loads(str(raw_reply).strip())
        corrected = payload.get("corrected") if isinstance(payload, dict) else None
        if not isinstance(corrected, str):
            return raw_text
        cleaned = corrected.strip()
        if not cleaned or len(cleaned) > max(len(text) * 4, 200):
            return raw_text
        return cleaned
    except (json.JSONDecodeError, OSError, RuntimeError, TimeoutError, TypeError, ValueError) as error:
        _logger.debug("asr.context_correction.fallback: %s", error)
        return raw_text
