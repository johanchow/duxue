"""Enable distinct skill steps and Ward story images in the current test Admin working draft."""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from app.agent_specs.admin_bundle import compile_bundle, contract_compatibility
from app.agent_specs.configuration import fetch_admin_snapshot
from app.agent_specs.creative_work import AUTHOR, GATE


OLD_RULE = "不得重复调用 completed_steps 中已成功的技能"
STEP_RULE = (
    "对照 completed_steps 判断具体目标是否已完成。不同材料、独立交付对象或明确的修订可复用同一技能，"
    "分别给出仅包含当前目标的 sub_goal。用户要求分别交付时每步只做一份，保留适用的共同约束。"
    "不要重做已完成的目标，不要仅改写措辞来重复调用。遵守 remaining_skill_budget"
)
REVIEW_SCOPE = (
    "复合任务逐份验收。instruction 是本次交付目标，context.original_request 提供整体背景和共同约束。"
    "核验本次产物及其适用约束，不要求把其他独立成果合入当前产物。"
    "只有 context.photo_review_target 存在时才允许返回 photo_repair。"
    "没有可见算式时 calculations 返回空数组。每条算式只填 expression 和 displayed_answer 两个字符串。"
)


def upgrade_prompts(files):
    for name in ("edu.main-agent", "edu.skill-planner"):
        unit = files.get(f"agents/{name}.json")
        if unit:
            prompt = unit["prompt"]
            prompt["template"] = prompt["template"].replace(OLD_RULE, STEP_RULE)
    review = files.get("agents/edu.creative-review.json")
    if review and REVIEW_SCOPE not in review["prompt"]["template"]:
        review["prompt"]["template"] += "\n" + REVIEW_SCOPE


def upgrade(record):
    result = deepcopy(record)
    bundle = result["bundle"]
    files = bundle["files"]
    upgrade_prompts(files)
    if files[f"gates/{GATE}.json"].get("accepts_images") is not True:
        raise ValueError("Ward authorship gate needs image support")
    files[f"agents/{AUTHOR}.json"]["accepts_images"] = True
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
        raise RuntimeError("Agent execution Admin read-back digest mismatch")
    print(f"Admin draft {verified['id']} revision={verified['revision']} digest={verified['digest']}")


if __name__ == "__main__":
    main()
