"""Unit tests for Phase 2A: HTML anchor injection, exact source-span replacement,
Anchor Fast Path (no silent full-page fallback), and A -> B -> C version tree.
"""

from __future__ import annotations

import json
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareConflictError,
    CoursewareInvariantViolationError,
    CoursewareVersion,
    MentorCourseware,
    VerificationBaseline,
)
from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter
from app.infrastructure.media.html_anchors import (
    apply_localized_anchor_edit,
    build_courseware_outline,
    find_anchor_span,
    inject_courseware_anchors,
)


SAMPLE_HTML = """<!doctype html>
<html>
<head><style>:root { --bg: #fff; } .step { padding: 12px; }</style></head>
<body>
  <section class="problem">
    <h2>第 16 题</h2>
    <p>已知数列满足递推关系。</p>
  </section>
  <section class="step" data-step="2">
    <h3>步骤 2 · 错位相减</h3>
    <p>将两式相减即可消去中间项。</p>
    <div class="formula">S_n = \\frac{1}{n}</div>
  </section>
  <script>
    const state = { step: 0, keep: "exact   spaces" };
    console.log(state.keep);
  </script>
</body>
</html>"""


def test_inject_anchors_is_idempotent_and_preserves_scripts_and_whitespace():
    anchored = inject_courseware_anchors(SAMPLE_HTML)
    assert 'data-duxue-block-id="blk-1"' in anchored
    assert 'data-duxue-block-id="blk-2"' in anchored
    assert 'data-duxue-node-id="node-1"' in anchored
    assert 'const state = { step: 0, keep: "exact   spaces" };' in anchored

    # Second pass must be byte-for-byte identical
    assert inject_courseware_anchors(anchored) == anchored


def test_replace_text_and_formula_guarantee_zero_diff_outside_target_span():
    anchored = inject_courseware_anchors(SAMPLE_HTML)
    # Locate the <p> inside step 2
    outline = build_courseware_outline(anchored)
    assert len(outline) == 2

    # Find node containing "将两式相减"
    target_node = None
    for idx in range(1, 10):
        sp = find_anchor_span(anchored, anchor_id=f"node-{idx}")
        if sp and "将两式相减" in sp.text_content:
            target_node = sp
            break
    assert target_node is not None
    assert target_node.kind == "text"
    assert target_node.block_id == "blk-2"

    updated, diff = apply_localized_anchor_edit(
        anchored,
        anchor_id=target_node.anchor_id,
        op="replace_text",
        new_text="将两式错位相减，即可把中间项全部消去。",
    )
    # Byte-for-byte identical outside [inner_start, inner_end)
    assert updated[:target_node.inner_start] == anchored[:target_node.inner_start]
    assert updated[target_node.inner_end - (len(anchored) - len(updated)):] == anchored[target_node.inner_end:]
    assert diff["op"] == "replace_text"
    assert diff["anchor_id"] == target_node.anchor_id
    assert diff["touched_blocks"] == ["blk-2"]
    assert diff["total_blocks"] == 2

    # Now replace formula node on the already-updated HTML (chained edit B -> C)
    formula_node = None
    for idx in range(1, 10):
        sp = find_anchor_span(updated, anchor_id=f"node-{idx}")
        if sp and sp.kind == "formula":
            formula_node = sp
            break
    assert formula_node is not None
    updated_c, diff_c = apply_localized_anchor_edit(
        updated,
        anchor_id=formula_node.anchor_id,
        op="replace_formula",
        new_formula="S_n = \\frac{1}{n+1}",
    )
    assert updated_c[:formula_node.inner_start] == updated[:formula_node.inner_start]
    assert diff_c["op"] == "replace_formula"
    assert diff_c["old_formula"] == "S_n = \\frac{1}{n}"
    assert diff_c["new_formula"] == "S_n = \\frac{1}{n+1}"


def test_replace_block_html_rejects_script_handlers_and_missing_anchor():
    anchored = inject_courseware_anchors(SAMPLE_HTML)
    with pytest.raises(ValueError, match="script/style"):
        apply_localized_anchor_edit(
            anchored,
            anchor_id="blk-2",
            op="replace_block_html",
            new_html='<section data-duxue-block-id="blk-2"><script>alert(1)</script></section>',
        )
    with pytest.raises(ValueError, match="未闭合标签"):
        apply_localized_anchor_edit(
            anchored,
            anchor_id="blk-2",
            op="replace_block_html",
            new_html='<section data-duxue-block-id="blk-2"><p>broken</section>',
        )
    with pytest.raises(ValueError, match="必须保留原锚点"):
        apply_localized_anchor_edit(
            anchored,
            anchor_id="blk-2",
            op="replace_block_html",
            new_html="<section><p>no id</p></section>",
        )


def test_draft_revision_anchor_fast_path_slices_context_and_forbids_silent_full_rewrite():
    anchored = inject_courseware_anchors(SAMPLE_HTML)
    target_node = None
    for idx in range(1, 10):
        sp = find_anchor_span(anchored, anchor_id=f"node-{idx}")
        if sp and "将两式相减" in sp.text_content:
            target_node = sp
            break
    assert target_node is not None

    baseline = VerificationBaseline.create(
        confidence="high",
        summary_answer="S_n = 1/(n+1)",
        stem_text="已知数列满足递推关系",
        subject="math",
    )
    cur_ver = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="初版",
        verification_status="verified",
        html_document=anchored,
        runtime_libs=("katex",),
    )
    adapter = ModelDirectorAdapter(model="qwen4-max")

    captured_calls: list[dict] = []

    def _fake_call_ok(*, component, model, user):
        payload = json.loads(user)
        captured_calls.append(payload)
        return {
            "op": "replace_text",
            "new_text": "把两式错位相减，中间项便全部消去。",
            "change_summary": "把步骤2说明写得更清晰",
            "requires_reverify": False,
            "is_visual_only": False,
        }

    with patch(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        side_effect=_fake_call_ok,
    ):
        result = adapter.draft_revision(
            current_version=cur_ver,
            baseline=baseline,
            instruction="把这句话写得更通俗",
            target_step_id=target_node.anchor_id,
        )

    assert len(captured_calls) == 1
    assert "current_html" not in captured_calls[0]
    assert captured_calls[0]["target_anchor_id"] == target_node.anchor_id
    assert result.localized_diff is not None
    assert result.localized_diff["op"] == "replace_text"
    assert "把两式错位相减，中间项便全部消去。" in result.html_document

    # Now verify failure NEVER silently falls back to force_full_html
    failed_calls: list[dict] = []

    def _fake_call_bad(*, component, model, user):
        failed_calls.append(json.loads(user))
        return {"op": "replace_text", "new_text": target_node.text_content}

    with patch(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        side_effect=_fake_call_bad,
    ):
        with pytest.raises(CoursewareInvariantViolationError) as exc_info:
            adapter.draft_revision(
                current_version=cur_ver,
                baseline=baseline,
                instruction="改一下",
                target_step_id=target_node.anchor_id,
            )
    assert exc_info.value.code == "localized_patch_failed"
    assert len(failed_calls) == 1


def test_version_tree_a_b_c_undo_to_b_and_reject_stale_write_from_a():
    baseline = VerificationBaseline.create(
        confidence="high",
        summary_answer="42",
        stem_text="test stem",
        subject="math",
    )
    cw = MentorCourseware.create(guardian_id=uuid4(), prompt_text="test")
    cw.attach_baseline(baseline)
    html_a = inject_courseware_anchors(SAMPLE_HTML)

    # Publish A (v1)
    ver_a = cw.publish_version(
        CoursewareVersion(
            version_no=0,
            parent_version_no=None,
            baseline_hash=baseline.baseline_hash,
            change_summary="初版",
            verification_status="verified",
            html_document=html_a,
        ),
        revision_id=None,
        base_version_no=None,
        expected_state_revision=cw.state_revision,
        requires_reverify=False,
        reverify_passed=None,
    )
    assert ver_a.version_no == 1
    assert ver_a.parent_version_no is None

    # A -> B (v2)
    slot_b = cw.begin_revision(
        revision_id="rev-b",
        base_version_no=1,
        expected_state_revision=cw.state_revision,
        instruction="改第一句",
        target_step_id="node-2",
    )
    html_b, diff_b = apply_localized_anchor_edit(
        html_a, anchor_id="node-2", op="replace_text", new_text="已知数列满足线性递推关系。"
    )
    ver_b = cw.publish_version(
        CoursewareVersion(
            version_no=0,
            parent_version_no=1,
            baseline_hash=baseline.baseline_hash,
            change_summary="改写题干",
            verification_status="verified",
            html_document=html_b,
            localized_diff=diff_b,
        ),
        revision_id=slot_b.revision_id,
        base_version_no=1,
        expected_state_revision=slot_b.started_state_revision,
        requires_reverify=False,
        reverify_passed=None,
    )
    assert ver_b.version_no == 2
    assert ver_b.parent_version_no == 1
    assert ver_b.localized_diff is not None

    # B -> C (v3) while previewing B
    slot_c = cw.begin_revision(
        revision_id="rev-c",
        base_version_no=2,
        expected_state_revision=cw.state_revision,
        instruction="再改一次",
        target_step_id="node-2",
    )
    html_c, diff_c = apply_localized_anchor_edit(
        html_b, anchor_id="node-2", op="replace_text", new_text="已知正项数列满足线性递推关系。"
    )
    ver_c = cw.publish_version(
        CoursewareVersion(
            version_no=0,
            parent_version_no=2,
            baseline_hash=baseline.baseline_hash,
            change_summary="补充正项条件",
            verification_status="verified",
            html_document=html_c,
            localized_diff=diff_c,
        ),
        revision_id=slot_c.revision_id,
        base_version_no=2,
        expected_state_revision=slot_c.started_state_revision,
        requires_reverify=False,
        reverify_passed=None,
    )
    assert ver_c.version_no == 3
    assert ver_c.parent_version_no == 2

    # Late request based on A must be rejected
    with pytest.raises(CoursewareConflictError):
        cw.begin_revision(
            revision_id="late-from-a",
            base_version_no=1,
            expected_state_revision=cw.state_revision,
            instruction="迟到请求",
        )

    # Undo from C must return precisely to B (v2), not A
    cw.undo(expected_state_revision=cw.state_revision)
    assert cw.current_version is not None
    assert cw.current_version.version_no == 2
    assert cw.current_version.parent_version_no == 1
    assert "已知数列满足线性递推关系。" in cw.current_version.html_document


def test_update_css_and_insert_after_block_preserve_existing_body_and_scripts():
    anchored = inject_courseware_anchors(SAMPLE_HTML)
    body_start = anchored.index("<body>")

    # 1. update_css: injects override style before </head>, body & script are byte-for-byte untouched
    styled, css_diff = apply_localized_anchor_edit(
        anchored,
        anchor_id="blk-1",
        op="update_css",
        new_css=":root { --bg: #0f172a; } body { background: #0f172a; color: #e2e8f0; }",
    )
    assert 'data-duxue-theme-override="1"' in styled
    assert styled[styled.index("<body>"):] == anchored[body_start:]
    assert css_diff["op"] == "update_css"

    # Security rejection on malicious CSS
    with pytest.raises(ValueError, match="禁止"):
        apply_localized_anchor_edit(
            anchored,
            anchor_id="blk-1",
            op="update_css",
            new_css="@import url(https://evil.test/x.css);",
        )

    # 2. insert_after_block: inserts fresh anchored <section> right after blk-2 without touching blk-1/blk-2/script
    span_blk2 = find_anchor_span(styled, anchor_id="blk-2")
    assert span_blk2 is not None
    inserted, ins_diff = apply_localized_anchor_edit(
        styled,
        anchor_id="blk-2",
        op="insert_after_block",
        new_html='<section class="step"><h3>变式思考</h3><p>若 n=6 则结果为 63。</p></section>',
    )
    assert ins_diff["op"] == "insert_after_block"
    assert ins_diff["anchor_id"] == "blk-3"
    assert 'data-duxue-block-id="blk-3"' in inserted
    assert inserted[:span_blk2.outer_end] == styled[:span_blk2.outer_end]
    assert inserted.endswith(styled[span_blk2.outer_end:])


def test_natural_language_target_x_operation_plan_and_clarification_gates():
    anchored = inject_courseware_anchors(SAMPLE_HTML)
    baseline = VerificationBaseline.create(
        confidence="high",
        summary_answer="S_n = 1/(n+1)",
        stem_text="已知数列满足递推关系",
        subject="math",
    )
    cur_ver = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="初版",
        verification_status="verified",
        html_document=anchored,
        runtime_libs=("katex",),
    )
    adapter = ModelDirectorAdapter(model="qwen4-max")

    # Case 1: "把步骤 2 改成深色" (no picker selection!) -> target=blk-2 x op=update_css (localized CSS!)
    calls_1: list[dict] = []

    def _fake_local_dark(*, component, model, user):
        payload = json.loads(user)
        calls_1.append(payload)
        if payload["task"] == "resolve_courseware_revision_plan":
            return {
                "change_summary": "plan",
                "fallback_summary": "plan",
                "html_document": "",
                "patches": [{
                    "search": "REVISION_PLAN",
                    "replace": json.dumps({
                        "target_scope": "block",
                        "target_anchor_ids": ["blk-2"],
                        "target_status": "resolved",
                        "operation": "update_css",
                        "intent_status": "clear",
                        "clarification_question": "",
                    }),
                }],
            }
        return {
            "change_summary": "将步骤 2 改为深色卡片",
            "fallback_summary": "步骤 2 深色样式",
            "html_document": "",
            "is_visual_only": True,
            "patches": [{
                "search": "UPDATE_CSS",
                "replace": '[data-duxue-block-id="blk-2"] { background: #0f172a; color: #f8fafc; }',
            }],
        }

    with patch("app.infrastructure.ai.mentor_courseware_adapters._call_chat_json", side_effect=_fake_local_dark):
        res = adapter.draft_revision(
            current_version=cur_ver,
            baseline=baseline,
            instruction="把步骤 2 改成深色",
            target_step_id=None,
        )
    assert len(calls_1) == 2
    assert all("current_html" not in c for c in calls_1)
    assert res.localized_diff is not None and res.localized_diff["op"] == "update_css"
    assert '[data-duxue-block-id="blk-2"]' in res.html_document
    assert res.html_document[res.html_document.index("<body>"):] == anchored[anchored.index("<body>"):]

    # Case 2: "把步骤 2 那个公式改一下" -> target resolved, but intent_status=needs_clarification -> stops safely!
    calls_2: list[dict] = []

    def _fake_needs_clarification(*, component, model, user):
        calls_2.append(json.loads(user))
        return {
            "change_summary": "plan",
            "fallback_summary": "plan",
            "html_document": "",
            "patches": [{
                "search": "REVISION_PLAN",
                "replace": json.dumps({
                    "target_scope": "node",
                    "target_anchor_ids": ["node-5"],
                    "target_status": "resolved",
                    "operation": "replace_formula",
                    "intent_status": "needs_clarification",
                    "clarification_question": "已定位到步骤 2 的公式 S_n = 1/n，请问您希望改成什么公式？",
                }),
            }],
        }

    with patch("app.infrastructure.ai.mentor_courseware_adapters._call_chat_json", side_effect=_fake_needs_clarification):
        with pytest.raises(CoursewareInvariantViolationError) as exc_clarify:
            adapter.draft_revision(
                current_version=cur_ver,
                baseline=baseline,
                instruction="把步骤 2 那个公式改一下",
                target_step_id=None,
            )
    assert exc_clarify.value.code == "revision_needs_clarification"
    assert "请问您希望改成什么公式" in exc_clarify.value.message
    assert len(calls_2) == 1

    # Case 3: ambiguous target -> stops safely after 1 call!
    def _fake_ambiguous(*, component, model, user):
        return {
            "change_summary": "plan",
            "fallback_summary": "plan",
            "html_document": "",
            "patches": [{
                "search": "REVISION_PLAN",
                "replace": json.dumps({
                    "target_scope": "node",
                    "target_anchor_ids": [],
                    "target_status": "ambiguous",
                    "operation": "replace_text",
                    "intent_status": "clear",
                    "clarification_question": "页面中有多处类似表述，请使用「点选提问」或指明具体步骤。",
                }),
            }],
        }

    with patch("app.infrastructure.ai.mentor_courseware_adapters._call_chat_json", side_effect=_fake_ambiguous):
        with pytest.raises(CoursewareInvariantViolationError) as exc_amb:
            adapter.draft_revision(
                current_version=cur_ver,
                baseline=baseline,
                instruction="把那句话改短一点",
                target_step_id=None,
            )
    assert exc_amb.value.code == "localized_target_ambiguous"


def test_submit_and_dispatch_revision_idempotency_and_dispatch_failure_recovery():
    from app.api.v1.guardian_courseware import submit_and_dispatch_revision
    from app.application.commands.mentor_courseware import (
        MentorCoursewareCommandService,
        RequestRevisionResult,
    )

    calls: list[str] = []
    failed_locks: list[tuple] = []

    class _FakeCommands:
        def __init__(self) -> None:
            self._seen: dict[str, RequestRevisionResult] = {}

        def request_revision(self, cmd):
            if cmd.command_id in self._seen:
                prev = self._seen[cmd.command_id]
                return RequestRevisionResult(
                    courseware_id=prev.courseware_id,
                    revision_id=prev.revision_id,
                    base_version_no=prev.base_version_no,
                    started_state_revision=prev.started_state_revision,
                    idempotent_replay=True,
                )
            res = RequestRevisionResult(
                courseware_id=cmd.courseware_id,
                revision_id="rev-fixed-1",
                base_version_no=cmd.base_version_no,
                started_state_revision=cmd.expected_state_revision + 1,
                idempotent_replay=False,
            )
            self._seen[cmd.command_id] = res
            return res

        def fail_production(self, *, courseware_id, reason_code, revision_id=None, degraded_text=None):
            failed_locks.append((courseware_id, reason_code, revision_id))

    cmds = _FakeCommands()
    cid = uuid4()
    gid = uuid4()

    with patch("app.api.v1.guardian_courseware._dispatch_revision", side_effect=lambda **kw: calls.append(kw["revision_id"])):
        r1 = submit_and_dispatch_revision(
            commands=cmds,  # type: ignore[arg-type]
            orchestrator=object(),  # type: ignore[arg-type]
            guardian_id=gid,
            courseware_id=cid,
            command_id="cmd-retry-1",
            instruction="修复播放按钮",
            base_version_no=1,
            expected_state_revision=3,
        )
        r2 = submit_and_dispatch_revision(
            commands=cmds,  # type: ignore[arg-type]
            orchestrator=object(),  # type: ignore[arg-type]
            guardian_id=gid,
            courseware_id=cid,
            command_id="cmd-retry-1",
            instruction="修复播放按钮",
            base_version_no=1,
            expected_state_revision=3,
        )
    assert r1.revision_id == r2.revision_id == "rev-fixed-1"
    assert r2.idempotent_replay is True
    assert calls == ["rev-fixed-1"]  # dispatched only once!

    # Dispatch failure must automatically release the active revision lock
    with patch("app.api.v1.guardian_courseware._dispatch_revision", side_effect=RuntimeError("broker down")):
        with pytest.raises(RuntimeError, match="broker down"):
            submit_and_dispatch_revision(
                commands=cmds,  # type: ignore[arg-type]
                orchestrator=object(),  # type: ignore[arg-type]
                guardian_id=gid,
                courseware_id=cid,
                command_id="cmd-fail-2",
                instruction="修复播放按钮",
                base_version_no=1,
                expected_state_revision=4,
            )
    assert len(failed_locks) == 1
    assert failed_locks[0][1] == "revision_dispatch_failed"



