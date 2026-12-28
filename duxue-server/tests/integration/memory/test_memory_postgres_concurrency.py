"""Phase 1 PostgreSQL Concurrency & Transaction Isolation Integration Test.

Verifies real PostgreSQL `FOR UPDATE SKIP LOCKED`, per-event `begin_nested()` savepoint
isolation, and concurrent worker consumption + Wiki compilation for the same ward/LO.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.application.commands.memory_worker import (
    compile_pending_wiki_pages,
    consume_pending_learning_facts,
)
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import (
    OutboxEvent,
    User,
    Ward,
    WardObjectiveState,
    uid,
)
from tests.support.postgres import isolated_database


def _resolve_postgres_base_url() -> str | None:
    """Only run against an explicitly configured disposable CI PostgreSQL URL (never touch .env RDS)."""
    url = os.getenv("TEST_GATEWAY_DATABASE_URL")
    if not url or not url.startswith("postgresql"):
        return None
    try:
        eng = create_engine(url)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        eng.dispose()
        return url
    except Exception:
        return None


def test_memory_worker_postgres_concurrent_consumption_and_savepoint_isolation():
    base_url = _resolve_postgres_base_url()
    if not base_url:
        pytest.skip("Reachable PostgreSQL instance required for concurrency test")

    with isolated_database(base_url) as db_url:
        engine = create_engine(db_url, pool_size=8, max_overflow=4)
        Base.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        try:
            ward_id = uid()
            with SessionLocal() as db:
                db.add(User(id=ward_id, type="ward"))
                db.add(Ward(id=ward_id, display_name="并发测试学生"))
                base_time = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)

                # Seed 10 valid events (7 correct, 3 incorrect) + 2 malformed events
                for i in range(10):
                    outcome = "correct" if i < 7 else "incorrect"
                    db.add(
                        OutboxEvent(
                            aggregate_type="tutoring_problem",
                            aggregate_id=uid(),
                            event_type="LearningFactRecorded.v1",
                            payload={
                                "schema_version": "LearningFactRecorded.v1",
                                "ward_id": ward_id,
                                "event_type": "tutoring.problem_settled",
                                "source_type": "tutoring_problem",
                                "source_id": uid(),
                                "source_version": 1,
                                "occurred_at": (base_time + timedelta(minutes=i)).isoformat(),
                                "source": "system",
                                "scope": {"domain": "academic", "channel": "independent_performance"},
                                "payload": {
                                    "observations": [
                                        {
                                            "objective_id": "math.complete_square.lo_1",
                                            "step_ref": "main",
                                            "independence": "independent",
                                            "outcome": outcome,
                                        }
                                    ]
                                },
                                "visibility": "guardian",
                            },
                            status="pending",
                        )
                    )
                for _j in range(2):
                    db.add(
                        OutboxEvent(
                            aggregate_type="tutoring_problem",
                            aggregate_id=uid(),
                            event_type="LearningFactRecorded.v1",
                            payload={"schema_version": "LearningFactRecorded.v1", "ward_id": ward_id},
                            status="pending",
                        )
                    )
                db.commit()

            # Spawn 4 concurrent workers consuming small batches via SKIP LOCKED
            def _run_worker(_: int) -> int:
                total = 0
                with SessionLocal() as wdb:
                    for _round in range(5):
                        n = consume_pending_learning_facts(wdb, limit=3)
                        total += n
                        if n == 0:
                            break
                return total

            with ThreadPoolExecutor(max_workers=4) as pool:
                counts = list(pool.map(_run_worker, range(4)))

            # Drain any stragglers that retried on transient unique-row contention
            with SessionLocal() as db:
                for row in db.query(OutboxEvent).filter_by(status="retry").all():
                    row.available_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
                db.commit()
                extra = consume_pending_learning_facts(db, limit=50)

            assert sum(counts) + extra == 10

            with SessionLocal() as db:
                published = db.query(OutboxEvent).filter_by(status="published").count()
                dead = db.query(OutboxEvent).filter_by(status="dead").count()
                assert published == 10
                assert dead == 2

                st = (
                    db.query(WardObjectiveState)
                    .filter_by(ward_id=ward_id, objective_id="math.complete_square.lo_1")
                    .one()
                )
                assert st.observed_performance["independent"] == {"success": 7, "evaluated": 10}
                assert compile_pending_wiki_pages(db) >= 1
        finally:
            engine.dispose()
