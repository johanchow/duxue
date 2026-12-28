"""Phase 1 Virtual Ward 90-Day Learning Journey Tests (see docs/technical/eval-memory.md).

Exercises 3 deterministic virtual wards end-to-end across L1 -> L2 -> L3 Wiki -> L4 ContextBuilder & Adult Diagnosis:
  1. 小明: 90-day struggling -> breakthrough -> transfer -> new domain-restriction gap + late event + interest isolation
  2. 小红: historical misconception challenged -> stale Wiki suppressed immediately -> clean recovery
  3. 小刚: low-sample / unobserved majority + multi-ward zero cross-contamination
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.commands.memory import SqlAlchemyMemoryFacade
from app.application.commands.memory_v3 import MemoryV3CommandService, ObservationInput
from app.application.queries.context_builder import ContextBuilder
from app.application.queries.memory_v3 import MemoryV3QueryService
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import (
    CurriculumMapping,
    CurriculumNode,
    CurriculumRelation,
    CurriculumRelease,
    GuardianWard,
    User,
    Ward,
    uid,
)


def _seed_virtual_campus() -> tuple[Session, dict[str, str]]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)

    teacher_id = uid()
    parent_id = uid()
    xiaoming = uid()
    xiaohong = uid()
    xiaogang = uid()

    db.add_all(
        [
            User(id=teacher_id, type="guardian"),
            User(id=parent_id, type="guardian"),
            User(id=xiaoming, type="ward"),
            Ward(id=xiaoming, display_name="小明"),
            User(id=xiaohong, type="ward"),
            Ward(id=xiaohong, display_name="小红"),
            User(id=xiaogang, type="ward"),
            Ward(id=xiaogang, display_name="小刚"),
            GuardianWard(guardian_id=teacher_id, ward_id=xiaoming),
            GuardianWard(guardian_id=teacher_id, ward_id=xiaohong),
            GuardianWard(guardian_id=teacher_id, ward_id=xiaogang),
            GuardianWard(guardian_id=parent_id, ward_id=xiaoming),
        ]
    )

    ver = "math-2026.1"
    db.add(CurriculumRelease(release_version=ver, subject="math", checksum="chk-virtual"))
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
                release_version=ver, node_key="math.quad_extrema", subject="math", level="concept",
                primary_parent_key="math", title="二次函数最值", grade_start=9, grade_end=9, aliases=["二次函数最值"],
            ),
            CurriculumNode(
                release_version=ver, node_key="math.complete_square.lo_1", subject="math", level="objective",
                primary_parent_key="math.complete_square", title="提取负号并配方为顶点式",
                grade_start=9, grade_end=9, aliases=["配方符号"],
            ),
            CurriculumNode(
                release_version=ver, node_key="math.quad_extrema.lo_1", subject="math", level="objective",
                primary_parent_key="math.quad_extrema", title="结合定义域区间求二次函数最值",
                grade_start=9, grade_end=9, aliases=["定义域最值"],
            ),
            CurriculumNode(
                release_version=ver, node_key="math.quad_extrema.lo_2", subject="math", level="objective",
                primary_parent_key="math.quad_extrema", title="建立二次函数模型解决实际最值问题",
                grade_start=9, grade_end=9, aliases=["实际最值应用"],
            ),
            CurriculumRelation(
                release_version=ver, source_key="math.complete_square", target_key="math.quad_extrema",
                relation_type="requires", strength="hard", reason="求最值强依赖配方找顶点",
            ),
            CurriculumMapping(
                release_version=ver, edition="pep-math", grade=9, term="fall",
                unit_code="u2", unit_title="二次函数", node_key="math.quad_extrema", sort_order=2,
            ),
        ]
    )
    db.commit()
    return db, {
        "teacher": teacher_id,
        "parent": parent_id,
        "xiaoming": xiaoming,
        "xiaohong": xiaohong,
        "xiaogang": xiaogang,
    }


def test_virtual_ward_90_day_learning_journey():
    """Full 90-day journey for 小明 + challenge recovery for 小红 + low-sample isolation for 小刚."""
    db, ids = _seed_virtual_campus()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)
    day0 = datetime(2026, 9, 1, 19, 0, tzinfo=timezone.utc)

    # === Virtual Ward 1: 小明 (90-day timeline) ===
    # Day 1 & Day 3: struggles with negative sign in completing the square
    ev_d1, _ = cmd.record_evidence_observations(
        ward_id=ids["xiaoming"],
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=day0 + timedelta(days=1),
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="incorrect",
                misconception_code="sign_flip_on_negative_factor",
            )
        ],
    )
    cmd.record_evidence_observations(
        ward_id=ids["xiaoming"],
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=day0 + timedelta(days=3),
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="incorrect",
                misconception_code="sign_flip_on_negative_factor",
            )
        ],
    )

    # Day 7: AI prompts expand-back verification -> student self-corrects (guided/correct) + playbook claim
    ev_d7, _ = cmd.record_evidence_observations(
        ward_id=ids["xiaoming"],
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=day0 + timedelta(days=7),
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="guided",
                outcome="correct",
            )
        ],
    )
    cmd.upsert_claim(
        owner_id=ids["xiaoming"],
        domain="academic",
        claim_type="effective_playbook",
        claim_key="math.complete_square.expand_check",
        statement="提示展开还原检查能帮学生自行发现括号内符号错误",
        value={"strategy": "expand_and_verify"},
        evidence_event_ids=[ev_d7.id],
        status="active",
    )

    # Day 15: astronomy interest exploration -> must stay strictly in interest domain
    ev_int, _ = cmd.record_evidence_observations(
        ward_id=ids["xiaoming"],
        event_type="creation.artwork_saved",
        source_type="edu_artifact",
        source_id=uid(),
        occurred_at=day0 + timedelta(days=15),
        domain="interest",
        channel="behavior_observation",
        visibility="guardian",
    )
    cmd.upsert_claim(
        owner_id=ids["xiaoming"],
        domain="interest",
        claim_type="interest_topic",
        claim_key="astronomy_black_holes",
        statement="对黑洞形成原理有浓厚兴趣",
        value={},
        evidence_event_ids=[ev_int.id],
        status="active",
    )

    # Day 25, 45, 60: breakthroughs on completing the square (independent + understanding + transfer)
    for d, dim in [(25, "independence"), (45, "understanding"), (60, "transfer")]:
        cmd.record_evidence_observations(
            ward_id=ids["xiaoming"],
            event_type="tutoring.problem_settled",
            source_type="tutoring_problem",
            source_id=uid(),
            occurred_at=day0 + timedelta(days=d),
            visibility="guardian",
            observations=[
                ObservationInput(
                    objective_id="math.complete_square.lo_1",
                    dimension=dim,  # type: ignore[arg-type]
                    independence="independent",
                    outcome="correct",
                )
            ],
        )

    # Day 75: new gap emerges on domain restriction in quadratic extrema
    cmd.record_evidence_observations(
        ward_id=ids["xiaoming"],
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=day0 + timedelta(days=75),
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.quad_extrema.lo_1",
                independence="independent",
                outcome="incorrect",
                misconception_code="ignore_domain_bounds",
            )
        ],
    )

    # Day 80: late-arriving Day 20 event -> immutable late_revision
    cmd.record_evidence_observations(
        ward_id=ids["xiaoming"],
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=day0 + timedelta(days=20),
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="correct",
            )
        ],
    )

    # === Virtual Ward 2: 小红 (challenged old misconception) ===
    ev_xh, _ = cmd.record_evidence_observations(
        ward_id=ids["xiaohong"],
        event_type="tutoring.problem_settled",
        source_type="tutoring_problem",
        source_id=uid(),
        occurred_at=day0 + timedelta(days=10),
        visibility="guardian",
        observations=[
            ObservationInput(
                objective_id="math.complete_square.lo_1",
                independence="independent",
                outcome="incorrect",
                misconception_code="old_mistake",
            )
        ],
    )
    xh_claim = cmd.upsert_claim(
        owner_id=ids["xiaohong"],
        domain="academic",
        claim_type="misconception",
        claim_key="math.complete_square.old_mistake",
        statement="旧错因",
        value={},
        evidence_event_ids=[ev_xh.id],
        status="active",
    )

    # Compile Wiki for all wards
    cmd.compile_dirty_wiki_pages(ids["xiaoming"])
    cmd.compile_dirty_wiki_pages(ids["xiaohong"])
    db.commit()

    # 小红 challenges her old misconception -> Wiki invalidated immediately
    cmd.challenge_claim(claim_id=xh_claim.id, ward_id=ids["xiaohong"], statement="我已经完全改掉了")
    db.commit()

    # === Day 90 Assertions for 小明 ===
    diag_xm = qry.diagnose_subject(
        actor_id=ids["teacher"], actor_role="teacher", ward_id=ids["xiaoming"], subject="math", grade=9
    )
    strength_ids = [s["objective_id"] for s in diag_xm["strengths"]]
    attention_ids = [n["objective_id"] for n in diag_xm["needs_attention"]]
    # Completing square has 3 recent independent successes -> strength, NOT needs_attention!
    assert "math.complete_square.lo_1" in strength_ids
    assert "math.complete_square.lo_1" not in attention_ids
    # Domain restriction is the active attention point; math.quad_extrema.lo_2 remains explicitly unobserved
    assert "math.quad_extrema.lo_1" in attention_ids
    assert diag_xm["observed_objectives"] == 2
    assert diag_xm["unobserved_count"] == 1

    # Pre-loop ContextBuilder injects compact INDEX.md for 小明
    env_xm = ContextBuilder(SqlAlchemyMemoryFacade(db)).build(
        run_id="run-d90",
        ward_id=ids["xiaoming"],
        actor_id=ids["xiaoming"],
        actor_role="ward",
        agent_type="tutoring",
        context_refs=[],
    )
    assert env_xm.profile is not None
    assert len(env_xm.profile["wiki_index"]["markdown"]) <= 2400
    assert "academic/math/math.quad_extrema.lo_1.md" in env_xm.profile["wiki_index"]["markdown"]
    assert "interest/_overview.md" in env_xm.profile["wiki_index"]["markdown"]  # ward sees own interest

    # Teacher reading 小明's INDEX.md does NOT see astronomy interest
    idx_teacher = qry.read_wiki_index(actor_id=ids["teacher"], actor_role="teacher", ward_id=ids["xiaoming"])
    assert "interest/_overview.md" not in idx_teacher["markdown"]

    # === Assertions for 小红 (stale Wiki suppression) ===
    xh_page = qry.open_wiki_pages(
        actor_id=ids["teacher"],
        actor_role="teacher",
        ward_id=ids["xiaohong"],
        paths=["academic/math/math.complete_square.lo_1.md"],
    )["pages"][0]
    assert xh_page["suppressed_stale_wiki"] is True
    assert xh_page["source"] == "l2_fallback_invalidated"

    # === Assertions for 小刚 (low-sample / unobserved, zero cross-ward bleed) ===
    diag_xg = qry.diagnose_subject(
        actor_id=ids["teacher"], actor_role="teacher", ward_id=ids["xiaogang"], subject="math", grade=9
    )
    assert diag_xg["observed_objectives"] == 0
    assert diag_xg["unobserved_count"] == 3
    assert diag_xg["strengths"] == []
    assert diag_xg["needs_attention"] == []
    assert diag_xg["diagnostic_hypotheses"] == []
