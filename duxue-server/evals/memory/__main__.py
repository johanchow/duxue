"""Unified CLI entrypoint for Memory QA Report (Extraction + Paired Teaching Value).

Usage:
    ENV_FILE=.env .venv/bin/python -m evals.memory --mode mock
    ENV_FILE=.env .venv/bin/python -m evals.memory --mode live --out var/evals/memory_qa_live.json
"""

from __future__ import annotations

import argparse
import json
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

from evals.memory.runner import run_l2_extraction_eval, run_l3_l4_ablation_eval


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Duxue Unified Memory QA Report")
    parser.add_argument("--mode", choices=["live", "mock"], default="live")
    parser.add_argument("--suite", choices=["all", "l2", "l4"], default="all")
    parser.add_argument("--actor-model", default="qwen3.8-flash")
    parser.add_argument("--judge-model", default="qwen3.7-plus")
    parser.add_argument("--out", default="")
    parser.add_argument("--admin-snapshot", type=Path)
    args = parser.parse_args()

    scope = nullcontext()
    if args.mode == "live":
        from app.agent_specs.configuration import (
            load_evaluation_snapshot,
            select_offline_snapshot,
        )
        from app.agent_specs.definitions import use_definitions

        record = load_evaluation_snapshot(snapshot_file=args.admin_snapshot)
        scope = use_definitions(select_offline_snapshot(record).catalog)
    with scope:
        _run(args)


def _run(args: argparse.Namespace) -> None:
    report: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
    }
    redlines: dict[str, int] = {}
    if args.suite in ("all", "l2"):
        l2 = run_l2_extraction_eval(mode=args.mode, actor_model=args.actor_model)
        report["extraction"] = l2
        redlines.update(l2["redlines"])
    if args.suite in ("all", "l4"):
        l4 = run_l3_l4_ablation_eval(
            mode=args.mode, actor_model=args.actor_model, judge_model=args.judge_model
        )
        report["teaching_value"] = l4
        redlines.update(l4["redlines"])

    report["redlines_summary"] = {
        "all_zero": all(v == 0 for v in redlines.values()),
        "violations": {k: v for k, v in redlines.items() if v != 0},
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== Memory QA Report ===")
    summary: dict = {"redlines_summary": report["redlines_summary"]}
    if "extraction" in report:
        summary["extraction_trends"] = report["extraction"]["trends"]
    if "teaching_value" in report:
        summary["teaching_value_trends"] = report["teaching_value"]["trends"]
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
