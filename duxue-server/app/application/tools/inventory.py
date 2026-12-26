"""Read-only projection of the same handlers and skills used for a turn."""

from app.agent_specs.blueprint_steps import WORKFLOW_ID
from app.agent_specs.mathstage import FLOW
from app.application.tools.registry import build_default_registries

FLOWS = {"problem.solve_and_verify": WORKFLOW_ID, "courseware.create_or_revise": FLOW}
MODEL_SETTINGS = {
    "media.generate_image": "IMAGE_GENERATION_MODEL",
    "media.edit_image": "IMAGE_EDIT_MODEL",
    "media.generate_audio": "TUTOR_TTS_MODEL",
}


def tool_inventory():
    tools, skills = build_default_registries()
    result = []
    for spec in sorted(tools.list_specs(), key=lambda item: item.id):
        handler = tools.get_handler(spec.handler_id)
        result.append(
            {
                **spec.model_dump(mode="json", exclude_none=True),
                "handler": f"{handler.__module__}.{handler.__name__}",
                "workflow": FLOWS.get(spec.id),
                "model_setting": MODEL_SETTINGS.get(spec.id),
                "skills": sorted(
                    s.id for s in skills.list_specs() if spec.id in s.tools
                ),
            }
        )
    return result
