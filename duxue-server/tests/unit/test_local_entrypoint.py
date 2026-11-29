import shutil
import subprocess
import sys
from pathlib import Path


def test_system_python_hands_local_startup_to_project_venv(tmp_path):
    entrypoint = tmp_path / "main.py"
    shutil.copyfile(Path(__file__).resolve().parents[2] / "main.py", entrypoint)
    interpreter = tmp_path / ".venv/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text('#!/bin/sh\nprintf "%s" "$1"\n')
    interpreter.chmod(0o700)
    (tmp_path / "uvicorn.py").write_text('raise AssertionError("loaded system uvicorn")')
    result = subprocess.run(
        [sys._base_executable, str(entrypoint)], capture_output=True, text=True, timeout=5, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == str(entrypoint)
