"""Tests for MathStage HTML courseware orchestration, sandbox auto-repair, and Patch revision."""

from __future__ import annotations

from uuid import uuid4

from app.application.commands.mentor_courseware import (
    CreateMentorCoursewareInput,
    MentorCoursewareCommandService,
    MoveCoursewareCursorInput,
    RequestCoursewareRevisionInput,
)
from app.application.ports.mentor_courseware import (
    DirectorDraftResult,
    PedagogicalJudgeResult,
)
from app.application.process_managers.mentor_courseware_orchestrator import (
    MentorCoursewareOrchestrator,
)
from app.application.queries.mentor_courseware import MentorCoursewareQueryService
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareVersion,
    VerificationBaseline,
)
from app.infrastructure.ai.mentor_courseware_adapters import (
    ComponentSceneMediaRenderer,
    ModelDirectorAdapter,
)
from app.infrastructure.persistence.mentor_courseware_store import (
    InMemoryCoursewareRepository,
    InMemoryProductionStatusStore,
)


class _StubVerifier:
    def solve_and_verify(self, *, prompt_text, attachment_keys, guardian_id):
        return VerificationBaseline.create(
            confidence="high",
            summary_answer="23 × 14 = 322",
            stem_text=prompt_text,
            subject="math",
            final_answers=["322"],
        )

    def reverify_revision(self, *, baseline, instruction, draft_steps, html_document=""):
        return True, baseline, "ok"


class _StubJudge:
    def review(self, *, prompt_text, baseline, draft, screenshot_data_url=None, revision_instruction=None, previous_html=None):
        return PedagogicalJudgeResult(passed=True)


class _RepairingHtmlDirector:
    """First emits broken JS; on repair emits clean interactive HTML; on user revision patches in place."""

    def __init__(self) -> None:
        self.repair_critiques: list[str] = []

    def draft_initial(self, *, prompt_text, baseline, target_grade_hint=None):
        return DirectorDraftResult(
            change_summary="乘法竖式互动课件",
            methodology_key="拆位面积模型 + 进位动效",
            html_document="<!DOCTYPE html><html><head></head><body><h1>乘法竖式</h1><script>brokenUndefinedFn();</script></body></html>",
            runtime_libs=("katex",),
            fallback_summary="23×14=322 分步演示",
        )

    def draft_revision(
        self,
        *,
        current_version: CoursewareVersion,
        baseline: VerificationBaseline,
        instruction: str,
        target_step_id=None,
        critique=None,
    ):
        if critique:
            self.repair_critiques.append(critique)
            return DirectorDraftResult(
                change_summary="修复脚本后的乘法竖式互动课件",
                methodology_key=current_version.methodology_key,
                html_document=(
                    "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'></head>"
                    "<body><h1>乘法竖式演示：$23 \\times 14 = 322$</h1>"
                    "<section id='step1'>第一步：个位 4×23 = 92</section>"
                    "<section id='step2'>第二步：十位 10×23 = 230</section>"
                    "<span class='carry'>进位1</span>"
                    "<canvas id='c' width='320' height='160'></canvas>"
                    "<script>const c=document.getElementById('c').getContext('2d');c.fillStyle='#2563eb';c.fillRect(10,10,120,60);</script>"
                    "</body></html>"
                ),
                runtime_libs=("katex",),
                fallback_summary="23×14=322 分步演示",
            )
        patched = current_version.html_document.replace(
            "<span class='carry'>进位1</span>",
            "<span class='carry' style='color:#dc2626;font-weight:700'>进位1</span>",
        )
        return DirectorDraftResult(
            change_summary="将进位 1 高亮为红色",
            methodology_key=current_version.methodology_key,
            html_document=patched,
            runtime_libs=("katex",),
            fallback_summary="23×14=322 分步演示（进位标红）",
            is_visual_only=True,
        )


def test_html_courseware_auto_repairs_js_error_and_preserves_content_on_revision():
    repo = InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    queries = MentorCoursewareQueryService(repo, status)
    director = _RepairingHtmlDirector()
    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status,
        verifier=_StubVerifier(),
        director=director,
        judge=_StubJudge(),
        renderer=ComponentSceneMediaRenderer(),
    )

    guardian_id = uuid4()
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=guardian_id,
            command_id="cmd-init",
            prompt_text="乘法竖式计算规则",
        )
    )
    orchestrator.run_initial(created.courseware_id)

    # Initial broken JS triggered automatic sandbox repair and succeeded
    assert len(director.repair_critiques) == 1
    assert "brokenUndefinedFn" in director.repair_critiques[0]

    v1_view = queries.get_view(courseware_id=created.courseware_id, guardian_id=guardian_id)
    assert v1_view["status"] == "ready"
    v1 = v1_view["current_version"]
    assert v1["version_no"] == 1
    assert "第一步：个位 4×23 = 92" in v1["html_document"]
    assert "Content-Security-Policy" in v1["rendered_html"]
    assert 'data-mathstage-lib="katex"' in v1["rendered_html"]
    assert v1["fallback_screenshot"].startswith("data:image/jpeg;base64,")

    # Localized revision preserves step1 & step2 and updates carry style
    rev = commands.request_revision(
        RequestCoursewareRevisionInput(
            guardian_id=guardian_id,
            courseware_id=created.courseware_id,
            command_id="cmd-rev-1",
            instruction="把进位1标红",
            base_version_no=1,
            expected_state_revision=v1_view["state_revision"],
        )
    )
    orchestrator.run_revision(
        courseware_id=created.courseware_id,
        revision_id=rev.revision_id,
        base_version_no=rev.base_version_no,
        started_state_revision=rev.started_state_revision,
        instruction="把进位1标红",
    )

    v2_view = queries.get_view(courseware_id=created.courseware_id, guardian_id=guardian_id)
    v2 = v2_view["current_version"]
    assert v2["version_no"] == 2
    assert "第一步：个位 4×23 = 92" in v2["html_document"]
    assert "第二步：十位 10×23 = 230" in v2["html_document"]
    assert "color:#dc2626" in v2["html_document"]

    # Zero-model Undo returns to v1 cleanly
    commands.undo(
        MoveCoursewareCursorInput(
            guardian_id=guardian_id,
            courseware_id=created.courseware_id,
            command_id="cmd-undo",
            expected_state_revision=v2_view["state_revision"],
        )
    )
    undone = queries.get_view(courseware_id=created.courseware_id, guardian_id=guardian_id)
    assert undone["current_version"]["version_no"] == 1
    assert "color:#dc2626" not in undone["current_version"]["html_document"]


def test_model_director_adapter_applies_patches_without_dropping_sections(monkeypatch):
    base_html = "<!DOCTYPE html><html><body><section>步骤1</section><section>步骤2：进位1</section></body></html>"
    ver = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash="abc",
        change_summary="v1",
        verification_status="verified",
        html_document=base_html,
        runtime_libs=("katex",),
    )
    baseline = VerificationBaseline.create(confidence="high", summary_answer="322", stem_text="23×14")

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        lambda **_kwargs: {
            "change_summary": "标红进位",
            "is_visual_only": True,
            "patches": [{"search": "步骤2：进位1", "replace": "步骤2：<b style='color:red'>进位1</b>"}],
            "html_document": "",
        },
    )
    adapter = ModelDirectorAdapter()
    draft = adapter.draft_revision(current_version=ver, baseline=baseline, instruction="标红进位")
    assert "<section>步骤1</section>" in draft.html_document
    assert "<b style='color:red'>进位1</b>" in draft.html_document
    assert draft.is_visual_only is True


def test_courseware_background_task_inherits_parent_traceparent():
    from opentelemetry import trace
    from starlette.requests import Request
    from app.api.v1.guardian_courseware import _capture_trace_context, _run_with_trace

    parent_trace_id = "10248324def9324f8cb9cbb103bfa975"
    parent_span_id = "9a01526112345678"
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/guardian/courseware",
        "headers": [(b"traceparent", f"00-{parent_trace_id}-{parent_span_id}-01".encode())],
    }
    ctx = _capture_trace_context(Request(scope))
    observed = {}

    def inner():
        sc = trace.get_current_span().get_span_context()
        observed["trace_id"] = format(sc.trace_id, "032x")
        observed["span_id"] = format(sc.span_id, "016x")

    _run_with_trace(ctx, inner)
    assert observed["trace_id"] == parent_trace_id
    assert observed["span_id"] == parent_span_id
