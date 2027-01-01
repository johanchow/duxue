"""Deliver a planned student turn only after the coordinator accepts its version."""

from time import perf_counter

from app.application.agent_entry.ward_routing import WardRoute
from app.application.ports.companion import WorkflowOutcome
from app.application.services.tutoring.direct_reply import (
    allow_cropped_reply,
    has_protected_problem,
    standard_reply,
)
from app.infrastructure.ai.client import model_time_budget

# The teaching loop reserves its last 5 s for review. Keep a separate 5 s
# margin for persisting and returning the result within a 90 s request target.
TUTORING_MODEL_SECONDS = 60
WARD_MODEL_CUTOFF_SECONDS = 85


def _dispatch_tutoring(dispatcher, invocation, started):
    remaining = WARD_MODEL_CUTOFF_SECONDS - (perf_counter() - started)
    with model_time_budget(max(0.0, min(TUTORING_MODEL_SECONDS, remaining))):
        return dispatcher.invoke(invocation)


def direct_context_allowed(step, reads, content, images, keys, continuing, history_image_ref):
    if not keys:
        return history_image_ref == "none"
    return reads.cropped and not continuing and allow_cropped_reply(step.answer, content, images, keys)


def reviewed_direct_answer(step, reads, content, window, keys):
    from app.application.gates.delivery import UNVERIFIED, approved_text

    answer = step.answer or ""
    if not keys and answer and not approved_text(answer, content, window):
        reads.photo_ref = None
        return UNVERIFIED
    return answer


def deliver_ward_turn(
    *,
    db,
    dispatcher,
    invocation,
    run,
    route: WardRoute,
    continuing,
    attachment_keys,
    content,
    structured_command,
    learner_action,
    started,
):
    ward_id, turn = invocation.ward_id, invocation.turn
    proposal, main_agent_step = route.proposal, route.step
    teaching_policy, reads = route.teaching_policy, route.reads
    study_action = proposal.study_control if proposal and route.study_controls else None
    confirm_sprint = route.study_controls and (structured_command or {}).get("command") == "sprint_command"
    if run.agent_type == "tutoring" and (study_action or confirm_sprint):
        from app.application.services.tutoring.study_conversation import (
            StudyConversation,
        )

        study = StudyConversation(db)
        if confirm_sprint:
            outcome = study.confirm(run, invocation, structured_command["payload"])
        else:
            context = study._current_sprint_context(ward_id)
            outcome = study.handle_action(
                run, invocation, study_action, expected_quiet_version=context.get("camera_hints_version")
            )
    elif (
        run.agent_type == "tutoring"
        and reads.reviewed_page
        and main_agent_step is not None
        and main_agent_step.action == "respond"
        and main_agent_step.answer == reads.reviewed_page
        and not structured_command
        and not learner_action
        and not has_protected_problem(db, invocation)
    ):
        outcome = standard_reply(
            invocation,
            reads.reviewed_page,
            reads,
            continuing=continuing,
        )
        outcome.worksheet_counts = reads.worksheet_counts
        outcome.worksheet = reads.worksheet
    elif (
        run.agent_type == "tutoring"
        and main_agent_step is not None
        and main_agent_step.action == "respond"
        and (main_agent_step.answer or (reads.photo_ref and not attachment_keys))
        and teaching_policy == "standard"
        and not structured_command
        and not learner_action
        and not has_protected_problem(db, invocation)
        and direct_context_allowed(main_agent_step, reads, content, route.images, attachment_keys,
                                   continuing, route.history_image_ref)
    ):
        db.commit()
        answer = reviewed_direct_answer(main_agent_step, reads, content, route.window, attachment_keys)
        outcome = standard_reply(
            invocation,
            answer,
            reads,
            continuing=continuing,
        )
    elif run.agent_type == "tutoring" and teaching_policy:
        from app.application.agent_entry.turn_runner import (
            execute_skill_command,
        )
        from app.application.commands.creative_works import create_candidate

        creative = route.creative and teaching_policy == "standard" and not structured_command
        from app.application.commands import ward_stage

        interactive = bool(
            creative and main_agent_step and main_agent_step.skill == "edu.interactive_courseware"
        )
        if interactive and (
            has_protected_problem(db, invocation)
            or ward_stage.protected_thread(db, ward_id, invocation.thread_id)
        ):
            interactive = creative = False
            invocation.turn["teaching_policy"] = "homework"
        if not creative:
            outcome = _dispatch_tutoring(dispatcher, invocation, started)
        else:
            if interactive:
                tool, skill = "courseware.create_or_revise", "edu.interactive_courseware"
                arguments = {"artifact_type": "interactive_courseware"}

                def invoke():
                    return ward_stage.create_candidate(
                        db, invocation, goal=main_agent_step.sub_goal, images=route.images or []
                    )
            else:
                tool, skill = "artifact.create_or_revise", "edu.creative_studio"
                arguments = {"artifact_type": "creative_work"}

                def invoke():
                    return create_candidate(db, invocation, images=route.images)

            def authorized(phase, result):
                if creative and turn["teaching_policy"] != "standard":
                    return False
                return phase == "write" or isinstance(result, WorkflowOutcome)

            def creative_review(phase, result):
                if phase == "write":
                    return creative
                response = result.response or {}
                if response.get("kind") == "interactive_courseware":
                    return interactive and bool(
                        result.reviewed_stage and result.reviewed_stage["source"]["ward_approved"]
                    )
                if response.get("kind") == "creative_work":
                    from app.agent_specs.creative_work import Story

                    return Story.model_validate(response["candidate"]).title == response["content"]
                return response.get("kind") in {"text", "creative_focus_reminder"}

            outcome = execute_skill_command(
                role="ward",
                owner=ward_id,
                thread_id=invocation.thread_id,
                skill=skill,
                tool=tool,
                arguments=arguments,
                invoke=invoke,
                gates={
                    "tutoring.answer_protection": authorized,
                    "ward.anti_ghostwriting": creative_review,
                    "artifact.verification_honesty": creative_review,
                    "media.script_sandbox_prerun": creative_review,
                },
            )
    elif run.agent_type == "tutoring":
        outcome = _dispatch_tutoring(dispatcher, invocation, started)
    else:
        outcome = dispatcher.invoke(invocation)
    return outcome
