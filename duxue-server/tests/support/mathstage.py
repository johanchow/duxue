"""MathStage tests pin an exported Admin snapshot; other suites keep their own."""

import json
from functools import lru_cache
from pathlib import Path

import pytest

from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.definitions import use_definitions

_MODULES = {
    "test_html_courseware_gates.py",
    "test_html_courseware_orchestrator.py",
    "test_mentor_courseware_orchestrator.py",
    "test_guardian_courseware_api.py",
    "test_mathstage_workflow.py",
    "test_mathstage_v4_verification.py",
    "test_mathstage_v4_shell_kit.py",
    "test_mathstage_v4_phase3_walkthrough.py",
    "test_saved_courseware_postgres.py",
}


@lru_cache(maxsize=1)
def _catalog():
    record = json.loads(
        (Path(__file__).parents[1] / "fixtures/mathstage-admin.json").read_text()
    )
    return compile_bundle(record["bundle"]).catalog


@pytest.fixture(autouse=True)
def mathstage_test_configuration(request):
    if Path(request.node.path).name not in _MODULES:
        yield
        return
    if Path(
        request.node.path
    ).name == "test_saved_courseware_postgres.py" and request.node.name not in {
        "test_saved_version_photo_and_expiry_transactions",
        "test_saved_courseware_survives_source_thread_deletion",
    }:
        yield
        return
    with use_definitions(_catalog()):
        yield
