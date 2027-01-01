"""Validate a JSON array of reviewed blank problems. Persist only with --apply."""

import argparse
from pathlib import Path

from pydantic import TypeAdapter

from app.application.commands.reviewed_bank import ReviewedQuestion, publish_question
from app.infrastructure.persistence.database import SessionLocal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    entries = TypeAdapter(list[ReviewedQuestion]).validate_json(args.file.read_bytes())
    with SessionLocal() as db:
        for item in entries:
            publish_question(db, item)
        if args.apply:
            db.commit()
        print("published" if args.apply else "dry run", len(entries))


if __name__ == "__main__":
    main()
