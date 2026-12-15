from datetime import timedelta

from app.application.commands.evening_reports import EveningReportCommands
from app.infrastructure.persistence.models import (
    ObservationSettings,
    EveningReportRecord,
    EveningReportVersion,
)
from tests.unit.behavior.test_evidence_journal import make_frame
from tests.unit.behavior.test_observation import T


def test_zero_observation_and_no_self_review_still_publish(db):
    frame = make_frame(db)
    db.add(ObservationSettings(ward_id=frame.ward_id, report_enabled=True))
    db.commit()
    service = EveningReportCommands(db, lambda: T + timedelta(hours=3))
    service.publish(frame.ward_id, T.date())
    db.commit()
    row = db.query(EveningReportVersion).one()
    assert row.content["observation"] is None
    assert row.content["status"] == "partial"
    assert row.content["tutoring"]["verified_count"] == 0
    service.publish(frame.ward_id, T.date())
    db.commit()
    assert db.query(EveningReportVersion).count() == 1


def test_before_deadline_never_publishes_fake_zero_report(db):
    frame = make_frame(db)
    db.add(ObservationSettings(ward_id=frame.ward_id, report_enabled=True))
    db.commit()
    assert EveningReportCommands(db, lambda: T).publish(frame.ward_id, T.date()) is None
    assert db.query(EveningReportRecord).count() == 0


def test_deadlines_are_durable_and_do_not_depend_on_frames(db):
    from app.infrastructure.persistence.models import ObservationJob
    from tests.support.factories import create_ward

    ward = create_ward(db)
    db.add(ObservationSettings(ward_id=ward.id, report_enabled=True))
    db.commit()
    service = EveningReportCommands(db, lambda: T)
    assert service.deadlines() == 2
    assert db.query(ObservationJob).filter_by(kind="report").count() == 2
    assert service.deadlines() == 0


def test_late_check_adds_version_but_later_message_cannot_rewrite_cutoff(db):
    from app.application.commands.memory import LearningFactRecorded, SqlAlchemyMemoryCommandService
    from app.infrastructure.persistence.models import uid
    from tests.application.study.test_guardian_evidence import AT, DAY, _evidence
    from tests.support.factories import create_ward

    ward = create_ward(db)
    problem, _, rows = _evidence(db, ward)
    db.add(ObservationSettings(ward_id=ward.id, report_enabled=True, deadline="00:06", timezone="Asia/Shanghai"))
    db.commit()
    service = EveningReportCommands(db, lambda: AT + timedelta(hours=2))
    service.publish(ward.id, DAY)
    db.commit()
    first = db.query(EveningReportVersion).one()
    assert first.content["tutoring"]["verification"] == "unverified"
    problem.status = "solved"
    problem.summary = "截止之后的新内容"
    from app.infrastructure.persistence.models import TutoringMessage
    db.add(TutoringMessage(tutoring_session_id=rows[0].tutoring_session_id, problem_id=problem.id,
                           role="ward", content="新的观察", evidence_kind="try:observation",
                           created_at=AT + timedelta(hours=1)))
    db.commit()
    service.publish(ward.id, DAY)
    db.commit()
    latest = db.query(EveningReportVersion).order_by(EveningReportVersion.version.desc()).first()
    assert latest.version == 1 and not latest.content["tutoring"]["contributions"]
    assert "截止之后" not in str(latest.content)
    assert latest.content["tutoring"]["verification"] == "unverified"
    SqlAlchemyMemoryCommandService(db).ingest_learning_fact(LearningFactRecorded(
        ward_id=ward.id, source_type="step_check", source_id=uid(), event_type="tutoring.step_checked",
        occurred_at=AT + timedelta(seconds=4), scope={"message_id": rows[2].id, "step_id": "a"},
        payload={"verdict": "verified"},
    ))
    service.publish(ward.id, DAY)
    db.commit()
    versions = db.query(EveningReportVersion).order_by(EveningReportVersion.version).all()
    assert len(versions) == 2
    assert versions[0].content["tutoring"]["verification"] == "unverified"
    assert versions[-1].content["tutoring"]["verification"] == "verified_step"
