"""文字给出了答案时重试一次改成提示；重试结果重新完整检查，fallback 只按最终结果记一次。"""

import json

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.application.capabilities.tutoring import tutor_loop
from app.application.capabilities.tutoring.tutor_loop import LEAK_REPAIR, run_tutor_turn
from app.application.capabilities.tutoring.tutor_tools import TutorToolbox
from app.application.capabilities.tutoring.tutoring_workflow import TutoringWorkflow
from app.contexts.tutoring.domain.tutor_permit import AttemptSummary, TutorPermit
from tests.support.fakes import StaticLeakJudge, StaticTutorModel, tutor_raw

PROTECTED = TutorPermit(True, AttemptSummary())
LEAKY = tutor_raw("guide", "先移项，x 就等于 4。")
HINT = tutor_raw("guide", "先想想：把 3 移到右边会怎样？")


class LeaksWhen(StaticLeakJudge):
    """Judges a reply as leaking when it contains ``marker``."""

    def __init__(self, marker: str):
        super().__init__()
        self.marker = marker

    def leaks(self, *, text, task_title, problem_summary, images=None):
        super().leaks(text=text, task_title=task_title, problem_summary=problem_summary, images=images)
        return self.marker in text


def _run(model, judge, monkeypatch=None, backup_model=None):
    fallbacks: list[str] = []
    if monkeypatch is not None:
        monkeypatch.setattr(tutor_loop, "record_llm_fallback", lambda **kw: fallbacks.append(kw["reason"]))
    tools = TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None, task_active=False, window=[])
    result = run_tutor_turn(
        model, {}, "{}", [], [], tools, permit=PROTECTED, leak_judge=judge,
        task_title="数学作业", problem_summary="第1题：解方程 x+3=7", backup_model=backup_model,
    )
    return result, fallbacks


def test_a_leaking_reply_is_retried_once_and_the_hint_is_shown(monkeypatch):
    model = StaticTutorModel(LEAKY, HINT)
    result, fallbacks = _run(model, LeaksWhen("等于 4"), monkeypatch)
    assert result.leak_retried and result.vetting.failure is None
    assert result.call.candidate.content == HINT["content"]
    assert model.calls[0]["repair_error"] is None
    assert model.calls[1]["repair_error"].startswith(LEAK_REPAIR)
    assert LEAKY["content"] in model.calls[1]["repair_error"]
    assert fallbacks == []  # the first, blocked version is not a fallback


def test_protected_review_receives_images_on_primary_repair_and_backup(monkeypatch):
    image = "data:image/jpeg;base64,cmV2aWV3LWltYWdl"
    judge = LeaksWhen("等于 4")
    backup = StaticTutorModel(HINT)
    fallbacks: list[str] = []
    monkeypatch.setattr(tutor_loop, "record_llm_fallback", lambda **kw: fallbacks.append(kw["reason"]))
    result = run_tutor_turn(
        StaticTutorModel(LEAKY), {}, "{}", [], [],
        TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None, task_active=False, window=[]),
        permit=PROTECTED, leak_judge=judge, task_title="数学作业", problem_summary="第1题：解方程 x+3=7",
        backup_model=backup, judge_images=[image],
    )
    assert result.vetting.failure is None and fallbacks == []
    assert judge.images == [[image], [image], [image]]


def test_a_retry_that_still_leaks_falls_back_once(monkeypatch):
    model = StaticTutorModel(LEAKY)
    result, fallbacks = _run(model, StaticLeakJudge(True), monkeypatch)
    assert result.leak_retried and result.vetting.failure == "leak_detected"
    assert len(model.calls) == 2 and fallbacks == ["leak_detected"]


def test_same_leak_reason_uses_backup_model_and_rechecks_it(monkeypatch):
    model = StaticTutorModel(LEAKY)
    backup = StaticTutorModel(HINT)
    result, fallbacks = _run(model, LeaksWhen("等于 4"), monkeypatch, backup_model=backup)
    assert len(model.calls) == 2 and len(backup.calls) == 1
    assert "被拒草稿" in backup.calls[0]["repair_error"]
    assert result.vetting.failure is None and result.call.candidate.content == HINT["content"]
    assert fallbacks == []


def test_backup_model_cannot_bypass_the_leak_judge(monkeypatch):
    model = StaticTutorModel(LEAKY)
    backup = StaticTutorModel(LEAKY)
    result, fallbacks = _run(model, LeaksWhen("等于 4"), monkeypatch, backup_model=backup)
    assert len(backup.calls) == 1
    assert result.vetting.failure == "leak_detected" and fallbacks == ["leak_detected"]


def test_all_rejected_attempts_keep_candidate_review_input_and_reason_in_one_trace(monkeypatch):
    from app.infrastructure.observability import telemetry

    class ExplainsLeak(StaticLeakJudge):
        def leaks(self, *, text, task_title, problem_summary, images=None):
            return {"leaks": True, "reason": "final_answer"}

    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry.trace, "get_tracer", provider.get_tracer)
    with telemetry.agent_turn_span():
        result, _ = _run(StaticTutorModel(LEAKY), ExplainsLeak(), backup_model=StaticTutorModel(LEAKY))

    assert result.vetting.failure == "leak_detected"
    spans = exporter.get_finished_spans()
    attempts = [s for s in spans if s.attributes.get("agent.step") == "tutoring.attempt"]
    assert [s.attributes["tutor.attempt.kind"] for s in attempts] == ["primary", "repair", "backup"]
    reviews = [s for s in spans if s.attributes.get("agent.step") == "tutoring.exit_gate"]
    assert len(reviews) == 3
    assert {s.parent.span_id for s in reviews} == {s.context.span_id for s in attempts}
    leak_checks = [s for s in spans if s.attributes.get("agent.step") == "tutoring.text_leak"]
    assert len(leak_checks) == 3
    assert {s.parent.span_id for s in leak_checks} == {s.context.span_id for s in reviews}
    for check in leak_checks:
        check_input = json.loads(check.attributes["langfuse.observation.input"])
        check_output = json.loads(check.attributes["langfuse.observation.output"])
        assert check_input["reply"] == LEAKY["content"]
        assert check_input["problem"] == "第1题：解方程 x+3=7"
        assert check_output == {"leaks": True, "reason": "final_answer"}
    for review in reviews:
        input_payload = json.loads(review.attributes["langfuse.observation.input"])
        output_payload = json.loads(review.attributes["langfuse.observation.output"])
        assert input_payload["candidate"]["content"] == LEAKY["content"]
        assert input_payload["permit"]["answer_protected"] is True
        assert input_payload["problem_summary"] == "第1题：解方程 x+3=7"
        assert output_payload["failure"] == "leak_detected"
        assert output_payload["leak_reason"] == "final_answer"
        assert review.attributes["tutor.leak.reason"] == "final_answer"


def test_rejected_schema_retries_keep_the_raw_candidate_and_error(monkeypatch):
    from app.infrastructure.observability import telemetry

    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry.trace, "get_tracer", provider.get_tracer)
    invalid = {"act": "guide", "content": "先想一想。"}  # missing work turn
    with telemetry.agent_turn_span():
        result, _ = _run(StaticTutorModel(invalid), StaticLeakJudge(False))

    assert result.call.candidate is None
    checks = [s for s in exporter.get_finished_spans()
              if s.attributes.get("agent.step") == "tutoring.candidate_schema"]
    assert len(checks) == 2
    for check in checks:
        assert json.loads(check.attributes["langfuse.observation.input"]) == invalid
        outcome = json.loads(check.attributes["langfuse.observation.output"])
        assert outcome["result"] == "rejected" and outcome["reason"]


def test_workflow_passes_backup_model_to_the_shared_exit_checks():
    backup = StaticTutorModel(HINT)
    workflow = TutoringWorkflow(
        None, turn_model=StaticTutorModel(LEAKY), backup_model=backup,
        leak_judge=LeaksWhen("等于 4"),
    )
    tools = TutorToolbox(None, tutoring_session_id=None, problem=None, task_title=None, task_active=False, window=[])
    result = workflow._run_model(
        {}, "{}", [], [], tools, permit=PROTECTED,
        task_title="数学作业", problem_summary="第1题：解方程 x+3=7",
    )
    assert len(backup.calls) == 1
    assert result.vetting.failure is None


def test_retry_includes_a_specific_review_reason_when_available():
    class ExplainsLeak(StaticLeakJudge):
        def leaks(self, *, text, task_title, problem_summary, images=None):
            super().leaks(text=text, task_title=task_title, problem_summary=problem_summary, images=images)
            return {"leaks": True, "reason": "premature_conclusion"}

    model = StaticTutorModel(LEAKY, HINT)
    _run(model, ExplainsLeak())
    assert "premature_conclusion" in model.calls[1]["repair_error"]


def test_a_broken_judge_is_not_retried(monkeypatch):
    model = StaticTutorModel(LEAKY, HINT)
    result, fallbacks = _run(model, StaticLeakJudge(None), monkeypatch)
    assert not result.leak_retried and result.vetting.failure == "leak_check_failed"
    assert len(model.calls) == 1 and fallbacks == ["leak_check_failed"]


def test_a_retry_without_a_valid_candidate_keeps_the_original_reason(monkeypatch):
    model = StaticTutorModel(LEAKY, {"act": "guide", "content": "先想想。"})  # guide without turn: invalid
    result, fallbacks = _run(model, LeaksWhen("等于 4"), monkeypatch)
    assert result.leak_retried and result.vetting.failure == "leak_detected"
    assert len(model.calls) == 2  # the retry is itself the one repair: no further structure retry
    assert fallbacks == ["leak_detected"]


def test_a_shown_reply_is_not_retried(monkeypatch):
    model = StaticTutorModel(HINT)
    result, fallbacks = _run(model, StaticLeakJudge(False), monkeypatch)
    assert not result.leak_retried and result.vetting.failure is None
    assert len(model.calls) == 1 and fallbacks == []


def test_verified_calculation_confirmation_can_pass_the_same_protected_exit():
    model = StaticTutorModel(tutor_raw("guide", "你算出的 x=4 是正确的。"))
    result, _ = _run(model, StaticLeakJudge(False))
    assert result.vetting.failure is None
    assert not result.leak_retried


def test_choice_confirmation_still_retries_when_semantic_judge_rejects_it():
    model = StaticTutorModel(tutor_raw("guide", "B 是对的。"), HINT)
    result, _ = _run(model, LeaksWhen("B 是对的"))
    assert result.leak_retried
    assert result.vetting.failure is None
    assert result.call.candidate.content == HINT["content"]


def test_final_answer_retry_does_not_echo_the_rejected_result(monkeypatch):
    class ExplainsLeak(StaticLeakJudge):
        def leaks(self, *, text, **_kwargs):
            return {'leaks': text == LEAKY['content'], 'reason': 'final_answer' if text == LEAKY['content'] else 'none'}
    model = StaticTutorModel(LEAKY, HINT)
    result, _ = _run(model, ExplainsLeak(True), monkeypatch)
    assert result.vetting.failure is None
    feedback = model.calls[1]['repair_error']
    assert 'final_answer' in feedback
    assert LEAKY['content'] not in feedback


def test_transient_judge_failure_recovers_in_place_without_retrying_tutor_model(monkeypatch):
    class FlakyJudge(StaticLeakJudge):
        def __init__(self):
            super().__init__(False)
            self.calls = 0

        def leaks(self, *, text, task_title, problem_summary, images=None):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("transient gateway timeout")
            return {"leaks": False, "reason": "none"}

    model = StaticTutorModel(HINT)
    judge = FlakyJudge()
    result, fallbacks = _run(model, judge, monkeypatch)
    assert judge.calls == 2
    assert len(model.calls) == 1
    assert not result.leak_retried
    assert result.vetting.failure is None
    assert fallbacks == []


def test_primary_invalid_candidate_falls_back_to_backup_model_and_vets_it(monkeypatch):
    from app.infrastructure.ai.components import ModelGatewayError

    class BrokenJsonModel:
        def __init__(self):
            self.calls = 0

        def complete(self, **kwargs):
            self.calls += 1
            raise ModelGatewayError("invalid_model_candidate")

    primary = BrokenJsonModel()
    backup = StaticTutorModel(HINT)
    judge = LeaksWhen("等于 4")
    result, fallbacks = _run(primary, judge, monkeypatch, backup_model=backup)
    assert primary.calls == 2
    assert len(backup.calls) == 1
    assert result.vetting is not None and result.vetting.failure is None
    assert result.call.candidate.content == HINT["content"]
    assert result.call.used_calls == 3
    assert fallbacks == []


def test_primary_invalid_candidate_backup_cannot_bypass_leak_judge(monkeypatch):
    from app.infrastructure.ai.components import ModelGatewayError

    class BrokenJsonModel:
        def complete(self, **kwargs):
            raise ModelGatewayError("invalid_model_candidate")

    backup = StaticTutorModel(LEAKY)
    result, fallbacks = _run(BrokenJsonModel(), LeaksWhen("等于 4"), monkeypatch, backup_model=backup)
    assert len(backup.calls) >= 1
    assert result.vetting is not None and result.vetting.failure == "leak_detected"
    assert fallbacks == ["leak_detected"]


def test_attempts_and_backup_share_call_ceiling(monkeypatch):
    original = tutor_loop.call_tutor_model
    budgets = []

    def consume(*args, **kwargs):
        budgets.append(kwargs["call_budget"])
        result = original(*args, **kwargs)
        return tutor_loop.ModelCall(result.candidate, result.failure, kwargs["call_budget"])

    monkeypatch.setattr(tutor_loop, "call_tutor_model", consume)
    result, _ = _run(StaticTutorModel(LEAKY, HINT), LeaksWhen("等于 4"), backup_model=StaticTutorModel(HINT))
    assert budgets == [tutor_loop.load_catalog().spec("tutoring").limits["model_calls"]]
    assert result.vetting.failure
