"""Reviewed handlers for the Admin-owned MathStage production and revision graph."""

import json
import logging
from dataclasses import replace
from hashlib import sha256

from app.agent_specs.catalog import load_catalog
from app.agent_specs.definitions import load_definitions
from app.agent_specs.mathstage import FLOW, MAX_MODEL_CALLS, REVIEW, SANDBOX
from app.agent_specs.runtime import GateDecision, execute_workflow
from app.application.ports.mentor_courseware import HtmlSandboxCheckResult
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareInvariantViolationError,
    CoursewareVersion,
)
from app.infrastructure.observability.telemetry import (
    _workflow_unit_attrs,
    set_observation_payload,
)

logger = logging.getLogger(__name__)


def fingerprint(draft):
    return sha256(
        json.dumps(
            {
                "html": draft.html_document,
                "libs": draft.runtime_libs,
                "steps": [s.to_dict() for s in draft.steps],
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()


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
):
    spec = load_catalog().spec(FLOW)
    model_call_limit = min(MAX_MODEL_CALLS, spec.limits.get("model_calls", MAX_MODEL_CALLS))
    from opentelemetry import trace

    root_span = trace.get_current_span()
    root_span.set_attributes(
        {
            **_workflow_unit_attrs(spec),
            "langfuse.trace.name": "mathstage.courseware",
            "artifact.id": str(courseware.courseware_id),
        }
    )
    state = {
        "revision": revision_id is not None,
        "calls": 0,
        "sandbox_repairs": 0,
        "review_repairs": 0,
        "published": False,
        "new_baseline": None,
        "reverify_passed": None,
    }
    base_version = next(
        (v for v in courseware.versions if v.version_no == base_version_no), None
    )

    def stage(name, message):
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
        if state["revision"]:
            if base_version is None:
                raise CoursewareInvariantViolationError(
                    "revision_base_missing", "修订基线不存在"
                )
            baseline = courseware.baseline_for_version(base_version_no)
            if baseline is None:
                raise CoursewareInvariantViolationError(
                    "revision_base_missing", "修订核验基线不存在"
                )
            state["expected_revision"] = started_state_revision
        else:
            stage("solving", "正在独立求解并核验题面…")
            baseline = owner._verifier.solve_and_verify(
                prompt_text=courseware.prompt_text,
                attachment_keys=courseware.attachment_keys,
                guardian_id=courseware.guardian_id,
            )
            attached = owner._commands.attach_baseline(
                courseware_id=courseware.courseware_id, baseline=baseline
            )
            state["expected_revision"] = attached.state_revision
        state["baseline"] = baseline
        state["original_baseline"] = baseline
        return {}

    def direct(kind):
        def handler(_):
            count_call()
            stage("directing", "正在生成或精准修订互动课件…")
            if kind == "initial":
                draft = owner._director.draft_initial(
                    prompt_text=courseware.prompt_text,
                    baseline=state["baseline"],
                    target_grade_hint=courseware.target_grade_hint,
                )
            elif kind == "revision":
                draft = owner._director.draft_revision(
                    current_version=base_version,
                    baseline=state["baseline"],
                    instruction=instruction,
                    target_step_id=target_step_id,
                )
            else:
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
                    fallback_summary=previous.fallback_summary,
                    methodology_key=previous.methodology_key,
                )
                if kind == "sandbox":
                    state["sandbox_repairs"] += 1
                    critique = "沙箱预运行未通过：\n" + "\n".join(
                        state["sandbox"].errors
                    )
                else:
                    state["review_repairs"] += 1
                    critique = state["review"].critique
                draft = owner._director.draft_revision(
                    current_version=current,
                    baseline=state["baseline"],
                    instruction=instruction if state["revision"] else "精准修复审核报告的问题，保留未修改内容与交互",
                    target_step_id=target_step_id,
                    critique=critique,
                )
                draft = replace(
                    draft,
                    requires_reverify=previous.requires_reverify
                    or draft.requires_reverify,
                )
            state["draft"] = draft
            state.pop("sandbox_hash", None)
            state.pop("review_hash", None)
            state.pop("review", None)
            return {"content_hash": fingerprint(draft)}

        return handler

    def sandbox(_):
        stage("rendering", "正在离线沙箱预运行课件…")
        draft = state["draft"]
        if draft.html_document.strip():
            check = owner._renderer.verify_html_stage(
                draft.html_document, runtime_libs=draft.runtime_libs
            )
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
            state["sandbox_hash"] = fingerprint(state["draft"])
        return GateDecision(
            "allow" if check.passed else "deny",
            "prerun_passed" if check.passed else "html_sandbox_failed",
        )

    def reverify(_):
        draft = state["draft"]
        if state["revision"] and draft.requires_reverify:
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
        verdict = owner._judge.review(
            prompt_text=courseware.prompt_text,
            baseline=state["baseline"],
            draft=state["draft"],
            screenshot_data_url=state["sandbox"].screenshot_data_url,
            revision_instruction=instruction if state["revision"] else None,
            previous_html=base_version.html_document if base_version else None,
        )
        state["review"] = verdict
        if verdict.passed:
            state["review_hash"] = fingerprint(state["draft"])
        return GateDecision(
            "allow" if verdict.passed else "deny",
            "passed" if verdict.passed else "pedagogical_review_failed",
        )

    def publish(_):
        draft = state["draft"]
        digest = fingerprint(draft)
        # Recheck before any write: even a malformed Admin edge cannot publish a failed or superseded candidate.
        if state.get("sandbox_hash") != digest or state.get("review_hash") != digest:
            raise CoursewareInvariantViolationError(
                "mathstage_gate_missing", "最终课件缺少匹配的预运行或审核凭证"
            )
        check = state["sandbox"]
        if not owner._check_output_safety(draft, text_preview=check.text_preview):
            raise CoursewareInvariantViolationError(
                "output_safety_blocked", "内容未通过安全审核"
            )
        baseline = state["baseline"]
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
            html_document=draft.html_document,
            runtime_libs=draft.runtime_libs,
            fallback_screenshot=check.screenshot_data_url,
            fallback_summary=draft.fallback_summary or check.text_preview,
        )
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
        )
        state["published"] = True
        stage("ready", "互动课件已就绪")
        definitions = load_definitions()
        receipt = {
            "version_no": version.version_no,
            "content_hash": digest,
            "config_digest": definitions.artifact_digest,
            "model_calls": state["calls"],
        }
        set_observation_payload(root_span, output=receipt)
        logger.info(
            "MathStage published artifact=%s version=%s content=%s config=%s trace=%032x",
            courseware.courseware_id,
            version.version_no,
            digest,
            definitions.artifact_digest,
            root_span.get_span_context().trace_id,
        )
        return receipt

    def fail(_):
        if not state["sandbox"].passed:
            raise CoursewareInvariantViolationError(
                "html_sandbox_failed", "互动课件沙箱预运行失败"
            )
        raise CoursewareInvariantViolationError(
            "pedagogical_review_failed", "教学审核未通过，未发布课件"
        )

    def room_to_repair():
        return state["calls"] + 2 <= model_call_limit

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
            and state["review_repairs"] < 1
            and room_to_repair()
        )

    return execute_workflow(
        spec,
        initial_state=state,
        handlers={
            "mathstage.prepare": prepare,
            FLOW + ".author": direct("initial"),
            FLOW + ".revise": direct("revision"),
            FLOW + ".sandbox_repair": direct("sandbox"),
            FLOW + ".review_repair": direct("review"),
            SANDBOX: sandbox,
            "mathstage.reverify": reverify,
            REVIEW: review,
            "mathstage.publish": publish,
            "mathstage.fail": fail,
        },
        conditions={
            "initial": lambda _: not state["revision"],
            "revision": lambda _: state["revision"],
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
            "publishing": lambda _: state["published"],
        },
    )
