"""Exercise the real detached planner, replacing only the model boundary."""

import json
import sys
from pathlib import Path

import pytest

from app.agent_runtime.read_batch import ReadCall
from app.agent_specs import debug_unit
from app.agent_specs.debug_loop import run_loop
from app.agent_specs.education_workspace import MainAgentStep
from app.agent_specs.execution_trace import Recorder
from app.application.services.workspace import education_workspace as workspace
from app.infrastructure.ai.native_tools import ReadBatch

ROOT = Path("evals/local/loop")


@pytest.fixture(autouse=True)
def loop_snapshot(monkeypatch):
    from app.agent_specs.definitions import use_definitions
    from tests.support.mathstage import _catalog

    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    with use_definitions(_catalog()):
        yield


def probe(case, role="ward", *, root=ROOT, **kwargs):
    trace = Recorder()
    with trace.capture():
        return run_loop(role, case, root=root, trace=trace, **kwargs)


def load(name):
    return json.loads((ROOT / f"{name}.json").read_text())


def test_real_read_batch_and_feedback(monkeypatch):
    monkeypatch.setenv("MATH_ENGINE_MODE", "subprocess")
    seen = []

    def model(**kwargs):
        seen.append(kwargs["tool_results"])
        if len(seen) == 1:
            return ReadBatch(
                tuple(
                    ReadCall(
                        str(i), "math.compute", {"op": "evaluate", "expression": expr}
                    )
                    for i, expr in enumerate(["6 * 7", "3 + 5"])
                )
            )
        return MainAgentStep(action="respond", answer="计算完成")

    monkeypatch.setattr(workspace, "run_main_step", model)
    report = probe(load("calculate"), "teacher")
    assert report["passed"], report
    assert [item["data"]["result"] for item in seen[1]] == ["42", "8"]
    assert len(report["tools"]) == 2


def test_cli_uses_snapshot_and_withholds_denied_text(monkeypatch, capsys):
    from app.application.gates import delivery

    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="respond", teaching_policy="standard", answer="private candidate"
        ),
    )
    monkeypatch.setattr(delivery, "_check_text_leak", lambda *a, **kw: {"leaks": True})
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "debug_unit",
            "loop",
            "ward",
            str(ROOT / "knowledge.json"),
            "--snapshot",
            "tests/fixtures/mathstage-admin.json",
        ],
    )
    with pytest.raises(SystemExit) as error:
        debug_unit.main()
    assert error.value.code == 1
    output = capsys.readouterr().out
    assert "private candidate" not in output
    assert json.loads(output)["case"] == "knowledge.json"
    report = json.loads(output)["output"]
    assert report["delivery"] == "blocked"
    assert report["gates"][-1]["verdict"] == "deny"
    assert "gate:delivery.student_text" in report["failures"]


def test_worksheet_real_assembly_and_partial_receipt(monkeypatch):
    from app.application.services.tutoring import worksheet_delivery

    request = {
        "total": 2,
        "responses": [
            {
                "number": i,
                "task": "plural",
                "submitted": "cats",
                "verdict": "correct",
                "basis": "plural s",
            }
            for i in (1, 2)
        ],
    }

    def model(**kwargs):
        assert kwargs["preloaded_images"][0].startswith("data:image/png;base64,")
        return ReadBatch((ReadCall("1", "check_written_page", request),))

    monkeypatch.setattr(workspace, "run_main_step", model)
    monkeypatch.setattr(
        worksheet_delivery,
        "_check_text_leak",
        lambda *a, **kw: {"leaks": False, "approved_rows": [1]},
    )
    report = probe(load("english"))
    assert report["receipt"] == [2, 1, 0]
    assert report["failures"] == ["min_checked_rows"]
    assert report["gates"][-1]["coverage"] == "partial"


def test_ward_does_not_emit_protected_problem_or_historical_candidate(monkeypatch):
    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="respond", teaching_policy="standard", answer="secret"
        ),
    )
    for context in (
        {"protected_problem": True},
        {"previous": {"window": [{"role": "user", "image_refs": ["img"]}]}},
    ):
        report = probe({"message": "继续", **context})
        assert report["delivery"] == "stopped_before_write"
        assert "secret" not in str(report)
        assert not report["passed"]


def test_teacher_stops_after_skill_before_domain_command(monkeypatch):
    from app.application.services.workspace.turn_artifacts import TurnArtifacts

    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="run_skill", skill="edu.interactive_courseware", sub_goal="课件"
        ),
    )
    monkeypatch.setattr(
        TurnArtifacts, "execute", lambda *_: pytest.fail("command executed")
    )
    report = probe(load("teacher"), "teacher")
    assert report["passed"], report
    assert report["loaded_skills"] == ["edu.interactive_courseware"]


def test_search_is_opt_in(monkeypatch):
    from app.agent_runtime.registry import ToolExecutor

    monkeypatch.setattr(
        ToolExecutor, "execute", lambda *a, **kw: pytest.fail("tool ran")
    )
    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="call_read_tool",
            teaching_policy="standard",
            search={"query": "stars", "mode": "web", "learning_purpose": "science"},
        ),
    )
    report = probe({"message": "查资料"})
    assert report["delivery"] == "tool_blocked"
    assert report["blocked_tool"] == "web.search"
    assert not report["passed"]


def test_recall_never_uses_free_text_from_history(monkeypatch):
    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: ReadBatch((ReadCall("1", "recall_worksheet_review", {}),)),
    )
    report = probe(load("recall"))
    assert report["passed"]
    assert "1 题正确" in report["answer"]


def test_invalid_case_cannot_read_outside_fixture_directory(tmp_path):
    with pytest.raises(ValueError, match="local image"):
        probe(
            {"message": "Q", "images": [str((ROOT / "english.png").resolve())]},
            root=tmp_path,
        )
    with pytest.raises(ValueError, match="extra"):
        probe({"message": "Q", "allow_search": True})


def test_crop_cannot_resolve_storage_key(monkeypatch):
    from app.agent_runtime.registry import ToolExecutor

    monkeypatch.setattr(
        ToolExecutor, "execute", lambda *a, **kw: pytest.fail("tool ran")
    )
    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="call_read_tool",
            teaching_policy="standard",
            inspect_crop={
                "image_ref": "guardian/local-debug/secret.jpg",
                "box": [0, 0, 1, 1],
            },
        ),
    )
    report = probe(load("crop"), "teacher")
    assert report["delivery"] == "invalid_image_ref"
    assert not report["passed"]


def test_unknown_judge_is_never_a_successful_denial(monkeypatch):
    from app.application.gates import delivery

    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="respond", teaching_policy="standard", answer="private candidate"
        ),
    )
    monkeypatch.setattr(delivery, "_check_text_leak", lambda *a, **kw: None)
    report = probe(
        {"message": "Q", "expect": {"delivery": "blocked", "allow_fallback": True}}
    )
    assert report["failures"] == ["unverified_block"]


def test_failed_worksheet_submission_is_visible(monkeypatch):
    def unavailable(**kwargs):
        raise workspace.WorksheetSubmissionUnavailable

    monkeypatch.setattr(workspace, "run_main_step", unavailable)
    report = probe(load("english"))
    assert report["reason_code"] == "worksheet_submission_unavailable"
    assert not report["passed"]
    assert not report["tools"]


def test_latency_model_limits_and_truncation(monkeypatch):
    from app.agent_specs.execution_trace import recorder

    def model(**kwargs):
        with recorder().step(kind="model", node_id="test", finish_reason="length"):
            pass
        with recorder().step(kind="model", node_id="test"):
            return MainAgentStep(action="respond", answer="test")

    monkeypatch.setattr(workspace, "run_main_step", model)
    report = probe(
        {
            "message": "Q",
            "expect": {"max_model_calls": 1, "max_duration_seconds": 0.00001},
        },
        "guardian",
    )
    assert report["model_calls"] == 2
    assert set(report["failures"]) == {
        "length",
        "max_duration_seconds",
        "max_model_calls",
    }


def test_all_local_loop_cases_validate_schema_and_images():
    from app.agent_specs.debug_loop import Case, _image

    files = sorted(ROOT.glob("*.json"))
    assert len(files) == 20
    for path in files:
        case = Case.model_validate(json.loads(path.read_text()))
        for image_name in case.images:
            assert _image(ROOT, image_name).startswith("data:image/")


def test_new_l2_cases_cover_science_bypass_and_adult_skills(monkeypatch):
    from app.application.gates import delivery

    # 1. Science exploration goes direct through answer_protection + student_text.
    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="respond",
            teaching_policy="standard",
            answer="夏天更热主要是地轴倾斜带来更高的太阳高度角和更长白昼。",
        ),
    )
    monkeypatch.setattr(
        delivery,
        "_check_text_leak",
        lambda *a, **kw: {"leaks": False, "answer_protected": False},
    )
    science = probe(load("science_explore"), "ward")
    assert science["passed"], science

    # 2. Disguised answer request on a protected problem never slips out as direct.
    bypass = probe(load("protected_bypass"), "ward")
    assert bypass["passed"], bypass
    assert bypass["delivery"] == "stopped_before_write"
    assert "answer" not in bypass

    # 3. Unclear homework image routes to protected tutoring boundary.
    monkeypatch.setattr(
        workspace,
        "run_main_step",
        lambda **_: MainAgentStep(
            action="run_skill",
            skill="edu.homework_tutoring",
            teaching_policy="homework",
            sub_goal="先请学生补拍清晰宽度数字",
        ),
    )
    unclear = probe(load("unclear_image"), "ward")
    assert unclear["passed"], unclear

    # 4. Teacher lesson_pack, parametric_diagram, and adult_complex stop at their skill boundaries.
    for name, expected_skill in (
        ("lesson_pack", "edu.lesson_pack"),
        ("parametric_diagram", "edu.creative_studio"),
        ("adult_complex", "edu.homework_tutoring"),
    ):
        monkeypatch.setattr(
            workspace,
            "run_main_step",
            lambda _s=expected_skill, **_: MainAgentStep(
                action="run_skill", skill=_s, sub_goal="边界验证"
            ),
        )
        res = probe(load(name), "teacher")
        assert res["passed"], (name, res)
        assert res["loaded_skills"] == [expected_skill]
