"""Bootstrap declarations and code-owned ceilings for the unified Tool catalog."""

from functools import lru_cache
import json
from pathlib import Path

from app.agent_runtime.registry import ToolRegistry


@lru_cache(maxsize=1)
def bootstrap_tools() -> dict[str, dict]:
    directory = Path(__file__).with_name("tools")
    return {
        "tools/" + path.name: json.loads(path.read_text())
        for path in sorted(directory.glob("*.json"))
    }


_OPTIONAL_PHASE1_TOOLS = frozenset(
    {
        "tools/diagram.render_and_verify.json",
        "tools/artifact.compile_export.json",
        "tools/image.crop_region.json",
        "tools/image.annotate_overlay.json",
        "tools/media.edit_image.json",
        "tools/media.parse_attachment.json",
    }
)


CREATIVE_AUDIO_TOOL = "tools/media.generate_audio.json"


def configured_tools(files: dict[str, dict]) -> dict[str, dict]:
    declarations = {
        path: spec for path, spec in files.items() if path.startswith("tools/")
    }
    if not declarations:
        return {}
    defaults = bootstrap_tools()
    required_keys = set(defaults.keys()) - _OPTIONAL_PHASE1_TOOLS - {CREATIVE_AUDIO_TOOL}
    if not required_keys.issubset(declarations.keys()) or not set(declarations.keys()).issubset(defaults.keys()):
        raise ValueError("incomplete education tool catalog")
    merged = {**{k: defaults[k] for k in _OPTIONAL_PHASE1_TOOLS if k in defaults}, **declarations}
    registry = ToolRegistry()
    for path, declaration in merged.items():
        registry.register_spec(declaration)
        baseline = defaults[path]
        for field in ("id", "kind", "owner_domain", "access", "handler_id"):
            if declaration.get(field) != baseline.get(field):
                raise ValueError(f"{path}: protected {field} changed")
        if declaration["timeout_ms"] > baseline["timeout_ms"]:
            raise ValueError(f"{path}: timeout_ms cannot exceed code ceiling")
    return merged
