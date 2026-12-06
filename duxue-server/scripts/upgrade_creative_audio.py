"""Enable creative audio in the current test Admin working draft."""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from app.agent_runtime.skill_catalog import bootstrap_skills
from app.agent_runtime.tool_catalog import CREATIVE_AUDIO_TOOL, bootstrap_tools
from app.agent_specs.admin_bundle import compile_bundle, contract_compatibility
from app.agent_specs.configuration import fetch_admin_snapshot
from app.agent_specs.creative_delivery import (
    AUDIO_AUTHOR_INSTRUCTIONS,
    AUDIO_REVIEW_INSTRUCTIONS,
    AUDIO_TOOL_TOKEN,
)
from app.agent_specs.education_workspace import contracts


def upgrade(record):
    result = deepcopy(record)
    bundle = result["bundle"]
    files = bundle["files"]
    files.setdefault(CREATIVE_AUDIO_TOOL, deepcopy(bootstrap_tools()[CREATIVE_AUDIO_TOOL]))
    skill_name = "skills/edu.creative_studio.json"
    declared_skill = bootstrap_skills()[skill_name]
    skill = files.setdefault(skill_name, deepcopy(declared_skill))
    if "media.generate_audio" not in skill["tools"]:
        skill["tools"].append("media.generate_audio")
        skill["description"] += " 也用于创作朗读、演讲示范或节奏跟读音频。"

    author_path = "agents/edu.creative-author.json"
    author = files[author_path]
    author["output_schema"] = contracts(files)[author_path]["output_schema"]
    prompt = author["prompt"]
    if AUDIO_AUTHOR_INSTRUCTIONS.strip() not in prompt["template"]:
        prompt["template"] = (
            prompt["template"].replace(
                '"media.generate_image"|"media.edit_image"',
                f'"media.generate_image"|{AUDIO_TOOL_TOKEN}|"media.edit_image"',
            )
            + "\n"
            + AUDIO_AUTHOR_INSTRUCTIONS
        )
    review = files["agents/edu.creative-review.json"]["prompt"]
    if AUDIO_REVIEW_INSTRUCTIONS not in review["template"]:
        review["template"] += "\n" + AUDIO_REVIEW_INSTRUCTIONS

    bundle["compatibility"] = contract_compatibility(files)
    result["digest"] = compile_bundle(bundle).digest
    result["kind"] = "draft"
    result["migration_source"] = {key: record[key] for key in ("id", "kind", "revision", "digest")}
    if result["migration_source"]["kind"] == "draft":
        result["migration_source"]["revision"] = int(record["revision"])
    return result


def main():
    current = fetch_admin_snapshot("working-draft")
    upgraded = upgrade(current)
    if upgraded["digest"] != current["digest"]:
        subprocess.run(
            ["npx", "--no-install", "tsx", "scripts/setup.ts", "import-upgrade", "-"],
            cwd=SERVER.parent / "duxue-admin",
            input=json.dumps(upgraded, ensure_ascii=False),
            text=True,
            check=True,
        )
    verified = fetch_admin_snapshot("working-draft")
    if verified["digest"] != upgraded["digest"]:
        raise RuntimeError("creative audio Admin read-back digest mismatch")
    print(f"Admin draft {verified['id']} revision={verified['revision']} digest={verified['digest']}")


if __name__ == "__main__":
    main()
