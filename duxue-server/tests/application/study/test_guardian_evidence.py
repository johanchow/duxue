from datetime import date, datetime, timedelta, timezone

from app.infrastructure.persistence.models import (
    TutoringMessage,
    TutoringProblem,
    TutoringSession,
)
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_guardian, create_study_session, create_ward

DAY = date(2026, 11, 3)
AT = datetime(2026, 11, 2, 16, 5, tzinfo=timezone.utc)  # Shanghai Nov 3


def _headers(user, role="guardian"):
    return {
        "Authorization": "Bearer "
        + create_access_token(
            user_id=user.id,
            role=role,
            ward_session_version=1 if role == "ward" else None,
        )
    }


def _evidence(db, ward):
    session = create_study_session(db, ward=ward)
    tutor = TutoringSession(ward_id=ward.id, study_session_id=session.id)
    db.add(tutor)
    db.flush()
    problem = TutoringProblem(
        tutoring_session_id=tutor.id, summary="分数应用题", status="submitted"
    )
    db.add(problem)
    db.flush()
    messages = []
    for offset, (role, kind, text) in enumerate(
        [
            ("ward", "question", "两个数量怎么比较？"),
            ("assistant", "guide", "先说说两个数量之间的关系。"),
            ("ward", "attempt", "我画了关系图，再列式。"),
            ("assistant", "reply", "请解释式子里的每一项。"),
        ]
    ):
        row = TutoringMessage(
            tutoring_session_id=tutor.id,
            problem_id=problem.id,
            role=role,
            evidence_kind=kind,
            content=text,
            created_at=AT + timedelta(seconds=offset),
        )
        db.add(row)
        messages.append(row)
    db.flush()
    return problem, tutor, messages


def test_bound_guardian_reads_only_that_days_problem_evidence_without_self_review(
    client, db
):
    guardian = create_guardian(db)
    ward = create_ward(db, guardian=guardian)
    problem, tutor, messages = _evidence(db, ward)
    db.add(
        TutoringMessage(tutoring_session_id=tutor.id, role="ward", content="私人闲聊")
    )
    db.add(
        TutoringMessage(
            tutoring_session_id=tutor.id,
            problem_id=problem.id,
            role="assistant",
            evidence_kind="guide",
            content="被拦截内容",
            safety_blocked=True,
            created_at=AT,
        )
    )
    db.commit()
    base = f"/wards/{ward.id}/tutoring-evidence"
    response = client.get(base, params={"date": str(DAY)}, headers=_headers(guardian))
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["items"]] == [problem.id]
    assert response.json()["items"][0]["status"] == "submitted"  # never verified
    detail = client.get(
        f"{base}/{problem.id}", params={"date": str(DAY)}, headers=_headers(guardian)
    )
    assert detail.status_code == 200
    assert [row["content"] for row in detail.json()["messages"]] == [
        row.content for row in messages
    ]
    assert (
        client.get(
            base, params={"date": "2026-11-02"}, headers=_headers(guardian)
        ).json()["items"]
        == []
    )
    assert (
        client.get(
            f"{base}/{problem.id}",
            params={"date": "2026-11-02"},
            headers=_headers(guardian),
        ).status_code
        == 404
    )


def test_evidence_needs_a_student_attempt_after_a_guide_and_does_not_backfill_history(
    client, db
):
    guardian = create_guardian(db)
    ward = create_ward(db, guardian=guardian)
    problem, tutor, messages = _evidence(db, ward)
    messages[2].evidence_kind = "question"
    # Old unbound messages and aggregate counters are not proof.
    problem.hints_given, problem.substantive_attempts = 5, 4
    db.add(
        TutoringMessage(
            tutoring_session_id=tutor.id, role="ward", content="旧尝试", created_at=AT
        )
    )
    db.commit()
    response = client.get(
        f"/wards/{ward.id}/tutoring-evidence",
        params={"date": str(DAY)},
        headers=_headers(guardian),
    )
    assert response.json()["items"] == []


def test_evidence_authorization_and_foreign_problem(client, db):
    guardian, stranger = create_guardian(db), create_guardian(db)
    ward, other = create_ward(db, guardian=guardian), create_ward(db, guardian=stranger)
    _own, _, _ = _evidence(db, ward)
    foreign, _, _ = _evidence(db, other)
    db.commit()
    base = f"/wards/{ward.id}/tutoring-evidence"
    assert (
        client.get(
            base, params={"date": str(DAY)}, headers=_headers(stranger)
        ).status_code
        == 404
    )
    assert (
        client.get(
            base, params={"date": str(DAY)}, headers=_headers(ward, "ward")
        ).status_code
        == 401
    )
    assert (
        client.get(
            f"{base}/{foreign.id}",
            params={"date": str(DAY)},
            headers=_headers(guardian),
        ).status_code
        == 404
    )


def test_unbinding_revokes_shared_guardian_access_and_blank_attempts_are_not_text_evidence(
    client, db
):
    from app.infrastructure.persistence.models import GuardianWard

    owner, shared = create_guardian(db), create_guardian(db)
    ward = create_ward(db, guardian=owner)
    relation = GuardianWard(guardian_id=shared.id, ward_id=ward.id)
    db.add(relation)
    _problem, _, messages = _evidence(db, ward)
    db.commit()
    base = f"/wards/{ward.id}/tutoring-evidence"
    assert (
        len(
            client.get(
                base, params={"date": str(DAY)}, headers=_headers(shared)
            ).json()["items"]
        )
        == 1
    )
    db.delete(relation)
    db.commit()
    assert (
        client.get(
            base, params={"date": str(DAY)}, headers=_headers(shared)
        ).status_code
        == 404
    )
    messages[2].content = ""
    db.commit()
    assert (
        client.get(base, params={"date": str(DAY)}, headers=_headers(owner)).json()[
            "items"
        ]
        == []
    )


def test_media_rechecks_content_ownership_and_deadline(client, db, monkeypatch):
    from app.agent_specs.image_refs import image_ref
    from app.application.queries.tutoring_evidence import evening_evidence
    from app.infrastructure.persistence.models import GuardianWard

    owner = create_guardian(db)
    ward = create_ward(db, guardian=owner)
    problem, _, rows = _evidence(db, ward)
    key = f"ward/{ward.id}/companion/{'b' * 32}.jpg"
    url = "data:image/jpeg;base64,YWJj"
    rows[2].content = ""
    from app.infrastructure.persistence.models import (
        CompanionCommand,
        CompanionMessage,
        ConversationThread,
        uid,
    )

    thread = ConversationThread(ward_id=ward.id, version=1)
    db.add(thread)
    db.flush()
    command = CompanionCommand(
        id=uid(), ward_id=ward.id, thread_id=thread.id, payload_digest="digest"
    )
    db.add(command)
    db.flush()
    db.add(
        CompanionMessage(
            ward_id=ward.id,
            thread_id=thread.id,
            command_id=command.id,
            thread_version=1,
            author_type="ward",
            attachment_refs=[key],
            content="",
        )
    )
    rows[2].media_urls = [
        {"key": key, "ref": image_ref(url), "version": 1, "command_id": command.id}
    ]
    db.commit()
    before = evening_evidence(db, ward.id, DAY, cutoff_at=AT + timedelta(seconds=1))
    assert before["certificates"] == [] and before["verification"] == "not_observed"
    assert evening_evidence(db, ward.id, DAY)["verification"] == "unverified"
    path = f"/wards/{ward.id}/tutoring-evidence/{problem.id}/messages/{rows[2].id}/images/0?date={DAY}"

    def read():
        return client.get(path, headers=_headers(owner))

    import base64

    monkeypatch.setattr(
        "app.infrastructure.storage.object_storage.storage.read_bytes",
        lambda _: base64.b64decode(url.split(",")[1]),
    )
    assert read().content == b"abc" and "no-store" in read().headers["cache-control"]
    url = "data:image/jpeg;base64,YWJk"
    assert read().status_code == 404
    url = "data:image/jpeg;base64,YWJj"
    thread.deleted = True
    db.commit()
    assert read().status_code == 404
    thread.deleted = False
    db.delete(db.query(GuardianWard).filter_by(ward_id=ward.id).one())
    db.commit()
    assert read().status_code == 404


def test_ward_only_feedback_preference_versions(client, db):
    ward, other = create_ward(db), create_ward(db)
    db.commit()
    path = "/v1/agent/feedback-preference"
    headers = _headers(ward, "ward")

    def change(timing, version):
        return client.put(
            path, headers=headers, json={"timing": timing, "expected_version": version}
        )

    assert change("after_speaking", 0).json() == {
        "version": 1,
        "timing": "after_speaking",
    }
    assert change("after_speaking", 0).json()["version"] == 1
    assert client.get(path, headers=_headers(other, "ward")).json()["timing"] is None
    assert change("immediate", 1).json()["version"] == 2
    assert change(None, 2).json() == {"version": 3, "timing": None}
    assert change("after_speaking", 0).status_code == 409
    assert client.get(path, headers=headers).json()["timing"] is None
    assert client.get(path, headers=_headers(create_guardian(db))).status_code == 403


def test_scoped_checks_replay_conflict_and_correction(db):
    from app.application.commands.memory import (
        LearningFactRecorded,
        SqlAlchemyMemoryCommandService,
    )
    from app.application.queries.tutoring_evidence import evening_evidence
    from app.infrastructure.persistence.models import uid

    ward = create_ward(db)
    _, _, rows = _evidence(db, ward)
    checker, other = uid(), uid()

    def check(source, version, verdict):
        return SqlAlchemyMemoryCommandService(db).ingest_learning_fact(
            LearningFactRecorded(
                ward_id=ward.id,
                event_type="tutoring.step_checked",
                source_type="step_check",
                source_id=source,
                source_version=version,
                occurred_at=AT + timedelta(seconds=5),
                scope={"message_id": rows[2].id, "step_id": "step-a"},
                payload={"verdict": verdict},
            )
        )

    first = check(checker, 2, "verified")
    assert check(checker, 2, "verified").id == first.id
    check(checker, 1, "rejected")
    assert (
        evening_evidence(db, ward.id, DAY, cutoff_at=AT + timedelta(seconds=4))[
            "verification"
        ]
        == "unverified"
    )
    report = evening_evidence(db, ward.id, DAY)
    assert (
        report["verification"] == "verified_step" and report["verified_count"] is None
    )
    check(other, 1, "rejected")
    assert evening_evidence(db, ward.id, DAY)["verification"] == "unverified"
    check(other, 2, "verified")
    assert evening_evidence(db, ward.id, DAY)["verification"] == "verified_step"


def test_independent_recalculation_requires_current_image_and_worker(db):
    from types import SimpleNamespace

    from app.application.capabilities.tutoring.step_checks import publish_step_checks
    from app.application.commands.memory_worker import consume_pending_learning_facts
    from app.application.queries.tutoring_evidence import evening_evidence

    ward = create_ward(db)
    _, _, rows = _evidence(db, ward)
    rows[2].media_urls = [{"ref": "current"}]
    review = SimpleNamespace(
        conclusion="partial",
        questions=[
            SimpleNamespace(image_ref="old", location="1", _calculation_status="equal"),
            SimpleNamespace(
                image_ref="current", location="2", _calculation_status=None
            ),
            SimpleNamespace(
                image_ref="current", location="3", _calculation_status="equal"
            ),
        ],
    )
    publish_step_checks(db, ward_id=ward.id, message=rows[2], review=review)
    db.commit()
    assert evening_evidence(db, ward.id, DAY)["verification"] == "unverified"
    assert consume_pending_learning_facts(db) == 1
    assert evening_evidence(db, ward.id, DAY)["verification"] == "verified_step"


def test_verified_first_submission_does_not_verify_followup(db):
    from app.application.commands.memory import LearningFactRecorded, SqlAlchemyMemoryCommandService
    from app.application.queries.tutoring_evidence import evening_evidence
    from app.infrastructure.persistence.models import uid

    ward = create_ward(db)
    _, _, rows = _evidence(db, ward)
    rows[0].evidence_kind = "attempt"
    SqlAlchemyMemoryCommandService(db).ingest_learning_fact(LearningFactRecorded(
        ward_id=ward.id, source_type="step_check", source_id=uid(), event_type="tutoring.step_checked",
        occurred_at=AT, scope={"message_id": rows[0].id, "step_id": "a"}, payload={"verdict": "verified"}))
    assert evening_evidence(db, ward.id, DAY, cutoff_at=AT)["verification"] == "not_observed"
    full = evening_evidence(db, ward.id, DAY)
    assert full["verification"] == full["certificates"][0]["verification"] == "unverified"
