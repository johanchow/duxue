from __future__ import annotations

import json

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.application.agent_entry.companion_coordinator import CompanionCoordinator
from app.application.services.tutoring.tutor_loop import (
    _ensure_widget_guidelines,
    run_tutor_turn,
)
from app.application.services.tutoring.tutor_tools import TutorToolbox
from app.contexts.tutoring.domain.tutor_permit import AttemptSummary, TutorPermit
from app.infrastructure.observability import telemetry
from tests.support.factories import create_ward
from tests.support.fakes import (
    FakeWorkflowDispatcher,
    StaticIntentClassifier,
    StaticTutorModel,
    StaticVisualLeakJudge,
    tutor_raw,
)


def _capture(monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry.trace, "get_tracer", provider.get_tracer)
    return exporter


def test_thread_session_contains_three_tutoring_turns_then_clarification(db, monkeypatch):
    exporter = _capture(monkeypatch)
    ward = create_ward(db)
    db.commit()
    classifier = StaticIntentClassifier("tutoring")
    dispatcher = FakeWorkflowDispatcher()
    from tests.support.fakes import StaticSceneSwitchVerifier

    coordinator = CompanionCoordinator(
        db, dispatcher=dispatcher, classifier=classifier,
        switch_verifier=StaticSceneSwitchVerifier(),
    )

    first = coordinator.handle(
        ward_id=ward.id, content="这题我不会", thread_id=None, expected_thread_version=0, route_hint=None,
    )
    second = coordinator.handle(
        ward_id=ward.id, content="除数是 130 吗", thread_id=first.thread_id,
        expected_thread_version=first.thread_version, route_hint=None,
    )
    classifier.intent = "tutoring"
    third = coordinator.handle(
        ward_id=ward.id, content="我该怎么验证这个步骤", thread_id=second.thread_id,
        expected_thread_version=second.thread_version, route_hint=None,
    )
    classifier.intent = "unclear"
    fourth = coordinator.handle(
        ward_id=ward.id, content="再说一遍", thread_id=third.thread_id,
        expected_thread_version=third.thread_version, route_hint=None,
    )

    assert first.thread_id == second.thread_id == third.thread_id == fourth.thread_id
    assert first.run_id == second.run_id == third.run_id
    assert fourth.run_id is None
    turns = [s for s in exporter.get_finished_spans() if s.name == "agent.turn"]
    assert len(turns) == 4
    assert all(s.attributes["langfuse.session.id"] == first.thread_id for s in turns)
    assert [s.attributes["langfuse.observation.input"] for s in turns] == [
        "这题我不会", "除数是 130 吗", "我该怎么验证这个步骤", "再说一遍",
    ]
    assert [s.attributes["langfuse.observation.output"] for s in turns[:3]] == ["请回答"] * 3
    assert turns[3].attributes["langfuse.observation.output"] == "你想先聊哪个问题？可以再说具体一点。"
    assert [s.attributes.get("langfuse.trace.metadata.run_id") for s in turns] == [
        first.run_id, second.run_id, third.run_id,
        None,
    ]
    routes = [s for s in exporter.get_finished_spans() if s.name == "agent.route"]
    assert len(routes) == 8
    assert all(s.attributes["langfuse.session.id"] == first.thread_id for s in routes)
    first_route = next(s for s in routes if s.attributes["agent.step"] == "intent_route")
    assert json.loads(first_route.attributes["langfuse.observation.input"])["content"] == "这题我不会"
    assert json.loads(first_route.attributes["langfuse.observation.output"])["target"] == "tutoring"
    workflows = [s for s in exporter.get_finished_spans() if s.name == "agent.workflow"]
    assert json.loads(workflows[0].attributes["langfuse.observation.input"])["turn"]["content"] == "这题我不会"
    assert json.loads(workflows[0].attributes["langfuse.observation.output"])["run_status"] == "waiting_for_ward"
    for span in (*routes, *workflows):
        assert "langfuse.observation.input" in span.attributes
        assert "langfuse.observation.output" in span.attributes


def test_companion_turn_root_contains_uploaded_image_for_session_replay(db, monkeypatch):

    exporter = _capture(monkeypatch)
    ward = create_ward(db)
    db.commit()
    from app.application.agent_entry import ward_routing
    monkeypatch.setattr(ward_routing, "current_turn_images", lambda *_: ["data:image/png;base64,secret"])
    coordinator = CompanionCoordinator(
        db, dispatcher=FakeWorkflowDispatcher(), classifier=StaticIntentClassifier("tutoring"),
    )
    coordinator.handle(
        ward_id=ward.id, content="看这张图", thread_id=None, expected_thread_version=0,
        route_hint="tutoring", attachment_keys=[f"ward/{ward.id}/companion/problem.png"],
    )
    turn = next(span for span in exporter.get_finished_spans() if span.name == "agent.turn")
    payload = json.loads(turn.attributes["langfuse.observation.input"])
    assert payload["content"][0] == {"type": "text", "text": "看这张图"}
    assert payload["content"][1]["image_url"]["url"] == "data:image/png;base64,secret"




def test_tutoring_tools_and_parallel_judges_are_children_of_one_trace(monkeypatch):
    exporter = _capture(monkeypatch)
    visual = {
        "kind": "segment", "alt": "小明 3 份，小红 5 份，合计未知",
        "bars": [
            {"label": "小明", "segments": [{"value": 3}]},
            {"label": "小红", "segments": [{"value": 5}]},
        ],
        "brackets": [{"bar": 1, "label": "合计", "unknown": True}],
    }
    model = StaticTutorModel(
        {"tool": "get_task_context", "args": {}},
        tutor_raw("guide", "先看看谁多谁少？", relation="same", visual=visual),
    )
    tools = TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None, task_active=False, window=[])
    with telemetry.agent_turn_span():
        telemetry.set_agent_context(thread_id="thread-1", run_id="run-1")
        result = run_tutor_turn(
            model, {}, "{}", [], [], tools, permit=TutorPermit(True, AttemptSummary()),
            leak_judge=StaticVisualLeakJudge(), task_title="应用题", problem_summary="小明和小红各有几份",
        )
        _ensure_widget_guidelines([])
        tools.run("private-child-tool-name", {"query": "private-child-query"})

    assert result.vetting is not None and result.vetting.failure is None
    spans = exporter.get_finished_spans()
    steps = {(s.name, s.attributes.get("agent.step")): s for s in spans}
    tool = steps[("agent.tool", "get_task_context")]
    preloaded = steps[("agent.tool", "widget_guidelines")]
    unknown = steps[("agent.tool", "unknown_tool")]
    assert tool.attributes["agent.tool.source"] == "model_request"
    assert tool.attributes["agent.tool.status"] == "no_match"
    assert preloaded.attributes["agent.tool.source"] == "preloaded"
    assert unknown.attributes["agent.tool.status"] == "tool_error"
    assert json.loads(unknown.attributes["langfuse.observation.input"]) == {"query": "private-child-query"}
    assert json.loads(unknown.attributes["langfuse.observation.output"])["tool"] == "private-child-tool-name"
    exit_attrs = steps[("agent.check", "tutoring.exit_gate")].attributes
    assert exit_attrs["agent.gate.verdict"] == exit_attrs["langfuse.observation.metadata.verdict"] == "allow"
    assert exit_attrs["agent.gate.reason_code"] == "approved"
    for name in ("tutoring.candidate_schema", "tutoring.visual_schema", "tutoring.exit_gate",
                 "tutoring.text_leak", "tutoring.visual_leak"):
        assert ("agent.check", name) in steps
        assert steps[("agent.check", name)].context.trace_id == tool.context.trace_id
        assert steps[("agent.check", name)].attributes["langfuse.session.id"] == "thread-1"
        assert "langfuse.observation.input" in steps[("agent.check", name)].attributes
        assert "langfuse.observation.output" in steps[("agent.check", name)].attributes


def test_tool_span_includes_admin_status_without_arguments(monkeypatch):
    exporter = _capture(monkeypatch)
    with telemetry.edu_agent_span("tool", "math.compute") as span:
        span.set_attribute("agent.status", "tool_error")
        span.set_attribute("agent.error_code", "tool_timeout")
    attrs = exporter.get_finished_spans()[0].attributes
    assert attrs["langfuse.observation.metadata.kind_id"] == "math.compute"
    assert attrs["langfuse.observation.metadata.status"] == "tool_error"
    assert attrs["langfuse.observation.metadata.error_code"] == "tool_timeout"


def test_delivery_decisions_and_policy_are_distinct_in_langfuse(monkeypatch):
    from app.agent_specs.worksheet_review import MixedPage
    from app.application.gates import delivery
    from app.application.gates.catalog import policy_runner
    from app.application.services.tutoring import worksheet_delivery as sheets

    exporter = _capture(monkeypatch)
    policy_runner({"tutoring.answer_protection": lambda *_: True}).evaluate(
        ["tutoring.answer_protection"], phase="respond", candidate=None
    )
    monkeypatch.setattr(
        delivery,
        "_check_text_leak",
        lambda *a, **kw: {"leaks": False, "answer_protected": True},
    )
    assert not delivery.approved_text("private answer", "question", [])

    def late(*a, **kw):
        raise TimeoutError()

    monkeypatch.setattr(delivery, "_check_text_leak", late)
    assert not delivery.approved_text("private answer", "question", [])
    page = MixedPage(
        total=2,
        responses=[
            {
                "number": 1,
                "task": "plural",
                "submitted": "cats",
                "verdict": "correct",
                "basis": "plural s",
            }
        ],
    )
    for rows in ([True], [1]):
        monkeypatch.setattr(
            sheets,
            "_check_text_leak",
            lambda *a, rows=rows, **kw: {"leaks": False, "approved_rows": rows},
        )
        sheets.review_page(
            page, image="img", question="核对", previous={}, engine=None, judge=None
        )
    spans = [
        s
        for s in exporter.get_finished_spans()
        if telemetry._should_export_to_langfuse(s)
    ]
    assert spans[0].name == "agent.policy"
    assert spans[0].attributes["agent.gate.title"] == "学生答疑路由授权"
    assert spans[0].attributes["agent.gate.verdict"] == "allow"
    checks = [s.attributes for s in spans if s.name == "agent.check"]
    assert [s["langfuse.observation.metadata.reason_code"] for s in checks] == [
        "protected_answer",
        "timeout",
        "invalid_approved_rows",
        "approved_rows",
    ]
    assert checks[-1]["agent.gate.verdict"] == "allow"
    assert checks[-1]["agent.gate.coverage"] == "partial"
    assert checks[-1]["agent.gate.component"] == "tutoring.leak-judge"
    assert checks[0]["agent.gate.id"] == "delivery.student_text"
    assert checks[0]["agent.gate.kind"] == "judge"
    assert checks[0]["langfuse.observation.metadata.kind"] == "check"
    assert checks[0]["langfuse.observation.metadata.gate_kind"] == "judge"
    assert checks[0]["agent.gate.component"] == "tutoring.text-review"
    assert checks[0]["langfuse.observation.metadata.title"] == "学生直答防泄题"
    assert checks[1]["agent.gate.allowed"] is False
    assert checks[-1]["agent.gate.checked"] == 1
    assert "private answer" not in str(checks)


def test_effective_model_settings_shared_by_trace_and_debug(monkeypatch):
    from app.agent_specs.execution_trace import Recorder

    exporter = _capture(monkeypatch)
    trace = Recorder()
    with (
        trace.capture(),
        telemetry.model_call_span(
            operation="test",
            model="unit-model",
            provider="unit",
            timeout_seconds=3.25,
            enable_thinking=False,
            thinking_effort="off",
            temperature=0.0,
            max_tokens=384,
        ),
    ):
        pass
    attrs = exporter.get_finished_spans()[0].attributes
    for key, value in {
        "enable_thinking": False,
        "thinking_effort": "off",
        "max_tokens": 384,
        "timeout_seconds": 3.25,
        "temperature": 0.0,
        "provider": "unit",
    }.items():
        assert attrs[f"langfuse.observation.metadata.{key}"] == value
        assert trace.events[0][key] == value


def test_transport_timeout_survives_student_gate_adapter(monkeypatch):
    from app.application.gates.delivery import approved_text
    from app.infrastructure.ai import components
    from app.infrastructure.ai.errors import ModelGatewayError

    def provider_timeout(**kwargs):
        raise ModelGatewayError("model_transport_error", outcome="timeout")

    exporter = _capture(monkeypatch)
    monkeypatch.setattr(components, "invoke_json_component", provider_timeout)
    from app.agent_specs.definitions import use_definitions
    from tests.support.mathstage import _catalog

    with use_definitions(_catalog()):
        assert not approved_text("answer", "question", [])
    check = next(
        s
        for s in exporter.get_finished_spans()
        if s.attributes.get("agent.step") == "delivery.student_text"
    )
    assert check.attributes["langfuse.observation.metadata.reason_code"] == "timeout"


def test_tutor_exit_distinguishes_denial_from_unavailable_review(monkeypatch):
    from app.application.gates.observation import observe_exit

    exporter = _capture(monkeypatch)
    for failure in ("math_check_failed", "leak_check_failed", "leak_detected"):
        with telemetry.agent_step_span("check", "tutoring.exit_gate") as span, observe_exit(span) as finish:
            finish(failure)
    attrs = [s.attributes for s in exporter.get_finished_spans() if s.name == "agent.check"]
    assert [a["agent.gate.verdict"] for a in attrs] == ["unknown", "unknown", "deny"]
    assert all(not a["agent.gate.allowed"] for a in attrs)
    assert all(a["agent.gate.verdict"] == a["langfuse.observation.metadata.verdict"] for a in attrs)
