"""Bind the active tool and skill contracts to application handlers."""

from app.agent_runtime.registry import SkillRegistry, ToolRegistry
from app.agent_runtime.tool_catalog import bootstrap_tools
from app.application.tools.atomic.operations import (
    handle_artifact_create_or_revise,
    handle_artifact_get_view,
    handle_math_compute,
    handle_study_get_focus_state,
    handle_ward_context_read_summary,
    handle_web_search,
)
from app.application.tools.workflows.courseware.handler import handle_courseware
from app.application.tools.workflows.problem_solving.handler import (
    handle_problem_solving_solve_and_verify,
)


def handle_load_skill(args, ctx):
    return {"skill_id": args["skill_id"]}


def build_default_registries() -> tuple[ToolRegistry, SkillRegistry]:
    from app.agent_runtime.skill_catalog import bootstrap_skills
    from app.agent_specs.definitions import active_definitions

    active = active_definitions()
    tool_declarations = getattr(active, "education_tools", None) or bootstrap_tools()
    tool_reg = ToolRegistry()
    for spec in tool_declarations.values():
        tool_reg.register_spec(spec)
    tool_reg.register_handler("agent.load_skill", handle_load_skill)
    tool_reg.register_handler("study.get_focus_state", handle_study_get_focus_state)
    tool_reg.register_handler(
        "ward_context.read_summary", handle_ward_context_read_summary
    )
    tool_reg.register_handler("math.compute", handle_math_compute)
    tool_reg.register_handler("web.search", handle_web_search)
    from app.application.tools.atomic.attachment_parser import (
        handle_media_parse_attachment,
    )
    from app.application.tools.atomic.audio_tools import handle_media_generate_audio
    from app.application.tools.atomic.creative_tools import (
        handle_artifact_compile_export,
        handle_diagram_render_and_verify,
        handle_media_generate_image,
    )
    from app.application.tools.atomic.image_tools import (
        handle_image_annotate_overlay,
        handle_image_crop_region,
        handle_image_inspect_crop,
        handle_media_edit_image,
    )

    tool_reg.register_handler(
        "diagram.render_and_verify", handle_diagram_render_and_verify
    )
    tool_reg.register_handler("artifact.compile_export", handle_artifact_compile_export)
    tool_reg.register_handler("media.generate_image", handle_media_generate_image)
    tool_reg.register_handler("media.generate_audio", handle_media_generate_audio)
    tool_reg.register_handler("media.edit_image", handle_media_edit_image)
    tool_reg.register_handler("media.parse_attachment", handle_media_parse_attachment)
    tool_reg.register_handler("image.inspect_crop", handle_image_inspect_crop)
    tool_reg.register_handler("image.crop_region", handle_image_crop_region)
    tool_reg.register_handler("image.annotate_overlay", handle_image_annotate_overlay)
    tool_reg.register_handler(
        "problem.solve_and_verify", handle_problem_solving_solve_and_verify
    )
    tool_reg.register_handler(
        "artifact.create_or_revise", handle_artifact_create_or_revise
    )
    tool_reg.register_handler("artifact.get_view", handle_artifact_get_view)
    tool_reg.register_handler("courseware.create_or_revise", handle_courseware)
    tool_reg.validate_alignment()

    skill_reg = SkillRegistry()
    declarations = getattr(active, "education_skills", None) or bootstrap_skills()
    for spec in declarations.values():
        skill_reg.register_skill(spec)
    skill_reg.validate_against_tools(tool_reg)
    return tool_reg, skill_reg
