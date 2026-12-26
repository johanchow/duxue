"""Tests for MathStage HTML courseware orchestration, sandbox auto-repair, and Patch revision."""

from __future__ import annotations

from uuid import uuid4

from app.application.tools.workflows.courseware.mentor_courseware_orchestrator import (
    MentorCoursewareOrchestrator,
)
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

_INTERACTIVE_PROGRESS_CONTROL = (
    "<input id='step-control' type='range' min='0' max='2' value='0' aria-label='演示进度'>"
    "<output for='step-control' id='step-progress'>演示进度 0</output>"
    "<script>"
    "document.getElementById('step-control').addEventListener('input', (event) => {"
    "  document.getElementById('step-progress').textContent = '演示进度 ' + event.target.value;"
    "});"
    "</script>"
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
                    f"{_INTERACTIVE_PROGRESS_CONTROL}"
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

def test_courseware_from_turn_shares_single_root_trace_and_session(monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from app.application.agent_entry.adult_turn import run_adult_composite_turn
    from app.infrastructure.observability import telemetry

    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry.trace, "get_tracer", provider.get_tracer)

    def create_courseware(*, prompt_text: str, attachment_keys: list[str]) -> str:
        with telemetry.child_workflow_span("interactive-courseware", thread_id="thread-abc"):
            pass
        return "cw-123"

    outcome = run_adult_composite_turn(
        role="guardian",
        owner="guardian-1",
        thread_id="thread-abc",
        message="做一份乘法竖式演示课件",
        attachments=[],
        previous=None,
        invoke_domain=dict,
        create_courseware=create_courseware,
        skill_hint="edu.interactive_courseware",
    )
    assert outcome.courseware_id == "cw-123"

    spans = exporter.get_finished_spans()
    turn_spans = [s for s in spans if s.name == "agent.turn"]
    workflow_spans = [s for s in spans if s.name == "agent.workflow"]
    assert len(turn_spans) == 1
    assert len(workflow_spans) == 1
    assert turn_spans[0].attributes.get("langfuse.session.id") == "thread-abc"
    assert workflow_spans[0].attributes.get("langfuse.session.id") == "thread-abc"
    assert workflow_spans[0].attributes.get("agent.unit.id") == "interactive-courseware"
    assert workflow_spans[0].get_span_context().trace_id == turn_spans[0].get_span_context().trace_id
    assert workflow_spans[0].parent is not None
    assert workflow_spans[0].parent.span_id != 0


def test_run_initial_records_failure_if_span_wrapper_raises(monkeypatch):
    from app.application.tools.workflows.courseware import (
        mentor_courseware_orchestrator as mod,
    )

    repo = InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    queries = MentorCoursewareQueryService(repo, status)
    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status,
        verifier=_StubVerifier(),
        director=_RepairingHtmlDirector(),
        judge=_StubJudge(),
        renderer=ComponentSceneMediaRenderer(),
    )
    guardian_id = uuid4()
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=guardian_id,
            command_id=f"cmd-span-fail-{uuid4().hex}",
            prompt_text="乘法竖式演示",
            attachment_keys=[],
        )
    )

    def _broken_span(*_args, **_kwargs):
        raise TypeError("broken span signature")

    monkeypatch.setattr(mod, "child_workflow_span", _broken_span)

    orchestrator.run_initial(created.courseware_id, thread_id="thread-err", as_child=True)

    view = queries.get_view(guardian_id=guardian_id, courseware_id=created.courseware_id)
    assert view["status"] == "failed"
    assert view["production_status"]["stage"] == "failed"


def test_initial_length_truncated_auto_retries_compact_mode_and_publishes():
    from app.infrastructure.ai.errors import ModelGatewayError

    class _CompactRecoveringDirector:
        def __init__(self) -> None:
            self.calls: list[bool] = []

        def draft_initial(self, *, prompt_text, baseline, target_grade_hint=None, compact_mode=False):
            self.calls.append(compact_mode)
            if not compact_mode:
                raise ModelGatewayError("invalid_model_candidate", outcome="length_truncated")
            return DirectorDraftResult(
                change_summary="精简版两位数除法竖式课件",
                methodology_key="分步试商与对齐",
                html_document=(
                    "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'></head>"
                    "<body><h1>74 ÷ 3 竖式演示</h1><div id='stage'>第0步：看十位 7</div>"
                    "<script>document.getElementById('stage').dataset.ready='1';</script>"
                    f"{_INTERACTIVE_PROGRESS_CONTROL}"
                    "</body></html>"
                ),
                runtime_libs=(),
                fallback_summary="74 ÷ 3 分步竖式演示",
            )

        def draft_revision(self, **kwargs):
            raise AssertionError("should not revise")

    class _CountingVerifier(_StubVerifier):
        def __init__(self) -> None:
            self.solve_calls = 0

        def solve_and_verify(self, *, prompt_text, attachment_keys, guardian_id):
            self.solve_calls += 1
            return super().solve_and_verify(
                prompt_text=prompt_text, attachment_keys=attachment_keys, guardian_id=guardian_id
            )

    repo = InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    queries = MentorCoursewareQueryService(repo, status)
    verifier = _CountingVerifier()
    director = _CompactRecoveringDirector()
    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status,
        verifier=verifier,
        director=director,
        judge=_StubJudge(),
        renderer=ComponentSceneMediaRenderer(),
    )
    guardian_id = uuid4()
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=guardian_id,
            command_id=f"cmd-compact-ok-{uuid4().hex}",
            prompt_text="做两位数除以一位数竖式演示课件",
            attachment_keys=[],
        )
    )
    orchestrator.run_initial(created.courseware_id)

    assert director.calls == [False, True]
    assert verifier.solve_calls == 1
    view = queries.get_view(guardian_id=guardian_id, courseware_id=created.courseware_id)
    assert view["status"] == "ready"
    assert view["current_version"]["version_no"] == 1


def test_initial_length_truncated_twice_fails_honestly_without_fake_degraded_summary():
    from app.infrastructure.ai.errors import ModelGatewayError

    class _ConceptVerifier:
        def solve_and_verify(self, *, prompt_text, attachment_keys, guardian_id):
            return VerificationBaseline.create(
                confidence="low",
                summary_answer=prompt_text,
                stem_text=prompt_text,
                subject="math",
                final_answers=[],
            )

        def reverify_revision(self, **kwargs):
            return True, None, "ok"

    class _AlwaysTruncatedDirector:
        def __init__(self) -> None:
            self.calls: list[bool] = []

        def draft_initial(self, *, prompt_text, baseline, target_grade_hint=None, compact_mode=False):
            self.calls.append(compact_mode)
            raise ModelGatewayError("invalid_model_candidate", outcome="length_truncated")

        def draft_revision(self, **kwargs):
            raise AssertionError("should not revise")

    repo = InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    queries = MentorCoursewareQueryService(repo, status)
    director = _AlwaysTruncatedDirector()
    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status,
        verifier=_ConceptVerifier(),
        director=director,
        judge=_StubJudge(),
        renderer=ComponentSceneMediaRenderer(),
    )
    guardian_id = uuid4()
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=guardian_id,
            command_id=f"cmd-compact-fail-{uuid4().hex}",
            prompt_text="设计一个两位数除以一位数竖式演示课件",
            attachment_keys=[],
        )
    )
    orchestrator.run_initial(created.courseware_id)

    assert director.calls == [False, True]
    view = queries.get_view(guardian_id=guardian_id, courseware_id=created.courseware_id)
    assert view["status"] == "failed"
    assert view["failure_reason"] == "output_length_truncated"
    assert view["degraded_text"] is None
    assert view["prompt_text"] == "设计一个两位数除以一位数竖式演示课件"
    assert "已保留可用内容" not in view["production_status"]["message"]
    assert view["production_status"]["error_code"] == "output_length_truncated"


def test_run_initial_records_failure_if_admin_config_unavailable(monkeypatch):
    from app.agent_specs.release_runtime import AgentConfigurationUnavailable
    from app.application.tools.workflows.courseware import (
        mentor_courseware_orchestrator as mod,
    )

    repo = InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    queries = MentorCoursewareQueryService(repo, status)
    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status,
        verifier=_StubVerifier(),
        director=_RepairingHtmlDirector(),
        judge=_StubJudge(),
        renderer=ComponentSceneMediaRenderer(),
    )
    guardian_id = uuid4()
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=guardian_id,
            command_id=f"cmd-cfg-unavailable-{uuid4().hex}",
            prompt_text="乘法竖式演示",
            attachment_keys=[],
        )
    )

    def _unavailable():
        raise AgentConfigurationUnavailable("No compatible Admin configuration is loaded")

    monkeypatch.setattr(mod, "pin_release", _unavailable)
    orchestrator.run_initial(created.courseware_id)

    view = queries.get_view(guardian_id=guardian_id, courseware_id=created.courseware_id)
    assert view["status"] == "failed"
    assert view["failure_reason"] == "production_failed"
    assert view["production_status"]["stage"] == "failed"


def test_mathstage_workflow_emits_node_and_check_spans_and_marks_denied_check_error(monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )
    from opentelemetry.trace import StatusCode

    from app.infrastructure.observability import telemetry

    class _CleanDirector:
        def draft_initial(self, *, prompt_text, baseline, target_grade_hint=None, compact_mode=False):
            return DirectorDraftResult(
                change_summary="初稿",
                methodology_key="竖式演示",
                html_document=(
                    "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'></head>"
                    "<body><h1>85 ÷ 3</h1><div id='ok'>ready</div>"
                    f"{_INTERACTIVE_PROGRESS_CONTROL}"
                    "</body></html>"
                ),
                runtime_libs=(),
                fallback_summary="85 ÷ 3",
            )

        def draft_revision(self, *, current_version, baseline, instruction, target_step_id=None, critique=None):
            return DirectorDraftResult(
                change_summary="修复稿",
                methodology_key="竖式演示",
                html_document=current_version.html_document.replace("ready", "fixed"),
                runtime_libs=(),
                fallback_summary="85 ÷ 3 fixed",
            )

    class _DenyingJudge:
        def review(self, **kwargs):
            return PedagogicalJudgeResult(
                passed=False,
                critique="除号缺少顶部横线",
                issues=("missing_top_bar",),
            )

    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry.trace, "get_tracer", provider.get_tracer)

    repo = InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status,
        verifier=_StubVerifier(),
        director=_CleanDirector(),
        judge=_DenyingJudge(),
        renderer=ComponentSceneMediaRenderer(),
    )
    guardian_id = uuid4()
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=guardian_id,
            command_id=f"cmd-spans-{uuid4().hex}",
            prompt_text="85 ÷ 3 竖式演示",
            attachment_keys=[],
        )
    )
    orchestrator.run_initial(created.courseware_id, thread_id="thread-spans")

    spans = exporter.get_finished_spans()
    turn_spans = [s for s in spans if s.name == "agent.turn"]
    node_spans = [s for s in spans if s.name == "agent.node"]
    check_spans = [s for s in spans if s.name == "agent.check"]

    assert len(turn_spans) == 1
    assert turn_spans[0].status.status_code != StatusCode.ERROR

    node_steps = {s.attributes.get("agent.step") for s in node_spans}
    assert {
        "interactive-courseware.prepare",
        "interactive-courseware.author",
        "interactive-courseware.review_repair",
        "interactive-courseware.fail",
    }.issubset(node_steps)

    sandbox_checks = [
        s for s in check_spans if s.attributes.get("agent.step") == "interactive-courseware.sandbox"
    ]
    review_checks = [
        s for s in check_spans if s.attributes.get("agent.step") == "interactive-courseware.review"
    ]
    # The initial draft and both review repairs must pass the sandbox before review.
    assert len(sandbox_checks) == 3
    assert all(s.attributes.get("agent.check.result") == "allowed" for s in sandbox_checks)
    assert all(s.status.status_code != StatusCode.ERROR for s in sandbox_checks)

    assert len(review_checks) == 3
    for span in review_checks:
        assert span.attributes.get("agent.check.result") == "denied"
        assert span.attributes.get("langfuse.observation.type") == "guardrail"
        assert span.attributes.get("langfuse.observation.level") == "ERROR"
        assert span.attributes.get("langfuse.observation.status_message") == "pedagogical_review_failed"
        assert span.status.status_code == StatusCode.ERROR


def test_mode_a_primitive_plan_routes_to_fast_path_and_injects_arith():
    from app.infrastructure.media.html_sandbox import assemble_sandbox_html

    class _FastPathDirector:
        def __init__(self) -> None:
            self.seen: dict = {}

        def plan_primitives(self, *, prompt_text, baseline):
            return ("arith",), "standard"

        def draft_initial(
            self,
            *,
            prompt_text,
            baseline,
            target_grade_hint=None,
            compact_mode=False,
            recommended_primitives=(),
            fast_path=False,
        ):
            self.seen = {
                "recommended_primitives": recommended_primitives,
                "fast_path": fast_path,
                "compact_mode": compact_mode,
            }
            return DirectorDraftResult(
                change_summary="长除法竖式原语课件",
                methodology_key="标准厂字号数位对齐",
                html_document=(
                    "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'></head>"
                    "<body><h1>85 ÷ 3 竖式演示</h1><div id='stage'></div>"
                    "<script>window.MathStageArith.longDivision('#stage',{dividend:85,divisor:3,stepIndex:0});</script>"
                    "</body></html>"
                ),
                runtime_libs=("arith", "katex"),
                fallback_summary="85 ÷ 3 = 28 …… 1",
            )

        def draft_revision(self, **kwargs):
            raise AssertionError("should not revise")

    repo = InMemoryCoursewareRepository()
    status = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    queries = MentorCoursewareQueryService(repo, status)
    director = _FastPathDirector()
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
            command_id=f"cmd-fast-arith-{uuid4().hex}",
            prompt_text="两位数除以一位数竖式演示",
            attachment_keys=[],
        )
    )
    orchestrator.run_initial(created.courseware_id)

    assert director.seen == {
        "recommended_primitives": ("arith",),
        "fast_path": True,
        "compact_mode": False,
    }
    view = queries.get_view(guardian_id=guardian_id, courseware_id=created.courseware_id)
    assert view["status"] == "ready"
    assembled = assemble_sandbox_html(
        view["current_version"]["html_document"],
        view["current_version"]["runtime_libs"],
    )
    assert 'data-mathstage-lib="arith"' in assembled
    assert 'data-mathstage-lib="katex-mhchem"' in assembled
    assert "window.MathStageArith" in assembled







def test_stream_total_wall_clock_timeout_aborts_slow_stream():
    import time
    from types import SimpleNamespace
    from app.infrastructure.ai.components import complete_json_chat

    closed = {"flag": False}

    class _SlowStream:
        def __iter__(self):
            yield SimpleNamespace(
                id="req-1",
                usage=None,
                choices=[SimpleNamespace(finish_reason=None, delta=SimpleNamespace(content="{", reasoning_content=None))],
            )
            time.sleep(0.08)
            yield SimpleNamespace(
                id="req-1",
                usage=None,
                choices=[SimpleNamespace(finish_reason=None, delta=SimpleNamespace(content='"a":1}', reasoning_content=None))],
            )

        def close(self):
            closed["flag"] = True

    class _FakeClient:
        class chat:
            class completions:
                @staticmethod
                def create(**_kwargs):
                    return _SlowStream()

    try:
        complete_json_chat(
            client=_FakeClient(),
            timeout=0.04,
            model="qwen4-max",
            messages=[{"role": "user", "content": "hi"}],
            temperature=0.0,
            max_tokens=128,
            enable_thinking=True,
        )
        assert False, "expected TimeoutError"
    except TimeoutError as exc:
        assert "stream_total_timeout_exceeded" in str(exc)
        assert closed["flag"] is True


def test_publish_v1_applies_short_title_and_bridge_includes_picker():
    from app.infrastructure.media.html_sandbox import assemble_sandbox_html

    repo = InMemoryCoursewareRepository()
    commands = MentorCoursewareCommandService(repo)
    gid = uuid4()
    prompt = "第16题（15分）：设数列{a_n}满足很长的OCR原始题干文字……"
    cw = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=gid,
            command_id="cmd-short-title",
            prompt_text=prompt,
        )
    )
    baseline = VerificationBaseline.create(
        confidence="high",
        summary_answer="证明略",
        stem_text=prompt,
        subject="math",
    )
    attached = commands.attach_baseline(courseware_id=cw.courseware_id, baseline=baseline)
    v1 = CoursewareVersion(
        version_no=0,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="初版",
        methodology_key="递推化等差",
        verification_status="verified",
        html_document="<!doctype html><html><body><div>ok</div></body></html>",
        fallback_summary="ok",
    )
    commands.publish_version(
        courseware_id=cw.courseware_id,
        revision_id=None,
        base_version_no=None,
        expected_state_revision=attached.state_revision,
        candidate_version=v1,
        requires_reverify=False,
        reverify_passed=None,
        short_title="第16题 · 递推化等差与错位相减",
    )
    updated = repo.get(cw.courseware_id)
    assert updated is not None
    assert updated.title == "第16题 · 递推化等差与错位相减"

    assembled = assemble_sandbox_html("<!doctype html><html><body><p>hi</p></body></html>", guardian_view=True)
    assert "mathstage:picker" in assembled
    assert "mathstage:selected" in assembled
