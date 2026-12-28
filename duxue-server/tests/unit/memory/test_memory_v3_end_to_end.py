"""End-to-end tests for CurriculumQueryService + Memory v3.1 (L1 Observations, L2 State/History/Claims, L3 Wiki, L4 Facade)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.commands.memory import MemoryAccessDenied
from app.application.commands.memory_v3 import (
    DomainIsolationError,
    MemoryV3CommandService,
    ObservationInput,
    WikiLintError,
)
from app.application.queries.curriculum import CurriculumQueryService
from app.application.queries.memory_v3 import MemoryV3QueryService
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import (
    CurriculumMapping,
    CurriculumNode,
    CurriculumRelation,
    CurriculumRelease,
    GuardianWard,
    MemoryWikiRevision,
    User,
    Ward,
    uid,
)


def _setup_db() -> tuple[Session, str, str]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)

    ward_id = uid()
    teacher_id = uid()
    db.add(User(id=ward_id, type="ward"))
    db.add(Ward(id=ward_id, display_name="小明"))
    db.add(User(id=teacher_id, type="guardian"))
    db.add(GuardianWard(guardian_id=teacher_id, ward_id=ward_id))

    # Seed minimal Curriculum release (math-2026.1) with prerequisites and mapping
    ver = "math-2026.1"
    db.add(CurriculumRelease(release_version=ver, subject="math", checksum="chk1"))
    db.add(
        CurriculumNode(
            release_version=ver, node_key="math", subject="math", level="subject",
            primary_parent_key=None, title="数学", grade_start=1, grade_end=12,
        )
    )
    db.add(
        CurriculumNode(
            release_version=ver, node_key="math.complete_square", subject="math", level="concept",
            primary_parent_key="math", title="配方法", grade_start=9, grade_end=9, aliases=["配方法"],
        )
    )
    db.add(
        CurriculumNode(
            release_version=ver, node_key="math.quad_extrema", subject="math", level="concept",
            primary_parent_key="math", title="二次函数最值", grade_start=9, grade_end=9, aliases=["抛物线最值"],
        )
    )
    for lo_key, parent, title in [
        ("math.complete_square.lo_1", "math.complete_square", "会把一般式配方为顶点式"),
        ("math.quad_extrema.lo_1", "math.quad_extrema", "会结合定义域求二次函数最值"),
        ("math.quad_extrema.lo_2", "math.quad_extrema", "能用二次函数模型解决实际最值问题"),
    ]:
        db.add(
            CurriculumNode(
                release_version=ver, node_key=lo_key, subject="math", level="objective",
                primary_parent_key=parent, title=title, grade_start=9, grade_end=9, aliases=[title],
            )
        )
    db.add(
        CurriculumRelation(
            release_version=ver, source_key="math.complete_square", target_key="math.quad_extrema",
            relation_type="requires", strength="hard", reason="求最值强依赖配方找顶点",
        )
    )
    db.add(
        CurriculumMapping(
            release_version=ver, edition="pep-math", grade=9, term="fall",
            unit_code="u2", unit_title="二次函数", node_key="math.quad_extrema", sort_order=2,
        )
    )
    db.commit()
    return db, ward_id, teacher_id


def test_multi_lo_step_attribution_and_trajectory_and_wiki_lifecycle():
    db, ward_id, teacher_id = _setup_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)

    # Month 1 (Sep): composite problem with 2 LOs: LO1 independent correct, LO2 independent incorrect then guided correct
    t1 = datetime(2026, 9, 15, 20, 0, tzinfo=timezone.utc)
    ev1, obs1 = cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=t1,
        domain="academic",
        channel="independent_performance",
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                step_ref="step_1",
                independence="independent",
                outcome="correct",
            ),
            ObservationInput(
                objective_id="math.quad_extrema.lo_1",
                step_ref="step_2_attempt",
                independence="independent",
                outcome="incorrect",
                misconception_code="ignore_domain_bounds",
            ),
            ObservationInput(
                objective_id="math.quad_extrema.lo_1",
                step_ref="step_2_guided",
                independence="guided",
                outcome="correct",
            ),
        ],
    )
    assert len(obs1) == 3

    # Month 2 (Oct): LO2 independent correct on a new task
    t2 = datetime(2026, 10, 20, 20, 0, tzinfo=timezone.utc)
    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=t2,
        domain="academic",
        channel="independent_performance",
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.quad_extrema.lo_1",
                step_ref="main",
                independence="independent",
                outcome="correct",
            ),
        ],
    )
    db.commit()

    # Check trajectory captures both observations cleanly (0/1 -> 1/2 independent)
    traj = qry.get_learning_trajectory(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        objective_ids=["math.quad_extrema.lo_1"],
    )
    pts = traj["trajectories"]["math.quad_extrema.lo_1"]
    assert len(pts) == 2
    assert pts[0]["performance_snapshot"]["independent"] == {"success": 0, "evaluated": 1}
    assert pts[1]["performance_snapshot"]["independent"] == {"success": 1, "evaluated": 2}
    assert pts[1]["estimated_mastery_snapshot"]["status"] == "uncalibrated"

    # Compile Wiki pages & verify revisions + navigation
    compiled = cmd.compile_dirty_wiki_pages(ward_id)
    db.commit()
    assert "INDEX.md" in compiled
    assert "academic/math/_overview.md" in compiled
    assert "academic/math/math.quad_extrema.lo_1.md" in compiled
    assert db.query(MemoryWikiRevision).count() == len(compiled)

    idx = qry.read_wiki_index(actor_id=teacher_id, actor_role="teacher", ward_id=ward_id)
    assert idx["source"] == "wiki"
    assert "academic/math/_overview.md" in idx["markdown"]

    # Direct L1 full evidence query works independently of Wiki compression
    topic_res = qry.query_topic_with_evidence(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        topic_or_query="抛物线最值",
        subject="math",
        include_evidence=True,
    )
    assert len(topic_res["evidences"]) == 3

    # Diagnosis shows explicit coverage (2/3 observed, 1 unobserved) + hard prerequisite candidate hypothesis
    diag = qry.diagnose_subject(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        subject="math",
        grade=9,
    )
    assert diag["observed_objectives"] == 2
    assert diag["total_objectives_in_scope"] == 3
    assert diag["unobserved_count"] == 1
    assert any(
        h.get("prerequisite_key") == "math.complete_square"
        for h in diag["diagnostic_hypotheses"]
    )
    assert diag["read_only"] is True


def test_domain_isolation_wiki_lint_invalidation_acl_and_purge():
    db, ward_id, teacher_id = _setup_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)

    # 1. Interest event cannot be used to create academic claim or cited in academic Wiki
    interest_ev, _ = cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="creation.artwork_saved",
        source_type="edu_artifact",
        source_id=uid(),
        domain="interest",
        channel="behavior_observation",
    )
    with pytest.raises(DomainIsolationError):
        cmd.upsert_claim(
            owner_id=ward_id,
            domain="academic",
            claim_type="misconception",
            claim_key="fake_math_gap",
            statement="不应该被兴趣污染",
            value={},
            evidence_event_ids=[interest_ev.id],
        )

    # Create valid academic event + misconception claim + compile Wiki
    acad_ev, _ = cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        domain="academic",
        channel="independent_performance",
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="incorrect",
                misconception_code="sign_flip",
            )
        ],
    )
    claim = cmd.upsert_claim(
        owner_id=ward_id,
        domain="academic",
        claim_type="misconception",
        claim_key="math.complete_square.sign_flip",
        statement="提取负号易漏变号",
        value={"misconception_code": "sign_flip"},
        evidence_event_ids=[acad_ev.id],
        status="active",
    )
    cmd.compile_dirty_wiki_pages(ward_id)
    db.commit()

    # Deterministic Wiki Lint blocks citing interest evidence inside an academic page
    with pytest.raises(WikiLintError):
        cmd.compile_wiki_page(
            ward_id,
            "academic/math/math.complete_square.lo_1.md",
            custom_markdown=f"# 篡改测试\n引用兴趣证据 [ev:{interest_ev.id}]",
        )

    # 2. Challenging a claim immediately invalidates Wiki pages -> read suppresses stale Wiki
    cmd.challenge_claim(claim_id=claim.id, ward_id=ward_id, statement="我已经改掉了")
    db.commit()
    opened = qry.open_wiki_pages(
        actor_id=ward_id,
        actor_role="ward",
        ward_id=ward_id,
        paths=["academic/math/math.complete_square.lo_1.md"],
    )
    assert opened["pages"][0]["suppressed_stale_wiki"] is True
    assert opened["pages"][0]["source"] == "l2_fallback_invalidated"
    assert "切勿沿用旧标签" in opened["pages"][0]["markdown"]
    assert "需针对性定位卡点" not in opened["pages"][0]["markdown"]

    idx_after_challenge = qry.read_wiki_index(actor_id=ward_id, actor_role="ward", ward_id=ward_id)
    assert idx_after_challenge["source"] == "l2_fallback"
    assert "切勿沿用旧薄弱标签" in idx_after_challenge["markdown"]

    # 3. Unbinding teacher immediately revokes read access
    db.query(GuardianWard).filter_by(guardian_id=teacher_id, ward_id=ward_id).delete()
    db.commit()
    with pytest.raises(MemoryAccessDenied):
        qry.read_wiki_index(actor_id=teacher_id, actor_role="teacher", ward_id=ward_id)

    # 4. Right to be forgotten purges L3 -> L2 -> L1 completely
    purged = cmd.purge_ward_memory(ward_id)
    db.commit()
    assert purged["wiki_pages"] > 0
    assert purged["objective_states"] == 1
    assert purged["evidence_observations"] == 1
    assert purged["learning_events"] >= 2


def test_pre_loop_context_builder_injection_worker_and_agent_tools():
    from app.agent_runtime.registry import ToolContext
    from app.application.agent_entry.role_policy import evaluate_role_policy
    from app.application.commands.memory import SqlAlchemyMemoryFacade
    from app.application.commands.memory_worker import (
        compile_pending_wiki_pages,
        consume_pending_learning_facts,
    )
    from app.application.queries.context_builder import ContextBuilder
    from app.application.tools.atomic.operations import (
        handle_memory_open_pages,
        handle_memory_query_topic,
        handle_ward_context_read_summary,
    )
    from app.infrastructure.persistence.models import ConversationThread, OutboxEvent

    db, ward_id, teacher_id = _setup_db()

    # 1. Worker consumes LearningFactRecorded.v1 with LO observations -> updates L2 + compiles Wiki
    outbox = OutboxEvent(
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
            "occurred_at": datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc).isoformat(),
            "source": "system",
            "scope": {"domain": "academic", "channel": "independent_performance"},
            "payload": {
                "observations": [
                    {
                        "objective_id": "math.quad_extrema.lo_1",
                        "step_ref": "main",
                        "independence": "independent",
                        "outcome": "incorrect",
                        "misconception_code": "ignore_domain",
                    }
                ]
            },
            "visibility": "guardian",
        },
        status="pending",
    )
    db.add(outbox)
    db.commit()
    assert consume_pending_learning_facts(db) == 1
    assert compile_pending_wiki_pages(db) >= 1

    # 2. Pre-loop ContextBuilder programmatically injects Wiki INDEX.md into ContextEnvelope.profile
    env = ContextBuilder(SqlAlchemyMemoryFacade(db)).build(
        run_id="run-1",
        ward_id=ward_id,
        actor_id=ward_id,
        actor_role="ward",
        agent_type="tutoring",
        context_refs=[],
    )
    assert env.profile is not None
    assert env.profile["wiki_index"]["source"] == "wiki"
    assert "academic/math/math.quad_extrema.lo_1.md" in env.profile["wiki_index"]["markdown"]

    # 3. RolePolicy gates memory tools properly for ward vs bound/unbound adult
    ward_pol = evaluate_role_policy(role="ward", context_ward_bound=False)
    assert {"memory.open_pages", "memory.query_topic"} <= ward_pol.base_tools
    assert "ward_context.read_summary" not in ward_pol.all_permitted_tools

    unbound_adult = evaluate_role_policy(role="teacher", context_ward_bound=False)
    assert "memory.open_pages" not in unbound_adult.all_permitted_tools
    assert "ward_context.read_summary" not in unbound_adult.all_permitted_tools

    bound_adult = evaluate_role_policy(role="teacher", context_ward_bound=True)
    assert {"ward_context.read_summary", "memory.open_pages", "memory.query_topic"} <= bound_adult.base_tools

    # 4. In-loop tools work cleanly for bound adult (read-only + diagnosis + open_pages + query_topic)
    thread = ConversationThread(
        id=uid(),
        guardian_id=teacher_id,
        context_ward_id=ward_id,
        title="备课",
        deleted=False,
    )
    db.add(thread)
    db.commit()
    ctx = ToolContext(
        actor_id=teacher_id,
        actor_role="teacher",
        context_ward_id=ward_id,
        thread_id=thread.id,
        db=db,
    )
    summary = handle_ward_context_read_summary({"subject": "math", "grade": 9}, ctx)
    assert summary["read_only"] is True
    assert summary["wiki_index"]["source"] == "wiki"
    assert summary["diagnosis"]["observed_objectives"] == 1
    assert summary["diagnosis"]["total_objectives_in_scope"] == 3

    opened = handle_memory_open_pages({"paths": ["academic/math/math.quad_extrema.lo_1.md"]}, ctx)
    assert len(opened["pages"]) == 1
    assert "ignore_domain" in opened["pages"][0]["markdown"]

    queried = handle_memory_query_topic(
        {"topic": "抛物线最值", "subject": "math", "include_evidence": True, "include_trajectory": True},
        ctx,
    )
    assert len(queried["evidences"]) == 1
    assert len(queried["trajectory"]["trajectories"]["math.quad_extrema.lo_1"]) == 1


def test_observation_input_requires_explicit_independence_and_outcome():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ObservationInput(objective_id="math.complete_square.lo_1")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ObservationInput(objective_id="math.complete_square.lo_1", independence="independent")  # type: ignore[call-arg]


def test_out_of_order_late_event_and_source_version_revision_dedup():
    """Reproduce: Dec A correct -> Sep B wrong (v1) -> Sep B revised correct (v2)."""
    db, ward_id, teacher_id = _setup_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)

    prob_a = uid()
    prob_b = uid()
    t_dec = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)
    t_sep = datetime(2026, 9, 10, 20, 0, tzinfo=timezone.utc)

    # 1. Dec arrives first: Problem A independent correct
    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=prob_a,
        source_version=1,
        occurred_at=t_dec,
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="correct",
            )
        ],
    )
    # 2. Sep late event arrives: Problem B v1 independent incorrect
    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=prob_b,
        source_version=1,
        occurred_at=t_sep,
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="incorrect",
            )
        ],
    )
    # 3. Sep revised event arrives: Problem B v2 actually independent correct
    state = cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=prob_b,
        source_version=2,
        occurred_at=t_sep,
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="correct",
            )
        ],
    )
    db.commit()
    assert state[0] is not None

    traj = qry.get_learning_trajectory(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        objective_ids=["math.complete_square.lo_1"],
    )["trajectories"]["math.complete_square.lo_1"]

    # Sep snapshots must NOT leak Dec future data; final Sep v2 snapshot is 1/1; Dec snapshot refreshed to 2/2
    sep_snaps = [p for p in traj if p["effective_at"].startswith("2026-09-10")]
    dec_snaps = [p for p in traj if p["effective_at"].startswith("2026-12-10")]
    assert sep_snaps[-1]["performance_snapshot"]["independent"] == {"success": 1, "evaluated": 1}
    assert sep_snaps[-1]["performance_snapshot"]["historical_error_count"] == 0
    assert dec_snaps[-1]["performance_snapshot"]["independent"] == {"success": 2, "evaluated": 2}
    assert dec_snaps[-1]["performance_snapshot"]["recent_unresolved_count"] == 0


def test_historical_error_followed_by_successes_is_not_permanently_unresolved():
    db, ward_id, teacher_id = _setup_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)

    # 1 historical error followed by 3 independent successes
    for idx, outcome in enumerate(["incorrect", "correct", "correct", "correct"], start=1):
        cmd.record_evidence_observations(
            ward_id=ward_id,
            event_type="tutoring.problem_settled",
            source_type="tutoring_problem",
            source_id=uid(),
            occurred_at=datetime(2026, 10, idx, 20, 0, tzinfo=timezone.utc),
            visibility="guardian",
            observations=[
                ObservationInput(
                    objective_id="math.complete_square.lo_1",
                    independence="independent",
                    outcome=outcome,  # type: ignore[arg-type]
                )
            ],
        )
    db.commit()
    diag = qry.diagnose_subject(
        actor_id=teacher_id, actor_role="teacher", ward_id=ward_id, subject="math", grade=9
    )
    strength_ids = [s["objective_id"] for s in diag["strengths"]]
    attention_ids = [n["objective_id"] for n in diag["needs_attention"]]
    assert "math.complete_square.lo_1" in strength_ids
    assert "math.complete_square.lo_1" not in attention_ids


def test_visibility_and_role_domain_redaction_for_teacher():
    db, ward_id, teacher_id = _setup_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)

    # System-only academic observation + interest claim
    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        visibility="system",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="correct",
            )
        ],
    )
    int_ev, _ = cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="creation.artwork_saved",
        source_type="edu_artifact",
        source_id=uid(),
        domain="interest",
        channel="behavior_observation",
        visibility="guardian",
    )
    cmd.upsert_claim(
        owner_id=ward_id,
        domain="interest",
        claim_type="interest_topic",
        claim_key="astronomy",
        statement="喜欢天文",
        value={},
        evidence_event_ids=[int_ev.id],
        status="active",
    )
    cmd.compile_dirty_wiki_pages(ward_id)
    db.commit()

    # Teacher cannot see visibility="system" L1 observations
    res = qry.query_topic_with_evidence(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        topic_or_query="math.complete_square.lo_1",
        include_evidence=True,
    )
    assert res["evidences"] == []

    # Teacher cannot open interest Wiki page and INDEX.md redacts interest section
    opened = qry.open_wiki_pages(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        paths=["interest/_overview.md"],
    )
    assert opened["pages"] == []
    idx = qry.read_wiki_index(actor_id=teacher_id, actor_role="teacher", ward_id=ward_id)
    assert "interest/_overview.md" not in idx["markdown"]

    # Teacher opening INDEX.md directly via open_wiki_pages gets the same redaction
    opened_idx = qry.open_wiki_pages(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        paths=["INDEX.md"],
    )
    assert len(opened_idx["pages"]) == 1
    assert "interest/_overview.md" not in opened_idx["pages"][0]["markdown"]

    # Teacher opening academic LO page has system-only evidence IDs redacted from frontmatter & markdown
    opened_lo = qry.open_wiki_pages(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        paths=["academic/math/math.complete_square.lo_1.md"],
    )
    assert len(opened_lo["pages"]) == 1
    assert opened_lo["pages"][0]["frontmatter"]["evidence_ids"] == []
    assert "[ev:" not in opened_lo["pages"][0]["markdown"]


def test_same_step_multiple_dimensions_not_deduplicated():
    from app.infrastructure.persistence.models import EvidenceObservation

    db, ward_id, _ = _setup_db()
    cmd = MemoryV3CommandService(db)

    ev, obs = cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                step_ref="step_1",
                dimension="independence",
                independence="independent",
                outcome="correct",
            ),
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                step_ref="step_1",
                dimension="understanding",
                independence="independent",
                outcome="incorrect",
                misconception_code="concept_gap",
            ),
        ],
    )
    db.commit()
    assert len(obs) == 2
    count = db.query(EvidenceObservation).filter_by(learning_event_id=ev.id).count()
    assert count == 2


def test_cross_lo_reattribution_and_empty_retraction_cleans_old_lo():
    from app.application.commands.memory_worker import consume_pending_learning_facts
    from app.infrastructure.persistence.models import OutboxEvent, WardObjectiveState

    db, ward_id, _ = _setup_db()
    cmd = MemoryV3CommandService(db)
    prob_id = uid()
    t1 = datetime(2026, 11, 1, 20, 0, tzinfo=timezone.utc)

    # v1 attributes to LO-A
    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=prob_id,
        source_version=1,
        occurred_at=t1,
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="incorrect",
            )
        ],
    )
    # v2 re-attributes same source_id to LO-B -> LO-A must be recomputed to 0
    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=prob_id,
        source_version=2,
        occurred_at=t1,
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.quad_extrema.lo_1",
                independence="independent",
                outcome="correct",
            )
        ],
    )
    db.commit()

    st_a = db.query(WardObjectiveState).filter_by(ward_id=ward_id, objective_id="math.complete_square.lo_1").one()
    st_b = db.query(WardObjectiveState).filter_by(ward_id=ward_id, objective_id="math.quad_extrema.lo_1").one()
    assert st_a.observed_performance["independent"]["evaluated"] == 0
    assert st_b.observed_performance["independent"] == {"success": 1, "evaluated": 1}

    # v3 retracts observations via worker with observations=[] -> LO-B must be recomputed to 0
    db.add(
        OutboxEvent(
            aggregate_type="tutoring_problem",
            aggregate_id=prob_id,
            event_type="LearningFactRecorded.v1",
            payload={
                "schema_version": "LearningFactRecorded.v1",
                "ward_id": ward_id,
                "event_type": "tutoring.problem_settled",
                "source_type": "tutoring_problem",
                "source_id": prob_id,
                "source_version": 3,
                "occurred_at": t1.isoformat(),
                "source": "system",
                "scope": {"domain": "academic", "channel": "independent_performance"},
                "payload": {"observations": []},
                "visibility": "guardian",
            },
            status="pending",
        )
    )
    db.commit()
    assert consume_pending_learning_facts(db) == 1
    db.refresh(st_b)
    assert st_b.observed_performance["independent"]["evaluated"] == 0


def test_immutable_history_late_revision_and_as_of_query():
    from app.infrastructure.persistence.models import WardObjectiveStateHistory

    db, ward_id, teacher_id = _setup_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)

    t_dec = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)
    t_sep = datetime(2026, 9, 10, 20, 0, tzinfo=timezone.utc)

    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=t_dec,
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="correct",
            )
        ],
    )
    db.commit()

    dec_initial = (
        db.query(WardObjectiveStateHistory)
        .filter_by(ward_id=ward_id, objective_id="math.complete_square.lo_1")
        .one()
    )
    t_before_late = dec_initial.recorded_at

    # Late Sep event arrives later -> must NOT mutate dec_initial, must append a late_revision row for Dec
    cmd.record_evidence_observations(
        ward_id=ward_id,
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=t_sep,
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="correct",
            )
        ],
    )
    db.commit()

    db.refresh(dec_initial)
    assert dec_initial.performance_snapshot["independent"] == {"success": 1, "evaluated": 1}

    all_rows = (
        db.query(WardObjectiveStateHistory)
        .filter_by(ward_id=ward_id, objective_id="math.complete_square.lo_1")
        .all()
    )
    assert any(r.change_type == "late_revision" for r in all_rows)

    # Historical as_of query returns as_known_then (1/1); default query returns latest revision (2/2)
    traj_then = qry.get_learning_trajectory(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        objective_ids=["math.complete_square.lo_1"],
        as_of=t_before_late,
    )["trajectories"]["math.complete_square.lo_1"]
    assert len(traj_then) == 1
    assert traj_then[0]["performance_snapshot"]["independent"] == {"success": 1, "evaluated": 1}

    traj_now = qry.get_learning_trajectory(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        objective_ids=["math.complete_square.lo_1"],
    )["trajectories"]["math.complete_square.lo_1"]
    dec_now = [p for p in traj_now if p["effective_at"].startswith("2026-12-10")]
    assert len(dec_now) == 1
    assert dec_now[0]["performance_snapshot"]["independent"] == {"success": 2, "evaluated": 2}


def test_overview_md_links_and_index_hard_char_budget():
    db, ward_id, teacher_id = _setup_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)

    # Create many objectives/claims to test overview .md links and INDEX.md <= 2400 char cap
    for i in range(40):
        lo_id = f"math.bulk.lo_{i}"
        cmd.record_evidence_observations(
            ward_id=ward_id,
            event_type="tutoring.problem_settled",
            source_type="tutoring_problem",
            source_id=uid(),
            visibility="guardian",
            observations=[
                ObservationInput(
                    objective_id=lo_id,
                    independence="independent",
                    outcome="incorrect",
                    misconception_code=f"very_long_misconception_code_for_budget_check_{i}",
                )
            ],
        )
    cmd.compile_dirty_wiki_pages(ward_id)
    db.commit()

    overview = qry.open_wiki_pages(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        paths=["academic/math/_overview.md"],
    )["pages"][0]
    assert "[[academic/math/math.bulk.lo_39.md]]" in overview["markdown"]
    opened_from_link = qry.open_wiki_pages(
        actor_id=teacher_id,
        actor_role="teacher",
        ward_id=ward_id,
        paths=["academic/math/math.bulk.lo_39.md"],
    )["pages"]
    assert len(opened_from_link) == 1

    idx = qry.read_wiki_index(actor_id=teacher_id, actor_role="teacher", ward_id=ward_id)
    assert len(idx["markdown"]) <= 2400


def test_worker_per_event_savepoint_isolation():
    from app.application.commands.memory_worker import (
        compile_pending_wiki_pages,
        consume_pending_learning_facts,
    )
    from app.infrastructure.persistence.models import OutboxEvent, WardObjectiveState

    db, ward_id, _ = _setup_db()

    # Batch has 1 malformed Outbox row + 1 valid Outbox row
    bad = OutboxEvent(
        aggregate_type="tutoring_problem",
        aggregate_id=uid(),
        event_type="LearningFactRecorded.v1",
        payload={"schema_version": "LearningFactRecorded.v1", "ward_id": ward_id},  # missing required fields
        status="pending",
    )
    good = OutboxEvent(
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
            "occurred_at": datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc).isoformat(),
            "source": "system",
            "scope": {"domain": "academic", "channel": "independent_performance"},
            "payload": {
                "observations": [
                    {
                        "objective_id": "math.complete_square.lo_1",
                        "independence": "independent",
                        "outcome": "correct",
                    }
                ]
            },
            "visibility": "guardian",
        },
        status="pending",
    )
    db.add_all([bad, good])
    db.commit()

    assert consume_pending_learning_facts(db) == 1
    db.refresh(bad)
    db.refresh(good)
    assert bad.status == "dead"
    assert good.status == "published"
    st = db.query(WardObjectiveState).filter_by(ward_id=ward_id, objective_id="math.complete_square.lo_1").one()
    assert st.observed_performance["independent"] == {"success": 1, "evaluated": 1}
    assert compile_pending_wiki_pages(db) >= 1
