"""Poll a durable, versioned solve request on the isolated solving queue."""

from app.application.commands.problem_solving import ExecuteDossierSolveCommand
from app.application.commands.solve_dispatch import claim_solve, finish_solve
from app.bootstrap.math_engine import math_engine
from app.infrastructure.persistence.database import SessionLocal

SOLVING_QUEUE = "solving"
SOLVE_TASK_NAME = "duxue.solve_problem_dossier"


def solve_problem_dossier() -> dict:
    from app.agent_specs.release_runtime import pin_release
    from app.application.queries.run_transcript import current_turn_images
    from app.infrastructure.persistence.models import ProblemDossierRecord

    with SessionLocal() as db:
        claim = claim_solve(db)
        if claim is None:
            return {"status": "idle"}
        event_id, attempt, dossier_id, keys, version = claim
        row = db.get(ProblemDossierRecord, dossier_id)
        if (
            row is None
            or row.status != "pending"
            or row.stem.get("stem_version", 1) != version
        ):
            finish_solve(db, event_id, attempt)
            return {"status": "obsolete"}
        owner = row.owner_ward_id
        db.commit()
        images = current_turn_images(owner, keys) if keys else []
        if len(images) != len(keys) or not all(images):
            raise ValueError("solve_attachment_unavailable")
        with pin_release():
            settled = ExecuteDossierSolveCommand(db, math_engine=math_engine()).execute(
                dossier_id=dossier_id,
                images=images,
                expected_version=version,
            )
        if not finish_solve(db, event_id, attempt):
            return {"status": "obsolete"}
        return {
            "dossier_id": dossier_id,
            "status": settled.status,
            "confidence": settled.confidence,
            "tier": settled.tier,
        }
