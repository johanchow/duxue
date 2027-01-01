"""Bind the active tool and skill contracts to application handlers."""

from pydantic import ConfigDict
from typing_extensions import Required, TypedDict

from app.agent_runtime.registry import SkillRegistry, ToolRegistry
from app.agent_runtime.tool_definition import tool
from app.application.tools.atomic.operations import (
    handle_artifact_create_or_revise,
    handle_artifact_get_view,
    handle_math_compute,
    handle_memory_open_pages,
    handle_memory_query_topic,
    handle_study_get_focus_state,
    handle_ward_context_read_summary,
)
from app.application.tools.atomic.search import handle_web_search
from app.application.tools.atomic.web_fetch import handle_web_fetch
from app.application.tools.catalog import bootstrap_tools
from app.application.tools.workflows.courseware.handler import handle_courseware
from app.application.tools.workflows.problem_solving.handler import (
    handle_problem_solving_solve_and_verify,
)


class AgentLoadSkillArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    skill_id: Required[str]


@tool(
    "agent.load_skill",
    domain="agent",
    description="按需加载指定教育 Skill 的详细 SOP 指令并解锁其专属工具。",
    timeout_ms=1000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_load_skill(args: AgentLoadSkillArgs, ctx):
    return {"skill_id": args["skill_id"]}


def handlers():
    """Explicit application bindings. IDs and schemas live on the handlers."""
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

    return (
        handle_artifact_compile_export,
        handle_artifact_create_or_revise,
        handle_artifact_get_view,
        handle_courseware,
        handle_diagram_render_and_verify,
        handle_image_annotate_overlay,
        handle_image_crop_region,
        handle_image_inspect_crop,
        handle_load_skill,
        handle_math_compute,
        handle_memory_open_pages,
        handle_memory_query_topic,
        handle_media_edit_image,
        handle_media_generate_audio,
        handle_media_generate_image,
        handle_media_parse_attachment,
        handle_problem_solving_solve_and_verify,
        handle_study_get_focus_state,
        handle_ward_context_read_summary,
        handle_web_fetch,
        handle_web_search,
    )


def build_default_registries() -> tuple[ToolRegistry, SkillRegistry]:
    from app.agent_specs.definitions import active_definitions
    from app.application.skills.catalog import bootstrap_skills

    active = active_definitions()
    tool_declarations = getattr(active, "education_tools", None) or bootstrap_tools()
    tool_reg = ToolRegistry()
    for spec in tool_declarations.values():
        tool_reg.register_spec(spec)
    for handler in handlers():
        tool_reg.register_handler(handler.tool_spec["id"], handler)
    tool_reg.validate_alignment()

    skill_reg = SkillRegistry()
    declarations = getattr(active, "education_skills", None) or bootstrap_skills()
    for spec in declarations.values():
        skill_reg.register_skill(spec)
    skill_reg.validate_against_tools(tool_reg)
    return tool_reg, skill_reg
