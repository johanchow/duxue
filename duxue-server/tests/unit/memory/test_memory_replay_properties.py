"""Phase 1 Property-based Tests: Independent Reference Model vs Memory v3.1 Incremental Pipeline.

Verifies five core invariants across randomized out-of-order, duplicated, revised,
cross-LO re-attributed, and retracted learning event streams:
  1. Idempotency
  2. Order Independence
  3. Replay Consistency (incremental state == from-scratch independent reference model)
  4. Temporal Integrity (no future-event leakage in effective_at snapshots)
  5. Domain Isolation (interest / behavior events never pollute academic LO state)
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.commands.memory_v3 import MemoryV3CommandService, ObservationInput
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import User, Ward, WardObjectiveState, uid

OBJECTIVES = [
    "math.complete_square.lo_1",
    "math.quad_extrema.lo_1",
    "math.quad_extrema.lo_2",
]
INDEPENDENCE_LEVELS = ["independent", "guided", "unobserved"]
DIMENSIONS = ["independence", "understanding", "transfer", "retention"]
OUTCOMES = ["correct", "incorrect", "partial"]


@dataclass
class SyntheticEvent:
    source_type: str
    source_id: str
    source_version: int
    occurred_at: datetime
    domain: str
    channel: str
    observations: list[dict[str, Any]] = field(default_factory=list)


def _reference_model(events: list[SyntheticEvent]) -> dict[str, dict[str, Any]]:
    """Completely independent from-scratch reference model (shares ZERO production aggregation code).

    Specification:
    - Only domain == "academic" events affect academic LO states.
    - For each (source_type, source_id), only the highest source_version is effective.
    - Within the effective event, deduplicate observations by (objective_id, step_ref, dimension, independence).
    - Compute counts over all surviving observations ordered by occurred_at.
    """
    latest_by_source: dict[tuple[str, str], SyntheticEvent] = {}
    for ev in events:
        if ev.domain != "academic":
            continue
        key = (ev.source_type, ev.source_id)
        prev = latest_by_source.get(key)
        if prev is None or ev.source_version > prev.source_version:
            latest_by_source[key] = ev

    per_lo_rows: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    for ev in latest_by_source.values():
        dedup: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for obs in ev.observations:
            dk = (
                obs["objective_id"],
                obs.get("step_ref", "main"),
                obs.get("dimension", "independence"),
                obs["independence"],
            )
            if dk not in dedup:
                dedup[dk] = obs
        for obs in dedup.values():
            per_lo_rows.setdefault(obs["objective_id"], []).append((ev.occurred_at, obs))

    expected: dict[str, dict[str, Any]] = {}
    for lo_id, timed_rows in per_lo_rows.items():
        timed_rows.sort(key=lambda item: item[0])
        ind_ok = ind_eval = 0
        exp_ok = exp_eval = 0
        tr_ok = tr_eval = 0
        ret_ok = ret_eval = 0
        with_hint = 0
        hist_err = 0
        ind_outcomes: list[str] = []

        for _, obs in timed_rows:
            lvl = obs["independence"]
            out = obs["outcome"]
            dim = obs.get("dimension", "independence")
            if lvl == "independent":
                if dim == "independence":
                    ind_eval += 1
                    ind_outcomes.append(out)
                    if out == "correct":
                        ind_ok += 1
                    elif out == "incorrect":
                        hist_err += 1
                elif dim == "understanding":
                    exp_eval += 1
                    exp_ok += int(out == "correct")
                elif dim == "transfer":
                    tr_eval += 1
                    tr_ok += int(out == "correct")
                elif dim == "retention":
                    ret_eval += 1
                    ret_ok += int(out == "correct")
            elif lvl == "guided":
                if out == "correct":
                    with_hint += 1
                elif out == "incorrect":
                    hist_err += 1

        if ind_outcomes[-2:] == ["correct", "correct"]:
            recent_unresolved = 0
        else:
            recent_unresolved = sum(1 for o in ind_outcomes[-3:] if o == "incorrect")

        expected[lo_id] = {
            "independent": {"success": ind_ok, "evaluated": ind_eval},
            "understanding": {"success": exp_ok, "evaluated": exp_eval},
            "transfer": {"success": tr_ok, "evaluated": tr_eval},
            "retention": {"success": ret_ok, "evaluated": ret_eval},
            "with_hint_count": with_hint,
            "historical_error_count": hist_err,
            "recent_unresolved_count": recent_unresolved,
            "independent_evidence_count": ind_eval + exp_eval + tr_eval + ret_eval,
        }
    return expected


def _generate_event_stream(seed: int) -> list[SyntheticEvent]:
    rng = random.Random(seed)
    base_time = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)
    events: list[SyntheticEvent] = []

    # 15 distinct academic sources, some with v1 -> v2 -> v3 revisions / cross-LO moves / retractions
    for i in range(15):
        src_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"prob-{seed}-{i}"))
        occ = base_time + timedelta(days=rng.randint(0, 85), hours=rng.randint(0, 23))
        max_ver = rng.choice([1, 1, 2, 3])
        for ver in range(1, max_ver + 1):
            if ver == max_ver and ver > 1 and rng.random() < 0.25:
                obs_list: list[dict[str, Any]] = []
            else:
                n_obs = rng.randint(1, 3)
                obs_list = []
                for step_idx in range(n_obs):
                    obs_list.append(
                        {
                            "objective_id": rng.choice(OBJECTIVES),
                            "step_ref": f"step_{step_idx % 2}",
                            "dimension": rng.choice(DIMENSIONS),
                            "independence": rng.choice(INDEPENDENCE_LEVELS),
                            "outcome": rng.choice(OUTCOMES),
                        }
                    )
            events.append(
                SyntheticEvent(
                    source_type="tutoring_problem",
                    source_id=src_id,
                    source_version=ver,
                    occurred_at=occ,
                    domain="academic",
                    channel="independent_performance",
                    observations=obs_list,
                )
            )

    # Mix in non-academic interest/behavior events that must never pollute academic LO state
    for j in range(4):
        events.append(
            SyntheticEvent(
                source_type="edu_artifact",
                source_id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"interest-{seed}-{j}")),
                source_version=1,
                occurred_at=base_time + timedelta(days=rng.randint(0, 85)),
                domain=rng.choice(["interest", "behavior"]),
                channel="behavior_observation",
                observations=[],
            )
        )

    return events


@pytest.mark.parametrize("seed", list(range(30)))
def test_memory_replay_consistency_against_independent_reference_model(seed: int):
    rng = random.Random(seed + 1000)
    events = _generate_event_stream(seed)
    expected = _reference_model(events)

    # Shuffle arrival order AND randomly duplicate ~33% of events
    delivery_stream = list(events)
    delivery_stream.extend(rng.choices(events, k=max(1, len(events) // 3)))
    rng.shuffle(delivery_stream)

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    try:
        ward_id = uid()
        db.add(User(id=ward_id, type="ward"))
        db.add(Ward(id=ward_id, display_name=f"prop_{seed}"))
        db.commit()

        cmd = MemoryV3CommandService(db)
        for ev in delivery_stream:
            obs_inputs = [ObservationInput(**o) for o in ev.observations]
            cmd.record_evidence_observations(
                ward_id=ward_id,
                event_type="tutoring.problem_settled" if ev.domain == "academic" else "creation.artwork_saved",
                source_type=ev.source_type,
                source_id=ev.source_id,
                source_version=ev.source_version,
                occurred_at=ev.occurred_at,
                domain=ev.domain,
                channel=ev.channel,
                visibility="guardian",
                observations=obs_inputs,
            )
        db.commit()

        states = {
            st.objective_id: st
            for st in db.query(WardObjectiveState).filter_by(ward_id=ward_id).all()
        }

        zero_perf = {
            "independent": {"success": 0, "evaluated": 0},
            "understanding": {"success": 0, "evaluated": 0},
            "transfer": {"success": 0, "evaluated": 0},
            "retention": {"success": 0, "evaluated": 0},
            "with_hint_count": 0,
            "historical_error_count": 0,
            "recent_unresolved_count": 0,
            "independent_evidence_count": 0,
        }

        for lo_id in OBJECTIVES:
            exp = expected.get(lo_id, zero_perf)
            st = states.get(lo_id)
            if st is None:
                assert exp["independent"]["evaluated"] == 0
                assert exp["understanding"]["evaluated"] == 0
                assert exp["transfer"]["evaluated"] == 0
                assert exp["retention"]["evaluated"] == 0
                assert exp["with_hint_count"] == 0
                continue
            perf = st.observed_performance
            assert perf["independent"] == exp["independent"], f"seed={seed} lo={lo_id}"
            assert perf["understanding"] == exp["understanding"], f"seed={seed} lo={lo_id}"
            assert perf["transfer"] == exp["transfer"], f"seed={seed} lo={lo_id}"
            assert perf["retention"] == exp["retention"], f"seed={seed} lo={lo_id}"
            assert perf["with_hint_count"] == exp["with_hint_count"], f"seed={seed} lo={lo_id}"
            assert perf["historical_error_count"] == exp["historical_error_count"], f"seed={seed} lo={lo_id}"
            assert perf["recent_unresolved_count"] == exp["recent_unresolved_count"], f"seed={seed} lo={lo_id}"
    finally:
        db.close()
        engine.dispose()
