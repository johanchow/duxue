"""CLI to import China Skill Taxonomy JSON data into PostgreSQL Curriculum tables.

Usage:
    cd duxue-server
    ENV_FILE=.env .venv/bin/python scripts/import_china_skill_taxonomy.py --data-dir /path/to/china-skill-taxonomy/data
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.application.commands.curriculum_import import import_china_skill_taxonomy
from app.infrastructure.persistence.database import SessionLocal


def main() -> int:
    parser = argparse.ArgumentParser(description="Import China Skill Taxonomy into Curriculum tables")
    parser.add_argument("--data-dir", required=True, type=Path, help="Path to china-skill-taxonomy/data directory")
    parser.add_argument("--release-version", default=None, help="Override release_version (default: cst-<manifest version>)")
    parser.add_argument("--subjects", default="", help="Optional comma-separated subject codes/names to filter")
    args = parser.parse_args()

    subjects = {s.strip() for s in args.subjects.split(",") if s.strip()} or None
    with SessionLocal() as db:
        summary = import_china_skill_taxonomy(
            db,
            args.data_dir,
            release_version=args.release_version,
            subjects=subjects,
        )
        db.commit()

    print(
        f"Imported release={summary.release_version}: "
        f"releases={summary.releases} (skipped={summary.skipped_subjects}), "
        f"nodes(subject={summary.nodes_subject}, concept={summary.nodes_concept}, objective={summary.nodes_objective}), "
        f"relations={summary.relations}, mappings={summary.mappings}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
