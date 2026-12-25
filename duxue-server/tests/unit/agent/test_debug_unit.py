from types import SimpleNamespace

import pytest

from app.agent_specs.debug_unit import run_unit


def test_local_tools_execute_real_math_but_never_commands_or_oss():
    result = run_unit(
        "tool", "math.compute", {"args": {"op": "evaluate", "expression": "6 * 7"}}
    )
    assert result["data"]["result"] == "42"
    for target in ("artifact.create_or_revise", "web.search", "media.generate_audio"):
        with pytest.raises(ValueError):
            run_unit("tool", target, {})
    with pytest.raises(KeyError):
        run_unit(
            "tool",
            "image.inspect_crop",
            {"args": {"image_ref": "guardian/local-debug/image"}},
        )


def test_local_component_runs_without_a_turn(monkeypatch):
    from app.infrastructure.ai import components

    monkeypatch.setattr(
        components,
        "COMPONENTS",
        SimpleNamespace(
            get=lambda name: SimpleNamespace(prompt=None, component_id=name)
        ),
    )
    monkeypatch.setattr(
        components,
        "invoke_json_component",
        lambda spec, user: (spec.component_id, user),
    )
    assert run_unit("component", "my-component", {"user": "fixture"}) == (
        "my-component",
        "fixture",
    )


def test_local_student_gate_withholds_unapproved_text(monkeypatch):
    from app.application.gates import delivery

    monkeypatch.setattr(delivery, "_check_text_leak", lambda *a, **kw: {"leaks": False})
    result = run_unit(
        "gate", "delivery.student_text", {"question": "Q", "answer": "secret"}
    )
    assert result == {"allowed": False}


@pytest.mark.parametrize("source", ["code", "snapshot"])
def test_cli_never_contacts_admin_for_local_inputs(
    monkeypatch, tmp_path, capsys, source
):
    import json
    import sys

    from app.agent_specs import debug_unit, release_runtime

    monkeypatch.setattr(
        release_runtime, "configured_runtime", lambda: pytest.fail("Admin contacted")
    )
    case = tmp_path / "case.json"
    if source == "code":
        case.write_text('{"args":{"op":"evaluate","expression":"6 * 7"}}')
        argv = ["debug_unit", "tool", "math.compute", str(case)]
    else:
        from app.application.gates import delivery

        monkeypatch.setattr(
            delivery,
            "_check_text_leak",
            lambda *a, **kw: {"leaks": False, "answer_protected": False},
        )
        case.write_text('{"question":"Q","answer":"A"}')
        argv = [
            "debug_unit",
            "gate",
            "delivery.student_text",
            str(case),
            "--snapshot",
            "tests/fixtures/mathstage-admin.json",
        ]
    monkeypatch.setattr(sys, "argv", argv)
    debug_unit.main()
    result = json.loads(capsys.readouterr().out)
    assert result["source"] == source
    if source == "code":
        assert result["output"]["data"]["result"] == "42"
    else:
        assert result["digest"] and result["output"]["allowed"] is True


def test_cli_rejects_changed_export_before_model_call(monkeypatch, tmp_path):
    import json
    import sys
    from pathlib import Path

    from app.agent_specs import debug_unit

    record = json.loads(Path("tests/fixtures/mathstage-admin.json").read_text())
    record["digest"] = "invalid"
    fixture = tmp_path / "export.json"
    fixture.write_text(json.dumps(record))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "debug_unit",
            "component",
            "edu.main-agent",
            str(fixture),
            "--snapshot",
            str(fixture),
        ],
    )
    monkeypatch.setattr(
        debug_unit, "run_unit", lambda *_: pytest.fail("invalid snapshot executed")
    )
    with pytest.raises(ValueError, match="摘要不匹配"):
        debug_unit.main()


def test_math_cli_has_no_server_environment_dependency(tmp_path):
    import json
    import os
    import subprocess
    import sys

    case = tmp_path / "math.json"
    case.write_text('{"args":{"op":"evaluate","expression":"6 * 7"}}')
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.agent_specs.debug_unit",
            "tool",
            "math.compute",
            str(case),
        ],
        env={"ENV_FILE": os.devnull, "PATH": os.environ["PATH"]},
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["output"]["data"]["result"] == "42"


def test_math_tool_reuses_engine_with_validated_input(monkeypatch):
    from app.agent_runtime.registry import ToolContext
    from app.application.tools.atomic.operations import handle_math_compute
    from app.bootstrap import math_engine

    engine = SimpleNamespace(execute=lambda req: {"expression": req.args["expression"]})
    monkeypatch.setattr(math_engine, "math_engine", lambda: engine)
    ctx = ToolContext(actor_role="ward", actor_id="debug")
    for expr in ("1+1", "2+2"):
        assert handle_math_compute({"op": "evaluate", "expression": expr}, ctx) == {
            "expression": expr
        }
