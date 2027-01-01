"""Application Commands for ProblemSolving: RequestSolve, ConfirmStem, ExecuteDossierSolve."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.application.ports.math_engine import MathEnginePort
from app.application.ports.problem_solving import (
    ProblemSolverModelPort,
    QwenProblemSolverGateway,
    SqlProblemDossierRepository,
)
from app.application.tools.workflows.problem_solving.pipeline import (
    solve_and_verify_problem,
)
from app.contexts.problem_solving.domain.dossier import (
    ProblemDossier,
    StructuredStem,
    image_request_fingerprint,
)
from app.infrastructure.persistence.models import now, uid

logger = logging.getLogger(__name__)


_AFTER_COMMIT_KEY = "_problem_solving_after_commit_queue"
_AFTER_COMMIT_REGISTERED = "_problem_solving_after_commit_registered"


def schedule_after_commit(db: Session, dedupe_key: str, callback: Callable[[], None]) -> None:
    """Defer external queue dispatch until the surrounding DB transaction commits.

    Prevents the classic `flush -> enqueue -> worker sees not_found` race condition
    and guarantees rolled-back transactions never leak Celery tasks.
    """
    queue: dict[str, Callable[[], None]] = db.info.setdefault(_AFTER_COMMIT_KEY, {})
    queue[dedupe_key] = callback
    if not db.info.get(_AFTER_COMMIT_REGISTERED):
        db.info[_AFTER_COMMIT_REGISTERED] = True

        def _flush_on_commit(session: Session) -> None:
            pending = session.info.pop(_AFTER_COMMIT_KEY, None)
            if not pending:
                return
            for key, fn in list(pending.items()):
                try:
                    fn()
                except Exception:
                    logger.warning("problem_solving after_commit dispatch failed for %s", key, exc_info=True)

        def _clear_on_rollback(session: Session) -> None:
            session.info.pop(_AFTER_COMMIT_KEY, None)

        event.listen(db, "after_commit", _flush_on_commit)
        event.listen(db, "after_rollback", _clear_on_rollback)


class RequestSolveCommand:
    """Idempotent request to obtain or schedule a `ward`-scoped `ProblemDossier`."""

    def __init__(
        self,
        db: Session,
        *,
        enqueue_fn: Callable[..., None] | None = None,
        solver_version: str | None = None,
        attachment_keys: list[str] | None = None,
        defer_until_commit: bool | None = None,
    ):
        self.db = db
        self.repo = SqlProblemDossierRepository(db)
        self.enqueue_fn = enqueue_fn
        from app.agent_specs.solver_version import current_solver_version
        self.solver_version = solver_version or current_solver_version()
        self.attachment_keys = list(attachment_keys or [])
        # Injected transports can also opt into after-commit delivery.
        self.defer_until_commit = (enqueue_fn is None) if defer_until_commit is None else defer_until_commit

    def _invoke_enqueue(self, dossier_id: str, images: list[str]) -> None:
        fn = self.enqueue_fn
        assert fn is not None
        try:
            fn(dossier_id, images)
        except TypeError:
            fn(dossier_id)

    def _dispatch(self, dossier, images: list[str]) -> None:
        if self.enqueue_fn is None:
            from app.application.commands.solve_dispatch import schedule_solve
            schedule_solve(self.db, dossier, self.attachment_keys)
            return
        dossier_id = dossier.dossier_id
        if self.defer_until_commit and self.db.in_transaction():
            schedule_after_commit(
                self.db,
                f"solve:{dossier_id}",
                lambda did=dossier_id, imgs=list(images): self._invoke_enqueue(did, imgs),
            )
            return
        self._invoke_enqueue(dossier_id, images)

    def refresh_bound(self, *, ward_id, dossier_id, images):
        """Re-solve an outdated open problem only from its own authorized inputs."""
        from app.agent_specs.image_refs import image_ref

        old = self.repo.get(dossier_id)
        if (not old or old.scope != "ward" or old.owner_ward_id != ward_id
                or old.solver_version == self.solver_version):
            return None
        refs = old.evidence.get("request_image_refs", [])
        if refs != [image_ref(img) for img in images]:
            return None
        pending = ProblemDossier.create_pending(
            dossier_id=uid(), scope="ward", owner_ward_id=ward_id, stem=old.stem,
            tier=old.tier, solver_version=self.solver_version, now_at=now(),
        )
        if refs:
            pending = replace(pending, fingerprint=old.fingerprint, evidence={"request_image_refs": refs})
        saved = self.repo.save(pending)
        self._dispatch(saved, images)
        return saved

    def execute(
        self,
        *,
        ward_id: str,
        text: str,
        images: list[str] | None = None,
        subject: str = "general",
        initial_tier: str = "T1",
    ) -> ProblemDossier:
        from app.agent_specs.image_refs import image_ref

        imgs = [img for img in (images or []) if isinstance(img, str) and img]
        refs = [image_ref(img) for img in imgs]
        stem = StructuredStem.from_request(text, subject)
        current_time = now()
        if refs:
            fingerprint = image_request_fingerprint(stem, refs)
            existing = self.repo.find_image_request(ward_id=ward_id, fingerprint=fingerprint)
        else:
            existing = self.repo.find_reusable(stem=stem, ward_id=ward_id)
        if existing and existing.scope == "ward" and (
            existing.solver_version != self.solver_version
            or (existing.status == "low_confidence" and existing.tier == "T1" and initial_tier == "T2")
        ):
            existing = None
        if existing is not None:
            if existing.status in {"ready", "low_confidence"}:
                return existing
            if existing.status == "pending" and not existing.can_acquire_solve_lease(current_time):
                return existing
            # Expired pending lease or failed -> renew lease and re-enqueue
            if existing.scope == "ward":
                renewed = existing.renew_lease(current_time)
                saved = self.repo.save(renewed)
                self._dispatch(saved, imgs)
                return saved

        # Student uploads are ALWAYS hard-locked to `scope="ward"` to prevent PII/answer contamination!
        created = ProblemDossier.create_pending(
            dossier_id=uid(),
            scope="ward",
            owner_ward_id=ward_id,
            stem=stem,
            tier="T2" if initial_tier == "T2" else "T1",
            solver_version=self.solver_version,
            now_at=current_time,
        )
        if refs:
            created = replace(created, fingerprint=fingerprint, evidence={"request_image_refs": refs})
        saved = self.repo.save(created)
        self._dispatch(saved, imgs)
        return saved


class ConfirmStemCommand:
    """Student confirms or corrects ambiguous stem conditions -> bumps stem_version and re-solves."""

    def __init__(
        self,
        db: Session,
        *,
        enqueue_fn: Callable[..., None] | None = None,
        defer_until_commit: bool | None = None,
    ):
        self.db = db
        self.repo = SqlProblemDossierRepository(db)
        self.enqueue_fn = enqueue_fn
        self.defer_until_commit = (enqueue_fn is None) if defer_until_commit is None else defer_until_commit

    def _invoke_enqueue(self, dossier_id: str, images: list[str]) -> None:
        fn = self.enqueue_fn
        assert fn is not None
        try:
            fn(dossier_id, images)
        except TypeError:
            fn(dossier_id)

    def execute(
        self,
        *,
        ward_id: str,
        dossier_id: str,
        confirmed_text: str,
        images: list[str] | None = None,
    ) -> ProblemDossier:
        dossier = self.repo.get(dossier_id)
        if dossier is None:
            raise ValueError("dossier_not_found")
        if dossier.scope != "ward" or dossier.owner_ward_id != ward_id:
            raise PermissionError("unauthorized_dossier_mutation")
        updated = dossier.confirm_stem(confirmed_text, now_at=now())
        saved = self.repo.save(updated)
        imgs = list(images or [])
        if self.enqueue_fn is None:
            from app.application.commands.solve_dispatch import schedule_solve
            schedule_solve(self.db, saved, [])
            return saved
        if self.defer_until_commit and self.db.in_transaction():
            schedule_after_commit(
                self.db,
                f"solve:{saved.dossier_id}:v{saved.stem.stem_version}",
                lambda did=saved.dossier_id, payload_imgs=imgs: self._invoke_enqueue(did, payload_imgs),
            )
        else:
            self._invoke_enqueue(saved.dossier_id, imgs)
        return saved


class ExecuteDossierSolveCommand:
    """Worker command for the assigned T1 or T2 policy. T1 cannot escalate on timeout."""

    def __init__(
        self,
        db: Session,
        *,
        solver: ProblemSolverModelPort | None = None,
        math_engine: MathEnginePort | None = None,
    ):
        self.db = db
        self.repo = SqlProblemDossierRepository(db)
        self.solver = solver
        self.math_engine = math_engine

    def _solver(self) -> ProblemSolverModelPort:
        return self.solver or QwenProblemSolverGateway(math_engine=self.math_engine)

    def execute(self, *, dossier_id: str, images: list[str] | None = None, expected_version: int | None = None) -> ProblemDossier:
        dossier = self.repo.get(dossier_id)
        if dossier is None:
            raise ValueError("dossier_not_found")
        if dossier.status == "ready":
            return dossier
        expected_stem_version = dossier.stem.stem_version
        from app.application.queries.subject_context import curriculum_evidence, teaching_context

        curriculum = curriculum_evidence(self.db, dossier.stem.raw_text, ward_id=dossier.owner_ward_id)
        if expected_version is not None:
            if expected_stem_version != expected_version or dossier.status != "pending":
                return dossier
            self.db.commit()  # release the read transaction for the remote solve

        needs_initial_extract = bool(
            images
            and dossier.stem.subject == "general"
            and not dossier.stem.subproblems
            and not dossier.stem.diagram_summary
            and dossier.stem.stem_version == 1
        )
        bind = self.db.get_bind()

        def lookup(*, stem):
            with Session(bind) as reader:
                return SqlProblemDossierRepository(reader).find_bank_ready(stem=stem)

        with teaching_context(curriculum, bind=bind if expected_version is not None else None, ward_id=dossier.owner_ward_id):
            solution = solve_and_verify_problem(
                stem=dossier.stem,
                images=images,
                solver=self._solver(),
                math_engine=self.math_engine,
                initial_tier=dossier.tier,
                question=dossier.stem.raw_text if needs_initial_extract else None,
                bank_lookup=lookup if images and expected_version is not None else None,
            )

        # Reload before writing back: reject stale results if stem_version advanced during solve,
        # and stay idempotent if a concurrent worker already settled the same version.
        self.db.expire_all()
        if expected_version is not None:
            from app.infrastructure.persistence.models import ProblemDossierRecord
            self.db.get(ProblemDossierRecord, dossier_id, with_for_update=True)
        latest = self.repo.get(dossier_id)
        if latest is None:
            raise ValueError("dossier_not_found")
        if latest.stem.stem_version != expected_stem_version:
            logger.info(
                "skipping stale dossier solve writeback for %s: solved_v=%s current_v=%s",
                dossier_id,
                expected_stem_version,
                latest.stem.stem_version,
            )
            return latest
        if latest.status == "ready":
            return latest

        if solution.status == "failed":
            failed = latest.mark_failed(reason=solution.failure_reason or "solve_failed")
            return self.repo.save(failed)

        settled = latest.complete_solve(
            approaches=solution.approaches,
            invariants=solution.invariants,
            scoring_points=solution.scoring_points,
            final_answers=solution.final_answers,
            confidence=solution.confidence,
            tier=solution.tier,
            evidence=solution.evidence,
            stem=solution.stem,
        )
        return self.repo.save(settled)
