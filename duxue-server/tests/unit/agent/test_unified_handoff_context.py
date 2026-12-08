"""Red-to-green regression tests for Unified Handoff Context and courseware fail-fast."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from jsonschema import validate

from app.agent_specs.education_workspace import SkillChoice, contracts
from app.application.agent_entry.selected_skill import run_adult_composite_turn
from app.contexts.artifact_workspace.domain.delivery import PRODUCTION_FAILURE_REASONS


def test_thread_history_projection_preserves_sanitized_image_refs_and_whitelist():
    from app.application.agent_entry.handoff_context import (
        build_adult_thread_context,
        resolve_authorized_history_images,
    )

    oss_key = "guardian/u1/experience/a1b2c3.jpg"
    turn = SimpleNamespace(
        id="t1",
        content="解答这个题",
        attachments=[oss_key],
        reply={"content": "题目：已知直角三角形两直角边为 3 和 4，求斜边长。解：斜边为 5。"},
        continuation={},
    )
    previous, window, authorized = build_adult_thread_context([turn])

    assert previous is not None
    assert authorized == {"hist_img_1": oss_key}
    assert previous["window"][0]["image_refs"] == ["hist_img_1"]
    assert oss_key not in str(previous)
    assert window[0]["attachment_refs"] == [oss_key]

    resolved = resolve_authorized_history_images(
        ["hist_img_1", "hist_img_999", "guardian/other/evil.jpg", "hist_img_1"],
        authorized,
    )
    assert resolved == [oss_key]


def test_requested_courseware_resolves_prior_problem_and_image_instead_of_bare_message():
    oss_key = "guardian/u1/experience/q1.jpg"
    previous = {
        "window": [
            {"author": "ward", "text": "解答这个题", "image_refs": ["hist_img_1"]},
            {
                "author": "companion",
                "text": "题目：已知直角三角形两直角边分别为 3cm 和 4cm，求斜边长。解答：由勾股定理得 5cm。",
            },
        ],
        "request": "解答这个题",
        "reply": "题目：已知直角三角形两直角边分别为 3cm 和 4cm，求斜边长。解答：由勾股定理得 5cm。",
    }
    captured: dict = {}

    def fake_create_courseware(*, prompt_text: str, attachment_keys: list[str]) -> str:
        captured["prompt_text"] = prompt_text
        captured["attachment_keys"] = list(attachment_keys)
        return "cw-123"

    resolved_choice = SkillChoice(
        action="run_skill",
        skill="edu.interactive_courseware",
        sub_goal="已知直角三角形两直角边分别为 3cm 和 4cm，求斜边长。请制作分步互动课件。",
        source_image_refs=["hist_img_1", "unauthorized_ref"],
    )

    with patch(
        "app.application.capabilities.workspace.education_workspace.choose_skill",
        return_value=resolved_choice,
    ) as mock_choose:
        outcome = run_adult_composite_turn(
            role="guardian",
            owner="u1",
            thread_id="thread-1",
            message="解答这个题",
            attachments=[],
            previous=previous,
            authorized_history_images={"hist_img_1": oss_key},
            invoke_domain=lambda: {"content": "unused"},
            create_courseware=fake_create_courseware,
            requested_skills=("edu.interactive_courseware",),
        )

    assert outcome.courseware_id == "cw-123"
    assert mock_choose.called
    assert mock_choose.call_args.kwargs.get("locked_skill") == "edu.interactive_courseware"
    assert captured["prompt_text"] == resolved_choice.sub_goal
    assert captured["attachment_keys"] == [oss_key]


@pytest.mark.parametrize(
    "skill_id,expected_kind",
    [
        ("edu.worksheet_grading", "grading_report"),
        ("edu.lesson_pack", "lesson_pack"),
        ("edu.creative_studio", "creative_work"),
    ],
)
def test_planner_other_capabilities_inherit_authorized_history_images(skill_id, expected_kind):
    oss_key = "guardian/u1/experience/hw-page-1.jpg"
    previous = {
        "window": [
            {"author": "ward", "text": "看看这页作业", "image_refs": ["hist_img_1"]},
            {"author": "companion", "text": "这是一页四年级竖式计算作业。"},
        ],
        "request": "看看这页作业",
        "reply": "这是一页四年级竖式计算作业。",
    }
    captured_keys: list[str] = []

    def fake_build_document(**kwargs):
        captured_keys.extend(kwargs["keys"])
        return SimpleNamespace(
            kind=expected_kind,
            title="测试产物",
            blocks=[{"kind": "markdown", "text": "ok"}],
            verified_items=(),
            context={},
        )

    choices = [
        SkillChoice(
            action="run_skill",
            skill=skill_id,
            sub_goal="基于刚才上传的作业页执行目标任务",
            source_image_refs=["hist_img_1"],
        ),
        SkillChoice(action="finish", skill="general", finish_reason="all_done"),
    ]

    with (
        patch(
            "app.application.capabilities.workspace.education_workspace.choose_skill",
            side_effect=choices,
        ),
        patch(
            "app.application.capabilities.workspace.education_workspace.build_document",
            side_effect=fake_build_document,
        ),
        patch("app.application.commands.workspace_documents.honest", return_value=True),
        patch(
            "app.application.capabilities.workspace.education_workspace.summarize_document",
            return_value={"kind": expected_kind, "title": "测试产物"},
        ),
        patch(
            "app.application.capabilities.workspace.education_workspace.delivery_summary",
            return_value="已完成",
        ),
    ):
        outcome = run_adult_composite_turn(
            role="guardian",
            owner="u1",
            thread_id="thread-1",
            message="帮我处理刚才那张图",
            attachments=[],
            previous=previous,
            authorized_history_images={"hist_img_1": oss_key},
            invoke_domain=lambda: {"content": "unused"},
        )

    assert len(outcome.documents) == 1
    assert captured_keys == [oss_key]


def test_skill_choice_schema_supports_source_image_refs_and_2400_sub_goal_with_legacy_compat():
    long_goal = "题干：" + "甲" * 1500
    payload = {
        "action": "run_skill",
        "skill": "edu.interactive_courseware",
        "sub_goal": long_goal,
        "source_image_refs": ["hist_img_1"],
    }
    validate(payload, SkillChoice.model_json_schema())
    parsed = SkillChoice.model_validate(payload)
    assert parsed.sub_goal == long_goal
    assert parsed.source_image_refs == ["hist_img_1"]

    legacy_schema = {
        "properties": {
            "skill": {"enum": ["general", "edu.homework_tutoring", "edu.interactive_courseware"]},
            "search": {"type": "object"},
            "action": {"type": "string"},
            "sub_goal": {"anyOf": [{"maxLength": 1000, "type": "string"}, {"type": "null"}]},
        }
    }
    built = contracts(
        files={
            "agents/edu.lesson-author.json": {"accepts_images": True},
            "agents/edu.skill-planner.json": {"output_schema": legacy_schema},
        }
    )
    planner_props = built["agents/edu.skill-planner.json"]["output_schema"]["properties"]
    assert "source_image_refs" not in planner_props
    assert planner_props["sub_goal"]["anyOf"][0]["maxLength"] == 1000


def test_courseware_prepare_fails_fast_when_problem_context_missing():
    from app.agent_specs.definitions import use_definitions
    from app.application.capabilities.courseware.mentor_courseware_orchestrator import (
        MentorCoursewareOrchestrator,
    )
    from app.application.commands.mentor_courseware import (
        CreateMentorCoursewareInput,
        MentorCoursewareCommandService,
    )
    from app.infrastructure.persistence.mentor_baseline_cache import (
        build_baseline_from_solution,
    )
    from app.infrastructure.persistence.mentor_courseware_store import (
        InMemoryCoursewareRepository,
        InMemoryProductionStatusStore,
    )
    from tests.support.mathstage import _catalog

    assert "problem_context_missing" in PRODUCTION_FAILURE_REASONS

    built = build_baseline_from_solution(
        prompt_text="解答这个题",
        verified=SimpleNamespace(
            confidence="low",
            approaches=[],
            final_answers={},
            stem=SimpleNamespace(
                raw_text="用户仅提供“解答这个题”，未给出具体题目文字",
                subject="待确认",
                needs_student_confirmation=True,
                subproblems=[],
            ),
        ),
    )
    assert built.missing_problem_context is True

    repo = InMemoryCoursewareRepository()
    status_store = InMemoryProductionStatusStore()
    commands = MentorCoursewareCommandService(repo)
    created = commands.create(
        CreateMentorCoursewareInput(
            guardian_id=uuid4(),
            command_id="cmd-missing-stem",
            prompt_text="解答这个题",
            attachment_keys=[],
        )
    )

    verifier = MagicMock()
    verifier.solve_and_verify.return_value = built
    director = MagicMock()
    judge = MagicMock()
    renderer = MagicMock()

    orchestrator = MentorCoursewareOrchestrator(
        repo=repo,
        commands=commands,
        status_store=status_store,
        verifier=verifier,
        director=director,
        judge=judge,
        renderer=renderer,
    )
    with use_definitions(_catalog()):
        orchestrator.run_initial(created.courseware_id)

    cw = repo.get(created.courseware_id)
    assert cw is not None
    assert cw.status == "failed"
    assert cw.failure_reason == "problem_context_missing"
    director.draft_initial.assert_not_called()
