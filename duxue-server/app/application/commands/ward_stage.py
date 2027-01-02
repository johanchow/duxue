"""Student exploration uses the shared MathStage graph without adult previews or solver privileges."""

import logging
from uuid import uuid4

from app.agent_specs.contexts import build_context
from app.agent_specs.creative_work import GATE
from app.agent_specs.verdicts import normalize_judge
from app.application.ports.companion import WorkflowOutcome
from app.application.queries.run_transcript import recent_thread_utterances
from app.application.tools.workflows.courseware.mathstage_workflow import (
    Exploration,
    produce,
)
from app.contexts.tutoring.domain.mentor_courseware import CoursewareVersion
from app.contexts.tutoring.domain.tutor_permit import PROTECTED_STATUSES
from app.infrastructure.ai import components
from app.infrastructure.ai.mentor_courseware_adapters import (
    ComponentSceneMediaRenderer,
    ModelDirectorAdapter,
    ModelPedagogicalJudgeAdapter,
)
from app.infrastructure.ai.tutoring_safety import LocalSafetyScreening
from app.infrastructure.persistence.models import (
    AgentRun,
    ArtifactVersion,
    InteractiveCourseware,
    TutoringProblem,
    TutoringSession,
)

logger = logging.getLogger(__name__)


class StudentStudio:
    def __init__(self):
        self._director = ModelDirectorAdapter()
        self._judge = ModelPedagogicalJudgeAdapter()
        self._renderer = ComponentSceneMediaRenderer(guardian_view=False)

    def _check_output_safety(self, draft, *, text_preview):
        return not LocalSafetyScreening().blocks_output(
            text="\n".join(
                filter(
                    None,
                    [
                        draft.short_title,
                        draft.change_summary,
                        draft.fallback_summary,
                        text_preview,
                    ],
                )
            )
        )


def protected_thread(db, ward_id, thread_id):
    refs = db.query(AgentRun.context_refs).filter_by(
        ward_id=ward_id, thread_id=thread_id
    )
    sessions = {
        ref.split(":", 1)[1]
        for (items,) in refs
        for ref in items or []
        if ref.startswith("tutoring_session:")
    }
    return bool(
        sessions
        and db.query(TutoringProblem.id)
        .join(TutoringSession)
        .filter(
            TutoringSession.id.in_(sessions),
            TutoringSession.ward_id == ward_id,
            TutoringProblem.status.in_(PROTECTED_STATUSES),
        )
        .first()
    )


def permitted(payload, images):
    spec = components.COMPONENTS.get(GATE)
    if images and not spec.accepts_images:
        return False
    raw = components.invoke_json_component(
        spec=spec, user=build_context(GATE, payload=payload, images=images)
    )
    return normalize_judge(GATE, raw).verdict == "allow"


def generate(identifier, prompt, *, recent=(), images=(), source=None, instruction=""):
    request = {
        "instruction": instruction or prompt,
        "recent": recent,
        "artifact_type": "interactive_courseware",
    }
    if source:
        request["original_request"] = prompt
    if not permitted(request, images):
        return None
    previous = CoursewareVersion.from_dict(source) if source else None
    version, title = produce(
        StudentStudio(),
        Exploration(identifier, prompt, previous, tuple(images)),
        instruction=instruction,
        as_child=True,
    )
    if (
        previous
        and version.html_document == previous.html_document
        and version.runtime_libs == previous.runtime_libs
    ):
        return None
    review_images = (
        (*images, version.fallback_screenshot)
        if version.fallback_screenshot
        else tuple(images)
    )
    if not permitted(
        {
            **request,
            "candidate_review": {
                "title": title,
                "summary": version.fallback_summary,
                "change_summary": version.change_summary,
                "has_rendered_preview": bool(version.fallback_screenshot),
                "preview_note": "最后一张图是互动演示在沙箱中的实际渲染截图。",
            },
            "candidate_teaching": version.teaching,
            "title": title,
        },
        review_images,
    ):
        return None
    data = version.to_dict()
    data.pop("fallback_screenshot", None)
    data.update(
        ward_approved=True,
        verification_scope="principle_demo",
        version_no=(previous.version_no + 1 if previous else 1),
    )
    return (title or "互动探索")[:80], data


def create_candidate(db, invocation, *, goal, images):
    def reply(text):
        return WorkflowOutcome(
            run_status="closed",
            outcome_type="response",
            response={"kind": "text", "content": text},
        )

    if len(images) != len(invocation.turn.get("attachment_keys") or []) or not all(
        images
    ):
        return reply("图片没有读完整，请重新上传后再试。")
    rows, _ = recent_thread_utterances(
        db,
        ward_id=invocation.ward_id,
        thread_id=invocation.thread_id,
        exclude_turn_id=invocation.turn_id,
    )
    prompt = invocation.turn["content"]
    if goal and goal != prompt:
        prompt += "\n本轮探索目标：" + goal
    identifier = str(uuid4())
    db.commit()
    try:
        result = generate(identifier, prompt, recent=rows, images=images)
    except Exception:
        logger.exception("Student stage generation did not pass production")
        return reply(
            "这次互动演示没有通过检查，暂时无法打开。可以换个更简单的演示再试。"
        )
    if not result:
        return reply("我们先从原理出发。你想改变哪个条件，观察什么变化？")
    title, data = result
    return WorkflowOutcome(
        run_status="closed",
        outcome_type="response",
        response={
            "kind": "interactive_courseware",
            "artifact_type": "interactive_courseware",
            "artifact_id": identifier,
            "version": 1,
            "content": title,
        },
        reviewed_stage={
            "source": data,
            "prompt": invocation.turn.get("student_content") or prompt,
        },
    )


def persist_candidate(db, thread, interaction, candidate, *, sources):
    identifier = interaction["artifact_id"]
    row = InteractiveCourseware(
        id=identifier,
        owner_id=thread.ward_id,
        owner_role="ward",
        container_kind="interactive_stage",
        source_thread_id=thread.id,
        title=interaction["content"],
        payload={
            "owner_role": "ward",
            "source_version": interaction["version"],
            "prompt_text": candidate["prompt"],
            "version_sources": {"1": sources},
        },
    )
    db.add(row)
    db.flush()
    db.add(
        ArtifactVersion(
            artifact_id=identifier, version_no=1, payload=candidate["source"]
        )
    )
