"""Compile Git-owned Skill instructions with restricted snapshot permissions."""

from functools import lru_cache
from pathlib import Path

import yaml

from app.agent_runtime.registry import SkillRegistry


@lru_cache(maxsize=1)
def bootstrap_skills():
    root = Path(__file__).resolve().parent
    skills = {}
    for path in sorted(root.glob("*/SKILL.md")):
        prefix, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
        data = yaml.safe_load(header)
        spec = data["metadata"]
        name = data["name"]
        if (
            prefix
            or name != path.parent.name
            or not body.strip()
            or spec["id"] != "edu." + name.replace("-", "_")
        ):
            raise ValueError(f"invalid skill: {path}")
        key = f"skills/{spec['id']}.json"
        if key in skills:
            raise ValueError(f"duplicate skill: {path}")
        skills[key] = {
            **spec,
            "description": data["description"],
            "instructions": body.strip(),
        }
    if not skills:
        raise ValueError("missing SKILL.md packages")
    return skills


def configured_skills(files):
    declarations = bootstrap_skills().copy()
    registry = SkillRegistry()
    for path, policy in files.items():
        if not path.startswith("skills/"):
            continue
        if path not in declarations or not isinstance(policy, dict):
            raise ValueError(f"{path}: invalid skill policy")
        baseline = declarations[path]
        for field in ("id", "kind", "output_artifact_type"):
            if field in policy and policy[field] != baseline.get(field):
                raise ValueError(f"{path}: protected {field} changed")
        if "required_gates" in policy and set(policy["required_gates"]) != set(
            baseline["required_gates"]
        ):
            raise ValueError(f"{path}: mandatory gates changed")
        declaration = declarations[path] = {
            **baseline,
            **{k: policy[k] for k in ("allowed_roles", "tools") if k in policy},
        }
        registry.register_skill(declaration)
        if not set(declaration["allowed_roles"]).issubset(baseline["allowed_roles"]):
            raise ValueError(f"{path}: role authority cannot expand")
        if not set(declaration["tools"]).issubset(baseline["tools"]):
            raise ValueError(f"{path}: tool authority cannot expand")
        for command in {
            "artifact.create_or_revise",
            "courseware.create_or_revise",
        } & set(baseline["tools"]):
            if command not in declaration["tools"]:
                raise ValueError(f"{path}: missing execution tool {command}")
    return declarations
