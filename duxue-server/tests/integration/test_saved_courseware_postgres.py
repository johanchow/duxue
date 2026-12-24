from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.application.commands.mentor_courseware import MentorCoursewareCommandService
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareConflictError,
    MentorCourseware,
)
from app.infrastructure.persistence.artifact_tables import artifacts as coursewares, versions
from app.infrastructure.persistence.pg_courseware import PgCoursewareRepository
from tests.integration.test_gateway_postgres import (  # noqa: F401
    migrated_engine,
    postgres_url,
)
from tests.unit.tutoring.test_guardian_courseware_api import _make_client


def test_saved_version_photo_and_expiry_transactions(migrated_engine):  # noqa: F811
    verify_courseware_transactions(migrated_engine)


def verify_courseware_transactions(engine):
    owner = uuid4()
    repo = PgCoursewareRepository(engine)
    cmd = MentorCoursewareCommandService(repo)
    client = _make_client([owner], repo)
    from uuid import UUID

    cid = UUID(
        client.post(
            "/guardian/courseware",
            json={"command_id": "first", "prompt_text": "测试独立课件"},
        ).json()["courseware_id"]
    )
    v1 = repo.get(cid)
    from fastapi import HTTPException
    from sqlalchemy.orm import Session
    from app.application.ports.materials import MaterialRef
    from app.application.queries.materials import options, resolve

    with Session(engine) as db:
        with pytest.raises(HTTPException) as error:
            options(db, str(owner), "guardian", cid)
        assert error.value.status_code == 404

    def unavailable(keys):
        raise OSError("temporary object unavailable")

    with pytest.raises(OSError):
        cmd.change_library(owner, cid, "save", "s", "", v1.state_revision, unavailable)
    assert repo.list_saved(owner) == []
    photos = ["dGVzdA=="]
    cmd.change_library(
        owner, cid, "save", "s", "", v1.state_revision, lambda keys: (photos, None)
    )
    fresh = PgCoursewareRepository(engine)
    saved = fresh.get(cid)
    assert saved.current_version == v1.current_version
    assert fresh.saved_photos(owner, cid) == photos
    assert not fresh.saved_photos(uuid4(), cid)
    with pytest.raises(CoursewareConflictError):
        fresh.save_cas(v1, expected_state_revision=v1.state_revision)
    path = f"/guardian/courseware/{cid}"
    assert (
        client.post(
            path + "/revisions",
            json={
                "command_id": "rev",
                "instruction": "拆细第一步",
                "base_version_no": 1,
                "expected_state_revision": saved.state_revision,
            },
        ).status_code
        == 202
    )
    revised = fresh.get(cid)
    assert revised.current_version.version_no == 2
    with Session(engine) as db:
        part = options(db, str(owner), "guardian", cid, 1)["parts"][0]
        ref = MaterialRef.model_validate(part["ref"])
        assert ref.anchor_id == v1.current_version.steps[0].step_id
        assert ref.version == 1
        assert resolve(db, str(owner), "guardian", [ref]).texts[0].startswith(part["preview"])
        with pytest.raises(HTTPException):
            resolve(db, str(uuid4()), "guardian", [ref])
    for op, expected in [("undo", 1), ("redo", 2)]:
        assert (
            client.post(
                path + "/" + op,
                json={
                    "command_id": op,
                    "expected_state_revision": fresh.get(cid).state_revision,
                },
            ).status_code
            == 200
        )
        assert fresh.get(cid).current_version.version_no == expected
    cmd.change_library(
        owner, cid, "delete", "del", "", fresh.get(cid).state_revision, None
    )
    assert fresh.get(cid) is None
    with pytest.raises(CoursewareConflictError):
        fresh.save_cas(revised, expected_state_revision=revised.state_revision)
    with engine.connect() as conn:
        assert (
            conn.scalar(
                select(versions.c.version_no).where(versions.c.artifact_id == cid)
            )
            is None
        )
    temp = MentorCourseware.create(guardian_id=owner, prompt_text="过期测试")
    repo.create(temp, command_id="expiry")
    with engine.begin() as conn:
        conn.execute(
            update(coursewares)
            .where(coursewares.c.artifact_id == temp.courseware_id)
            .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        )
    assert fresh.get(temp.courseware_id) is None
    # Limit the business-database probe to rows owned by this test.
    with engine.begin() as conn:
        conn.execute(
            coursewares.delete().where(
                coursewares.c.artifact_id == temp.courseware_id
            )
        )


def test_saved_courseware_survives_source_thread_deletion(migrated_engine, monkeypatch):  # noqa: F811
    from sqlalchemy.orm import Session
    from app.api.deps import Principal, current_guardian_or_ward, get_db
    from app.api.v1 import agent, conversations, guardian_courseware, guardian_experience
    from app.infrastructure.persistence.models import Guardian, User

    owner = uuid4()
    principal = Principal(user_id=str(owner), role="guardian")
    with Session(migrated_engine) as db:
        db.add(User(id=str(owner), type="guardian"))
        db.flush()
        db.add(Guardian(id=str(owner), name="老师", email=f"{owner}@example.org", role="guardian"))
        db.commit()

    def session():
        with Session(migrated_engine) as db:
            yield db

    client = _make_client([owner], PgCoursewareRepository(migrated_engine))
    commands, queries, _ = client.app.dependency_overrides[guardian_courseware.get_courseware_services]()
    monkeypatch.setattr(guardian_courseware, "_commands", commands)
    monkeypatch.setattr(guardian_courseware, "_queries", queries)
    client.app.include_router(agent.router)
    client.app.include_router(conversations.router)
    client.app.include_router(guardian_experience.router)
    client.app.dependency_overrides[current_guardian_or_ward] = lambda: principal
    client.app.dependency_overrides[get_db] = session
    monkeypatch.setattr(guardian_experience, "experience_turn", lambda **kw: {"content": "画图理解通分"})
    root = "/v1/conversations"
    thread = client.post(root, json={}).json()["thread_id"]
    answer = client.post("/v1/agent/turns", json={
        "thread_id": thread, "mode": "guardian_explain", "content": "演示通分",
        "command_id": "turn-a", "skill_hint": "edu.homework_tutoring",
    }).json()
    courseware = client.post("/guardian/courseware", json={
        "command_id": "turn-" + answer["message_id"], "prompt_text": "演示通分",
    }).json()["courseware_id"]
    view = client.get("/guardian/courseware/" + courseware).json()
    assert view["status"] == "ready"
    assert client.post(f"/guardian/courseware/{courseware}/save", json={
        "command_id": "save", "expected_state_revision": view["state_revision"],
    }).is_success
    messages = client.get(f"{root}/{thread}/messages").json()["items"]
    assert messages[-1]["courseware_id"] == courseware
    assert messages[-1]["artifacts"][0]["delivery_status"] == "ready"
    assert messages[-1]["artifacts"][0]["version"] == 1
    path = f"/guardian/courseware/{courseware}"
    current = client.get(path).json()
    revision = {
        "command_id": "revision-in-conversation",
        "instruction": "放慢演示",
        "base_version_no": 1,
        "expected_state_revision": current["state_revision"],
        "conversation_id": thread,
    }
    submitted = client.post(path + "/revisions", json=revision)
    assert submitted.status_code == 202
    assert client.post(path + "/revisions", json=revision).json() == submitted.json()
    revised = client.get(f"{root}/{thread}/messages").json()["items"]
    assert len(revised) == len(messages) + 2
    assert revised[-2]["content"] == "放慢演示"
    assert "v1 修订至 v2" in revised[-1]["content"]
    assert revised[-1]["artifacts"][0]["version"] == 2
    assert client.get(path, params={"version": 1}).json()["current_version"]["version_no"] == 1

    _, _, orchestrator = client.app.dependency_overrides[guardian_courseware.get_courseware_services]()
    def fail_revision(**kwargs):
        orchestrator._commands.fail_production(
            courseware_id=kwargs["courseware_id"],
            revision_id=kwargs["revision_id"],
            reason_code="model_timeout",
        )
    monkeypatch.setattr(orchestrator, "run_revision", fail_revision)
    current = client.get(path).json()
    assert client.post(path + "/revisions", json={
        **revision, "command_id": "failed-revision",
        "base_version_no": 2, "expected_state_revision": current["state_revision"],
    }).status_code == 202
    failed = client.get(f"{root}/{thread}/messages").json()["items"][-1]
    assert failed["failure_reason"] == "model_timeout"
    assert failed["artifacts"][0]["delivery_status"] == "failed"
    assert client.get(path).json()["current_version"]["version_no"] == 2
    assert client.delete(f"{root}/{thread}").status_code == 204
    assert client.get(f"{root}/{thread}/messages").status_code == 404
    assert client.get("/guardian/courseware/" + courseware).json()["retention_status"] == "saved"


def test_story_source_thread_is_id_only(migrated_engine):  # noqa: F811
    from sqlalchemy import inspect
    from app.infrastructure.persistence.models import CreativeWork

    assert not CreativeWork.__table__.c.source_thread_id.foreign_keys
    inspector = inspect(migrated_engine)
    constraints = inspector.get_foreign_keys("edu_artifacts")
    assert not any("source_thread_id" in key["constrained_columns"] for key in constraints)
    assert any(key["column_names"] == ["source_thread_id"] for key in inspector.get_indexes("edu_artifacts"))


def test_late_ward_reply_cannot_reappear_after_an_independent_clear(migrated_engine):  # noqa: F811
    from fastapi import HTTPException
    from sqlalchemy.orm import Session
    from app.application.commands.companion_history import clear_history
    from app.application.agent_entry.companion_coordinator import CompanionCoordinator
    from app.infrastructure.persistence.models import CompanionMessage
    from tests.support.factories import create_ward
    from tests.support.fakes import FakeWorkflowDispatcher, StaticIntentClassifier

    with Session(migrated_engine) as db:
        ward = create_ward(db)
        db.commit()
        owner = ward.id

        class ClearingDispatcher(FakeWorkflowDispatcher):
            def invoke(self, invocation):
                with Session(migrated_engine) as writer:
                    clear_history(writer, ward_id=owner, command_id=str(uuid4()))
                return super().invoke(invocation)

        coordinator = CompanionCoordinator(db, dispatcher=ClearingDispatcher(), classifier=StaticIntentClassifier("tutoring"))
        with pytest.raises(HTTPException) as failure:
            coordinator.handle(ward_id=owner, content="先给我提示", thread_id=None, expected_thread_version=0, route_hint="tutoring")
        assert failure.value.status_code == 409
        with Session(migrated_engine) as reader:
            from app.api.v1.companion import current_companion_messages
            from app.api.deps import Principal
            messages = current_companion_messages(before_thread_version=None, limit=50, principal=Principal(owner, "ward"), db=reader)
            assert messages["messages"] == []
            assert reader.query(CompanionMessage).filter_by(ward_id=owner, author_type="companion").count() == 0


def test_paid_illustration_claim_survives_redelivery_and_concurrent_revision(
    migrated_engine, monkeypatch  # noqa: F811
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import time

    from sqlalchemy.orm import Session

    from app.application.commands import (
        artifact_media_async as media,
        artifact_workspace,
    )
    from app.infrastructure.persistence.models import ArtifactVersion, CreativeWork

    identity = str(uuid4())
    job_id = str(uuid4())
    with Session(migrated_engine) as db:
        row = CreativeWork(
            id=identity,
            owner_id=str(uuid4()),
            title="插画",
            payload={
                "owner_role": "guardian",
                "media_job": {
                    "id": job_id,
                    "status": "queued",
                    "version": 1,
                    "revision": 1,
                    "role": "guardian",
                    "instruction": "画图",
                    "at": time(),
                },
            },
        )
        row.saved = True
        db.add(row)
        db.flush()
        db.add(
            ArtifactVersion(
                artifact_id=identity,
                version_no=1,
                payload={
                    "title": "插画",
                    "blocks": [
                        {"kind": "illustration", "block_id": "img", "prompt": "海洋"}
                    ],
                },
            )
        )
        db.commit()

    entered, release = Event(), Event()
    calls = []

    def generate(*args):
        calls.append(args)
        entered.set()
        assert release.wait(10)
        return "test-asset"

    monkeypatch.setattr(media, "_generate_asset", generate)
    monkeypatch.setattr(media, "media_view", lambda blocks, owner: blocks)
    monkeypatch.setattr(
        "app.application.capabilities.creative.creative_studio.review_delivery", lambda *args: None
    )

    def consume():
        with Session(migrated_engine) as db:
            return media.render_illustrations(db, identity, job_id)

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(consume)
        try:
            assert entered.wait(10)
            assert consume() == "skipped"
            with Session(migrated_engine) as db:
                row = media.lock_artifact(db, identity)
                artifact_workspace.apply(
                    db,
                    row,
                    "revise",
                    {
                        "title": "用户新版",
                        "blocks": [{"kind": "markdown", "text": "保留"}],
                    },
                )
                db.commit()
        finally:
            release.set()
        assert first.result(timeout=10) == "failed"
    assert len(calls) == 1
    with Session(migrated_engine) as db:
        row = db.get(CreativeWork, identity)
        assert row.branch == [1, 2]
        assert artifact_workspace.view(db, row)["pages"]["title"] == "用户新版"


def test_courseware_outbox_recovers_initial_and_revision(migrated_engine, monkeypatch):  # noqa: F811
    from uuid import UUID

    from sqlalchemy.orm import sessionmaker

    from app.api.v1 import guardian_courseware as api
    from app.infrastructure.persistence.models import OutboxEvent, now
    from app.workers import courseware_tasks as tasks

    owner = uuid4()
    repo = PgCoursewareRepository(migrated_engine)
    client = _make_client([owner], repo)
    commands, queries, orch = client.app.dependency_overrides[api.get_courseware_services]()
    monkeypatch.setattr(api, "_commands", commands)
    monkeypatch.setattr(api, "_orchestrator", orch)
    monkeypatch.setattr(api, "_queries", queries)
    monkeypatch.setattr(api, "_should_use_celery", lambda _: True)
    sessions = sessionmaker(migrated_engine)
    monkeypatch.setattr(tasks, "SessionLocal", sessions)

    payload = {"command_id": "job-1", "prompt_text": "三角形演示"}
    response = client.post("/guardian/courseware", json=payload)
    assert response.status_code == 202, response.text
    cid = UUID(response.json()["courseware_id"])
    assert repo.get(cid).status == "drafting"
    assert UUID(client.post("/guardian/courseware", json=payload).json()["courseware_id"]) == cid
    with sessions() as db:
        job_id, attempt, target, metadata = tasks.claim(db)
        assert target == cid and attempt == 1 and "prompt_text" not in metadata
        assert tasks.claim(db) is None
        db.get(OutboxEvent, job_id).available_at = now() - timedelta(seconds=1)
        db.commit()
    assert tasks.produce_pending_courseware() == "published"
    initial = repo.get(cid)
    assert initial.current_version.version_no == 1
    path = f"/guardian/courseware/{cid}/revisions"
    response = client.post(path, json={
        "command_id": "job-2", "instruction": "拆细第一步", "base_version_no": 1,
        "expected_state_revision": initial.state_revision,
    })
    assert response.status_code == 202, response.text
    assert repo.get(cid).active_revision is not None
    assert tasks.produce_pending_courseware() == "published"
    assert repo.get(cid).current_version.version_no == 2
    assert tasks.produce_pending_courseware() == "idle"
    # Simulate a crash after the publication CAS but before acknowledging the job.
    with sessions() as db:
        job = db.get(OutboxEvent, job_id)
        job.status, job.available_at = "running", now() - timedelta(seconds=1)
        db.commit()
    assert tasks.produce_pending_courseware() == "obsolete"
    assert repo.get(cid).current_version.version_no == 2
