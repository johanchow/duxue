"""End-to-end upstream integration tests: real Tutoring records -> ObservationExtractor -> Outbox -> Memory v3.1 -> Wiki -> ContextBuilder."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.commands.memory import SqlAlchemyMemoryFacade
from app.application.commands.memory_worker import (
    compile_pending_wiki_pages,
    consume_pending_learning_facts,
)
from app.application.queries.context_builder import ContextBuilder
from app.application.queries.memory_v3 import MemoryV3QueryService
from app.application.services.tutoring.observation_extractor import (
    derive_independence,
    extract_problem_observations,
    publish_problem_settlement_observations,
)
from app.application.services.tutoring.step_checks import publish_step_checks
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import (
    CurriculumNode,
    CurriculumRelease,
    GuardianWard,
    StudySession,
    TutoringMessage,
    TutoringProblem,
    TutoringSession,
    User,
    Ward,
    WardObjectiveState,
    uid,
)


def _setup_tutoring_db() -> tuple[Session, str, str, StudySession, TutoringSession]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)

    ward_id = uid()
    teacher_id = uid()
    db.add_all(
        [
            User(id=ward_id, type="ward"),
            Ward(id=ward_id, display_name="小明"),
            User(id=teacher_id, type="guardian"),
            GuardianWard(guardian_id=teacher_id, ward_id=ward_id),
        ]
    )

    ver = "math-2026.1"
    db.add(CurriculumRelease(release_version=ver, subject="math", checksum="chk-tut"))
    db.add_all(
        [
            CurriculumNode(
                release_version=ver, node_key="math", subject="math", level="subject",
                primary_parent_key=None, title="数学", grade_start=1, grade_end=12,
            ),
            CurriculumNode(
                release_version=ver, node_key="math.complete_square", subject="math", level="concept",
                primary_parent_key="math", title="配方法", grade_start=9, grade_end=9, aliases=["配方法"],
            ),
            CurriculumNode(
                release_version=ver, node_key="math.complete_square.lo_1", subject="math", level="objective",
                primary_parent_key="math.complete_square", title="提取负号并配方为顶点式",
                grade_start=9, grade_end=9, aliases=["配方符号"],
            ),
        ]
    )

    study = StudySession(ward_id=ward_id, status="active")
    db.add(study)
    db.flush()
    tutor = TutoringSession(ward_id=ward_id, study_session_id=study.id, status="open")
    db.add(tutor)
    db.commit()
    return db, ward_id, teacher_id, study, tutor


def test_real_tutoring_settlement_flows_end_to_end_into_memory_v3_and_context_builder():
    db, ward_id, teacher_id, _study, tutor = _setup_tutoring_db()
    t0 = datetime(2026, 12, 22, 19, 0, tzinfo=timezone.utc)

    # Problem 1: independent verified success (hints_given=0, no prior guide)
    p1 = TutoringProblem(
        tutoring_session_id=tutor.id,
        status="submitted",
        substantive_attempts=1,
        hints_given=0,
        summary="用配方法求顶点式",
        internal_blueprint={"subject": "math", "objective_ids": ["math.complete_square.lo_1"]},
    )
    db.add(p1)
    db.flush()
    db.add(
        TutoringMessage(
            tutoring_session_id=tutor.id,
            problem_id=p1.id,
            role="ward",
            content="我写成 -2(x-2)^2 + 8",
            evidence_kind="attempt",
            assessment_context={
                "progress": {
                    "status": "demonstrated",
                    "independence": "independent",
                    "understanding": {"demonstrated": "正确配方", "remaining_gap": None},
                }
            },
            created_at=t0,
        )
    )

    # Problem 2: guided correction (hints_given=1 + prior guide) -> must NOT count as independent
    p2 = TutoringProblem(
        tutoring_session_id=tutor.id,
        status="submitted",
        substantive_attempts=1,
        hints_given=1,
        summary="配方法提取负号",
        internal_blueprint={"subject": "math", "objective_ids": ["math.complete_square.lo_1"]},
    )
    db.add(p2)
    db.flush()
    db.add(
        TutoringMessage(
            tutoring_session_id=tutor.id,
            problem_id=p2.id,
            role="assistant",
            content="检查一下括号里的符号哦",
            evidence_kind="guide",
            created_at=t0 + timedelta(minutes=1),
        )
    )
    db.add(
        TutoringMessage(
            tutoring_session_id=tutor.id,
            problem_id=p2.id,
            role="ward",
            content="哦，应该是 +8",
            evidence_kind="attempt",
            assessment_context={
                "progress": {
                    "status": "demonstrated",
                    "independence": "independent",  # even if model over-claims, code caps to guided!
                    "understanding": {"demonstrated": "修正负号", "remaining_gap": None},
                }
            },
            created_at=t0 + timedelta(minutes=2),
        )
    )
    db.commit()

    emitted = publish_problem_settlement_observations(db, ward_id=ward_id, tutor=tutor)
    db.commit()
    assert emitted == 2

    assert consume_pending_learning_facts(db) == 2
    assert compile_pending_wiki_pages(db) >= 1

    st = (
        db.query(WardObjectiveState)
        .filter_by(ward_id=ward_id, objective_id="math.complete_square.lo_1")
        .one()
    )
    assert st.observed_performance["independent"] == {"success": 1, "evaluated": 1}
    assert st.observed_performance["with_hint_count"] == 1

    # Next session ContextBuilder immediately injects compiled INDEX.md
    env = ContextBuilder(SqlAlchemyMemoryFacade(db)).build(
        run_id="run-next",
        ward_id=ward_id,
        actor_id=ward_id,
        actor_role="ward",
        agent_type="tutoring",
        context_refs=[],
    )
    assert env.profile is not None
    assert env.profile["wiki_index"]["source"] == "wiki"
    assert "academic/math/math.complete_square.lo_1.md" in env.profile["wiki_index"]["markdown"]

    qry = MemoryV3QueryService(db)
    diag = qry.diagnose_subject(
        actor_id=teacher_id, actor_role="teacher", ward_id=ward_id, subject="math", grade=9
    )
    assert diag["observed_objectives"] == 1


def test_observation_extractor_enforces_redlines_on_ai_reveal_zero_attempts_and_hallucinated_lo():
    db, _ward_id, _teacher_id, _study, tutor = _setup_tutoring_db()

    # 1. AI revealed answer -> independence forced to unobserved
    assert derive_independence(hints_given=0, has_prior_guide=False, ai_revealed_answer=True) == "unobserved"
    assert derive_independence(hints_given=1, has_prior_guide=False, proposed_independence="independent") == "guided"
    assert derive_independence(hints_given=0, has_prior_guide=True, proposed_independence="independent") == "guided"

    # 2. Zero substantive attempts -> returns empty list
    p_zero = TutoringProblem(
        tutoring_session_id=tutor.id,
        status="open",
        substantive_attempts=0,
        hints_given=0,
        summary="不会做",
        internal_blueprint={"objective_ids": ["math.complete_square.lo_1"]},
    )
    db.add(p_zero)
    db.flush()
    assert extract_problem_observations(db, problem=p_zero, messages=[]) == []

    # 3. Hallucinated LO from semantic extractor is dropped; AI-revealed answer is capped to unobserved
    p_rev = TutoringProblem(
        tutoring_session_id=tutor.id,
        status="submitted",
        substantive_attempts=1,
        hints_given=0,
        summary="配方题",
        internal_blueprint={"answer_revealed": True},
    )
    db.add(p_rev)
    db.flush()

    def _mock_extractor(_prob, _msgs, _cur):
        return [
            {
                "objective_id": "math.nonexistent.fake_lo_999",
                "independence": "independent",
                "outcome": "correct",
            },
            {
                "objective_id": "math.complete_square.lo_1",
                "independence": "independent",
                "outcome": "correct",
            },
        ]

    obs = extract_problem_observations(db, problem=p_rev, messages=[], extractor_fn=_mock_extractor)
    assert len(obs) == 1
    assert obs[0]["objective_id"] == "math.complete_square.lo_1"
    assert obs[0]["independence"] == "unobserved"


def test_publish_step_checks_emits_grounded_observations_into_memory_v3():
    db, ward_id, _teacher_id, _study, tutor = _setup_tutoring_db()
    prob = TutoringProblem(
        tutoring_session_id=tutor.id,
        status="open",
        substantive_attempts=1,
        hints_given=0,
        summary="配方法",
        internal_blueprint={"objective_ids": ["math.complete_square.lo_1"]},
    )
    db.add(prob)
    db.flush()
    msg = TutoringMessage(
        tutoring_session_id=tutor.id,
        problem_id=prob.id,
        role="ward",
        content="拍照提交",
        media_urls=[{"ref": "img_1", "url": "https://example.com/1.png"}],
    )
    db.add(msg)
    db.commit()

    review = SimpleNamespace(
        conclusion="checked",
        questions=[
            SimpleNamespace(image_ref="img_1", location="q1", _calculation_status="equal"),
            SimpleNamespace(image_ref="img_1", location="q2", _calculation_status="not_equal"),
        ],
    )
    publish_step_checks(db, ward_id=ward_id, message=msg, review=review)
    db.commit()

    assert consume_pending_learning_facts(db) == 2
    st = (
        db.query(WardObjectiveState)
        .filter_by(ward_id=ward_id, objective_id="math.complete_square.lo_1")
        .one()
    )
    assert st.observed_performance["independent"] == {"success": 1, "evaluated": 2}
