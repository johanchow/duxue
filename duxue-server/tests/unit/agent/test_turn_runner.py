from pathlib import Path

import pytest
from fastapi import HTTPException


def test_only_turn_runner_starts_a_planning_loop():
    root = Path("app/application")
    assert not (root / "agent_entry/selected_skill.py").exists()
    assert [p.name for p in root.rglob("*.py") if "EduAgentOrchestrator(" in p.read_text()] == [
        "turn_runner.py"
    ]


@pytest.mark.parametrize("blocked", ["write", "respond", None])
def test_fixed_command_is_gated_once_without_replanning(monkeypatch, blocked):
    from app.agent_runtime.loop import EduAgentOrchestrator
    from app.application.agent_entry.turn_runner import execute_skill_command

    monkeypatch.setattr(EduAgentOrchestrator, "run", lambda *a, **kw: pytest.fail("unexpected second loop"))
    events = []

    def check(phase, candidate):
        events.append(phase)
        return phase != blocked

    def run(role):
        return execute_skill_command(
            role=role,
            owner="owner",
            thread_id="t",
            skill="edu.lesson_pack",
            tool="artifact.create_or_revise",
            arguments={"artifact_type": "lesson_pack"},
            invoke=lambda: events.append("execute") or "lesson",
            gates={"artifact.verification_honesty": check},
        )

    with pytest.raises(HTTPException) as exc:
        run("ward")
    assert exc.value.status_code == 403 and not events
    if blocked:
        with pytest.raises(RuntimeError):
            run("teacher")
    else:
        assert run("teacher") == "lesson"
    assert events == (["write"] if blocked == "write" else ["write", "execute", "respond"])


def test_main_agent_reuses_original_images_and_keeps_crops_out_of_observations(monkeypatch):
    from app.agent_runtime.registry import ToolContext
    from app.application.agent_entry.turn_runner import TurnRunner
    from app.application.services.workspace import education_workspace as ws

    loads = []
    monkeypatch.setattr(
        ws, "_load_turn_images", lambda actor, keys: loads.append((actor, keys)) or ["original"]
    )
    monkeypatch.setattr(ws, "run_main_step", lambda **kw: kw)
    for role in ("teacher", "ward"):
        runner = TurnRunner(ToolContext(actor_id=role, actor_role=role))
        args = {"message": "看看", "attachments": ["p"], "previous": {}}
        assert runner.main_step({"tool_results": []}, **args)["preloaded_images"] == ["original"]
        results = [{"tool_id": "image.inspect_crop", "data": {"data_url": "crop", "label": "a"}}]
        step = runner.main_step({"tool_results": results}, **args)
        assert step["preloaded_images"] == ["original", "crop"]
        assert step["tool_results"][0]["data"] == {"label": "a"}
        assert results[0]["data"]["data_url"] == "crop"
        assert runner.ctx.extras["source_images"] == ["original"]
    assert loads == [("teacher", ["p"]), ("ward", ["p"])]


def test_fixed_command_propagates_failure_without_retry():
    from app.application.agent_entry.turn_runner import execute_skill_command

    attempts = []

    def write():
        attempts.append(1)
        raise ValueError("domain error")

    with pytest.raises(ValueError, match="domain error"):
        execute_skill_command(
            role="teacher",
            owner="a",
            thread_id="t",
            skill="edu.lesson_pack",
            tool="artifact.create_or_revise",
            arguments={"artifact_type": "lesson_pack"},
            invoke=write,
            gates={"artifact.verification_honesty": lambda phase, result: True},
        )
    assert attempts == [1]


def test_workspace_capability_does_not_import_the_turn_runner():
    source = Path("app/application/services/workspace/education_workspace.py").read_text()
    assert "agent_entry.turn_runner" not in source
