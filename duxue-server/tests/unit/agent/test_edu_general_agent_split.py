"""Unit tests for splitting edu.skill-planner (router) and edu.general-agent (general loop)."""

from __future__ import annotations

from app.agent_specs.education_workspace import (
    GeneralTurnReply,
    MainAgentStep,
    SearchStep,
    SkillChoice,
    contracts,
    multi_node_workflows,
)
from app.application.agent_entry.adult_turn import run_adult_composite_turn
from app.application.services.workspace import education_workspace as ws


def test_edu_skill_runner_workflow_and_main_agent_contracts_present():
    from app.agent_specs.education_workspace import GENERAL_AGENT_ALLOWED_TOOLS

    all_contracts = contracts()
    assert "agents/edu.main-agent.json" in all_contracts
    assert "agents/edu.skill-planner.json" not in all_contracts
    assert "agents/edu.general-agent.json" not in all_contracts
    main_doc = all_contracts["agents/edu.main-agent.json"]
    assert main_doc["accepts_images"] is True
    assert set(GENERAL_AGENT_ALLOWED_TOOLS) == {
        "tutoring.web_search",
        "tutoring.inspect_image",
        "tutoring.math",
    }

    flows = multi_node_workflows()
    assert "workflows/edu-skill-runner.json" in flows
    runner = flows["workflows/edu-skill-runner.json"]
    assert runner["entry"] == "edu-skill-runner.main"
    node_ids = [n["id"] for n in runner["nodes"]]
    assert node_ids == [
        "edu-skill-runner.main",
        "edu-skill-runner.read_tool",
        "edu-skill-runner.dispatch_skill",
    ]
    node_refs = {n.get("ref") for n in runner["nodes"] if n.get("kind") == "agent"}
    assert node_refs == {"edu.main-agent"}

    # Historical snapshots lacking agents/edu.main-agent.json keep original contracts.
    legacy_files = {
        k: v
        for k, v in all_contracts.items()
        if k != "agents/edu.main-agent.json"
    }
    legacy_files["agents/edu.skill-planner.json"] = {
        "output_schema": SkillChoice.model_json_schema()
    }
    legacy_contracts = contracts(legacy_files)
    assert "agents/edu.main-agent.json" not in legacy_contracts
    assert "agents/edu.skill-planner.json" in legacy_contracts
    assert "agents/edu.general-agent.json" not in legacy_contracts


def test_general_tool_specs_enforces_role_policy_base_tools_ceiling():
    ids_no_img, specs_no_img = ws.general_tool_specs_for(
        "guardian",
        keys=(),
        configured_tools=[
            "web.search",
            "image.inspect_crop",
            "artifact.create_or_revise",
            "media.generate_image",
        ],
    )
    assert ids_no_img == ["web.search", "web.fetch"]
    assert len(specs_no_img) == 2
    assert specs_no_img[0]["id"] == "web.search"
    assert "image" in specs_no_img[0]["modes"]

    ids_with_img, _ = ws.general_tool_specs_for(
        "guardian",
        keys=("k1",),
        configured_tools=["web.search", "image.inspect_crop", "math.compute"],
    )
    assert ids_with_img == ["web.search", "image.inspect_crop", "math.compute", "web.fetch"]


def test_edu_general_agent_runs_read_tool_and_attaches_inline_media(monkeypatch):
    monkeypatch.setattr(ws, "has_main_agent", lambda: False)
    monkeypatch.setattr(ws, "has_general_agent", lambda: True)
    monkeypatch.setattr(
        ws,
        "choose_skill",
        lambda **_kw: SkillChoice(skill="general", action="run_skill"),
    )

    class FakeSearcher:
        def search(self, args):
            return {
                "status": "found",
                "results": [{"photo_ref": "school_1", "title": "荔林小学正门"}],
            }

        def photo(self, ref):
            assert ref == "school_1"
            return ("https://example.org/lilin", "荔林小学官网", b"fake-jpeg")

    from app.application.tools import registry as core_tools

    from functools import wraps

    @wraps(core_tools.handle_web_search)
    def fake_web_search(args, ctx):
        searcher = FakeSearcher()
        ctx.extras["web_search"] = searcher
        return searcher.search(args)

    monkeypatch.setattr(core_tools, "handle_web_search", fake_web_search)

    calls: list[int] = []

    def fake_general_step(**kwargs):
        results = kwargs.get("tool_results") or []
        calls.append(len(results))
        if not results:
            return GeneralTurnReply(
                action="call_read_tool",
                search=SearchStep(
                    mode="image",
                    query="深圳荔林小学 校园实拍",
                    learning_purpose="查看学校照片",
                ),
            )
        return GeneralTurnReply(
            action="respond",
            answer="已为你找到深圳南山实验教育集团荔林小学的实拍照片：",
        )

    monkeypatch.setattr(ws, "run_general_step", fake_general_step)

    outcome = run_adult_composite_turn(
        role="guardian",
        owner="adult-1",
        thread_id="thread-1",
        message="帮我找一下深圳荔林小学的图片",
        attachments=[],
        previous={},
        invoke_domain=lambda: {"content": "should_not_be_called", "act": "answer"},
    )
    assert calls == [0, 1]
    assert outcome.documents == ()
    assert outcome.reply is not None
    assert "荔林小学" in outcome.reply["content"]
    assert len(outcome.reply["media"]) == 1
    assert outcome.reply["media"][0]["kind"] == "image"
    assert outcome.reply["media"][0]["source_url"] == "https://example.org/lilin"


def test_legacy_snapshot_without_general_agent_falls_back_to_invoke_domain(monkeypatch):
    monkeypatch.setattr(ws, "has_main_agent", lambda: False)
    monkeypatch.setattr(ws, "has_general_agent", lambda: False)
    monkeypatch.setattr(
        ws,
        "choose_skill",
        lambda **_kw: SkillChoice(skill="general", action="run_skill"),
    )
    outcome = run_adult_composite_turn(
        role="guardian",
        owner="adult-1",
        thread_id="thread-1",
        message="你好",
        attachments=[],
        previous={},
        invoke_domain=lambda: {"content": "旧快照兜底回复", "act": "answer"},
    )
    assert outcome.documents == ()
    assert outcome.reply == {"content": "旧快照兜底回复", "act": "answer"}


def test_superseded_workflows_only_hide_skill_planner_when_skill_runner_present():
    from app.agent_specs.education_workspace import superseded_single_node_workflows

    old_multi = superseded_single_node_workflows(
        {"edu-creative-studio", "edu-lesson-pack", "edu-worksheet-grading"}
    )
    assert "edu-skill-planner" not in old_multi
    assert "edu-lesson-author" in old_multi

    with_runner = superseded_single_node_workflows({"edu-skill-runner"})
    assert with_runner == frozenset(
        {"edu-main-agent", "edu-skill-planner", "edu-general-agent"}
    )


def test_run_main_step_and_general_step_pass_uploaded_images(monkeypatch):
    from types import SimpleNamespace

    captured: list[tuple[str, dict, list[str] | None]] = []

    fake_unit = SimpleNamespace(
        tools=["tutoring.web_search", "tutoring.inspect_image", "tutoring.math"],
        output_schema=MainAgentStep.model_json_schema(),
    )
    monkeypatch.setattr(
        ws,
        "load_definitions",
        lambda: SimpleNamespace(
            units={"edu.main-agent": fake_unit, "edu.general-agent": fake_unit}
        ),
    )
    monkeypatch.setattr(
        ws,
        "_image",
        lambda owner, key: f"data:image/jpeg;base64,fake-{owner}-{key}",
    )

    def fake_proposal(unit, payload, images=None):
        captured.append((unit, payload, images))
        if unit == "edu.main-agent":
            return MainAgentStep(action="respond", answer="看到了题目图片")
        return GeneralTurnReply(action="respond", answer="旧快照也看到了图片")

    monkeypatch.setattr(ws, "proposal", fake_proposal)

    main_res = ws.run_main_step(
        content="提取图里的题目",
        keys=["guardian/u1/img1.jpg"],
        owner="u1",
        role="guardian",
    )
    assert main_res.action == "respond"
    assert captured[0][0] == "edu.main-agent"
    assert captured[0][2] == ["data:image/jpeg;base64,fake-u1-guardian/u1/img1.jpg"]

    gen_res = ws.run_general_step(
        content="看看这张图",
        keys=["guardian/u1/img2.jpg"],
        owner="u1",
        role="guardian",
    )
    assert gen_res.action == "respond"
    assert captured[1][0] == "edu.general-agent"
    assert captured[1][2] == ["data:image/jpeg;base64,fake-u1-guardian/u1/img2.jpg"]


def test_edu_main_agent_runs_read_tool_and_dispatches_creative_studio(monkeypatch):
    monkeypatch.setattr(ws, "has_main_agent", lambda: True)

    calls: list[dict] = []

    def fake_main_step(**kwargs):
        calls.append(kwargs)
        if not kwargs.get("completed_steps"):
            return MainAgentStep(
                action="run_skill",
                skill="edu.creative_studio",
                sub_goal="提取图片里的题目（去除作答）整理成可导出 PDF 文档",
            )
        return MainAgentStep(
            action="respond",
            finish_reason="all_done",
            answer="已为你整理题目文档，可直接点击导出 PDF。",
        )

    monkeypatch.setattr(ws, "run_main_step", fake_main_step)
    fake_blocks = [{"kind": "markdown", "heading": "第1题", "text": "计算 1+1"}]
    fake_doc = ws.Document(
        kind="creative_work",
        title="图片题目整理",
        blocks=fake_blocks,
        verified_items=(
            ws.evidence_digest(
                {
                    "title": "图片题目整理",
                    "blocks": fake_blocks,
                    "instruction": "提取图片里的题目（去除作答）整理成可导出 PDF 文档",
                }
            ),
        ),
        instruction="提取图片里的题目（去除作答）整理成可导出 PDF 文档",
    )
    monkeypatch.setattr(ws, "build_document", lambda **_kw: fake_doc)
    monkeypatch.setattr(ws, "delivery_summary", lambda doc: f"已生成《{doc.title}》")

    outcome = run_adult_composite_turn(
        role="guardian",
        owner="adult-1",
        thread_id="thread-1",
        message="帮我把这个图片的题目提取到1个pdf里面，只要题目不要作答",
        attachments=["guardian/adult-1/q.jpg"],
        previous={},
        invoke_domain=lambda: {"content": "unused", "act": "answer"},
    )
    assert len(calls) == 2
    assert calls[0]["owner"] == "adult-1"
    assert calls[0]["keys"] == ["guardian/adult-1/q.jpg"]
    assert len(outcome.documents) == 1
    assert outcome.documents[0].title == "图片题目整理"
    assert outcome.completed_skills == ("edu.creative_studio",)


def test_homework_turn_has_no_nested_command_and_friendly_fallback():
    from app.application.tools.registry import build_default_registries
    from app.application.services.tutoring.tutor_turn import fallback_text

    tools, skills = build_default_registries()
    assert tools.get_spec("tutoring.run_homework_turn") is None
    assert "tutoring.run_homework_turn" not in skills.get("edu.homework_tutoring").tools
    msg = fallback_text("model_time_budget_exhausted")
    assert "超时" in msg
    assert "3～5 道题" in msg


def test_resolve_effective_teaching_policy_is_code_deterministic():
    from app.application.agent_entry.role_policy import resolve_effective_teaching_policy

    for adult_role in ("guardian", "teacher", "coach", "admin"):
        assert resolve_effective_teaching_policy(adult_role, "homework") is None
        assert resolve_effective_teaching_policy(adult_role, "pronunciation") is None
        assert resolve_effective_teaching_policy(adult_role, "standard") is None
        assert resolve_effective_teaching_policy(adult_role, None) is None

    assert resolve_effective_teaching_policy("ward", "homework") == "homework"
    assert resolve_effective_teaching_policy("ward", "pronunciation") == "pronunciation"
    assert resolve_effective_teaching_policy("ward", "standard") == "standard"
    # Ward missing or unknown policy fails closed to homework.
    assert resolve_effective_teaching_policy("ward", None) == "homework"
    assert resolve_effective_teaching_policy("ward", "unknown") == "homework"


def test_run_main_step_role_isolation_and_ward_homework_hard_lock(monkeypatch):
    from types import SimpleNamespace

    captured: list[tuple[dict, list[str] | None]] = []
    fake_unit = SimpleNamespace(
        tools=["tutoring.web_search", "tutoring.inspect_image", "tutoring.math"],
        output_schema=MainAgentStep.model_json_schema(),
    )
    monkeypatch.setattr(
        ws,
        "load_definitions",
        lambda: SimpleNamespace(units={"edu.main-agent": fake_unit}),
    )
    monkeypatch.setattr(
        ws,
        "_image",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not call guardian _image")),
    )

    queued: list[MainAgentStep] = [
        # 1. Guardian: LLM mistakenly outputs teaching_policy="homework" -> stripped to None.
        MainAgentStep(action="respond", answer="这道题答案是 42", teaching_policy="homework"),
        # 2. Ward homework: LLM tries to respond directly -> hard-locked to edu.homework_tutoring.
        MainAgentStep(action="respond", answer="答案是 42", teaching_policy="homework", problem_complexity="complex"),
        # 3. Ward standard: pure concept question -> allowed to respond directly.
        MainAgentStep(action="respond", answer="天空呈蓝色是因为瑞利散射。", teaching_policy="standard"),
    ]

    def fake_proposal(unit, payload, images=None):
        assert unit == "edu.main-agent"
        captured.append((payload, images))
        return queued.pop(0)

    monkeypatch.setattr(ws, "proposal", fake_proposal)

    g_res = ws.run_main_step(content="这道题怎么做", keys=[], owner="g1", role="guardian")
    assert g_res.action == "respond"
    assert g_res.teaching_policy is None
    assert g_res.answer == "这道题答案是 42"
    assert captured[0][0]["actor_role"] == "guardian"
    assert "ward_policy_instruction" not in captured[0][0]
    assert "ward_response_contract" not in captured[0][0]

    w_hw = ws.run_main_step(
        content="这道数学题选什么",
        keys=["ward/w1/hw.jpg"],
        owner="w1",
        role="ward",
        preloaded_images=["data:image/jpeg;base64,ward-img"],
    )
    assert w_hw.action == "run_skill"
    assert w_hw.skill == "edu.homework_tutoring"
    assert w_hw.teaching_policy == "homework"
    assert w_hw.answer is None
    assert w_hw.problem_complexity == "complex"
    assert captured[1][0]["actor_role"] == "ward"
    assert "ward_policy_instruction" in captured[1][0]
    assert "家长端" in captured[1][0]["ward_policy_instruction"]
    assert "教师端" in captured[1][0]["ward_policy_instruction"]
    assert captured[1][0]["ward_response_contract"]["required"] == ["teaching_policy", "action"]
    assert captured[1][1] == ["data:image/jpeg;base64,ward-img"]

    w_std = ws.run_main_step(content="天空为什么是蓝色的？", keys=[], owner="w1", role="ward")
    assert w_std.action == "respond"
    assert w_std.teaching_policy == "standard"
    assert "瑞利散射" in w_std.answer


def test_validate_output_edu_main_agent_accepts_teaching_policy_on_legacy_schema():
    from types import SimpleNamespace

    from app.agent_specs.contracts import validate_output

    legacy_schema = MainAgentStep.model_json_schema()
    legacy_schema["properties"].pop("teaching_policy", None)
    unit = SimpleNamespace(
        id="edu.main-agent",
        output_schema=legacy_schema,
    )
    payload = {
        "action": "run_skill",
        "skill": "edu.homework_tutoring",
        "source_image_refs": [0],
        "teaching_policy": "homework",
    }
    validate_output(unit, payload)
    assert payload["source_image_refs"] == []
    parsed = MainAgentStep.model_validate(payload)
    assert parsed.teaching_policy == "homework"
    assert parsed.source_image_refs == []


def test_image_review_allows_multiple_subitems_under_same_section_label_and_rejects_true_duplicates():
    import json
    import pytest

    from app.application.services.tutoring.image_review import (
        ImageReview,
        ImageReviewProtocolError,
        reconcile_calculations,
    )
    from app.application.services.tutoring.tutor_turn import fallback_text

    ref = "img_34da53a0d24a425cb2ccc0f8"
    report = ImageReview.model_validate({
        "conclusion": "some_incorrect",
        "scope": "all_visible",
        "coverage": "complete",
        "expected_count": 3,
        "arithmetic_rows": {
            ref: [
                ["1(1)", "96÷3", "32"],
                ["1(1)", "48÷3", "36"],
                ["1(1)", "2400÷8", "25"],
            ],
        },
        "questions": [],
    })
    reconciled = reconcile_calculations(report)
    assert reconciled.supported_conclusion() is reconciled
    assert [q.verdict for q in reconciled.questions] == ["correct", "incorrect", "incorrect"]

    dup = ImageReview.model_validate({
        "conclusion": "all_correct",
        "scope": "all_visible",
        "coverage": "complete",
        "arithmetic_rows": {
            ref: [
                ["1(1)", "96÷3", "32"],
                ["1(1)", "96÷3", "32"],
            ],
        },
        "questions": [],
    })
    with pytest.raises(ImageReviewProtocolError) as exc_info:
        dup.supported_conclusion()
    fb = json.loads(exc_info.value.feedback())
    assert fb["error_code"] == "duplicate_image_review_question"
    assert fb["location"] == "1(1)"
    assert fb.get("hint")

    proto_msg = fallback_text("image_review_protocol_error")
    assert "完整性检查" in proto_msg
    assert "哪几道题" in proto_msg



def test_ward_read_tool_loop_uses_shared_executor_and_stops_repeating(monkeypatch):
    from app.application.agent_entry.ward_turn import plan_ward_turn
    from app.application.tools import registry as core_tools

    from functools import wraps

    seen = []
    @wraps(core_tools.handle_web_search)
    def search(args, ctx):
        assert ctx.actor_role == "ward"
        seen.append(args["query"])
        return {"status": "ok", "sources": [{"title": "月球"}]}

    def plan(**kw):
        if kw.get("tool_results"):
            assert kw["tool_results"][-1]["data"]["sources"][0]["title"] == "月球"
        return MainAgentStep(action="call_read_tool", teaching_policy="standard",
                             search={"query": "月球", "learning_purpose": "探索"})

    monkeypatch.setattr(core_tools, "handle_web_search", search)
    monkeypatch.setattr(ws, "run_main_step", plan)
    step = plan_ward_turn(owner="ward", content="月球", keys=[], previous={}, preloaded_images=[])
    assert step.action == "respond" and seen == ["月球"]


def test_invalid_locked_skill_rejected_before_model(monkeypatch):
    import pytest
    from types import SimpleNamespace
    unit = SimpleNamespace(tools=[], output_schema=MainAgentStep.model_json_schema())
    monkeypatch.setattr(ws, "load_definitions", lambda: SimpleNamespace(units={"edu.main-agent": unit}))
    monkeypatch.setattr(ws, "proposal", lambda *a, **kw: pytest.fail("must reject before calling model"))
    with pytest.raises(PermissionError):
        ws.run_main_step(content="观察", role="ward", owner="w", locked_skill="edu.lesson_pack")


def test_ward_crop_direct_reply_fails_closed(monkeypatch):
    from app.application.services.tutoring import direct_reply
    for verdict in [None, {"leaks": False}, {"leaks": True}, {"leaks": False, "answer_protected": True}]:
        monkeypatch.setattr(direct_reply, "_check_text_leak", lambda *args, result=verdict: result)
        assert not direct_reply.allow_cropped_reply("候选", "问题", ["image"], ["key"])
