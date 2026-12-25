"""Verify current code-owned topology and historical Admin migrations."""

import copy
import json
from pathlib import Path

import pytest

from tests.support.mathstage import previous_mathstage_record

from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.catalog import AgentSpec
from app.agent_specs.mathstage import FLOW, validate_safety


def snapshot():
    return json.loads(
        (Path(__file__).parents[2] / "fixtures/mathstage-admin.json").read_text()
    )


def test_admin_export_compiles_with_real_courseware_workflow():
    record = snapshot()
    compiled = compile_bundle(record["bundle"])
    assert compiled.digest == record["digest"]
    spec = compiled.catalog.workflow_catalog.spec(FLOW)
    assert spec.node("sandbox").ref == "media.script_sandbox_prerun"
    assert spec.node("review").ref == "courseware.review"
    assert spec.limits["model_calls"] == 8


@pytest.mark.parametrize("workflow,budget,allowed", [(FLOW, 8, True), (FLOW, 9, False), ("other", 5, False)])
def test_only_mathstage_can_use_eight_model_calls(workflow, budget, allowed):
    doc = {
        "id": workflow, "kind": "workflow", "version": "test", "handler": workflow,
        "entry": f"{workflow}.step",
        "nodes": [{"id": f"{workflow}.step", "kind": "action", "handler_id": "test"}],
        "edges": [{"from": "START", "to": f"{workflow}.step"},
                  {"from": f"{workflow}.step", "to": "END"}],
        "limits": {"model_calls": budget},
    }
    if allowed:
        assert AgentSpec.model_validate(doc).limits["model_calls"] == budget
    else:
        with pytest.raises(ValueError, match="unsafe limit"):
            AgentSpec.model_validate(doc)


@pytest.mark.parametrize("target", ["sandbox", "review"])
def test_admin_cannot_remove_mandatory_gate(target):
    record = snapshot()
    doc = copy.deepcopy(record["bundle"]["files"][f"workflows/{FLOW}.json"])
    doc["nodes"] = [n for n in doc["nodes"] if n["id"] != f"{FLOW}.{target}"]
    with pytest.raises(ValueError):
        validate_safety(doc)


def test_admin_cannot_route_to_publish_without_review():
    record = snapshot()
    doc = copy.deepcopy(record["bundle"]["files"][f"workflows/{FLOW}.json"])
    doc["edges"].append(
        {
            "from": f"{FLOW}.sandbox",
            "to": f"{FLOW}.publish",
            "condition_id": "sandbox_passed",
        }
    )
    with pytest.raises(ValueError):
        validate_safety(doc)


@pytest.mark.parametrize(
    "environment,database",
    [
        ("production", "duxue-prod"),
        ("test", "duxue-prod"),
        ("development", "duxue-test"),
    ],
)
def test_live_qa_account_creation_refuses_other_environments(environment, database):
    from scripts.prepare_mathstage_test_login import require_test_target

    with pytest.raises(ValueError):
        require_test_target(environment, database)


def test_v2_visual_judge_cannot_silently_drop_image_input():
    from app.agent_specs.admin_bundle import contract_compatibility

    record = snapshot()
    bundle = copy.deepcopy(record["bundle"])
    judge = bundle["files"]["gates/courseware.review.json"]
    assert judge["input_contract"] == "courseware.review.input.v2"
    judge["accepts_images"] = False
    bundle["compatibility"] = contract_compatibility(bundle["files"])
    with pytest.raises(ValueError):
        compile_bundle(bundle)


def test_action_plan_upgrade_preserves_legacy_bundle_and_rejects_empty_v3_plan():
    from pydantic import ValidationError

    from app.agent_specs.mathstage import PLAN, ActionCoursewarePlan
    from scripts.upgrade_mathstage import upgrade_learning_actions

    original = previous_mathstage_record()
    revised = upgrade_learning_actions(original)
    assert compile_bundle(original["bundle"]).digest == original["digest"]
    assert compile_bundle(revised["bundle"]).digest == revised["digest"]
    assert upgrade_learning_actions(revised)["digest"] == revised["digest"]
    spec = revised["bundle"]["files"]["agents/courseware.plan.json"]
    assert spec["output_contract"] == PLAN + ".output.v3"
    with pytest.raises(ValidationError):
        ActionCoursewarePlan.model_validate({"learning_actions": []})


def test_classify_failure_reason_maps_revision_contract_errors_to_model_output_invalid():
    from app.application.tools.workflows.courseware.mentor_courseware_orchestrator import (
        _classify_failure_reason,
    )
    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareInvariantViolationError,
    )

    for code in (
        "html_patch_failed",
        "html_revision_empty",
        "html_revision_unchanged",
        "scene_spec_invalid",
    ):
        assert (
            _classify_failure_reason(CoursewareInvariantViolationError(code, "detail"))
            == "model_output_invalid"
        )


def test_upgrade_mathstage_prompts_align_with_v2_native_web_and_revise_full_html():
    from app.agent_specs.mathstage import AUTHOR, PLAN, REVISE
    from scripts.upgrade_mathstage import PROMPTS

    assert "board-v1" not in PROMPTS[PLAN]
    assert "优先直接填 `scene_spec`" not in PROMPTS[AUTHOR]
    assert "网格线显隐" in PROMPTS[AUTHOR]
    assert "跨多处联动重构" in PROMPTS[REVISE]
    assert "严禁不同补丁的 `search` 区间重叠" in PROMPTS[REVISE]


def test_upgrade_mathstage_plan_contract_matches_prompt_and_fast_path_guard(monkeypatch):
    import json
    import re

    from jsonschema import validate

    from app.agent_specs.mathstage import AUTHOR, PLAN, REVISE
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter
    from app.infrastructure.media.html_sandbox import primitive_docs_for
    from scripts.upgrade_mathstage import upgrade

    upgraded = upgrade(previous_mathstage_record())
    compile_bundle(upgraded["bundle"])

    plan_doc = upgraded["bundle"]["files"][f"agents/{PLAN}.json"]
    author_doc = upgraded["bundle"]["files"][f"agents/{AUTHOR}.json"]
    revise_doc = upgraded["bundle"]["files"][f"agents/{REVISE}.json"]

    assert plan_doc["output_contract"] == f"{PLAN}.output.v1"
    assert "learning_actions" not in plan_doc["output_schema"]["properties"]
    assert "board-v1" not in plan_doc["output_schema"]["properties"]["recommended_primitives"]["items"]["enum"]
    assert "scene_spec" not in author_doc["output_schema"]["properties"]
    assert "scene_spec" not in revise_doc["output_schema"]["properties"]

    # Prompt example JSON must satisfy the upgraded output_schema.
    match = re.search(r"示例：(\{.*\})", plan_doc["prompt"]["template"])
    assert match is not None
    validate(instance=json.loads(match.group(1)), schema=plan_doc["output_schema"])

    # Fast-path guard: only pure arith (optionally with katex) takes standard fast path.
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="23×14", summary_answer="322"
    )
    adapter = ModelDirectorAdapter()
    for resp, expected_complexity in [
        ({"recommended_primitives": ["arith"], "complexity": "standard"}, "standard"),
        ({"recommended_primitives": ["arith", "katex"], "complexity": "standard"}, "standard"),
        ({"recommended_primitives": ["arith", "physics"], "complexity": "standard"}, "complex"),
        ({"recommended_primitives": ["katex"], "complexity": "standard"}, "complex"),
    ]:
        monkeypatch.setattr(
            "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
            lambda resp=resp, **kw: resp,
        )
        monkeypatch.setattr(
            "app.agent_specs.definitions.load_definitions",
            lambda: compile_bundle(upgraded["bundle"]).catalog,
        )
        intent = adapter.plan_primitives(prompt_text="竖式", baseline=baseline)
        assert intent.complexity == expected_complexity

    physics_doc = primitive_docs_for(["physics"])[0]["usage"]
    assert "无需额外声明 `reactive`" in physics_doc


def test_plan_primitives_falls_back_to_complex_even_on_legacy_v3_contract_error(
    monkeypatch,
):
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai.errors import ModelGatewayError
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter
    from scripts.upgrade_mathstage import upgrade_learning_actions

    legacy_v3 = upgrade_learning_actions(previous_mathstage_record())
    monkeypatch.setattr(
        "app.agent_specs.definitions.load_definitions",
        lambda: compile_bundle(legacy_v3["bundle"]).catalog,
    )

    def _boom(**kw):
        raise ModelGatewayError("schema mismatch", outcome="contract_error")

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _boom,
    )
    baseline = VerificationBaseline.create(
        confidence="low", stem_text="平行金属板复合场", summary_answer="物理压轴题"
    )
    intent = ModelDirectorAdapter().plan_primitives(
        prompt_text="制作解答该题的课件", baseline=baseline
    )
    assert intent.primitives == ()
    assert intent.complexity == "complex"


def test_missing_problem_context_not_bypassed_by_apology_final_answer():
    from types import SimpleNamespace

    from app.infrastructure.persistence.mentor_baseline_cache import (
        build_baseline_from_solution,
    )

    verified = SimpleNamespace(
        confidence="low",
        approaches=[],
        scoring_points=[],
        final_answers={"main": "无法作答：题面缺失，请补充完整试题"},
        stem=SimpleNamespace(
            raw_text="制作解答该题的课件",
            subject="待确认",
            needs_student_confirmation=True,
            subproblems=[],
        ),
    )
    baseline = build_baseline_from_solution(prompt_text="制作解答该题的课件", verified=verified)
    assert baseline.missing_problem_context is True


def test_director_honesty_notice_and_judge_attaches_source_images(monkeypatch):
    import json

    from app.application.ports.mentor_courseware import DirectorDraftResult
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai.mentor_courseware_adapters import (
        ModelDirectorAdapter,
        ModelPedagogicalJudgeAdapter,
    )

    captured: list[dict] = []

    def _fake_call(**kw):
        captured.append(kw)
        if kw["component"] == "courseware.author":
            return {
                "change_summary": "demo",
                "methodology_key": "k",
                "runtime_libs": [],
                "fallback_summary": "summary",
                "html_document": "<!doctype html><html><body>demo</body></html>",
            }
        return {"passed": True, "critique": "", "issues": []}

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _fake_call,
    )
    baseline = VerificationBaseline.create(
        confidence="low", stem_text="复合场物理题", summary_answer="待核验"
    )
    ModelDirectorAdapter().draft_initial(prompt_text="做课件", baseline=baseline)
    author_payload = json.loads(captured[0]["user"])
    assert "baseline_honesty_notice" in author_payload

    draft = DirectorDraftResult(
        change_summary="demo",
        methodology_key="k",
        steps=(),
        html_document="<!doctype html><html><body>demo</body></html>",
    )
    ModelPedagogicalJudgeAdapter().review(
        prompt_text="做课件",
        baseline=baseline,
        draft=draft,
        screenshot_data_url="data:image/jpeg;base64,SCREENSHOT",
        source_image_urls=("data:image/png;base64,ORIGIN",),
    )
    review_user = captured[1]["user"]
    assert isinstance(review_user, list)
    assert len(review_user) == 3
    assert review_user[1]["image_url"]["url"] == "data:image/png;base64,ORIGIN"
    assert review_user[2]["image_url"]["url"] == "data:image/jpeg;base64,SCREENSHOT"
    assert "attached_images_note" in json.loads(review_user[0]["text"])


def test_sandbox_rejects_stepper_only_ppt_when_direct_interaction_required():
    from app.infrastructure.media.html_sandbox import prerun_html_sandbox

    stepper_only_html = """<!doctype html><html><body>
      <div id="step">第 0 / 2 步</div>
      <button id="prev">上一步</button>
      <button id="next" onclick="document.getElementById('step').textContent='第 1 / 2 步'">下一步</button>
      <button id="reset">重置</button>
    </body></html>"""
    res_fail = prerun_html_sandbox(
        stepper_only_html,
        guardian_view=True,
        capture_screenshot=False,
        require_direct_interaction=True,
    )
    assert res_fail.passed is False
    assert any("缺少直接操纵交互控件" in err for err in res_fail.errors)

    interactive_html = """<!doctype html><html><body>
      <input id="sl" type="range" min="1" max="10" value="2"
             oninput="document.getElementById('out').textContent='当前数值：' + this.value" />
      <div id="out">当前数值：2</div>
    </body></html>"""
    res_ok = prerun_html_sandbox(
        interactive_html,
        guardian_view=True,
        capture_screenshot=False,
        require_direct_interaction=True,
    )
    assert res_ok.passed is True


def test_problem_solving_invoke_once_records_failure_audit(monkeypatch):
    from types import SimpleNamespace

    from app.application.ports.problem_solving import QwenProblemSolverGateway

    audits: list[dict] = []
    monkeypatch.setattr(
        "app.infrastructure.observability.telemetry.record_llm_failure_audit",
        lambda **kw: audits.append(kw),
    )

    def _timeout(**kw):
        raise TimeoutError("read timed out")

    monkeypatch.setattr(
        "app.infrastructure.ai.components.invoke_agent_component",
        _timeout,
    )
    spec = SimpleNamespace(component_id="tutoring.blueprint-planner")
    res = QwenProblemSolverGateway()._invoke_once(
        spec=spec, user="hi", retry_on_timeout=False
    )
    assert res is None
    assert len(audits) == 1
    assert audits[0]["operation"] == "tutoring.blueprint-planner"
    assert audits[0]["outcome"] == "timeout"


def test_revise_preserves_runtime_libs_when_model_omits_field(monkeypatch):
    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareVersion,
        VerificationBaseline,
    )
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter

    def _fake_revise(**kw):
        return {
            "change_summary": "fix svg",
            "methodology_key": "k",
            "requires_reverify": False,
            "is_visual_only": True,
            "fallback_summary": "summary",
            "patches": [],
            "html_document": "<!doctype html><html><body><div>updated svg</div></body></html>",
        }

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _fake_revise,
    )
    current = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash="h",
        change_summary="init",
        verification_status="verified",
        steps=(),
        html_document="<!doctype html><html><body><div>old</div></body></html>",
        runtime_libs=("katex",),
        fallback_summary="summary",
        methodology_key="k",
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="题干", summary_answer="答案"
    )
    draft = ModelDirectorAdapter().draft_revision(
        current_version=current,
        baseline=baseline,
        instruction="修复图形",
    )
    assert draft.runtime_libs == ("katex",)


def test_director_initial_and_revision_attach_source_images(monkeypatch):
    import json

    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareVersion,
        VerificationBaseline,
    )
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter

    captured: list[dict] = []

    def _fake_call(**kw):
        captured.append(kw)
        if kw["component"] == "courseware.author":
            return {
                "change_summary": "init",
                "methodology_key": "k",
                "runtime_libs": ["katex"],
                "fallback_summary": "summary",
                "html_document": "<!doctype html><html><body><div>init</div></body></html>",
            }
        return {
            "change_summary": "fix",
            "methodology_key": "k",
            "requires_reverify": False,
            "is_visual_only": True,
            "runtime_libs": ["katex"],
            "fallback_summary": "summary",
            "patches": [],
            "html_document": "<!doctype html><html><body><div>fixed</div></body></html>",
        }

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _fake_call,
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="题干", summary_answer="(1) L=4h"
    )
    adapter = ModelDirectorAdapter()
    adapter.draft_initial(
        prompt_text="做课件",
        baseline=baseline,
        source_image_urls=("data:image/png;base64,ORIGIN1",),
    )
    init_user = captured[0]["user"]
    assert isinstance(init_user, list)
    assert init_user[1]["image_url"]["url"] == "data:image/png;base64,ORIGIN1"
    assert "source_images_note" in json.loads(init_user[0]["text"])

    current = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash=baseline.baseline_hash,
        change_summary="init",
        verification_status="verified",
        steps=(),
        html_document="<!doctype html><html><body><div>init</div></body></html>",
        runtime_libs=("katex",),
        fallback_summary="summary",
        methodology_key="k",
    )
    adapter.draft_revision(
        current_version=current,
        baseline=baseline,
        instruction="修正几何角度",
        source_image_urls=("data:image/png;base64,ORIGIN1",),
    )
    rev_user = captured[1]["user"]
    assert isinstance(rev_user, list)
    assert rev_user[1]["image_url"]["url"] == "data:image/png;base64,ORIGIN1"
    assert "source_images_note" in json.loads(rev_user[0]["text"])


def test_revise_retries_on_noop_patch_and_preserves_source_images(monkeypatch):
    import json

    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareVersion,
        VerificationBaseline,
    )
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter

    calls: list[dict] = []

    def _fake_revise(**kw):
        calls.append(kw)
        if len(calls) == 1:
            return {
                "change_summary": "noop",
                "methodology_key": "k",
                "requires_reverify": False,
                "is_visual_only": False,
                "runtime_libs": ["katex"],
                "fallback_summary": "summary",
                "patches": [{"search": "<div>old</div>", "replace": "<div>old</div>"}],
                "html_document": "",
            }
        return {
            "change_summary": "real fix",
            "methodology_key": "k",
            "requires_reverify": False,
            "is_visual_only": False,
            "runtime_libs": ["katex"],
            "fallback_summary": "summary",
            "patches": [],
            "html_document": "<!doctype html><html><body><div>fixed</div></body></html>",
        }

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _fake_revise,
    )
    current = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash="h",
        change_summary="init",
        verification_status="verified",
        steps=(),
        html_document="<!doctype html><html><body><div>old</div></body></html>",
        runtime_libs=("katex",),
        fallback_summary="summary",
        methodology_key="k",
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="题干", summary_answer="答案"
    )
    draft = ModelDirectorAdapter().draft_revision(
        current_version=current,
        baseline=baseline,
        instruction="修复语法错误",
        source_image_urls=("data:image/png;base64,IMG1",),
    )
    assert len(calls) == 2
    assert "<div>fixed</div>" in draft.html_document
    retry_user = calls[1]["user"]
    assert isinstance(retry_user, list)
    assert retry_user[1]["image_url"]["url"] == "data:image/png;base64,IMG1"
    assert "search 与 replace 相同" in json.loads(retry_user[0]["text"])["patch_fallback_note"]


def test_revise_retains_referenced_katex_even_when_model_returns_empty_runtime_libs(
    monkeypatch,
):
    from app.contexts.tutoring.domain.mentor_courseware import (
        CoursewareVersion,
        VerificationBaseline,
    )
    from app.infrastructure.ai.mentor_courseware_adapters import ModelDirectorAdapter

    def _fake_revise(**kw):
        return {
            "change_summary": "fix formula",
            "methodology_key": "k",
            "requires_reverify": False,
            "is_visual_only": True,
            "runtime_libs": [],
            "fallback_summary": "summary",
            "patches": [],
            "html_document": "<!doctype html><html><body><div id='f'></div><script>renderMathInElement(document.body);</script></body></html>",
        }

    monkeypatch.setattr(
        "app.infrastructure.ai.mentor_courseware_adapters._call_chat_json",
        _fake_revise,
    )
    current = CoursewareVersion(
        version_no=1,
        parent_version_no=None,
        baseline_hash="h",
        change_summary="init",
        verification_status="verified",
        steps=(),
        html_document="<!doctype html><html><body><div>old</div></body></html>",
        runtime_libs=("katex",),
        fallback_summary="summary",
        methodology_key="k",
    )
    baseline = VerificationBaseline.create(
        confidence="high", stem_text="题干", summary_answer="答案"
    )
    draft = ModelDirectorAdapter().draft_revision(
        current_version=current,
        baseline=baseline,
        instruction="修复公式",
    )
    assert draft.runtime_libs == ("katex",)


def test_validate_output_normalizes_int_source_image_refs_for_main_agent():
    from types import SimpleNamespace

    from app.agent_specs.contracts import validate_output
    from app.agent_specs.education_workspace import MainAgentStep

    unit = SimpleNamespace(
        id="edu.main-agent",
        kind="agent",
        provider_output_schema=None,
        output_schema=MainAgentStep.model_json_schema(),
        verdict_schema=None,
    )
    payload = {
        "action": "run_skill",
        "skill": "edu.creative_studio",
        "intermediate_only": False,
        "sub_goal": "从上传图片中提取全部题目",
        "source_image_refs": [0, " hist_img_1 "],
    }
    validate_output(unit, payload)
    assert payload["source_image_refs"] == ["hist_img_1"]


def test_sandbox_repair_preserves_initial_short_title():
    from app.application.ports.mentor_courseware import HtmlSandboxCheckResult
    from tests.unit.tutoring.test_html_courseware_gates import _draft, _setup

    cid, repo, _, _, director, _, renderer, _, orch = _setup()
    title = "第16题 · 递推化等差与错位相减"
    director.draft_initial.return_value = _draft("<h1>bad</h1>", short_title=title)
    director.draft_revision.return_value = _draft("<h1>fixed</h1>", short_title="")
    renderer.verify_html_stage.side_effect = [
        HtmlSandboxCheckResult(False, errors=("JS 语法错",)),
        HtmlSandboxCheckResult(True),
    ]
    orch.run_initial(cid)
    assert director.draft_revision.call_count == 1
    assert repo.get(cid).title == title


def test_lightweight_interaction_plan_reaches_author(monkeypatch):
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai import mentor_courseware_adapters as adapters
    from scripts.upgrade_mathstage import upgrade_interactions

    record = upgrade_interactions(previous_mathstage_record())
    catalog = compile_bundle(record["bundle"]).catalog
    monkeypatch.setattr("app.agent_specs.definitions.load_definitions", lambda: catalog)
    intent = {"composition": "single_stage", "stages": [
        {"mode": "hotspot_explorer", "goal": "选取细胞器并观察功能"}
    ]}
    calls = []

    def generate(**kw):
        calls.append(json.loads(kw["user"]))
        if kw["component"] == "courseware.plan":
            return dict(intent, recommended_primitives=[], complexity="complex")
        return {"change_summary": "细胞", "html_document": "<html><body>细胞</body></html>"}

    monkeypatch.setattr(adapters, "_call_chat_json", generate)
    director = adapters.ModelDirectorAdapter()
    baseline = VerificationBaseline.create(confidence="low", stem_text="细胞", summary_answer="示意")
    plan = director.plan_primitives(prompt_text="观察", baseline=baseline)
    assert plan.interaction == intent
    director.draft_initial(prompt_text="观察", baseline=baseline, interaction_plan=plan.interaction,
                           compact_mode=True)
    assert calls[-1]["interaction_plan"] == intent
    assert "播放器" not in calls[-1]["interaction_guidelines"]
    director.draft_initial(prompt_text="观察", baseline=baseline, compact_mode=True)
    assert "播放器" not in calls[-1]["interaction_guidelines"]
    assert "时间轴滑块" not in calls[-1]["interaction_guidelines"]
    assert "基础控制栏" not in calls[-1]["compact_constraints"]


@pytest.mark.parametrize("effect,valid", [
    ("out.textContent='细胞核'", True), ("", False), ("this.textContent='已点'", False),
])
def test_native_hotspot_needs_independent_visible_feedback(effect, valid):
    from app.infrastructure.media.html_sandbox import prerun_html_sandbox

    html = f"""<!doctype html><html><body data-dx-path='[{{"click":"pick","output":"out"}}]'>
      <h2>观察细胞结构并选择细胞器查看功能说明</h2><button id="pick" onclick="{effect}">选择</button><div id="out">待选</div></body></html>"""
    result = prerun_html_sandbox(html, capture_screenshot=False, require_direct_interaction=True)
    assert result.passed is valid, result.errors
    if valid:
        assert result.interactions_tested >= 1


def test_interaction_context_survives_compact_repair_and_review():
    from app.application.ports.mentor_courseware import (
        CoursewareIntent,
        HtmlSandboxCheckResult,
    )
    from app.infrastructure.ai.errors import ModelGatewayError
    from tests.unit.tutoring.test_html_courseware_gates import _draft, _setup

    cid, _, _, _, director, judge, renderer, _, orch = _setup()
    intent = {"composition": "continuous_scene", "stages": [
        {"mode": "direct_action", "goal": goal} for goal in ["上船", "标记", "离船", "加石", "对比"]
    ]}
    director.plan_primitives.return_value = CoursewareIntent((), "complex", intent)
    director.draft_initial.side_effect = [
        ModelGatewayError("truncated", outcome="length_truncated"), _draft("<h1>bad</h1>")
    ]
    renderer.verify_html_stage.side_effect = [
        HtmlSandboxCheckResult(False, errors=("操作无效",)),
        HtmlSandboxCheckResult(True, stage_checks=({"click": "mark", "after": "已标记"},)),
    ]
    orch.run_initial(cid)
    assert director.draft_initial.call_count == 2
    assert director.draft_initial.call_args.kwargs["compact_mode"]
    for call in [*director.draft_initial.call_args_list, director.draft_revision.call_args,
                 judge.review.call_args]:
        assert call.kwargs["interaction_plan"] == intent
    assert judge.review.call_args.kwargs["stage_checks"][0]["click"] == "mark"


def test_v4_contract_is_opt_in_and_does_not_accept_dom_bindings():
    from app.agent_specs.contracts import validate_output
    from scripts.upgrade_mathstage import upgrade_interactions

    original = previous_mathstage_record()
    upgraded = upgrade_interactions(original)
    assert upgrade_interactions(upgraded)["digest"] == upgraded["digest"]
    assert original == previous_mathstage_record()
    unit = compile_bundle(upgraded["bundle"]).catalog.units["courseware.plan"]
    assert unit.output_contract == "courseware.plan.output.v4"
    payload = {"complexity": "complex", "recommended_primitives": [],
               "composition": "continuous_scene", "stages": [
                   {"mode": "direct_action", "goal": goal}
                   for goal in ["上船", "标记", "离船", "加石", "对比"]]}
    validate_output(unit, payload)
    with pytest.raises(ValueError):
        validate_output(unit, dict(payload, composition="single_stage"))
    from jsonschema import ValidationError
    payload["stages"][0]["control_id"] = "button"
    with pytest.raises(ValidationError):
        validate_output(unit, payload)


def test_truncated_v4_plan_falls_back_without_legacy_player(monkeypatch):
    from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
    from app.infrastructure.ai import mentor_courseware_adapters as adapters
    from app.infrastructure.ai.errors import ModelGatewayError
    from scripts.upgrade_mathstage import upgrade_interactions

    catalog = compile_bundle(upgrade_interactions(previous_mathstage_record())["bundle"]).catalog
    monkeypatch.setattr("app.agent_specs.definitions.load_definitions", lambda: catalog)
    calls = []

    def generate(**kw):
        calls.append(kw)
        if kw["component"] == "courseware.plan":
            raise ModelGatewayError("truncated", outcome="length_truncated")
        return {"change_summary": "示意", "html_document": "<html><body>示意</body></html>"}

    monkeypatch.setattr(adapters, "_call_chat_json", generate)
    director = adapters.ModelDirectorAdapter()
    baseline = VerificationBaseline.create(confidence="low", stem_text="示意", summary_answer="示意")
    plan = director.plan_primitives(prompt_text="演示", baseline=baseline)
    assert plan.complexity == "complex" and plan.interaction == {}
    director.draft_initial(prompt_text="演示", baseline=baseline, interaction_plan=plan.interaction)
    assert "播放器" not in calls[-1]["user"]


def test_v5_grounding_upgrade_compiles_and_validates_contract():
    from app.agent_specs.catalog import load_catalog
    from app.agent_specs.contracts import validate_output
    from app.agent_specs.definitions import use_definitions
    from scripts.upgrade_mathstage import upgrade_grounding, upgrade_interactions

    v4 = upgrade_interactions(previous_mathstage_record())
    v5 = upgrade_grounding(v4)
    assert upgrade_grounding(v5)["digest"] == v5["digest"]
    compiled = compile_bundle(v5["bundle"])
    unit = compiled.catalog.units["courseware.plan"]
    assert unit.output_contract == "courseware.plan.output.v5"
    with use_definitions(compiled.catalog):
        wf = load_catalog().spec("interactive-courseware")
    assert any(n.id == "interactive-courseware.grounding" for n in wf.nodes)
    edge_conds = {(e.source, e.target, e.condition) for e in wf.edges}
    assert ("interactive-courseware.plan", "interactive-courseware.grounding", "needs_grounding") in edge_conds
    assert ("interactive-courseware.plan", "interactive-courseware.author", "principle_demo_complex") in edge_conds
    assert ("interactive-courseware.grounding", "interactive-courseware.author", "initial_complex") in edge_conds

    payload = {
        "complexity": "complex",
        "recommended_primitives": [],
        "composition": "continuous_scene",
        "stages": [{"mode": "direct_action", "goal": "放象划线"}, {"mode": "guided_derivation", "goal": "对比载重"}],
        "grounding_mode": "principle_demo",
    }
    validate_output(unit, payload)


def test_v5_principle_demo_skips_problem_solving_and_publishes():
    from app.agent_specs.definitions import use_definitions
    from app.application.ports.mentor_courseware import CoursewareIntent
    from scripts.upgrade_mathstage import upgrade_grounding, upgrade_interactions
    from tests.unit.tutoring.test_html_courseware_gates import _setup

    compiled = compile_bundle(upgrade_grounding(upgrade_interactions(previous_mathstage_record()))["bundle"])
    with use_definitions(compiled.catalog):
        cid, repo, _, _, director, _, _, verifier, orch = _setup()
        intent = {"composition": "single_stage", "stages": [{"mode": "sandbox_lab", "goal": "曹冲称象"}]}
        director.plan_primitives.return_value = CoursewareIntent(
            (), "complex", intent, grounding_mode="principle_demo"
        )
        orch.run_initial(cid)
        assert verifier.solve_and_verify.call_count == 0
        cw = repo.get(cid)
        assert cw.status == "ready"
        assert cw.current_version.version_no == 1
        assert cw.current_version.delivery_grade == "verified"
        assert cw.current_version.verification_status == "low_confidence"


def test_v5_problem_solving_and_attachments_run_grounding_node():
    from uuid import uuid4

    from app.agent_specs.definitions import use_definitions
    from app.application.commands.mentor_courseware import CreateMentorCoursewareInput
    from app.application.ports.mentor_courseware import CoursewareIntent
    from scripts.upgrade_mathstage import upgrade_grounding, upgrade_interactions
    from tests.unit.tutoring.test_html_courseware_gates import _setup

    compiled = compile_bundle(upgrade_grounding(upgrade_interactions(previous_mathstage_record()))["bundle"])
    with use_definitions(compiled.catalog):
        # Case 1: explicit problem_solving runs grounding
        cid, repo, _, cmds, director, _, _, verifier, orch = _setup()
        intent = {"composition": "single_stage", "stages": [{"mode": "guided_derivation", "goal": "求解函数最值"}]}
        director.plan_primitives.return_value = CoursewareIntent(
            ("katex",), "complex", intent, grounding_mode="problem_solving"
        )
        orch.run_initial(cid)
        assert verifier.solve_and_verify.call_count == 1
        assert repo.get(cid).current_version.verification_status == "verified"

        # Case 2: attached problem image forces grounding even if plan returns principle_demo
        owner = uuid4()
        created = cmds.create(
            CreateMentorCoursewareInput(
                guardian_id=owner,
                command_id="with-photo",
                prompt_text="讲讲这道题",
                attachment_keys=["guardian/photo.png"],
            )
        )
        verifier.solve_and_verify.reset_mock()
        director.plan_primitives.return_value = CoursewareIntent(
            (), "complex", intent, grounding_mode="principle_demo"
        )
        orch.run_initial(created.courseware_id)
        assert verifier.solve_and_verify.call_count == 1
        assert repo.get(created.courseware_id).current_version.verification_status == "verified"


def test_combined_upgrade_preserves_grounding_in_both_orders():
    from scripts.upgrade_mathstage import upgrade_grounding, upgrade_interactions

    base = previous_mathstage_record()
    grounded = upgrade_grounding(base)
    combined = upgrade_interactions(grounded)
    assert combined["digest"] == upgrade_grounding(upgrade_interactions(base))["digest"]
    assert combined["digest"] == upgrade_interactions(combined)["digest"]
    assert combined["digest"] == upgrade_grounding(combined)["digest"]
    files = combined["bundle"]["files"]
    assert files["workflows/interactive-courseware.json"] == grounded["bundle"]["files"]["workflows/interactive-courseware.json"]
    plan = files["agents/courseware.plan.json"]
    assert plan["output_contract"] == "courseware.plan.output.v5"
    template = plan["prompt"]["template"]
    assert template.count("仅返回严格 JSON 对象，示例：") == 1
    example = json.loads(template.split("仅返回严格 JSON 对象，示例：")[1])
    assert {"composition", "stages", "grounding_mode"} <= example.keys()
    assert "data-dx-path" in files["agents/courseware.author.json"]["prompt"]["template"]


@pytest.mark.parametrize("elapsed,expected", [(24, 2), (101, 1)])
def test_repair_window_starts_once_at_first_sandbox(monkeypatch, elapsed, expected):
    from dataclasses import replace

    from app.application.ports.mentor_courseware import HtmlSandboxCheckResult
    from app.infrastructure.ai import client
    from tests.unit.tutoring.test_html_courseware_gates import _draft, _setup

    now = 0
    monkeypatch.setattr(client, "monotonic", lambda: now)
    cid, repo, _, _, director, _, renderer, _, orch = _setup()
    draft = replace(_draft(), fallback_summary="静态示意")

    def initial(**kw):
        nonlocal now
        now += 215
        return draft

    def repair(**kw):
        nonlocal now
        now += elapsed
        return draft

    director.draft_initial.side_effect = initial
    director.draft_revision.side_effect = repair
    renderer.verify_html_stage.return_value = HtmlSandboxCheckResult(False, errors=("结构异常",))
    orch.run_initial(cid)
    assert director.draft_revision.call_count == expected
    assert f"自动修复 {expected} 次" in repo.get(cid).current_version.review_notes[0]
    assert client.can_start_repair()
