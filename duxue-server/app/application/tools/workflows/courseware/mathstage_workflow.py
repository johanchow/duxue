"""Reviewed handlers for the Admin-owned MathStage production and revision graph."""

import json
import logging
from contextlib import ExitStack
from dataclasses import dataclass, replace
from hashlib import sha256

from app.agent_runtime.primitives import GateVerdict
from app.agent_specs.catalog import load_catalog
from app.agent_specs.definitions import load_definitions
from app.agent_specs.mathstage import FLOW, MAX_MODEL_CALLS, REVIEW, SANDBOX
from app.agent_specs.runtime import execute_workflow
from app.application.ports.mentor_courseware import (
    CoursewareIntent,
    DirectorDraftResult,
    HtmlSandboxCheckResult,
)
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareInvariantViolationError,
    CoursewareVersion,
    VerificationBaseline,
)
from app.infrastructure.ai.client import can_start_repair, repair_budget
from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.media.html_anchors import inject_courseware_anchors
from app.infrastructure.observability.telemetry import (
    _workflow_unit_attrs,
    mark_check_denied,
    set_observation_payload,
    workflow_node_span,
)

logger = logging.getLogger(__name__)
_COMPACT_RETRY_OUTCOMES = frozenset({"length_truncated", "json_parse_error", "contract_error"})


def fingerprint(draft, learning_actions=()):
    return sha256(
        json.dumps(
            {
                "html": draft.html_document,
                "libs": draft.runtime_libs,
                **({"learning_actions": learning_actions} if learning_actions else {}),
                "steps": [s.to_dict() for s in draft.steps],
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Exploration:
    """Transient authoring input. The caller owns publication and version numbers."""
    courseware_id: str
    prompt_text: str
    previous: CoursewareVersion | None = None
    images: tuple[str, ...] = ()
    target_grade_hint: str = "学生自主探索，原理示意"


def produce(
    owner,
    courseware,
    *,
    revision_id=None,
    base_version_no=None,
    started_state_revision=None,
    instruction="",
    target_step_id=None,
    allow_unverified_override=False,
    as_child=False,
    selected_materials=None,
):
    exploration = isinstance(courseware, Exploration)
    if exploration and courseware.previous:
        base_version_no = courseware.previous.version_no
    prompt_text = selected_materials.include(courseware.prompt_text) if selected_materials else courseware.prompt_text
    spec = load_catalog().spec(FLOW)
    model_call_limit = min(MAX_MODEL_CALLS, spec.limits.get("model_calls", MAX_MODEL_CALLS))
    from opentelemetry import trace

    root_span = trace.get_current_span()
    attrs = {
        **_workflow_unit_attrs(spec),
        "artifact.id": str(courseware.courseware_id),
    }
    if not as_child:
        attrs["langfuse.trace.name"] = (
            f"{FLOW}.revision" if revision_id is not None else FLOW
        )
    root_span.set_attributes(attrs)
    state = {
        "revision": revision_id is not None or (exploration and courseware.previous is not None),
        "calls": 0,
        "compact_repairs": 0,
        "sandbox_repairs": 0,
        "review_repairs": 0,
        "published": False,
        "new_baseline": None,
        "reverify_passed": None,
        "author_error": None,
        "recommended_primitives": (),
        "complexity": "complex",
        "interaction_plan": None,
        "learning_actions": (),
        "grounding_mode": "principle_demo" if exploration else "problem_solving",
        "baseline_attached": False,
    }
    has_compact_node = any(node.id == FLOW + ".author_compact" for node in spec.nodes)
    has_grounding_node = any(node.id == FLOW + ".grounding" for node in spec.nodes)
    base_version = courseware.previous if exploration else next(
        (v for v in courseware.versions if v.version_no == base_version_no), None
    )

    def stage(name, message):
        if exploration:
            return
        owner._set_stage(
            courseware.courseware_id, name, message, revision_id=revision_id
        )

    def count_call():
        if state["calls"] >= model_call_limit:
            raise CoursewareInvariantViolationError(
                "mathstage_budget_exhausted", "课件制作已达到执行次数上限"
            )
        state["calls"] += 1

    def prepare(flow_state):
        nonlocal state
        state = flow_state
        if exploration:
            baseline = VerificationBaseline.create(
                confidence="low", summary_answer="", subject="principle_demo",
                stem_text=prompt_text,
            )
            if base_version:
                state["learning_actions"] = base_version.learning_actions
        elif state["revision"]:
            if base_version is None:
                raise CoursewareInvariantViolationError(
                    "revision_base_missing", "修订基线不存在"
                )
            state["learning_actions"] = base_version.learning_actions
            baseline = courseware.baseline_for_version(base_version_no)
            if baseline is None:
                raise CoursewareInvariantViolationError(
                    "revision_base_missing", "修订核验基线不存在"
                )
            state["expected_revision"] = started_state_revision
            state["baseline_attached"] = True
        elif has_grounding_node:
            # Defer ProblemSolving to the explicit `grounding` node after `plan` decides whether
            # this request has a concrete problem to solve or is a concept/principle demonstration.
            baseline = VerificationBaseline.create(
                confidence="low",
                summary_answer="",
                subject="principle_demo",
                stem_text=prompt_text,
            )
            state["expected_revision"] = courseware.state_revision
            state["baseline_attached"] = False
        else:
            stage("solving", "正在独立求解并核验题面…")
            baseline = owner._verifier.solve_and_verify(
                prompt_text=prompt_text,
                attachment_keys=courseware.attachment_keys,
                guardian_id=courseware.guardian_id,
            )
            if getattr(baseline, "missing_problem_context", False):
                raise CoursewareInvariantViolationError(
                    "problem_context_missing",
                    "缺少具体题目内容或题图，请补充完整题目或上传题图后重试。",
                )
            attached = owner._commands.attach_baseline(
                courseware_id=courseware.courseware_id, baseline=baseline
            )
            state["expected_revision"] = attached.state_revision
            state["baseline_attached"] = True
        state["baseline"] = baseline
        state["original_baseline"] = baseline
        state["teaching_mode"] = (
            "concept_exploration"
            if exploration or (state["revision"] and baseline.subject == "principle_demo")
            else "problem_walkthrough"
            if state["revision"] or bool(courseware.attachment_keys)
            else None
        )
        state["extension_intent"] = None
        state["template_id"] = None
        if exploration:
            state["source_image_urls"] = courseware.images
            return {}
        source_images: list[str] = []
        if courseware.attachment_keys:
            from app.application.services.workspace.guardian_experience import (
                _image,
            )

            for key in courseware.attachment_keys[:2]:
                try:
                    img = _image(str(courseware.guardian_id), key)
                    if img:
                        source_images.append(img)
                except Exception:  # noqa: BLE001 - best-effort visual context
                    logger.debug("Skipping unavailable courseware source image key=%s", key)
        state["source_image_urls"] = tuple(source_images)
        return {}

    def interaction_context():
        plan = state["interaction_plan"]
        return {"interaction_plan": plan} if plan is not None else {}

    def plan_step(_):
        has_attachments = bool(not exploration and courseware.attachment_keys)
        if not state["revision"] and hasattr(owner._director, "plan_primitives"):
            try:
                planned = owner._director.plan_primitives(
                    prompt_text=prompt_text,
                    baseline=state["baseline"],
                    has_attachments=has_attachments,
                )
            except TypeError:
                planned = owner._director.plan_primitives(
                    prompt_text=prompt_text,
                    baseline=state["baseline"],
                )
            if isinstance(planned, CoursewareIntent):
                state["interaction_plan"] = planned.interaction
                state["recommended_primitives"] = planned.primitives
                state["complexity"] = planned.complexity
                if exploration:
                    state["grounding_mode"] = "principle_demo"
                    state["teaching_mode"] = "concept_exploration"
                elif has_attachments:
                    state["grounding_mode"] = "problem_solving"
                    state["teaching_mode"] = planned.teaching_mode or "problem_walkthrough"
                else:
                    state["grounding_mode"] = planned.grounding_mode
                    state["teaching_mode"] = (
                        planned.teaching_mode
                        or (
                            "concept_exploration"
                            if planned.grounding_mode == "principle_demo"
                            else "problem_walkthrough"
                        )
                    )
                state["extension_intent"] = planned.extension if state["teaching_mode"] == "problem_walkthrough" else None
                raw_tpl = getattr(planned, "template_id", None)
                if raw_tpl and not has_attachments and not state["revision"]:
                    from app.infrastructure.media.stage_templates import (
                        TEMPLATE_CATALOG,
                    )

                    if raw_tpl in TEMPLATE_CATALOG:
                        state["template_id"] = raw_tpl
                        state["grounding_mode"] = "principle_demo"
                        state["teaching_mode"] = "concept_exploration"
            elif (
                isinstance(planned, tuple)
                and len(planned) in {2, 3}
                and isinstance(planned[0], (tuple, list))
                and planned[1] in {"standard", "complex"}
            ):
                state["recommended_primitives"] = tuple(planned[0])
                state["complexity"] = planned[1]
                if len(planned) == 3:
                    state["learning_actions"] = planned[2]
        root_span.set_attributes(
            {
                "courseware.teaching_mode": str(state.get("teaching_mode") or ""),
                "courseware.grounding_mode": str(state.get("grounding_mode") or ""),
                "courseware.template_hit": bool(state.get("template_id")),
                "courseware.template_id": str(state.get("template_id") or ""),
            }
        )
        return {
            "recommended_primitives": list(state["recommended_primitives"]),
            "complexity": state["complexity"],
            "grounding_mode": state["grounding_mode"],
            "teaching_mode": state.get("teaching_mode"),
            "template_id": state.get("template_id"),
            "learning_actions": list(state["learning_actions"]),
            **interaction_context(),
        }

    def grounding_step(_):
        if exploration or state["revision"] or state.get("baseline_attached"):
            return {"grounding": "skipped", "grounding_mode": state["grounding_mode"]}
        stage("solving", "正在独立求解并核验题面…")
        baseline = owner._verifier.solve_and_verify(
            prompt_text=prompt_text,
            attachment_keys=courseware.attachment_keys,
            guardian_id=courseware.guardian_id,
        )
        if getattr(baseline, "missing_problem_context", False):
            raise CoursewareInvariantViolationError(
                "problem_context_missing",
                "缺少具体题目内容或题图，请补充完整题目或上传题图后重试。",
            )
        attached = owner._commands.attach_baseline(
            courseware_id=courseware.courseware_id, baseline=baseline
        )
        state["expected_revision"] = attached.state_revision
        state["baseline"] = baseline
        state["original_baseline"] = baseline
        state["baseline_attached"] = True
        return {
            "grounding": "problem_solving",
            "confidence": baseline.confidence,
            "subject": baseline.subject,
        }

    def _can_compact_retry(exc: Exception) -> bool:
        return (
            isinstance(exc, ModelGatewayError)
            and getattr(exc, "outcome", None) in _COMPACT_RETRY_OUTCOMES
            and state["compact_repairs"] < 1
            and room_to_repair()
        )

    def _draft_initial_call(*, compact_mode: bool = False, fast_path: bool = False):
        kwargs = {
            **interaction_context(),
            "prompt_text": prompt_text,
            "baseline": state["baseline"],
            "target_grade_hint": courseware.target_grade_hint,
        }
        if compact_mode:
            kwargs["compact_mode"] = True
        if state["recommended_primitives"]:
            kwargs["recommended_primitives"] = state["recommended_primitives"]
        if state["learning_actions"]:
            kwargs["learning_actions"] = state["learning_actions"]
        if fast_path:
            kwargs["fast_path"] = True
        source_imgs = state.get("source_image_urls") or ()
        extra: dict = {}
        if source_imgs:
            extra["source_image_urls"] = source_imgs
        if state.get("teaching_mode"):
            extra["teaching_mode"] = state["teaching_mode"]
        if state.get("extension_intent"):
            extra["extension_intent"] = state["extension_intent"]
        if extra:
            try:
                return owner._director.draft_initial(**kwargs, **extra)
            except TypeError:
                if source_imgs:
                    try:
                        return owner._director.draft_initial(**kwargs, source_image_urls=source_imgs)
                    except TypeError:
                        return owner._director.draft_initial(**kwargs)
                return owner._director.draft_initial(**kwargs)
        return owner._director.draft_initial(**kwargs)

    def direct(kind):
        def handler(_):
            count_call()
            if kind in {"initial", "initial_fast"}:
                if not exploration and not state["revision"] and not state.get("baseline_attached"):
                    attached = owner._commands.attach_baseline(
                        courseware_id=courseware.courseware_id,
                        baseline=state["baseline"],
                    )
                    state["expected_revision"] = attached.state_revision
                    state["baseline_attached"] = True
                if state.get("template_id"):
                    from app.infrastructure.media.stage_templates import (
                        TEMPLATE_CATALOG,
                        assemble_template_html,
                    )

                    tpl_id = state["template_id"]
                    tpl_meta = TEMPLATE_CATALOG[tpl_id]
                    stage("directing", f"命中黄金母版「{tpl_meta['title']}」，正在快速组装…")
                    tpl_cfg = {}
                    if courseware.target_grade_hint:
                        tpl_cfg["grade_hint"] = str(courseware.target_grade_hint)[:30]
                    try:
                        tpl_html, tpl_libs, validated_cfg = assemble_template_html(tpl_id, tpl_cfg)
                    except ValueError as tpl_exc:
                        logger.warning(
                            "Golden template %s config validation failed (%s); regenerating with defaults",
                            tpl_id,
                            tpl_exc,
                        )
                        tpl_html, tpl_libs, validated_cfg = assemble_template_html(tpl_id, {})
                    draft = DirectorDraftResult(
                        change_summary=validated_cfg["title"],
                        methodology_key=tpl_meta["use_when"][:120],
                        html_document=tpl_html,
                        runtime_libs=tpl_libs,
                        fallback_summary=validated_cfg["title"],
                        short_title=validated_cfg["title"][:40],
                    )
                    state["author_error"] = None
                else:
                    use_fast = kind == "initial_fast"
                    stage(
                        "directing",
                        "正在快速生成互动课件…" if use_fast else "正在生成互动课件…",
                    )
                    state["author_error"] = None
                    try:
                        draft = _draft_initial_call(compact_mode=False, fast_path=use_fast)
                    except ModelGatewayError as exc:
                        if has_compact_node:
                            state["author_error"] = exc
                            return {"author_error": getattr(exc, "outcome", None) or str(exc)}
                        if _can_compact_retry(exc):
                            state["compact_repairs"] += 1
                            count_call()
                            stage("directing", "初稿篇幅过长，正在自动切换精简模式重生成…")
                            draft = _draft_initial_call(compact_mode=True, fast_path=use_fast)
                        else:
                            raise
            elif kind == "initial_compact":
                state["compact_repairs"] += 1
                state["author_error"] = None
                stage("directing", "初稿篇幅过长，正在自动切换精简模式重生成…")
                try:
                    draft = _draft_initial_call(compact_mode=True, fast_path=False)
                except ModelGatewayError as exc:
                    state["author_error"] = exc
                    return {"author_error": getattr(exc, "outcome", None) or str(exc)}
            elif kind == "revision":
                stage("directing", "正在精准修订互动课件…")
                rev_kwargs = {
                    "current_version": base_version,
                    "baseline": state["baseline"],
                    "instruction": instruction,
                    "target_step_id": target_step_id,
                }
                source_imgs = state.get("source_image_urls") or ()
                if source_imgs:
                    try:
                        draft = owner._director.draft_revision(**rev_kwargs, source_image_urls=source_imgs)
                    except TypeError:
                        draft = owner._director.draft_revision(**rev_kwargs)
                else:
                    draft = owner._director.draft_revision(**rev_kwargs)
            else:
                stage("directing", "正在自动修复互动课件…")
                previous = state["draft"]
                current = CoursewareVersion(
                    version_no=base_version_no or 1,
                    parent_version_no=None,
                    baseline_hash=state["baseline"].baseline_hash,
                    change_summary=previous.change_summary,
                    verification_status="low_confidence",
                    steps=previous.steps,
                    html_document=previous.html_document,
                    runtime_libs=previous.runtime_libs,
                    learning_actions=state["learning_actions"],
                    fallback_summary=previous.fallback_summary,
                    methodology_key=previous.methodology_key,
                )
                if kind == "sandbox":
                    state["sandbox_repairs"] += 1
                    repair_scope = "local_patch"
                    critique = "沙箱预运行未通过：\n" + "\n".join(
                        state["sandbox"].errors
                    )
                else:
                    state["review_repairs"] += 1
                    repair_scope = getattr(state["review"], "repair_scope", None) or "local_patch"
                    critique = state["review"].critique
                source_imgs = state.get("source_image_urls") or ()
                try:
                    if kind == "review" and repair_scope == "regenerate" and not state["revision"]:
                        stage("directing", "检测到科学模型根本偏差，正在重新构建互动课件…")
                        regen_prompt = (
                            f"{prompt_text}\n\n"
                            f"【上轮科学核验否决（严禁重犯）】：{critique[:600]}\n"
                            "请彻底放弃有误的旧模型，重新建立正确的物理/几何关系并用 MathStageKit 确定性原语绘制。"
                        )
                        draft = owner._director.draft_initial(
                            **interaction_context(),
                            prompt_text=regen_prompt,
                            baseline=state["baseline"],
                            target_grade_hint=courseware.target_grade_hint,
                            **(
                                {"recommended_primitives": state["recommended_primitives"]}
                                if state["recommended_primitives"]
                                else {}
                            ),
                            **(
                                {"teaching_mode": state["teaching_mode"]}
                                if state.get("teaching_mode")
                                else {}
                            ),
                            **({"source_image_urls": source_imgs} if source_imgs else {}),
                        )
                    else:
                        repair_kwargs = {
                            **interaction_context(),
                            "current_version": current,
                            "baseline": state["baseline"],
                            "instruction": instruction if state["revision"] else "精准修复审核报告的问题，保留未修改内容与交互",
                            "target_step_id": target_step_id,
                            "critique": critique,
                        }
                        extra_repair: dict = {"repair_scope": repair_scope}
                        if source_imgs:
                            extra_repair["source_image_urls"] = source_imgs
                        try:
                            draft = owner._director.draft_revision(**repair_kwargs, **extra_repair)
                        except TypeError:
                            if source_imgs:
                                try:
                                    draft = owner._director.draft_revision(**repair_kwargs, source_image_urls=source_imgs)
                                except TypeError:
                                    draft = owner._director.draft_revision(**repair_kwargs)
                            else:
                                draft = owner._director.draft_revision(**repair_kwargs)
                except (CoursewareInvariantViolationError, ModelGatewayError) as exc:
                    if kind == "review" and state.get("sandbox") and state["sandbox"].passed:
                        logger.warning(
                            "courseware review_repair failed (%s); preserving sandbox-passed draft for graceful delivery",
                            exc,
                        )
                        return {"content_hash": fingerprint(previous, state["learning_actions"]), "repair_error": str(exc)}
                    if kind == "sandbox" and not state["revision"]:
                        logger.warning(
                            "courseware sandbox_repair failed (%s); returning to workflow loop for retry or fallback_only",
                            exc,
                        )
                        return {"content_hash": fingerprint(previous, state["learning_actions"]), "repair_error": str(exc)}
                    raise
                draft = replace(
                    draft,
                    requires_reverify=previous.requires_reverify
                    or draft.requires_reverify,
                    short_title=draft.short_title or previous.short_title,
                )
            if kind == "initial" and getattr(draft, "short_title", ""):
                state["initial_short_title"] = draft.short_title
            state["draft"] = draft
            state.pop("sandbox_hash", None)
            state.pop("review_hash", None)
            state.pop("review", None)
            return {"content_hash": fingerprint(draft, state["learning_actions"])}

        return handler

    def sandbox(_):
        # The first candidate opens a single window shared by every subsequent gate.
        if "sandbox" not in state:
            repair_scope.enter_context(repair_budget(120))
        stage("rendering", "正在离线沙箱预运行课件…")
        draft = state["draft"]
        if draft.html_document.strip():
            sb_kwargs = {
                "runtime_libs": draft.runtime_libs,
                **({"learning_actions": state["learning_actions"]} if state["learning_actions"] else {}),
            }
            t_mode = state.get("teaching_mode")
            if t_mode:
                try:
                    check = owner._renderer.verify_html_stage(
                        draft.html_document, **sb_kwargs, teaching_mode=t_mode
                    )
                except TypeError:
                    check = owner._renderer.verify_html_stage(draft.html_document, **sb_kwargs)
            else:
                check = owner._renderer.verify_html_stage(draft.html_document, **sb_kwargs)
        elif exploration or state["learning_actions"]:
            check = HtmlSandboxCheckResult(passed=False, errors=("缺少执行规划动作所需的 HTML 课件",))
        else:
            # Existing structured test Ports still use the deterministic component validator.
            steps = owner._prepare_steps(
                draft.steps,
                preserved_by_id={s.step_id: s for s in base_version.steps}
                if base_version
                else None,
                target_step_ids=draft.target_step_ids,
            )
            state["draft"] = replace(draft, steps=steps)
            check = HtmlSandboxCheckResult(passed=bool(steps))
        state["sandbox"] = check
        if check.passed:
            state["sandbox_hash"] = fingerprint(state["draft"], state["learning_actions"])
        return GateVerdict(
            verdict="allow" if check.passed else "deny",
            reason_code="prerun_passed" if check.passed else "html_sandbox_failed",
        )

    def reverify(_):
        draft = state["draft"]
        if not exploration and state["revision"] and draft.requires_reverify:
            stage("solving", "正在核验实际修订内容…")
            passed, baseline, _ = owner._verifier.reverify_revision(
                baseline=state["original_baseline"],
                instruction=instruction,
                draft_steps=draft.steps,
                html_document=draft.html_document,
            )
            state["reverify_passed"] = passed
            if baseline is not None:
                state["baseline"] = baseline
                state["new_baseline"] = baseline
        return {}

    def review(_):
        count_call()
        stage("judging", "正在独立审核完整课件…")
        sb = state["sandbox"]
        review_kwargs = {
            **interaction_context(),
            "prompt_text": prompt_text,
            "baseline": state["baseline"],
            "draft": state["draft"],
            "screenshot_data_url": sb.screenshot_data_url,
            **({"teaching": sb.teaching} if sb.teaching else {}),
            **({"stage_checks": sb.stage_checks} if sb.stage_checks else {}),
            "revision_instruction": instruction if state["revision"] else None,
            "previous_html": base_version.html_document if base_version else None,
            **({"learning_actions": state["learning_actions"]} if state["learning_actions"] else {}),
        }
        optional_extra: dict = {}
        if getattr(sb, "storyboard_data_url", None):
            optional_extra["storyboard_data_url"] = sb.storyboard_data_url
            optional_extra["frame_labels"] = getattr(sb, "frame_labels", ())
        if getattr(sb, "frame_observations", ()):
            optional_extra["frame_observations"] = sb.frame_observations
        if getattr(sb, "runtime_inventory", None):
            optional_extra["runtime_inventory"] = sb.runtime_inventory
        if state.get("teaching_mode"):
            optional_extra["teaching_mode"] = state["teaching_mode"]
        source_imgs = state.get("source_image_urls") or ()
        if source_imgs:
            optional_extra["source_image_urls"] = source_imgs
        if optional_extra:
            try:
                verdict = owner._judge.review(**review_kwargs, **optional_extra)
            except TypeError:
                # Backward-compatible fallback for test doubles accepting only legacy kwargs.
                if source_imgs:
                    try:
                        verdict = owner._judge.review(**review_kwargs, source_image_urls=source_imgs)
                    except TypeError:
                        verdict = owner._judge.review(**review_kwargs)
                else:
                    verdict = owner._judge.review(**review_kwargs)
        else:
            verdict = owner._judge.review(**review_kwargs)
        sci_status = getattr(verdict, "scientific_status", None)
        effective_passed = bool(verdict.passed) and sci_status not in {"failed", "insufficient_evidence"}
        if effective_passed != bool(verdict.passed):
            verdict = replace(verdict, passed=False)
        state["review"] = verdict
        if effective_passed:
            state["review_hash"] = fingerprint(state["draft"], state["learning_actions"])
        reason = (
            "passed"
            if effective_passed
            else f"scientific_{sci_status}"
            if sci_status in {"failed", "insufficient_evidence"}
            else "pedagogical_review_failed"
        )
        return GateVerdict(verdict="allow" if effective_passed else "deny", reason_code=reason)

    def _publish_version(
        *,
        draft,
        digest: str,
        check,
        delivery_grade: str,
        review_warnings: tuple[str, ...] = (),
        review_notes: tuple[str, ...] = (),
        html_document: str | None = None,
        stage_message: str = "互动课件已就绪",
    ):
        if not owner._check_output_safety(draft, text_preview=check.text_preview):
            raise CoursewareInvariantViolationError(
                "output_safety_blocked", "内容未通过安全审核"
            )
        baseline = state["baseline"]
        raw_html = draft.html_document if html_document is None else html_document
        effective_html = inject_courseware_anchors(raw_html) if not exploration and raw_html.strip() else raw_html
        libs = draft.runtime_libs if effective_html else ()
        active_units = load_definitions().units
        root_span.set_attributes(
            {
                "courseware.used_shell_kit": bool(set(libs) & {"kit", "shell"}),
                "courseware.runtime_libs": ",".join(libs),
                "courseware.delivery_grade": delivery_grade,
                "courseware.plan_contract": getattr(active_units.get("courseware.plan"), "output_contract", "") or "",
                "courseware.author_contract": getattr(active_units.get("courseware.author"), "output_contract", "") or "",
                "courseware.review_contract": getattr(active_units.get("courseware.review"), "output_contract", "") or "",
            }
        )
        candidate = CoursewareVersion(
            version_no=0,
            parent_version_no=base_version_no,
            baseline_hash=baseline.baseline_hash,
            change_summary=draft.change_summary,
            methodology_key=draft.methodology_key,
            steps=draft.steps,
            verification_status="verified"
            if baseline.confidence != "low"
            else "low_confidence",
            html_document=effective_html,
            runtime_libs=libs,
            learning_actions=state["learning_actions"],
            fallback_screenshot=check.screenshot_data_url,
            fallback_summary=draft.fallback_summary or check.text_preview,
            delivery_grade=delivery_grade,  # type: ignore[arg-type]
            review_warnings=review_warnings,  # type: ignore[arg-type]
            review_notes=review_notes,
            teaching=check.teaching if delivery_grade == "verified" and effective_html else None,
            localized_diff=getattr(draft, "localized_diff", None),
        )
        if exploration:
            if delivery_grade != "verified" or not effective_html or not check.screenshot_data_url:
                raise CoursewareInvariantViolationError("unapproved_stage", "互动作品尚未通过审核")
            state["reviewed_candidate"] = candidate
            state["short_title"] = getattr(draft, "short_title", "") or state.get("initial_short_title")
            state["published_verified"] = True
            return {"content_hash": digest, "scope": "principle_demo"}
        version = owner._commands.publish_version(
            courseware_id=courseware.courseware_id,
            revision_id=revision_id,
            base_version_no=base_version_no,
            expected_state_revision=state["expected_revision"],
            candidate_version=candidate,
            requires_reverify=bool(state["revision"] and draft.requires_reverify),
            reverify_passed=state["reverify_passed"],
            allow_unverified_override=allow_unverified_override,
            new_baseline=state["new_baseline"],
            short_title=getattr(draft, "short_title", "") or state.get("initial_short_title") or None,
        )
        state["published"] = True
        if delivery_grade == "verified":
            state["published_verified"] = True
        stage("ready", stage_message)
        definitions = load_definitions()
        receipt = {
            "version_no": version.version_no,
            "content_hash": digest,
            "config_digest": definitions.artifact_digest,
            "model_calls": state["calls"],
            "delivery_grade": delivery_grade,
            "review_warnings": list(review_warnings),
        }
        set_observation_payload(root_span, output=receipt)
        logger.info(
            "MathStage published artifact=%s version=%s grade=%s warnings=%s content=%s config=%s trace=%032x",
            courseware.courseware_id,
            version.version_no,
            delivery_grade,
            list(review_warnings),
            digest,
            definitions.artifact_digest,
            root_span.get_span_context().trace_id,
        )
        return receipt

    def publish(_):
        draft = state["draft"]
        digest = fingerprint(draft, state["learning_actions"])
        # Recheck before any write: even a malformed Admin edge cannot publish a failed or superseded candidate as verified.
        if state.get("sandbox_hash") != digest or state.get("review_hash") != digest:
            raise CoursewareInvariantViolationError(
                "mathstage_gate_missing", "最终课件缺少匹配的预运行或审核凭证"
            )
        return _publish_version(
            draft=draft,
            digest=digest,
            check=state["sandbox"],
            delivery_grade="verified",
        )

    def fail(_):
        if state.get("author_error") is not None:
            raise state["author_error"]
        draft = state.get("draft")
        check = state.get("sandbox")
        if draft is None or check is None:
            raise CoursewareInvariantViolationError(
                "model_output_invalid", "未能生成可用的课件草稿"
            )
        digest = fingerprint(draft, state["learning_actions"])
        if not check.passed:
            attempts = state["sandbox_repairs"]
            summary = f"沙箱自动修复 {attempts} 次，复检仍未通过" if attempts else "沙箱自检未通过，未启动自动修复"
            if not room_to_repair() and attempts < 2:
                summary += "（剩余时间或调用次数不足）"
            notes = (summary, *(str(e) for e in check.errors[:3] if str(e).strip()))
            if state["revision"]:
                detail = (
                    "修订后的互动演示未通过离线沙箱自检：" + "；".join(notes)
                    if notes
                    else "修订后的互动演示未通过离线沙箱自检"
                )
                raise CoursewareInvariantViolationError("html_sandbox_failed", detail)
            has_static = bool(draft.steps) or bool((draft.fallback_summary or check.text_preview or "").strip())
            if has_static:
                return _publish_version(
                    draft=draft,
                    digest=digest,
                    check=check,
                    delivery_grade="fallback_only",
                    review_warnings=("html_sandbox_failed",),
                    review_notes=notes,
                    html_document="",
                    stage_message="互动演示已降级为静态步骤草稿，可按提示继续修复",
                )
            raise CoursewareInvariantViolationError(
                "model_output_invalid", "互动课件沙箱预运行失败且无静态降级内容"
            )

        verdict = state.get("review")
        sci_status = getattr(verdict, "scientific_status", None) if verdict is not None else None
        if sci_status == "failed":
            # Hard scientific red line: never publish a broken animation, its screenshot, or its summary as fallback.
            detail_parts = [
                part.strip()
                for part in (
                    getattr(verdict, "critique", ""),
                    *(str(i) for i in (getattr(verdict, "issues", ()) or ())[:3]),
                )
                if part and part.strip()
            ]
            detail = (
                "科学核验未通过，已阻断错误互动动画交付：" + "；".join(detail_parts[:2])
                if detail_parts
                else "科学核验未通过，已阻断错误互动动画交付，请调整要求后重试。"
            )
            raise CoursewareInvariantViolationError("scientific_verification_failed", detail)
        warnings: list[str] = []
        notes: list[str] = []
        if sci_status == "insufficient_evidence":
            if exploration:
                raise CoursewareInvariantViolationError("unapproved_stage", "科学证据不足，互动作品未通过学生审核")
            warnings.append("review_unavailable")
            notes.append("科学核验证据不足（insufficient_evidence），当前仅作为成人待审草稿保留，严禁标记已验证。")
            if verdict is not None and verdict.critique:
                notes.append(verdict.critique)
        elif verdict is not None and {"judge_unavailable", "judge_invalid_output"}.intersection(
            verdict.issues
        ):
            warnings.append("review_unavailable")
            notes.append("独立教学审核暂不可用，已先交付可预览草稿，请核对后继续修订。")
        else:
            warnings.append("pedagogical_review_failed")
            if verdict is not None and verdict.critique:
                notes.append(verdict.critique)
            elif verdict is not None and verdict.issues:
                notes.extend(str(i) for i in verdict.issues[:3] if str(i).strip())
            else:
                notes.append("独立教学审核提出修改建议，已作为草稿交付，可按提示继续修复。")
        if not room_to_repair():
            warnings.append("budget_reached_with_draft")
        return _publish_version(
            draft=draft,
            digest=digest,
            check=check,
            delivery_grade="draft_needs_review",
            review_warnings=tuple(warnings),
            review_notes=tuple(notes),
            stage_message="互动课件草稿已就绪（含审校提示，可继续迭代）",
        )

    def room_to_repair():
        return state["calls"] + 2 <= model_call_limit and can_start_repair()

    def author_compact_retry():
        err = state.get("author_error")
        return err is not None and _can_compact_retry(err)

    def sandbox_retry():
        return (
            not state["sandbox"].passed
            and state["sandbox_repairs"] < 2
            and room_to_repair()
        )

    def review_retry():
        verdict = state["review"]
        return (
            not verdict.passed
            and bool(verdict.critique)
            and not {"judge_unavailable", "judge_invalid_output"}.intersection(
                verdict.issues
            )
            and state["review_repairs"] < 2
            and room_to_repair()
        )

    raw_handlers = {
        "courseware.prepare": prepare,
        "courseware.grounding": grounding_step,
        FLOW + ".plan": plan_step,
        FLOW + ".author": direct("initial"),
        FLOW + ".author_fast": direct("initial_fast"),
        FLOW + ".author_compact": direct("initial_compact"),
        FLOW + ".revise": direct("revision"),
        FLOW + ".sandbox_repair": direct("sandbox"),
        FLOW + ".review_repair": direct("review"),
        SANDBOX: sandbox,
        "courseware.reverify": reverify,
        REVIEW: review,
        "courseware.publish": publish,
        "courseware.fail": fail,
    }

    def _wrap_node(node):
        key = node.id if node.id in raw_handlers else (
            node.ref if node.kind in {"agent", "gate"} else node.handler
        )
        fn = raw_handlers.get(key)
        if fn is None:
            return None
        unit_id = node.ref or node.handler or node.id

        def wrapped(flow_state):
            with workflow_node_span(
                workflow_id=spec.id,
                workflow_version=spec.version,
                node_id=node.id,
                node_kind=node.kind,
                unit_id=unit_id,
            ) as span:
                try:
                    result = fn(flow_state)
                except Exception as exc:
                    if node.id == FLOW + ".fail":
                        mark_check_denied(
                            span,
                            reason_code=getattr(exc, "code", type(exc).__name__),
                            output={"error": str(exc)},
                        )
                    raise
                if isinstance(result, GateVerdict):
                    extra: dict = {
                        "verdict": result.verdict,
                        "reason_code": result.reason_code,
                    }
                    if node.ref == SANDBOX and state.get("sandbox") is not None:
                        extra["errors"] = list(state["sandbox"].errors[:5])
                    elif node.ref == REVIEW and state.get("review") is not None:
                        extra["issues"] = list(state["review"].issues[:5])
                        if state["review"].critique:
                            extra["critique"] = state["review"].critique[:400]
                    if result.verdict == "deny":
                        mark_check_denied(
                            span,
                            reason_code=result.reason_code,
                            output=extra,
                        )
                    else:
                        span.set_attribute("agent.check.result", "allowed")
                        set_observation_payload(span, output=extra)
                elif result is not None:
                    set_observation_payload(span, output=result)
                return result

        return wrapped

    traced_handlers = dict(raw_handlers)
    for node in spec.nodes:
        wrapped = _wrap_node(node)
        if wrapped is not None:
            traced_handlers[node.id] = wrapped

    conditions = {
        "initial": lambda _: not state["revision"],
        "needs_grounding": lambda _: (
            not state["revision"]
            and not exploration
            and state.get("grounding_mode") == "problem_solving"
        ),
        "principle_demo_fast": lambda _: (
            not state["revision"]
            and (exploration or state.get("grounding_mode") != "problem_solving")
            and state.get("complexity") == "standard"
        ),
        "principle_demo_complex": lambda _: (
            not state["revision"]
            and (exploration or state.get("grounding_mode") != "problem_solving")
            and state.get("complexity") != "standard"
        ),
        "initial_fast": lambda _: (
            not state["revision"] and state.get("complexity") == "standard"
        ),
        "initial_complex": lambda _: (
            not state["revision"] and state.get("complexity") != "standard"
        ),
        "revision": lambda _: state["revision"],
        "author_succeeded": lambda _: state.get("author_error") is None,
        "author_compact_retry": lambda _: author_compact_retry(),
        "author_failed": lambda _: (
            state.get("author_error") is not None and not author_compact_retry()
        ),
        "sandbox_passed": lambda _: state["sandbox"].passed,
        "sandbox_retry": lambda _: sandbox_retry(),
        "sandbox_failed": lambda _: (
            not state["sandbox"].passed and not sandbox_retry()
        ),
        "review_passed": lambda _: state["review"].passed,
        "review_retry": lambda _: review_retry(),
        "review_failed": lambda _: (
            not state["review"].passed and not review_retry()
        ),
        "publishing": lambda _: bool(state.get("published_verified")),
    }
    with ExitStack() as repair_scope:
        result = execute_workflow(
            spec, initial_state=state, handlers=traced_handlers, conditions=conditions,
        )
    if exploration:
        if not state.get("reviewed_candidate"):
            raise CoursewareInvariantViolationError("unapproved_stage", "互动作品尚未通过审核")
        return state["reviewed_candidate"], state["short_title"]
    return result
