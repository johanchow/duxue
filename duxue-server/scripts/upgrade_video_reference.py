"""Upgrade a local Admin draft only. Run as python -m scripts.upgrade_video_reference INPUT OUTPUT."""

import argparse
import json
from copy import deepcopy
from pathlib import Path

from app.agent_specs import education_workspace, web_search
from app.agent_specs.admin_bundle import compile_bundle, contract_compatibility, digest
from app.agent_specs.creative_delivery import VIDEO_AUTHOR_INSTRUCTIONS


def upgrade(record: dict) -> dict:
    if record["kind"] != "draft" or digest(record["bundle"]) != record["digest"]:
        raise ValueError("Expected an intact Admin draft")
    result = deepcopy(record)
    bundle = result["bundle"]
    files = bundle["files"]
    contracts = education_workspace.contracts(files)
    for name, definition, field in (
        ("edu.main-agent", "SearchStep", "mode"),
        ("edu.talk-plan", "SearchStep", "mode"),
        ("edu.creative-author", "CreativeBlock", "kind"),
    ):
        key = f"agents/{name}.json"
        if key not in files:
            continue
        props = files[key]["output_schema"]["$defs"][definition]["properties"]
        current = contracts[key]["output_schema"]["$defs"][definition]["properties"][field]
        props[field]["enum"] = current["enum"]
    if web_search.FILE in files:
        mode = files[web_search.FILE]["input_schema"]["properties"]["mode"]
        mode["enum"] = list(web_search.CONTRACT["input_schema"]["properties"]["mode"]["enum"])
    prompt = files["agents/edu.creative-author.json"]["prompt"]
    if VIDEO_AUTHOR_INSTRUCTIONS.strip() not in prompt["template"]:
        prompt["template"] += "\n" + VIDEO_AUTHOR_INSTRUCTIONS
    bundle["compatibility"] = contract_compatibility(files)
    result["digest"] = compile_bundle(bundle).digest
    if result["digest"] != record["digest"]:
        result["migration_source"] = {
            key: record[key] for key in ("kind", "id", "revision", "digest")
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    upgraded = upgrade(json.loads(args.source.read_text(encoding="utf-8")))
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(upgraded, out, indent=2, ensure_ascii=False)
        out.write("\n")
