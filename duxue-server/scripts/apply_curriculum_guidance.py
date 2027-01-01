"""Idempotently overlay L1 teaching guidance and aliases onto published Curriculum nodes.

Usage:
    cd duxue-server
    ENV_FILE=.env .venv/bin/python scripts/apply_curriculum_guidance.py \\
        --file data/curriculum/l1_humanities_guidance.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.application.commands.curriculum_import import apply_curriculum_guidance
from app.infrastructure.persistence.database import SessionLocal


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--file",
        type=Path,
        required=True,
        help="Path to a reviewed L1 guidance JSON overlay file",
    )
    parser.add_argument(
        "--release-version",
        default=None,
        help="Optional explicit CurriculumRelease version (defaults to latest published per subject)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate without committing")
    args = parser.parse_args()

    with SessionLocal() as db:
        summary = apply_curriculum_guidance(
            db, args.file, release_version=args.release_version
        )
        if args.dry_run:
            db.rollback()
            print(f"[DRY-RUN] {summary}")
        else:
            db.commit()
            print(f"[COMMITTED] {summary}")


if __name__ == "__main__":
    main()
