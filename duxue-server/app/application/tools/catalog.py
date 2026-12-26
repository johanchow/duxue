"""Export decorated handlers and apply optional, restrictive execution limits."""

from functools import lru_cache

from app.agent_runtime.registry import ToolRegistry

CREATIVE_AUDIO_TOOL = "tools/media.generate_audio.json"


@lru_cache(maxsize=1)
def bootstrap_tools() -> dict[str, dict]:
    from app.application.tools.registry import handlers

    tools = {}
    for handler in handlers():
        spec = handler.tool_spec
        key = f"tools/{spec['id']}.json"
        if key in tools:
            raise ValueError(f"duplicate tool: {key}")
        tools[key] = spec
    return tools


def configured_tools(files: dict[str, dict]) -> dict[str, dict]:
    tools = bootstrap_tools().copy()
    for path, policy in files.items():
        if not path.startswith("tools/"):
            continue
        if path not in tools or not isinstance(policy, dict):
            raise ValueError(f"{path}: invalid tool policy")
        baseline = tools[path]
        for field in ("id", "kind", "owner_domain", "access", "handler_id"):
            if field in policy and policy[field] != baseline[field]:
                raise ValueError(f"{path}: protected {field} changed")
        # Handler annotations own the schema, including when a snapshot contains
        # an older exported copy. Only narrower roles and timeouts are applied.
        spec = {
            **baseline,
            **{k: policy[k] for k in ("timeout_ms", "allowed_roles") if k in policy},
        }
        ToolRegistry().register_spec(spec)
        if spec["timeout_ms"] > baseline["timeout_ms"]:
            raise ValueError(f"{path}: timeout_ms cannot exceed code ceiling")
        if not set(spec["allowed_roles"]).issubset(baseline["allowed_roles"]):
            raise ValueError(f"{path}: roles exceed code ceiling")
        tools[path] = spec
    return tools
