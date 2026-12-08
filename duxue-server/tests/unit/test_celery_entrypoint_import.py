"""Regression test: Celery worker must keep project root on sys.path for lazy imports."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from celery import Celery

_PROBE_QUEUE = "celery_entrypoint_probe"


def _build_probe_app() -> Celery:
    broker_dir = os.environ.get("CELERY_PROBE_BROKER_DIR", "")
    app = Celery("celery_entrypoint_probe", broker="filesystem://")
    if broker_dir:
        base = Path(broker_dir)
        app.conf.broker_transport_options = {
            "data_folder_in": str(base / "out"),
            "data_folder_out": str(base / "out"),
            "data_folder_processed": str(base / "processed"),
            "control_folder": str(base / "control"),
        }
    app.conf.task_default_queue = _PROBE_QUEUE
    return app


app = _build_probe_app()


@app.task(name="celery_entrypoint_probe.lazy_import_sandbox")
def lazy_import_sandbox(result_path: str) -> None:
    target = Path(result_path)
    try:
        from html_sandbox_executor.server import WarmChromiumWorker

        target.write_text(f"OK:{WarmChromiumWorker.__name__}", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        target.write_text(f"ERR:{type(exc).__name__}:{exc}", encoding="utf-8")


def _run_probe_worker(cmd: list[str], *, server_dir: Path, tmp_path: Path, label: str) -> str:
    broker_dir = tmp_path / label
    (broker_dir / "out").mkdir(parents=True, exist_ok=True)
    (broker_dir / "processed").mkdir(parents=True, exist_ok=True)
    (broker_dir / "control").mkdir(parents=True, exist_ok=True)
    result_file = broker_dir / "result.txt"

    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["CELERY_PROBE_BROKER_DIR"] = str(broker_dir)

    proc = subprocess.Popen(
        cmd,
        cwd=str(server_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        producer = Celery("celery_entrypoint_probe", broker="filesystem://")
        producer.conf.broker_transport_options = {
            "data_folder_in": str(broker_dir / "out"),
            "data_folder_out": str(broker_dir / "out"),
            "data_folder_processed": str(broker_dir / "processed"),
            "control_folder": str(broker_dir / "control"),
        }
        producer.send_task(
            "celery_entrypoint_probe.lazy_import_sandbox",
            args=[str(result_file)],
            queue=_PROBE_QUEUE,
        )

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline and not result_file.exists():
            if proc.poll() is not None:
                break
            time.sleep(0.1)

        if not result_file.exists():
            stderr = proc.stderr.read() if proc.stderr else ""
            raise AssertionError(
                f"Celery probe worker ({label}) did not produce result (rc={proc.poll()}): {stderr}"
            )
        return result_file.read_text(encoding="utf-8")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_python_m_celery_preserves_project_root_for_lazy_sandbox_import(tmp_path: Path):
    server_dir = Path(__file__).resolve().parents[2]
    celery_bin = str(Path(sys.executable).parent / "celery")
    common_args = [
        "-A",
        "tests.unit.test_celery_entrypoint_import",
        "worker",
        "-Q",
        _PROBE_QUEUE,
        "--pool=solo",
        "-l",
        "warning",
        "--without-gossip",
        "--without-mingle",
        "--without-heartbeat",
    ]

    old_result = _run_probe_worker(
        [celery_bin, *common_args],
        server_dir=server_dir,
        tmp_path=tmp_path,
        label="old_script_entry",
    )
    assert old_result == "ERR:ModuleNotFoundError:No module named 'html_sandbox_executor'"

    new_result = _run_probe_worker(
        [sys.executable, "-m", "celery", *common_args],
        server_dir=server_dir,
        tmp_path=tmp_path,
        label="python_m_entry",
    )
    assert new_result == "OK:WarmChromiumWorker"
