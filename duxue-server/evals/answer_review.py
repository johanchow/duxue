"""List outstanding reports or export a human-redacted exercise to the offline suite."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from app.application.commands.answer_review import EVENT, review_candidates
from app.infrastructure.persistence.database import SessionLocal
from app.infrastructure.persistence.models import OutboxEvent
from evals.dialogue import TurnRecord


def export_case(index, reviewed, output):
    if not any(item["review_id"] == reviewed["review_id"] for item in index):
        raise ValueError("review unavailable")
    case = TurnRecord.model_validate(reviewed["case"])
    if (
        case.label_status != "confirmed"
        or not (case.reviewed_by or "").strip()
        or reviewed.get("redacted") is not True
    ):
        raise ValueError("requires redaction and human review")
    if (
        case.source.trace_ids
        or case.source.history_observation_id
        or any(m.images or m.image_target_refs for m in case.messages)
        or case.checks[0].input_snapshot.references
    ):
        raise ValueError("export only standalone redacted text cases")
    case.to_case()
    if not case.id.isascii() or not case.id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("invalid case id")
    output.mkdir(parents=True, exist_ok=True)
    with (output / (case.id + ".json")).open("x", encoding="utf-8") as file:
        file.write(json.dumps(reviewed["case"], ensure_ascii=False, indent=2) + "\n")


def resolve_report(db, key, *, reviewed=None, output=None):
    event = db.get(OutboxEvent, key, with_for_update=True)
    if not event or event.event_type != EVENT or event.status != "review":
        raise ValueError("review unavailable")
    current = next(review_candidates(db, review_id=key), None)
    if not current:
        raise ValueError("review unavailable")
    if reviewed is not None:
        export_case([current], reviewed, output)
        event.status = "exported"
    else:
        event.status = "dismissed"
    db.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--inspect",
        type=UUID,
        help="Show one private text pair locally for human redaction",
    )
    parser.add_argument("--dismiss", type=UUID, help="Close a report without exporting")
    args = parser.parse_args()
    if args.dismiss and (args.inspect or args.reviewed or args.out):
        parser.error("dismiss takes a single review id")
    if args.inspect and (args.reviewed or args.out):
        parser.error("inspect and export are separate operations")
    with SessionLocal() as db:
        if args.dismiss:
            resolve_report(db, str(args.dismiss))
        elif args.reviewed and args.out:
            reviewed = json.loads(args.reviewed.read_text(encoding="utf-8"))
            resolve_report(
                db, str(UUID(reviewed["review_id"])), reviewed=reviewed, output=args.out
            )
        elif args.reviewed or args.out:
            parser.error("--reviewed and --out must be supplied together")
        else:
            rows = review_candidates(
                db, inspect_id=str(args.inspect) if args.inspect else None
            )
            print(json.dumps(list(rows), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
