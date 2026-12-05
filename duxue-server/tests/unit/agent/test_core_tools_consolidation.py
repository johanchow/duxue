"""Tests verifying unified Agent Tool consolidation (no placeholder stubs)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.agent_runtime.registry import ToolContext
from app.application.capabilities.shared_tools import core_tools


def test_no_unimplemented_placeholder_in_core_tools():
    assert not hasattr(core_tools, "_unimplemented_placeholder")
    tool_reg, _ = core_tools.build_default_registries()
    for tool_id in (
        "problem_solving.solve_and_verify",
        "artifact.get_view",
        "artifact.create_or_revise",
        "tutoring.run_homework_turn",
        "math.compute",
        "media.parse_attachment",
    ):
        assert tool_reg.get_spec(tool_id) is not None
        assert tool_reg.get_handler(tool_id) is not None


def test_problem_solving_default_handler_enforces_role_and_calls_verify():
    ward_ctx = ToolContext(actor_role="ward", actor_id="w1")
    with pytest.raises(PermissionError):
        core_tools.handle_problem_solving_solve_and_verify(
            {"prompt": "2 + 3 = ?"}, ward_ctx
        )

    teacher_ctx = ToolContext(actor_role="teacher", actor_id="t1")
    with patch(
        "app.application.capabilities.workspace.education_workspace.verify",
        return_value={"answer": "5"},
    ) as mock_verify:
        result = core_tools.handle_problem_solving_solve_and_verify(
            {"prompt": "2 + 3 = ?"}, teacher_ctx
        )
    mock_verify.assert_called_once_with("2 + 3 = ?")
    assert result == {
        "verified": True,
        "final_answers": {"answer": "5"},
        "prompt": "2 + 3 = ?",
    }


def test_math_compute_falls_back_to_default_engine_when_extras_empty():
    fake_result = SimpleNamespace(
        model_dump=lambda: {"status": "ok", "result": "42", "checked_scope": "value"}
    )
    fake_engine = SimpleNamespace(execute=lambda req: fake_result)
    ctx = ToolContext(actor_role="guardian", actor_id="g1")

    with patch("app.bootstrap.math_engine.math_engine", return_value=fake_engine):
        out = core_tools.handle_math_compute(
            {"op": "evaluate", "expression": "6 * 7"}, ctx
        )

    assert out["status"] == "ok"
    assert out["result"] == "42"
    assert ctx.extras["math_engine"] is fake_engine


def test_artifact_get_view_default_handler_requires_owner_and_db():
    ctx_no_db = ToolContext(actor_role="guardian", actor_id="g1", db=None)
    with pytest.raises(ValueError, match="database session"):
        core_tools.handle_artifact_get_view({"artifact_id": str(uuid4())}, ctx_no_db)

    # Delegate override still works for tests/orchestrators
    ctx_delegate = ToolContext(
        actor_role="guardian",
        actor_id="g1",
        extras={"artifact.get_view": lambda args, c: {"id": args["artifact_id"], "ok": True}},
    )
    aid = str(uuid4())
    assert core_tools.handle_artifact_get_view({"artifact_id": aid}, ctx_delegate) == {
        "id": aid,
        "ok": True,
    }
