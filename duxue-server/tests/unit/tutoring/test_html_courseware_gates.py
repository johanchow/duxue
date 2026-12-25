"""Publication gates must reject invalid candidates, including repair and revision paths."""

from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.application.tools.workflows.courseware.mentor_courseware_orchestrator import (
    MentorCoursewareOrchestrator,
)
from app.application.commands.mentor_courseware import (
    CreateMentorCoursewareInput,
    MentorCoursewareCommandService,
    RequestCoursewareRevisionInput,
)
from app.application.ports.mentor_courseware import (
    DirectorDraftResult,
    HtmlSandboxCheckResult,
    PedagogicalJudgeResult,
)
from app.application.queries.mentor_courseware import MentorCoursewareQueryService
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareInvariantViolationError,
    CoursewareVersion,
    VerificationBaseline,
)
from app.infrastructure.ai.mentor_courseware_adapters import (
    ModelDirectorAdapter,
    ModelPedagogicalJudgeAdapter,
)
from app.infrastructure.media.html_sandbox import apply_html_patches
from app.infrastructure.persistence.mentor_courseware_store import (
    InMemoryCoursewareRepository,
    InMemoryProductionStatusStore,
)


def _draft(html="<h1>23 × 14 = 322</h1>", **kwargs):
    return DirectorDraftResult(
        change_summary="演示", methodology_key=None, html_document=html, **kwargs
    )


def _setup(repo=None):
    repo = repo if repo is not None else InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    director = Mock()
    director.draft_initial.return_value = _draft()
    director.draft_revision.return_value = _draft()
    judge = Mock()
    judge.review.return_value = PedagogicalJudgeResult(passed=True)
    renderer = Mock()
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(passed=True)
    verifier = Mock()
    verifier.solve_and_verify.return_value = baseline
    verifier.reverify_revision.return_value = (True, baseline, "ok")
    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status,
        verifier=verifier,
        director=director,
        judge=judge,
        renderer=renderer,
    )
    owner = uuid4()
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=owner, command_id="create", prompt_text="23×14"
        )
    )
    return (
        created.courseware_id,
        repo,
        status,
        commands,
        director,
        judge,
        renderer,
        verifier,
        orchestrator,
    )


@pytest.mark.parametrize("critique", ["", "结论错误"])
def test_rejected_initial_publishes_draft_needs_review_never_verified(critique):
    cid, repo, status, _, director, judge, _, _, orch = _setup()
    judge.review.return_value = PedagogicalJudgeResult(passed=False, critique=critique)
    orch.run_initial(cid)
    current = repo.get(cid).current_version
    assert current is not None
    assert current.delivery_grade == "draft_needs_review"
    assert "pedagogical_review_failed" in current.review_warnings
    if critique:
        assert critique in current.review_notes
    assert status.get_status(cid).stage == "ready"
    view = MentorCoursewareQueryService(repo, status).get_view(
        courseware_id=cid, guardian_id=repo.get(cid).guardian_id
    )
    assert view["production_status"]["stage"] == "ready"
    assert view["current_version"]["delivery_grade"] == "draft_needs_review"
    assert "pedagogical_review_failed" in view["current_version"]["review_warnings"]
    assert director.draft_revision.call_count <= 2
    assert judge.review.call_count <= 3


def test_repaired_candidate_is_reviewed_again_before_publication():
    cid, repo, _, _, director, judge, renderer, _, orch = _setup()
    repaired = _draft("<h1>修复后：23 × 14 = 322</h1>")
    director.draft_revision.return_value = repaired
    judge.review.side_effect = [
        PedagogicalJudgeResult(False, "请补推导"),
        PedagogicalJudgeResult(True),
    ]
    orch.run_initial(cid)
    assert judge.review.call_count == 2
    assert (
        judge.review.call_args.kwargs["draft"].html_document == repaired.html_document
    )
    assert renderer.verify_html_stage.call_args.args[0] == repaired.html_document
    assert repo.get(cid).current_version.html_document == repaired.html_document


def test_revision_is_reviewed_even_when_director_claims_visual_only():
    cid, repo, status, commands, director, judge, _, _, orch = _setup()
    orch.run_initial(cid)
    initial = repo.get(cid)
    original = initial.current_version
    revision = commands.request_revision(
        RequestCoursewareRevisionInput(
            guardian_id=initial.guardian_id,
            courseware_id=cid,
            command_id="revise",
            instruction="改成红色",
            base_version_no=1,
            expected_state_revision=initial.state_revision,
        )
    )
    director.draft_revision.return_value = _draft(
        "<h1>23 × 14 = 999</h1>", is_visual_only=True
    )
    judge.review.reset_mock()
    judge.review.return_value = PedagogicalJudgeResult(False, "新结论与核验基线矛盾")
    orch.run_revision(
        courseware_id=cid,
        revision_id=revision.revision_id,
        base_version_no=1,
        started_state_revision=revision.started_state_revision,
        instruction="改成红色",
    )
    assert judge.review.called
    assert judge.review.call_args.kwargs["previous_html"] == original.html_document
    assert judge.review.call_args.kwargs["revision_instruction"] == "改成红色"
    revised = repo.get(cid).current_version
    assert revised.version_no == 2
    assert revised.delivery_grade == "draft_needs_review"
    assert "pedagogical_review_failed" in revised.review_warnings
    assert "新结论与核验基线矛盾" in revised.review_notes
    assert not repo.get(cid).active_revision
    assert status.get_status(cid).stage == "ready"
    view = MentorCoursewareQueryService(repo, status).get_view(
        courseware_id=cid, guardian_id=initial.guardian_id
    )
    assert view["current_version"]["delivery_grade"] == "draft_needs_review"
    assert view["history_controls"]["can_undo"] is True


def test_sandbox_repairs_are_bounded_and_no_candidate_is_published_on_exhaustion():
    cid, repo, _, _, director, judge, renderer, _, orch = _setup()
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
        False, errors=("broken JS",)
    )
    orch.run_initial(cid)
    assert renderer.verify_html_stage.call_count == 3
    assert director.draft_revision.call_count == 2
    judge.review.assert_not_called()
    assert repo.get(cid).current_version is None


@pytest.mark.parametrize("sandbox_failures,budget,published", [(1, 6, True), (2, 6, True), (1, 4, False)])
def test_sandbox_and_review_repairs_share_a_bounded_budget(
    monkeypatch, sandbox_failures, budget, published
):
    from app.agent_specs.catalog import load_catalog
    from app.agent_specs.mathstage import FLOW

    monkeypatch.setitem(load_catalog().spec(FLOW).limits, "model_calls", budget)
    cid, repo, status, _, director, judge, renderer, _, orch = _setup()
    final = _draft("<h1>最终修复：23 × 14 = 322</h1>")
    director.draft_revision.side_effect = [
        _draft(f"<h1>沙箱修复 {i}</h1>") for i in range(sandbox_failures)
    ] + [final]
    renderer.verify_html_stage.side_effect = [
        HtmlSandboxCheckResult(False, errors=("broken JS",))
    ] * sandbox_failures + [HtmlSandboxCheckResult(True)] * 2
    judge.review.side_effect = [
        PedagogicalJudgeResult(False, "请补推导"),
        PedagogicalJudgeResult(True),
    ]

    orch.run_initial(cid)

    calls = 1 + director.draft_revision.call_count + judge.review.call_count
    assert calls <= budget
    if published:
        assert calls == sandbox_failures + 4
        assert judge.review.call_count == 2
        assert renderer.verify_html_stage.call_count == sandbox_failures + 2
        assert repo.get(cid).current_version.html_document == final.html_document
        assert repo.get(cid).current_version.delivery_grade == "verified"
    else:
        current = repo.get(cid).current_version
        assert current is not None
        assert current.delivery_grade == "draft_needs_review"
        assert "pedagogical_review_failed" in current.review_warnings
        assert "budget_reached_with_draft" in current.review_warnings
        assert status.get_status(cid).stage == "ready"
        assert director.draft_revision.call_count == sandbox_failures


@pytest.mark.parametrize(
    "result", [{}, {"passed": "false"}, {"passed": 1}, {"passed": None}]
)
def test_judge_malformed_output_is_not_a_pass(monkeypatch, result):
    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        lambda **kw: result,
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    assert (
        ModelPedagogicalJudgeAdapter()
        .review(prompt_text="23×14", baseline=baseline, draft=_draft())
        .passed
        is False
    )


def test_judge_unavailable_does_not_pass(monkeypatch):
    def unavailable(**kwargs):
        raise TimeoutError("judge unavailable")

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json", unavailable
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    assert (
        ModelPedagogicalJudgeAdapter()
        .review(prompt_text="23×14", baseline=baseline, draft=_draft())
        .passed
        is False
    )


def test_judge_receives_full_candidate_including_late_content(monkeypatch):
    captured = []
    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        lambda **kw: captured.append(kw) or {"passed": True},
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    ModelPedagogicalJudgeAdapter().review(
        prompt_text="23×14",
        baseline=baseline,
        draft=_draft(" " * 17000 + "TAIL_CONTENT"),
    )
    assert "TAIL_CONTENT" in captured[0]["user"]


def test_patch_miss_is_an_explicit_error_without_silent_full_document_replacement(
    monkeypatch,
):
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    version = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="v1",
        verification_status="verified",
        html_document="<p>保留内容</p>",
    )
    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        lambda **kw: {
            "patches": [{"search": "不存在", "replace": "改色"}],
            "html_document": "<p>丢失原内容</p>",
        },
    )
    with pytest.raises(CoursewareInvariantViolationError, match="补丁"):
        ModelDirectorAdapter().draft_revision(
            current_version=version, baseline=baseline, instruction="改色"
        )


@pytest.mark.parametrize(
    ("retry_runtime_libs", "expected_runtime_libs"),
    [({}, ("katex",)), ({"runtime_libs": []}, ())],
)
def test_patch_miss_retries_with_full_html_when_model_clears_patches(
    monkeypatch, retry_runtime_libs, expected_runtime_libs
):
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="平行四边形面积", summary_answer="S = a × h"
    )
    version = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="v1",
        verification_status="verified",
        html_document="<p>原课件</p>",
        runtime_libs=("katex",),
    )
    calls = []

    def fake_call(**kw):
        calls.append(kw["user"])
        if len(calls) == 1:
            return {
                "patches": [{"search": "不存在", "replace": "改色"}],
                "html_document": "",
                "runtime_libs": ["board-v1"],
            }
        return {
            "patches": [],
            "html_document": "<!DOCTYPE html><p>完整重构版</p>",
            "change_summary": "完整重构为可拖拽顶点",
            **retry_runtime_libs,
        }

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        fake_call,
    )
    result = ModelDirectorAdapter().draft_revision(
        current_version=version, baseline=baseline, instruction="支持拖动顶点"
    )
    assert len(calls) == 2
    assert result.runtime_libs == expected_runtime_libs
    assert '"force_full_html": true' in calls[1]
    assert result.html_document == "<!DOCTYPE html><p>完整重构版</p>"


def test_ambiguous_patch_rolls_back_all_changes():
    html = "<p>标题</p><span>1</span><span>1</span>"
    updated, errors = apply_html_patches(
        html,
        [
            {"search": "标题", "replace": "新标题"},
            {"search": "<span>1</span>", "replace": "<b>1</b>"},
        ],
    )
    assert errors
    assert updated == html


def test_runtime_library_fix_is_a_real_revision_even_when_html_is_unchanged(
    monkeypatch,
):
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="正方体", summary_answer="6 个面"
    )
    version = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="v1",
        verification_status="verified",
        html_document="<h1>3D 正方体</h1>",
    )
    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        lambda **kw: {
            "runtime_libs": ["three"],
            "html_document": version.html_document,
        },
    )
    draft = ModelDirectorAdapter().draft_revision(
        current_version=version, baseline=baseline, instruction="修复缺少 Three.js"
    )
    assert draft.runtime_libs == ("three",)
    assert draft.html_document == version.html_document


def test_reverification_receives_the_actual_html_candidate():
    cid, repo, _, commands, director, _, _, verifier, orch = _setup()
    orch.run_initial(cid)
    initial = repo.get(cid)
    revision = commands.request_revision(
        RequestCoursewareRevisionInput(
            guardian_id=initial.guardian_id,
            courseware_id=cid,
            command_id="revise",
            instruction="更新例题",
            base_version_no=1,
            expected_state_revision=initial.state_revision,
        )
    )
    html = "<h1>新例题：24 × 14 = 336</h1>"
    director.draft_revision.return_value = _draft(html, requires_reverify=True)
    orch.run_revision(
        courseware_id=cid,
        revision_id=revision.revision_id,
        base_version_no=1,
        started_state_revision=revision.started_state_revision,
        instruction="更新例题",
    )
    assert verifier.reverify_revision.call_args.kwargs["html_document"] == html


def test_final_judge_receives_actual_sandbox_screenshot():
    cid, repo, _, _, _, judge, renderer, _, orch = _setup()
    screenshot = "data:image/jpeg;base64,dGVzdA=="
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
        True, screenshot_data_url=screenshot
    )
    orch.run_initial(cid)
    assert repo.get(cid).current_version is not None
    assert judge.review.call_args.kwargs["screenshot_data_url"] == screenshot


def test_low_confidence_baseline_is_not_promoted_by_a_passing_judge():
    cid, repo, _, _, _, _, _, verifier, orch = _setup()
    verifier.solve_and_verify.return_value = VerificationBaseline.create(
        confidence="low", stem_text="23×14", summary_answer="待核对"
    )
    orch.run_initial(cid)
    assert repo.get(cid).current_version.verification_status == "low_confidence"


def test_judge_model_input_preserves_revision_scope_and_render_evidence(monkeypatch):
    import json

    captured = []
    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        lambda **kw: captured.append(kw) or {"passed": True},
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    screenshot = "data:image/jpeg;base64,dGVzdA=="
    ModelPedagogicalJudgeAdapter().review(
        prompt_text="23×14",
        baseline=baseline,
        draft=_draft(),
        screenshot_data_url=screenshot,
        revision_instruction="仅修改标题颜色",
        previous_html="<h1>原内容</h1>",
    )
    parts = captured[0]["user"]
    payload = json.loads(parts[0]["text"])
    assert payload["previous_html"] == "<h1>原内容</h1>"
    assert payload["revision_instruction"] == "仅修改标题颜色"
    assert parts[1]["image_url"]["url"] == screenshot


def test_html_version_snapshot_survives_save_and_fresh_repository_reopen():
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from app.infrastructure.persistence.artifact_tables import (
        artifacts,
        receipts,
        versions,
    )
    from app.infrastructure.persistence.pg_courseware import PgCoursewareRepository

    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    try:
        for table in (artifacts, versions, receipts):
            table.create(engine)
        cid, repo, _, commands, director, _, renderer, _, orch = _setup(
            PgCoursewareRepository(engine)
        )
        director.draft_initial.return_value = _draft(
            runtime_libs=("katex", "three"), fallback_summary="乘法分步讲解"
        )
        screenshot = "data:image/jpeg;base64,dGVzdA=="
        renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
            True, screenshot_data_url=screenshot
        )
        orch.run_initial(cid)
        current = repo.get(cid)
        assert current.current_version is not None
        expected = current.current_version.to_dict()
        commands.change_library(
            current.guardian_id,
            cid,
            "save",
            "save",
            "",
            current.state_revision,
            lambda keys: ([], None),
        )
        reopened = PgCoursewareRepository(engine).get(cid)
        assert reopened.retention_status == "saved"
        assert reopened.current_version.to_dict() == expected
        assert reopened.current_version.runtime_libs == ("katex", "three")
        assert reopened.current_version.fallback_screenshot == screenshot
    finally:
        engine.dispose()


@pytest.mark.parametrize("failed_gate", ["sandbox", "review"])
def test_revision_repair_keeps_teacher_request_and_target_step(failed_gate):
    cid, repo, _, commands, director, judge, renderer, _, orch = _setup()
    orch.run_initial(cid)
    courseware = repo.get(cid)
    instruction = "只把第二步的进位标红"
    target = "s2"
    revision = commands.request_revision(
        RequestCoursewareRevisionInput(
            guardian_id=courseware.guardian_id,
            courseware_id=cid,
            command_id="revise",
            instruction=instruction,
            target_step_id=target,
            base_version_no=1,
            expected_state_revision=courseware.state_revision,
        )
    )
    if failed_gate == "sandbox":
        feedback = "重播时报错"
        renderer.verify_html_stage.side_effect = [
            HtmlSandboxCheckResult(False, errors=(feedback,)), HtmlSandboxCheckResult(True)
        ]
    else:
        feedback = "进位位置错误"
        judge.review.side_effect = [PedagogicalJudgeResult(False, feedback), PedagogicalJudgeResult(True)]

    orch.run_revision(
        courseware_id=cid,
        revision_id=revision.revision_id,
        base_version_no=1,
        started_state_revision=revision.started_state_revision,
        instruction=instruction,
        target_step_id=target,
    )
    assert director.draft_revision.call_count == 2
    repair = director.draft_revision.call_args.kwargs
    assert repair["instruction"] == instruction
    assert repair["target_step_id"] == target
    assert feedback in repair["critique"]


def test_sandbox_exhaustion_with_static_summary_publishes_fallback_only():
    cid, repo, status, _, director, judge, renderer, _, orch = _setup()
    draft = _draft("<h1>broken</h1>")
    director.draft_initial.return_value = DirectorDraftResult(
        change_summary=draft.change_summary,
        methodology_key=draft.methodology_key,
        steps=draft.steps,
        html_document=draft.html_document,
        fallback_summary="分步文字板书：先算 23 × 10 = 230，再算 23 × 4 = 92，合计 322。",
    )
    director.draft_revision.return_value = director.draft_initial.return_value
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
        False, errors=("ReferenceError: foo is not defined",)
    )
    orch.run_initial(cid)
    judge.review.assert_not_called()
    current = repo.get(cid).current_version
    assert current is not None
    assert current.delivery_grade == "fallback_only"
    assert current.html_document == ""
    assert "html_sandbox_failed" in current.review_warnings
    assert "ReferenceError: foo is not defined" in current.review_notes
    assert status.get_status(cid).stage == "ready"


def test_revision_sandbox_exhaustion_preserves_ready_version_instead_of_fallback_only():
    cid, repo, status, commands, director, judge, renderer, _, orch = _setup()
    orch.run_initial(cid)
    courseware = repo.get(cid)
    v1 = courseware.current_version
    assert v1 is not None and v1.version_no == 1 and v1.html_document

    broken_rev = DirectorDraftResult(
        change_summary="改为拖顶点",
        methodology_key="割补法",
        steps=(),
        html_document="<h1>broken revision</h1>",
        fallback_summary="这段文字摘要绝不能覆盖掉可用的 v1 互动课件",
    )
    director.draft_revision.return_value = broken_rev
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(
        False, errors=("TypeError: cannot read property",)
    )
    revision = commands.request_revision(
        RequestCoursewareRevisionInput(
            guardian_id=courseware.guardian_id,
            courseware_id=cid,
            command_id="rev-hard-fail-1",
            instruction="支持拖动顶点",
            target_step_id=None,
            base_version_no=1,
            expected_state_revision=courseware.state_revision,
        )
    )
    orch.run_revision(
        courseware_id=cid,
        revision_id=revision.revision_id,
        base_version_no=1,
        started_state_revision=revision.started_state_revision,
        instruction="支持拖动顶点",
    )

    cw = repo.get(cid)
    assert cw.status == "ready"
    assert cw.current_version is not None
    assert cw.current_version.version_no == 1
    assert cw.current_version.html_document == v1.html_document
    assert cw.current_version.delivery_grade == "verified"
    assert status.get_status(cid).stage == "failed"


def test_revision_explicit_empty_runtime_libs_clears_legacy_libs(monkeypatch):
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="平行四边形面积", summary_answer="S = a × h"
    )
    version = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="v1",
        verification_status="verified",
        html_document="<p>legacy</p>",
        runtime_libs=("board-v1", "reactive"),
    )
    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        lambda **kw: {
            "patches": [],
            "html_document": "<!DOCTYPE html><svg></svg>",
            "runtime_libs": [],
            "change_summary": "迁移为原生 SVG",
        },
    )
    res = ModelDirectorAdapter().draft_revision(
        current_version=version, baseline=baseline, instruction="改为原生 SVG 实现"
    )
    assert res.runtime_libs == ()


def test_judge_unavailable_publishes_draft_with_review_unavailable_warning():
    cid, repo, status, _, _, judge, _, _, orch = _setup()
    judge.review.return_value = PedagogicalJudgeResult(
        passed=False, critique="", issues=("judge_unavailable",)
    )
    orch.run_initial(cid)
    current = repo.get(cid).current_version
    assert current is not None
    assert current.delivery_grade == "draft_needs_review"
    assert "review_unavailable" in current.review_warnings
    assert status.get_status(cid).stage == "ready"


def test_output_safety_block_still_hard_fails_without_publishing_draft():
    cid, repo, status, _, _, judge, _, _, orch = _setup()
    judge.review.return_value = PedagogicalJudgeResult(passed=False, critique="小瑕疵")
    orch._check_output_safety = lambda *_a, **_kw: False
    orch.run_initial(cid)
    assert repo.get(cid).current_version is None
    assert repo.get(cid).status == "failed"
    assert status.get_status(cid).error_code == "output_safety_blocked"


def test_server_action_plan_reaches_author_retry_and_saved_revision():
    cid, repo, _, commands, director, _, renderer, _, orch = _setup()
    actions = ({"control_id": "top", "kind": "drag_point", "output_id": "area"},)
    director.plan_primitives.return_value = (("board-v1",), "standard", actions)
    renderer.verify_html_stage.side_effect = [
        HtmlSandboxCheckResult(passed=False, errors=("缺少规划控件 top",)),
        HtmlSandboxCheckResult(passed=True),
        HtmlSandboxCheckResult(passed=True),
    ]
    orch.run_initial(cid)
    assert director.draft_initial.call_args.kwargs["learning_actions"] == actions
    assert director.draft_revision.call_args.kwargs["current_version"].learning_actions == actions
    initial = repo.get(cid)
    restored = CoursewareVersion.from_dict(initial.current_version.to_dict())
    assert restored.learning_actions == actions
    revision = commands.request_revision(RequestCoursewareRevisionInput(
        guardian_id=initial.guardian_id, courseware_id=cid, command_id="revise",
        instruction="修改标题", base_version_no=1, expected_state_revision=initial.state_revision,
    ))
    orch.run_revision(courseware_id=cid, revision_id=revision.revision_id, base_version_no=1,
                      started_state_revision=revision.started_state_revision, instruction="修改标题")
    assert len(renderer.verify_html_stage.call_args_list) == 3
    assert all(call.kwargs["learning_actions"] == actions for call in renderer.verify_html_stage.call_args_list)
    assert repo.get(cid).current_version.learning_actions == actions
