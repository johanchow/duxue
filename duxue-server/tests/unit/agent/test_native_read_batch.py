import json
from threading import Barrier
from types import SimpleNamespace

import pytest

from app.agent_runtime.budget import TurnBudget
from app.agent_runtime.loop import EduAgentOrchestrator, OrchestratorStep
from app.agent_runtime.read_batch import ReadCall, execute_reads
from app.agent_runtime.registry import ToolContext
from app.agent_specs.runtime import node_started
from app.application.agent_entry.role_policy import evaluate_role_policy
from app.application.tools.registry import (
    build_default_registries,
)
from app.infrastructure.ai.components import invoke_json_component as _real_invoke_json
from app.infrastructure.ai.native_tools import declarations, decode_calls
from app.infrastructure.ai.providers import DashScopeAdapter


def call(name="math_compute_batch", id="request", **args):
    return SimpleNamespace(
        id=id, function=SimpleNamespace(name=name, arguments=json.dumps(args))
    )


def test_provider_native_wire_and_independent_parallel_results(monkeypatch):
    request = {}

    def create(**kwargs):
        request.update(kwargs)
        message = SimpleNamespace(
            content=None, tool_calls=[call(expressions=["1+1", "2+2"])]
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="tool_calls")]
        )

    tools = declarations(["math.compute"])
    result = DashScopeAdapter().complete_json_chat(
        client=SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ),
        model="qwen",
        messages=[],
        temperature=0,
        max_tokens=4000,
        native_tools=tools,
    )
    assert request["tools"] == list(tools) and "response_format" not in request
    calls = decode_calls(result.native_calls, tools)
    barrier = Barrier(2)

    def run(args, _ctx):
        barrier.wait(timeout=2)
        if args["expression"] == "2+2":
            raise ValueError("bad calculation")
        return {"result": "2"}

    registry, skills = build_default_registries()
    monkeypatch.setattr(registry, "get_handler", lambda name: run)
    events = []
    token = node_started.set(events.append)
    try:
        outcome = EduAgentOrchestrator(
            tool_registry=registry, skill_registry=skills
        ).run(
            ctx=ToolContext(actor_role="teacher", actor_id="t"),
            message="check",
            planner=lambda state: (
                OrchestratorStep(action="call_tool", calls=calls)
                if not state["tool_results"]
                else OrchestratorStep(action="respond", content="done")
            ),
        )
    finally:
        node_started.reset(token)
    first, second = outcome.tool_results
    assert first.data == {"result": "2", "call_id": "request:0"}
    assert second.status != "ok" and second.data["call_id"] == "request:1"
    assert events == ["tool.math.compute"] * 2


def test_native_calls_cannot_grant_authority_or_overrun_batch():
    math = declarations(["math.compute"])
    for raw in (
        [call("artifact.create_or_revise")],
        [call(expressions=["0"] * 11), call(id="more", expressions=["0"] * 10)],
        [call(expressions=["0"])] * 2,
        [call(expressions=["0"] * 21)],
    ):
        with pytest.raises(ValueError):
            decode_calls(raw, math)
    registry, skills = build_default_registries()
    policy = evaluate_role_policy(role="teacher")
    result = execute_reads(
        [ReadCall("1", "artifact.create_or_revise", {})],
        executor=EduAgentOrchestrator(
            tool_registry=registry, skill_registry=skills
        ).executor,
        ctx=ToolContext(actor_id="t", actor_role="teacher"),
        policy=policy,
        active_tools=policy.all_permitted_tools,
        timeout=1,
    )
    assert result[0].status == "denied"


def test_delivery_reserve_blocks_a_late_tool_and_forces_one_summary(monkeypatch):
    now = [100]
    monkeypatch.setattr("app.agent_runtime.budget.monotonic", lambda: now[0])
    registry, skills = build_default_registries()
    budget = TurnBudget.start(30, 8)
    phases = []

    def planner(state):
        phases.append(state["force_respond"])
        if state["force_respond"]:
            return OrchestratorStep(action="respond", content="partial")
        now[0] += 23
        return OrchestratorStep(action="call_tool", tool_id="math.compute")

    result = EduAgentOrchestrator(tool_registry=registry, skill_registry=skills).run(
        ctx=ToolContext(actor_role="teacher", actor_id="t"),
        message="check",
        planner=planner,
        budget=budget,
    )
    assert result.content == "partial" and result.degraded
    assert not result.tool_results and phases == [False, True]
    assert budget.remaining(delivery=True) == 7


def test_numbered_worksheet_main_loop_one_approved_message(monkeypatch):
    from app.application.agent_entry.ward_turn import (
        WardReadResults,
        plan_ward_turn,
    )
    from app.infrastructure.ai.native_tools import ReadBatch
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

    tools = declarations(["math.compute", "image.inspect_crop"], worksheet=True)
    raw = call(
        "check_written_page",
        total=15,
        unreadable=[14, 15],
        written=[
            {"number": i, "expression": "3+2", "submitted": "5" if i != 4 else "6"}
            for i in range(1, 11)
        ],
    )
    batch = ReadBatch(decode_calls([raw], tools))
    with pytest.raises(ValueError):
        decode_calls([raw], declarations(["math.compute"]))
    with pytest.raises(ValueError):
        decode_calls([raw, call(expressions=["3+2"])], tools)
    observed = []

    def check(pairs, timeout):
        assert len(pairs) == 10
        return ["equal" if answer == "5" else "not_equal" for _, answer in pairs]

    monkeypatch.setattr(
        "app.bootstrap.math_engine.math_engine",
        lambda: SimpleNamespace(check_arithmetic=check),
    )
    monkeypatch.setattr(
        "app.application.services.workspace.education_workspace.run_main_step",
        lambda **kw: batch,
    )

    def judge(self, **kwargs):
        observed.append(kwargs)
        return {"leaks": len(observed) > 1, "approved_rows": list(range(1, 11))}

    monkeypatch.setattr(QwenLeakJudge, "leaks", judge)
    for allowed in (True, False):
        reads = WardReadResults()
        step = plan_ward_turn(
            owner="w",
            content="核对",
            keys=["page"],
            preloaded_images=["image"],
            previous={},
            reads=reads,
        )
        assert step.action == "respond" and step.answer == reads.reviewed_page
        if allowed:
            assert step.answer.count("正确") == 9 and "第 4 题有误" in step.answer
            assert "3 题还没核验" in step.answer and "请补拍第 14、15 题" in step.answer
            assert "3+2" not in step.answer
        else:
            assert "正确" not in step.answer and "有误" not in step.answer
    assert len(observed) == 2 and observed[0]["images"] == ["image"]
    assert observed[0]["text"] == ""
    assert json.loads(observed[0]["problem_summary"])["current_request"] == "核对"
    assert (
        json.loads(observed[0]["problem_summary"])["image_review_phase"]
        == "evidence_only"
    )
    assert len(json.loads(observed[0]["problem_summary"])["math_records"]) == 10


def test_graph_policy_can_change_but_not_the_control_flow():
    from copy import deepcopy

    from app.agent_specs.professional import (
        bind_topology,
        blueprint_steps,
        courseware_workflow,
    )

    for graph in (courseware_workflow(), blueprint_steps.workflow()):
        snapshot = deepcopy(graph)
        snapshot["limits"] = {"model_calls": 4}
        assert bind_topology(snapshot, graph)["limits"]["model_calls"] == 4
        snapshot["edges"].pop()
        with pytest.raises(ValueError, match="topology mismatch"):
            bind_topology(snapshot, graph)


def test_text_review_has_an_independent_bounded_slot():
    from pathlib import Path

    from app.agent_specs.admin_bundle import compile_bundle
    from scripts.upgrade_edu_runtime import upgrade

    current = json.loads(Path("tests/fixtures/mathstage-admin.json").read_text())
    assert upgrade(current)["digest"] == current["digest"]
    bundle = current["bundle"]
    visual, text = bundle["files"]["gates/tutoring.leak-judge.json"]["models"]
    assert text["component_id"] == "tutoring.text-review"
    assert text["timeout_ms"] == 4000
    assert visual["component_id"] == "tutoring.leak-judge"
    for field, invalid in (("timeout_ms", 4001), ("thinking_effort", "low")):
        old = text[field]
        text[field] = invalid
        with pytest.raises(ValueError, match="text review requires"):
            compile_bundle(bundle)
        text[field] = old
    fragments = bundle["files"]["gates/tutoring.leak-judge.json"]["prompt"]["fragments"]
    fragments["worksheet_rows"]["template"] = " "
    with pytest.raises(ValueError, match="worksheet_rows"):
        compile_bundle(bundle)


def test_mixed_page_withholds_unanswered_uncertain_and_unapproved_items(monkeypatch):
    from app.application.gates.delivery import UNVERIFIED
    from app.application.agent_entry.ward_turn import (
        WardReadResults,
        plan_ward_turn,
    )
    from app.infrastructure.ai.native_tools import ReadBatch
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

    request = call(
        "check_written_page",
        total=6,
        unreadable=[6],
        written=[{"number": 1, "expression": "3+2", "submitted": "5"}],
        responses=[
            {
                "number": i,
                "task": "原题",
                "submitted": "学生原文",
                "basis": "私有依据",
                "verdict": verdict,
            }
            for i, verdict in enumerate(["correct", "incorrect", "uncertain"], 2)
        ],
    )
    tools = declarations(["math.compute", "image.inspect_crop"], worksheet=True)
    batch = ReadBatch(decode_calls([request], tools))
    monkeypatch.setattr(
        "app.application.services.workspace.education_workspace.run_main_step",
        lambda **kw: batch,
    )
    engine = SimpleNamespace(check_arithmetic=lambda pairs, timeout: ["equal"])
    monkeypatch.setattr("app.bootstrap.math_engine.math_engine", lambda: engine)
    decisions = iter(
        [
            {"leaks": False, "approved_rows": [1, 2, 3]},
            {"leaks": False, "evidence_issues": [{"row": 1}]},
            None,
        ]
    )

    def judge(self, **kwargs):
        assert kwargs["images"] == ["source"]
        assert "学生原文" in kwargs["problem_summary"]
        assert "私有依据" not in kwargs["text"]
        return next(decisions)

    monkeypatch.setattr(QwenLeakJudge, "leaks", judge)
    for index in range(3):
        answer = plan_ward_turn(
            owner="w",
            content="检查整页",
            keys=["page"],
            preloaded_images=["source"],
            previous={},
            reads=WardReadResults(),
        ).answer
        if index:
            assert answer == UNVERIFIED
        else:
            assert answer.startswith("第 1 题正确。\n第 2 题正确。\n第 3 题有误")
            assert "另有 2 题还没核验" in answer and "请补拍第 6 题" in answer
            assert "学生原文" not in answer


def test_late_parallel_result_cannot_replace_a_delivered_timeout(monkeypatch):
    from threading import Event

    registry, skills = build_default_registries()
    runner = EduAgentOrchestrator(tool_registry=registry, skill_registry=skills)
    policy = evaluate_role_policy(role="teacher")
    release, stopped = Event(), Event()

    def resolve(args, _ctx):
        if args["expression"] == "slow":
            try:
                release.wait(timeout=3)
                return {"result": "late"}
            finally:
                stopped.set()
        return {"result": "5"}

    monkeypatch.setattr(registry, "get_handler", lambda _: resolve)
    try:
        output = execute_reads(
            decode_calls(
                [call(expressions=["2+3", "slow"])], declarations(["math.compute"])
            ),
            executor=runner.executor,
            ctx=ToolContext(actor_role="teacher", actor_id="t"),
            policy=policy,
            active_tools=policy.base_tools,
            timeout=0.5,
        )
        assert output[0].data["result"] == "5"
        assert output[1].error_code == "tool_timeout"
    finally:
        release.set()
    assert stopped.wait(timeout=2)
    assert output[1].data == {"call_id": "request:1"}


def test_search_and_pronunciation_are_separate_authorized_functions(monkeypatch):
    from app.application.services.workspace import education_workspace as ws
    from app.infrastructure.ai.native_tools import ReadBatch

    search = call(
        "web_search",
        query="蒸发",
        learning_purpose="理解水循环",
        teaching_policy="standard",
    )
    speech = call(
        "pronounce",
        id="speech",
        content="跟读",
        lessons=[
            {
                "source_text": "hello",
                "locale": "en-US",
                "introduction": "问候",
                "reading_guide": "重读第二音节",
            }
        ],
    )
    assert decode_calls([speech], declarations(["pronounce"]))[0].tool_id == "pronounce"
    with pytest.raises(ValueError):
        decode_calls([speech], declarations(["web.search"]))
    with pytest.raises(ValueError):
        decode_calls([speech, search], declarations(["web.search", "pronounce"]))
    monkeypatch.setattr(
        ws,
        "proposal",
        lambda *a, **kw: ReadBatch(
            decode_calls([search], declarations(["web.search"]))
        ),
    )
    from app.agent_specs.definitions import use_definitions
    from tests.support.mathstage import _catalog

    with use_definitions(_catalog()):
        step = ws.run_main_step(content="检索蒸发", role="ward", tool_results=[])
    assert step.action == "call_read_tool" and step.search.query == "蒸发"
    search.function.arguments = search.function.arguments.replace(
        "standard", "homework"
    )
    with use_definitions(_catalog()):
        assert (
            ws.run_main_step(content="作业", role="ward", tool_results=[]).skill
            == "edu.homework_tutoring"
        )


def test_compact_snapshot_carries_editable_policy_and_no_retired_graphs():
    from pathlib import Path

    from app.agent_specs.admin_bundle import compile_bundle, digest
    from app.agent_specs.solve_policy import FILE

    bundle = json.loads(Path("tests/fixtures/mathstage-admin.json").read_text())[
        "bundle"
    ]
    assert {k for k in bundle["files"] if k.startswith("workflows/")} == {
        "workflows/interactive-courseware.json",
        "workflows/tutoring-blueprint.json",
    }
    policy = bundle["files"][FILE]
    policy["T1"]["allow_backup"] = False
    compiled = compile_bundle(bundle)
    assert compiled.digest == digest(bundle) and compiled.bundle == bundle
    assert compiled.catalog.workflow_catalog.spec("tutoring").rollout_percent == 100
    assert not compiled.catalog.solve_policy.T1.allow_backup
    from app.agent_specs.definitions import use_definitions
    from app.application.tools.workflows.problem_solving.pipeline import _call_solve_route
    from app.infrastructure.ai.client import remaining_model_time

    with use_definitions(compiled.catalog):
        assert (
            _call_solve_route(None, stem=None, images=[], route_hint="T1_backup")
            is None
        )
        solver = SimpleNamespace(
            solve_route=lambda **kw: {"time": remaining_model_time()}
        )
        result = _call_solve_route(
            solver, stem=None, images=[], route_hint="T2_alternative"
        )
        assert 0 < result["time"] <= policy["T2"]["route_seconds"]
    policy["T2"]["disable_consensus"] = True
    with pytest.raises(ValueError):
        compile_bundle(bundle)


def test_pronunciation_provider_call_returns_valid_candidate(monkeypatch):
    from app.agent_specs.definitions import use_definitions
    from app.infrastructure.ai import components
    from app.infrastructure.ai.tutor_turn_model import QwenTutorTurnGateway
    from tests.support.mathstage import _catalog

    def complete(**kwargs):
        assert [t["function"]["name"] for t in kwargs["native_tools"]] == ["pronounce"]
        return components.ChatCompletionResult(
            raw="",
            finish_reason="tool_calls",
            native_calls=(
                call(
                    "pronounce",
                    content="跟读",
                    lessons=[
                        {
                            "source_text": "hello",
                            "locale": "en-US",
                            "introduction": "问候",
                            "reading_guide": "重读第二音节",
                        }
                    ],
                ),
            ),
        )

    monkeypatch.setattr(components, "complete_json_chat", complete)
    monkeypatch.setattr(components, "invoke_json_component", _real_invoke_json)
    monkeypatch.setattr(
        "app.infrastructure.ai.client.dashscope_client", lambda **kw: object()
    )
    with use_definitions(_catalog()):
        result = QwenTutorTurnGateway(settings_obj=components.settings).complete(
            instruction=json.dumps(
                {"expected_act": "pronounce", "student_said": "hello"}
            ),
            envelope={"tutoring_intent": "pronunciation"},
        )
    assert (
        result["act"] == "pronounce"
        and result["pronounce"]["lessons"][0]["source_text"] == "hello"
    )


def test_review_deadlines_allow_jitter_but_discard_late_answers(monkeypatch):
    from app.agent_specs.worksheet_review import ArithmeticPage
    from app.application.gates import delivery
    from app.application.services.tutoring import worksheet_delivery as sheets
    from app.infrastructure.ai import client

    now = [0.0]
    monkeypatch.setattr(client, "monotonic", lambda: now[0])

    def check(*args, **kwargs):
        now[0] += delay
        return {"leaks": False, "answer_protected": False, "approved_rows": [1]}

    monkeypatch.setattr(delivery, "_check_text_leak", check)
    delay = 3.5
    assert delivery.approved_text("答", "问", [])
    delay = 4.1
    assert not delivery.approved_text("答", "问", [])
    monkeypatch.setattr(sheets, "_check_text_leak", check)
    page = ArithmeticPage(
        total=1,
        written=[{"number": 1, "expression": "2+2", "submitted": "4"}],
        unreadable=[],
    )
    engine = SimpleNamespace(check_arithmetic=lambda pairs, seconds: ["equal"])
    delay = 14.1
    assert sheets.review_page(
        page, image="source", question="核对", previous={}, engine=engine, judge=None
    )
    with client.model_time_budget(9), pytest.raises(TimeoutError):
        sheets.review_page(
            page,
            image="source",
            question="核对",
            previous={},
            engine=engine,
            judge=None,
        )


def test_worksheet_followup_uses_only_immediately_preceding_verified_counts(
    monkeypatch,
):
    from app.application.agent_entry.ward_turn import (
        WardReadResults,
        plan_ward_turn,
    )
    from app.infrastructure.ai.native_tools import ReadBatch

    calls = decode_calls(
        [call("recall_worksheet_review")], declarations(["recall_worksheet_review"])
    )
    monkeypatch.setattr(
        "app.application.services.workspace.education_workspace.run_main_step",
        lambda **kw: ReadBatch(calls),
    )
    reads = WardReadResults()
    step = plan_ward_turn(
        owner="w",
        content="刚才都对吗",
        keys=[],
        preloaded_images=[],
        previous={
            "window": [
                {
                    "role": "assistant",
                    "worksheet_counts": [8, 5, 1],
                    "content": "不可照抄",
                }
            ]
        },
        reads=reads,
    )
    assert step.answer == reads.reviewed_page
    assert (
        "5 题正确" in step.answer
        and "1 题有误" in step.answer
        and "2 题" in step.answer
    )
    assert "不可照抄" not in step.answer


def test_disputed_numbers_are_withheld_without_losing_other_rows(monkeypatch):
    from app.agent_specs.worksheet_review import ArithmeticPage
    from app.application.services.tutoring import worksheet_delivery as sheets

    page = ArithmeticPage(
        total=2,
        written=[
            {"number": 1, "expression": "1+1", "submitted": "2"},
            {"number": 2, "expression": "3+1", "submitted": "4"},
            {"number": 2, "expression": "3+1", "submitted": "5"},
        ],
        unreadable=[],
    )
    monkeypatch.setattr(
        sheets,
        "_check_text_leak",
        lambda *a, **kw: {"leaks": False, "approved_rows": [1]},
    )
    result = sheets.review_page(
        page,
        image="source",
        question="核对",
        previous={},
        engine=SimpleNamespace(check_arithmetic=lambda pairs, seconds: ["equal"]),
        judge=None,
    )
    assert result == "第 1 题正确。\n另有 1 题还没核验，如需继续检查请拉近重拍对应题目发给我。"


def test_reading_order_cannot_invent_unseen_questions_or_claim_full_coverage(
    monkeypatch,
):
    from app.agent_specs.worksheet_review import ArithmeticPage
    from app.application.services.tutoring import worksheet_delivery as sheets

    monkeypatch.setattr(
        sheets,
        "_check_text_leak",
        lambda *a, **kw: {"leaks": False, "approved_rows": [1]},
    )
    page = ArithmeticPage(
        total=6,
        numbering="reading_order",
        written=[{"number": 1, "expression": "1+1", "submitted": "2"}],
        unreadable=[],
    )
    receipt = []
    answer = sheets.review_page(
        page,
        image="source",
        question="整页",
        previous={},
        engine=SimpleNamespace(check_arithmetic=lambda pairs, seconds: ["equal"]),
        judge=None,
        receipt=receipt,
    )
    assert "5 题" not in answer and "未确认整页" in answer
    assert "全部正确" not in sheets.recall_counts(receipt)
    assert "5 题" not in sheets.recall_counts(receipt)


def test_mixed_page_can_omit_empty_arrays():
    from app.agent_specs.worksheet_review import MixedPage

    page = MixedPage(
        total=1,
        responses=[
            {
                "number": 1,
                "task": "题",
                "submitted": "答",
                "verdict": "correct",
                "basis": "依据",
            }
        ],
    )
    assert page.written == page.unreadable == []


def test_only_approved_remainder_of_disputed_page_is_delivered(monkeypatch):
    from app.agent_specs.worksheet_review import ArithmeticPage
    from app.application.services.tutoring import worksheet_delivery as sheets

    page = ArithmeticPage(
        total=2,
        written=[{"number": n, "expression": "1+1", "submitted": "2"} for n in (1, 2)],
    )
    calls = []

    def check(judge, text, title, summary, images, *, phase):
        calls.append(json.loads(summary))
        return {"leaks": False, "approved_rows": [2]}

    monkeypatch.setattr(sheets, "_check_text_leak", check)
    receipt = []
    result = sheets.review_page(
        page,
        image="img",
        question="核对",
        previous={},
        engine=SimpleNamespace(
            check_arithmetic=lambda pairs, seconds: ["equal"] * len(pairs)
        ),
        judge=None,
        receipt=receipt,
    )
    assert len(calls) == 1
    assert [q["row"] for q in calls[0]["image_review"]["questions"]] == [1, 2]
    assert result == "第 2 题正确。\n另有 1 题还没核验，如需继续检查请拉近重拍对应题目发给我。"
    assert receipt == [2, 1, 0]


@pytest.mark.parametrize("submit", [True, False])
def test_worksheet_skill_route_does_not_restart_tutoring(monkeypatch, submit):
    from app.agent_specs.definitions import use_definitions
    from app.application.gates.delivery import UNVERIFIED
    from app.application.agent_entry.ward_turn import (
        WardReadResults,
        plan_ward_turn,
    )
    from app.application.services.workspace import education_workspace as ws
    from tests.support.mathstage import _catalog

    route = ws.MainAgentStep(
        action="run_skill",
        skill="edu.worksheet_review",
        teaching_policy="homework",
        sub_goal="核对",
    )
    request = call(
        "check_written_page",
        total=1,
        written=[{"number": 1, "expression": "1+1", "submitted": "2"}],
    )
    batch = ws.ReadBatch(
        decode_calls([request], declarations(["math.compute"], worksheet=True))
    )
    calls = []

    def propose(unit, payload, images):
        calls.append(payload)
        return batch if submit and len(calls) == 2 else route

    monkeypatch.setattr(ws, "proposal", propose)
    monkeypatch.setattr(
        "app.application.services.tutoring.worksheet_delivery.review_page",
        lambda *a, **kw: "第 1 题正确。",
    )
    with use_definitions(_catalog()):
        reads = WardReadResults()
        step = plan_ward_turn(
            owner="w",
            content="核对",
            keys=["p"],
            previous={},
            preloaded_images=["img"],
            reads=reads,
        )
    assert len(calls) == 2
    assert step.action == "respond" and step.answer == reads.reviewed_page
    assert step.answer == ("第 1 题正确。" if submit else UNVERIFIED)


@pytest.mark.parametrize("approved", [None, [], [0], [2], [1, 1], [True], ["1"]])
def test_explicit_row_approval_is_mandatory(monkeypatch, approved):
    from app.agent_specs.worksheet_review import ArithmeticPage
    from app.application.services.tutoring import worksheet_delivery as sheets

    page = ArithmeticPage(
        total=1, written=[{"number": 1, "expression": "1+1", "submitted": "2"}]
    )
    monkeypatch.setattr(
        sheets,
        "_check_text_leak",
        lambda *a, **kw: {"leaks": False, "approved_rows": approved},
    )
    assert (
        sheets.review_page(
            page,
            image="img",
            question="核对",
            previous={},
            engine=SimpleNamespace(check_arithmetic=lambda pairs, seconds: ["equal"]),
            judge=None,
        )
        is None
    )


@pytest.mark.parametrize("matches", [True, False])
def test_fixed_row_judge_uses_compact_protocol_and_no_thinking(monkeypatch, matches):
    from app.agent_specs.definitions import use_definitions
    from app.infrastructure.ai import components
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
    from tests.support.mathstage import _catalog

    observed = []

    def judge(*, spec, user, **kwargs):
        observed.append((spec, json.loads(user[0]["text"])))
        return {"image_matches": matches, "approved_rows": [2]}

    monkeypatch.setattr(components, "invoke_json_component", judge)
    summary = {
        "current_request": "核对",
        "image_review_phase": "evidence_only",
        "delivery_mode": "fixed_rows",
        "image_review": {"conclusion": "uncertain"},
    }
    with use_definitions(_catalog()):
        result = QwenLeakJudge(bounded_review=True).leaks(
            text="",
            task_title=None,
            problem_summary=json.dumps(summary),
            images=["img"],
        )
    spec, context = observed[0]
    assert spec.operation == "tutor_worksheet_rows" and spec.enable_thinking is False
    assert spec.thinking_effort == "off" and spec.thinking_budget is None
    assert set(context["response_schema"]["required"]) == {
        "image_matches",
        "approved_rows",
    }
    assert result == {"leaks": not matches, "approved_rows": [2]}


@pytest.mark.parametrize("field", ["approved_rows", "image_matches"])
def test_worksheet_release_rejects_nonempty_prompt_with_stale_output_fields(field):
    from pathlib import Path
    from app.agent_specs.admin_bundle import compile_bundle

    bundle = json.loads(Path("tests/fixtures/mathstage-admin.json").read_text())["bundle"]
    fragment = bundle["files"]["gates/tutoring.leak-judge.json"]["prompt"]["fragments"]["worksheet_rows"]
    fragment["template"] = fragment["template"].replace(field, "old_" + field)
    with pytest.raises(ValueError, match=field):
        compile_bundle(bundle)


def test_parallel_reads_cannot_shadow_a_write_or_response():
    calls = (ReadCall("r1", "math.compute", {}),)
    with pytest.raises(ValueError):
        OrchestratorStep(action="call_tool", tool_id="artifact.create_or_revise", calls=calls)
    with pytest.raises(ValueError):
        OrchestratorStep(action="respond", calls=calls)


def test_unified_check_written_page_accepts_arithmetic_or_responses_and_rejects_empty():
    from app.infrastructure.ai.native_tools import NativeToolValidationError

    tools = declarations(["math.compute", "image.inspect_crop"], worksheet=True)
    names = [t["function"]["name"] for t in tools]
    assert "check_written_page" in names
    assert "check_written_arithmetic" not in names

    # Arithmetic-only works with written[]
    arith = call(
        "check_written_page",
        total=1,
        written=[{"number": 1, "expression": "2+3", "submitted": "5"}],
    )
    assert decode_calls([arith], tools)[0].tool_id == "check_written_page"

    # Non-arithmetic-only works with responses[]
    lang = call(
        "check_written_page",
        total=1,
        responses=[
            {
                "number": 1,
                "task": "Plural of cat",
                "submitted": "cats",
                "verdict": "correct",
                "basis": "regular plural",
            }
        ],
    )
    assert decode_calls([lang], tools)[0].tool_id == "check_written_page"

    # Empty submission (neither written nor responses) raises NativeToolValidationError
    empty = call("check_written_page", total=1)
    with pytest.raises(NativeToolValidationError) as exc_info:
        decode_calls([empty], tools)
    assert exc_info.value.tool_name == "check_written_page"


def test_native_tool_validation_error_retries_with_tool_guidance_and_required_choice(monkeypatch):
    from app.agent_specs.definitions import use_definitions
    from app.application.services.workspace import education_workspace as ws
    from app.infrastructure.ai import components
    from app.infrastructure.ai.native_tools import NativeToolValidationError
    from tests.support.mathstage import _catalog

    seen = []
    valid_batch = ws.ReadBatch(
        decode_calls(
            [
                call(
                    "check_written_page",
                    total=1,
                    responses=[
                        {
                            "number": 1,
                            "task": "Plural of cat",
                            "submitted": "cats",
                            "verdict": "correct",
                            "basis": "ok",
                        }
                    ],
                )
            ],
            declarations(["math.compute"], worksheet=True),
        )
    )

    def fake_invoke(*, spec, user, **kwargs):
        seen.append((spec, user))
        if len(seen) == 1:
            raise NativeToolValidationError("check_written_page", "responses.0.basis: required")
        return valid_batch

    monkeypatch.setattr(components, "invoke_json_component", fake_invoke)
    with use_definitions(_catalog()):
        result = ws.proposal(
            "edu.main-agent",
            {
                "actor_role": "ward",
                "message": "核对",
                "general_tools": ["math.compute", "image.inspect_crop"],
                "worksheet_submission": True,
            },
            images=["data:image/png;base64,AA=="],
        )
    assert result == valid_batch
    assert len(seen) == 2
    retry_spec, retry_user = seen[1]
    assert retry_spec.native_tool_choice == "required"
    retry_text = json.dumps(retry_user, ensure_ascii=False)
    assert "check_written_page" in retry_text
    assert "required_output_fields" not in retry_text


def test_ward_worksheet_submission_hides_duplicate_worksheet_review_skill(monkeypatch):
    from app.agent_specs.definitions import use_definitions
    from app.application.services.workspace import education_workspace as ws
    from tests.support.mathstage import _catalog

    captured = []

    def fake_proposal(unit, payload, images=None):
        captured.append(payload)
        return ws.MainAgentStep(
            action="run_skill",
            skill="edu.homework_tutoring",
            teaching_policy="homework",
            sub_goal="guide",
        )

    monkeypatch.setattr(ws, "proposal", fake_proposal)
    with use_definitions(_catalog()):
        ws.run_main_step(
            content="核对整页作业",
            keys=["page-1"],
            role="ward",
            owner="w",
            tool_results=[],
            preloaded_images=["data:image/png;base64,AA=="],
        )
    assert len(captured) == 1
    skill_ids = [item["id"] for item in captured[0]["skills"]]
    assert "edu.worksheet_review" not in skill_ids
    assert captured[0]["worksheet_submission"] is True


@pytest.mark.parametrize("role,expected", [("ward", ["web_search"]), ("guardian", ["web_search", "web_fetch"])])
def test_fact_check_keeps_read_permissions_and_requires_source_support(role, expected):
    tools = declarations(evaluate_role_policy(role=role).base_tools & {"web.search", "web.fetch"})
    assert [tool["function"]["name"] for tool in tools] == expected
    description = tools[0]["function"]["description"]
    assert "核对来源" in description and "摘要不足" in description
    assert not declarations([])
