"""Add general oral feedback-timing guidance to tutoring.turn in Admin working draft."""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from app.agent_specs.admin_bundle import compile_bundle, contract_compatibility
from app.agent_specs.configuration import fetch_admin_snapshot

MARKER = "[oral-feedback-preference.v1]"
ORAL_FEEDBACK_RULE = (
    f"{MARKER}\n"
    "当 context.session.feedback_timing == \"after_speaking\"（口语“说完再纠正”偏好）"
    "且学生本轮未明确要求立即纠错时：若学生仍在表达或表示尚未说完，先简短倾听、鼓励并等待学生把想说的内容说完，"
    "不要打断学生或提前指出语法、用词、时态或发音错误；待学生说完或明确要求反馈时，再集中针对具体表达给出反馈与引导。"
    "当 context.session.current_instruction_takes_precedence 为真且学生本轮明确提出与偏好不同的即时要求时，"
    "以学生本轮明确要求为准。仅依据当前观察到的实际表达反馈，不因单次尝试推断或宣称学生已长期掌握。"
)


def upgrade_prompts(files: dict) -> None:
    unit = files.get("agents/tutoring.turn.json")
    if not unit:
        raise ValueError("Missing agents/tutoring.turn.json in Admin bundle")
    template = unit["prompt"]["template"]
    if MARKER not in template:
        unit["prompt"]["template"] = template.rstrip() + "\n\n" + ORAL_FEEDBACK_RULE + "\n"


def upgrade(record: dict) -> dict:
    result = deepcopy(record)
    bundle = result["bundle"]
    files = bundle["files"]
    upgrade_prompts(files)
    bundle["compatibility"] = contract_compatibility(files)
    result["digest"] = compile_bundle(bundle).digest
    result["kind"] = "draft"
    result["migration_source"] = {
        key: record[key] for key in ("id", "kind", "revision", "digest")
    }
    if result["migration_source"]["kind"] == "draft":
        result["migration_source"]["revision"] = int(record["revision"])
    return result


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv(SERVER / ".env", override=False)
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
        raise RuntimeError("Oral feedback prompt Admin read-back digest mismatch")
    print(
        f"Admin draft {verified['id']} revision={verified['revision']} digest={verified['digest']}"
    )


if __name__ == "__main__":
    main()
