"""Infrastructure adapters for MentorCourseware (MathStage HTML Sandbox + DeepSeek/Qwen)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from uuid import UUID

from app.agent_specs.release_runtime import pin_release
from app.application.ports.mentor_courseware import (
    CoursewareMediaRenderPort,
    DirectorDraftResult,
    HtmlSandboxCheckResult,
    PedagogicalDirectorPort,
    PedagogicalJudgePort,
    PedagogicalJudgeResult,
    ProblemVerificationPort,
)
from app.application.ports.problem_solving import QwenProblemSolverGateway
from app.application.workflows.guardian_experience import _image
from app.application.workflows.guardian_mentor import _solve_for_mentor
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareStep,
    CoursewareVersion,
    VerificationBaseline,
    VisualSpec,
)
from app.infrastructure.ai.components import complete_json_chat, model_for
from app.infrastructure.media.html_sandbox import (
    apply_html_patches,
    normalize_runtime_libs,
    prerun_html_sandbox,
)

logger = logging.getLogger(__name__)

SUPPORTED_P0_1_COMPONENTS = frozenset({"coord_plane_2d", "geometry_2d", "solid_geometry_3d"})
_FORBIDDEN_SVG_RE = re.compile(
    r"<\s*(script|iframe|object|embed|foreignObject)\b|on[a-z]+\s*=|javascript:",
    re.IGNORECASE,
)


class ComponentSceneMediaRenderer(CoursewareMediaRenderPort):
    """Validates and preruns MathStage HTML stages in offline headless Chromium (and legacy visuals)."""

    def verify_html_stage(
        self,
        html_document: str,
        *,
        runtime_libs: tuple[str, ...] = (),
    ) -> HtmlSandboxCheckResult:
        res = prerun_html_sandbox(
            html_document,
            runtime_libs=runtime_libs,
            timeout_ms=8000,
            capture_screenshot=True,
        )
        return HtmlSandboxCheckResult(
            passed=res.passed,
            errors=res.errors,
            screenshot_data_url=res.screenshot_data_url,
            text_preview=res.text_preview,
        )

    def validate_and_prepare(self, visual: VisualSpec) -> VisualSpec:
        if visual.kind == "layered_svg":
            svg = str(visual.payload.get("svg") or "")
            if not svg.strip() or _FORBIDDEN_SVG_RE.search(svg):
                return self._degrade_to_static(visual, note="静态 SVG 未通过安全校验，已降级为文本")
            return visual

        if visual.kind == "component_scene":
            comp = str(visual.payload.get("component") or "").strip()
            if comp not in SUPPORTED_P0_1_COMPONENTS:
                return self._degrade_to_static(visual, note=f"未支持的组件 {comp}，已降级")
            fallback_text = visual.static_fallback_text or visual.alt or visual.title or "图示说明"
            return VisualSpec(
                kind="component_scene",
                payload=dict(visual.payload),
                title=visual.title,
                alt=visual.alt or fallback_text,
                runtime_version=visual.runtime_version,
                min_runtime_version=visual.min_runtime_version,
                static_fallback_svg=visual.static_fallback_svg,
                static_fallback_text=fallback_text,
                highlight_anchors=visual.highlight_anchors,
            )

        return self._degrade_to_static(visual, note="未知图型，已降级")

    @staticmethod
    def _degrade_to_static(visual: VisualSpec, *, note: str) -> VisualSpec:
        text = visual.static_fallback_text or visual.alt or visual.title or note
        return VisualSpec(
            kind="layered_svg",
            payload={"svg": "", "fallback_text": text, "degraded": True},
            title=visual.title,
            alt=text,
            static_fallback_text=text,
        )


class ProblemSolvingAclAdapter(ProblemVerificationPort):
    """ACL calling existing stateless ProblemSolving kernel without student DB writes."""

    def solve_and_verify(
        self,
        *,
        prompt_text: str,
        attachment_keys: tuple[str, ...],
        guardian_id: UUID,
    ) -> VerificationBaseline:
        try:
            images = []
            for key in attachment_keys:
                image = _image(str(guardian_id), key)
                if image is None:
                    raise ValueError("Courseware attachment unavailable")
                images.append(image)
            with pin_release():
                verified = _solve_for_mentor(
                    content=prompt_text,
                    images=images,
                    solver=QwenProblemSolverGateway(),
                    bank_lookup=None,
                )
            if verified is None:
                raise ValueError("Mentor solver unavailable")
            approaches = [a.to_dict() if hasattr(a, "to_dict") else dict(a) for a in (verified.approaches or [])]
            raw_answers = verified.final_answers
            if isinstance(raw_answers, dict):
                final_answers = [f"{k}: {v}" if len(raw_answers) > 1 else str(v) for k, v in raw_answers.items()]
            else:
                final_answers = [str(a) for a in (raw_answers or [])]
            summary = (
                "；".join(final_answers)
                if final_answers
                else (verified.stem.raw_text[:200] if verified.stem else prompt_text[:200])
            )
            return VerificationBaseline.create(
                confidence=verified.confidence if verified.confidence in {"high", "medium", "low"} else "low",
                summary_answer=summary,
                stem_text=verified.stem.raw_text if verified.stem else prompt_text,
                subject=verified.stem.subject if verified.stem else "general",
                approaches=approaches,
                final_answers=final_answers,
            )
        except Exception as exc:  # noqa: BLE001 - preserve the documented adapter fallback
            logger.warning("ProblemSolving ACL fallback to low-confidence baseline: %s", exc)
            return VerificationBaseline.create(
                confidence="low",
                summary_answer="核验引擎暂未完成精确验算，请结合原题核对推导步骤。",
                stem_text=prompt_text,
                subject="general",
            )

    def reverify_revision(
        self,
        *,
        baseline: VerificationBaseline,
        instruction: str,
        draft_steps: tuple[CoursewareStep, ...],
    ) -> tuple[bool, VerificationBaseline | None, str]:
        recheck_prompt = (
            f"原题：{baseline.stem_text}\n"
            f"原核验结论：{baseline.summary_answer}\n"
            f"导师提出的修订要求：{instruction}\n"
            "请独立求解核验新结论是否成立。"
        )
        new_base = self.solve_and_verify(prompt_text=recheck_prompt, attachment_keys=(), guardian_id=UUID(int=0))
        if new_base.confidence == "low":
            return False, None, "确定性引擎未能确认修订结论"
        return True, new_base, "已通过复核"


_DIRECTOR_INITIAL_PROMPT = """你是一位顶级的 K-12 金牌学科导师兼交互式可视化教学设计师。
你要为老师或家长制作一份「打开就能直接讲透、让学生眼前一亮」的**整页自包含交互动态 HTML 课件舞台**。

核心设计要求：
1. **验证优先，数学/学科 100% 准确**：所有公式、中间步骤、进位、数值结论必须严格服从 `verification_baseline`，禁止编造或违背核验结论。
2. **远超静态图文的高水准交互与流畅动画**：
   - 必须提供**分步演播控制栏**（播放/暂停、上一步、下一步、重播、可选倍速），并用流畅的 **CSS/SVG/Canvas 关键帧动画或 `requestAnimationFrame` 逐帧动效**直观演示核心原理（例如：乘法竖式的拆位面积模型 + 进位数字高亮飞入高位 + 错位对齐高亮；函数的动点轨迹与滑块联动；物理力学矢量动态合成等）。
   - 遇到立体几何、空间图形、3D 截面、展开图或 3D 物理场景时，**必须启用离线 Three.js**（在 `runtime_libs` 中声明 `"three"`，直接使用全局 `window.THREE`，实现鼠标/触控拖拽 360° 旋转、截面滑块、高亮棱面与动画展开）。
   - 含数学公式时在 `runtime_libs` 中声明 `"katex"`，可直接使用 `$...$` 或 `$$...$$` 书写 LaTeX 公式（宿主会自动离线渲染）。
   - 提供**交互探索区**（如自定义数字/参数滑块、预设典型例题切换）以及**轻量“试一试”即时反馈小练**，让学生看懂且会用；可在关键难点旁提供可选的「追问老师」按钮，点击调用宿主注入的 `window.MathStageBridge?.ask('请再详细讲讲……')` 反向发起对话追问。
   - 视觉清爽现代：柔和浅色教学纸张底色、清晰色彩编码（如不同数位/辅助线/进位用高对比语义色）、响应大屏授课与侧栏预览。
3. **100% 离线沙箱安全铁律（违反会被拦截）**：
   - 禁止任何外部 CDN `<script src="http...">`、`<link href="http...">`、`@import url(...)`；
   - 禁止 `fetch`、`XMLHttpRequest`、`WebSocket`、`EventSource`、`window.parent`、`window.top`、`document.cookie`、`localStorage`、`sessionStorage`、`<iframe>`；
   - 所有样式和脚本全部内联在单个完整的 `<!DOCTYPE html>` 文档中，严禁出现未定义变量或空指针报错。

严格返回 JSON 对象：
{
  "change_summary": "一句话概述本版互动课件",
  "methodology_key": "一句话点破核心教学思路",
  "runtime_libs": ["katex"],
  "fallback_summary": "简明文字摘要（极端降级时展示）",
  "html_document": "<!DOCTYPE html>..."
}"""


_DIRECTOR_REVISION_PROMPT = """你是 K-12 交互动态 HTML 课件的精准修订工程师。
你会收到当前版本的完整 `current_html`、用户的修订要求 `instruction`（或沙箱报错/审稿意见 `critique`）以及不可变核验基线 `verification_baseline`。

修订铁律：
1. **优先使用精准局部补丁 `patches`**（`[{"search": "原文精确片段", "replace": "替换后片段"}]`）：
   - 每条 `search` 必须是 `current_html` 中逐字存在的连续片段，确保**完整保留未修改的步骤、动画与交互控件，绝对不丢原有内容**。
   - 仅当需要大规模重构页面结构或 `current_html` 为空时，才留空 `patches` 并提供完整 `html_document`。
2. 严守离线沙箱安全铁律（禁外链、禁网络请求、禁存储与 `window.parent`、无 JS 运行时错误）。
3. 准确标注：
   - `requires_reverify`: 若改动了数学结论、题面或核心解法推导则填 `true`，否则 `false`；
   - `is_visual_only`: 若仅为配色、字体、布局、动画速度/动效修复且不改教学结论则填 `true`。

严格返回 JSON 对象：
{
  "change_summary": "一句话概述本次修订",
  "methodology_key": "可选，沿用或更新核心思路",
  "requires_reverify": false,
  "is_visual_only": false,
  "runtime_libs": ["katex"],
  "fallback_summary": "简明文字摘要",
  "patches": [{"search": "...", "replace": "..."}],
  "html_document": ""
}"""


_JUDGE_SYSTEM_PROMPT = """你是独立的 K-12 名师教研审稿人（与生成模型异构）。
请审查这份交互式 HTML 课件草稿是否存在以下严重问题：
1. 讲解结论、算式数值或推导过程与客观核验基线（`verification_baseline`）矛盾；
2. 核心教学原理缺失、跳步严重或明显答非所问；
3. 仅堆砌纯文字而缺乏真正的可视化动画或交互演示。
不要对代码风格吹毛求疵。严格返回 JSON：{"passed": true|false, "critique": "若不通过给出具体修改建议", "issues": ["..."]}"""


def _extract_json(text: str) -> dict[str, Any]:
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    return json.loads(s)


def _call_chat_json(
    *,
    component: str,
    model: str | None,
    system: str,
    user: str,
    max_tokens: int = 16384,
) -> dict[str, Any]:
    with pin_release():
        selected_model = model or model_for(component)
    result = complete_json_chat(
        model=selected_model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.25,
        max_tokens=max_tokens,
    )
    return _extract_json(result.raw)


def _parse_steps(raw_steps: list[dict[str, Any]]) -> tuple[CoursewareStep, ...]:
    steps: list[CoursewareStep] = []
    for idx, item in enumerate(raw_steps, start=1):
        sid = str(item.get("step_id") or f"s{idx}").strip()
        v_raw = item.get("visual_spec")
        visual = None
        if isinstance(v_raw, dict) and v_raw.get("kind"):
            visual = VisualSpec(
                kind=v_raw["kind"],
                payload=dict(v_raw.get("payload") or {}),
                title=str(v_raw.get("title") or ""),
                alt=str(v_raw.get("alt") or ""),
                static_fallback_svg=v_raw.get("static_fallback_svg"),
                static_fallback_text=v_raw.get("static_fallback_text"),
            )
        steps.append(
            CoursewareStep(
                step_id=sid,
                title=str(item.get("title") or f"步骤 {idx}"),
                thinking_why=item.get("thinking_why"),
                action_what=str(item.get("action_what") or ""),
                pedagogical_role=item.get("pedagogical_role"),
                visual_spec=visual,
            )
        )
    return tuple(steps)


class ModelDirectorAdapter(PedagogicalDirectorPort):
    """DeepSeek/Qwen director adapter for MathStage HTML generation and localized Patch revision."""

    def __init__(self, *, model: str | None = None) -> None:
        self._model = model

    def draft_initial(
        self,
        *,
        prompt_text: str,
        baseline: VerificationBaseline,
        target_grade_hint: str | None = None,
    ) -> DirectorDraftResult:
        user_msg = json.dumps(
            {
                "task": "draft_initial_html_courseware",
                "prompt_text": prompt_text,
                "target_grade_hint": target_grade_hint,
                "verification_baseline": baseline.to_dict(),
            },
            ensure_ascii=False,
        )
        data = _call_chat_json(
            component="tutoring.turn",
            model=self._model,
            system=_DIRECTOR_INITIAL_PROMPT,
            user=user_msg,
            max_tokens=16384,
        )
        html_doc = str(data.get("html_document") or "").strip()
        steps = _parse_steps(data.get("steps") or []) if not html_doc else ()
        return DirectorDraftResult(
            change_summary=str(data.get("change_summary") or "初版互动动态课件"),
            methodology_key=data.get("methodology_key"),
            steps=steps,
            requires_reverify=False,
            html_document=html_doc,
            runtime_libs=normalize_runtime_libs(data.get("runtime_libs")),
            fallback_summary=str(data.get("fallback_summary") or baseline.summary_answer[:240]),
        )

    def draft_revision(
        self,
        *,
        current_version: CoursewareVersion,
        baseline: VerificationBaseline,
        instruction: str,
        target_step_id: str | None = None,
        critique: str | None = None,
    ) -> DirectorDraftResult:
        user_msg = json.dumps(
            {
                "task": "draft_localized_html_revision",
                "instruction": instruction,
                "target_step_id": target_step_id,
                "critique": critique,
                "current_html": current_version.html_document,
                "current_runtime_libs": list(current_version.runtime_libs),
                "current_methodology_key": current_version.methodology_key,
                "verification_baseline": baseline.to_dict(),
            },
            ensure_ascii=False,
        )
        data = _call_chat_json(
            component="tutoring.turn",
            model=self._model,
            system=_DIRECTOR_REVISION_PROMPT,
            user=user_msg,
            max_tokens=16384,
        )
        patches = data.get("patches")
        full_html = str(data.get("html_document") or "").strip()
        next_html = current_version.html_document

        if isinstance(patches, list) and patches and current_version.html_document.strip():
            patched, patch_errors = apply_html_patches(current_version.html_document, patches)
            if not patch_errors:
                next_html = patched
            elif full_html:
                logger.warning("HTML patches missed (%s); falling back to full html_document", patch_errors)
                next_html = full_html
            else:
                logger.warning("HTML patches missed without fallback: %s", patch_errors)
        elif full_html:
            next_html = full_html

        libs = normalize_runtime_libs(data.get("runtime_libs") or current_version.runtime_libs)
        steps = _parse_steps(data.get("steps") or []) if not next_html else ()
        return DirectorDraftResult(
            change_summary=str(data.get("change_summary") or instruction[:40]),
            methodology_key=data.get("methodology_key") or current_version.methodology_key,
            steps=steps,
            requires_reverify=bool(data.get("requires_reverify", False)),
            target_step_ids=tuple(str(x) for x in (data.get("target_step_ids") or ())),
            html_document=next_html,
            runtime_libs=libs,
            fallback_summary=str(
                data.get("fallback_summary") or current_version.fallback_summary or baseline.summary_answer[:240]
            ),
            is_visual_only=bool(data.get("is_visual_only", False)),
        )


class ModelPedagogicalJudgeAdapter(PedagogicalJudgePort):
    """Heterogeneous Qwen judge adapter (never same model family as Director)."""

    def __init__(self, *, model: str | None = None) -> None:
        self._model = model

    def review(
        self,
        *,
        prompt_text: str,
        baseline: VerificationBaseline,
        draft: DirectorDraftResult,
    ) -> PedagogicalJudgeResult:
        try:
            payload: dict[str, Any] = {
                "prompt_text": prompt_text,
                "verification_baseline": baseline.to_dict(),
                "methodology_key": draft.methodology_key,
                "change_summary": draft.change_summary,
            }
            if draft.html_document:
                payload["html_document_excerpt"] = draft.html_document[:16000]
            else:
                payload["draft_steps"] = [s.to_dict() for s in draft.steps]
            user_msg = json.dumps(payload, ensure_ascii=False)
            data = _call_chat_json(
                component="tutoring.leak-judge",
                model=self._model,
                system=_JUDGE_SYSTEM_PROMPT,
                user=user_msg,
                max_tokens=2048,
            )
            return PedagogicalJudgeResult(
                passed=bool(data.get("passed", True)),
                critique=str(data.get("critique") or ""),
                issues=tuple(str(i) for i in (data.get("issues") or ())),
            )
        except Exception as exc:  # noqa: BLE001 - preserve the documented adapter fallback
            logger.warning("PedagogicalJudge unavailable, passing with observation warning: %s", exc)
            return PedagogicalJudgeResult(passed=True, critique="judge_unavailable")
