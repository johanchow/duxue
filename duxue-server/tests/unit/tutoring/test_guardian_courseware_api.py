"""API contract tests for /guardian/courseware/* endpoints."""

from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import Principal, current_guardian
from app.api.v1 import guardian_courseware as gc_api
from app.application.commands.mentor_courseware import MentorCoursewareCommandService
from app.application.ports.mentor_courseware import (
    DirectorDraftResult,
    PedagogicalDirectorPort,
    PedagogicalJudgePort,
    PedagogicalJudgeResult,
    ProblemVerificationPort,
)
from app.application.tools.workflows.courseware.mentor_courseware_orchestrator import (
    MentorCoursewareOrchestrator,
)
from app.application.queries.mentor_courseware import MentorCoursewareQueryService
from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareStep,
    VerificationBaseline,
    VisualSpec,
)
from app.infrastructure.ai.mentor_courseware_adapters import ComponentSceneMediaRenderer
from app.infrastructure.persistence.mentor_courseware_store import (
    InMemoryCoursewareRepository,
    InMemoryProductionStatusStore,
)


class _ApiVerifier(ProblemVerificationPort):
    def solve_and_verify(self, *, prompt_text, attachment_keys, guardian_id):
        return VerificationBaseline.create(confidence="high", summary_answer="2√13", stem_text=prompt_text, final_answers=["2√13"])

    def reverify_revision(self, *, baseline, instruction, draft_steps, html_document=""):
        return True, baseline, "ok"


class _ApiDirector(PedagogicalDirectorPort):
    def draft_initial(self, *, prompt_text, baseline, target_grade_hint=None):
        return DirectorDraftResult(
            change_summary="初版",
            methodology_key="化折为直",
            steps=(
                CoursewareStep(
                    step_id="s1",
                    title="对称转化",
                    thinking_why="同侧折线难以直接求最值",
                    action_what="作 A 关于 x 轴对称点 A'(1,-2)",
                    visual_spec=VisualSpec(
                        kind="component_scene",
                        payload={"component": "coord_plane_2d", "points": [{"id": "A", "x": 1, "y": 2}]},
                        static_fallback_text="A(1,2) 对称得 A'(1,-2)",
                    ),
                ),
            ),
        )

    def draft_revision(self, *, current_version, baseline, instruction, target_step_id=None, critique=None):
        return DirectorDraftResult(
            change_summary="已修订",
            methodology_key=current_version.methodology_key,
            steps=(
                CoursewareStep(
                    step_id="s1",
                    title="对称转化（修订）",
                    thinking_why="同侧折线难以直接求最值",
                    action_what=f"修订：{instruction}",
                ),
            ),
            target_step_ids=("s1",),
        )


class _ApiJudge(PedagogicalJudgePort):
    def review(self, *, prompt_text, baseline, draft, screenshot_data_url=None, revision_instruction=None, previous_html=None):
        return PedagogicalJudgeResult(passed=True)


def _make_client(active_guardian: list[UUID], repo=None):
    repo = repo or InMemoryCoursewareRepository()
    status_store = InMemoryProductionStatusStore()
    cmds = MentorCoursewareCommandService(repo)
    queries = MentorCoursewareQueryService(repo, status_store)
    orch = MentorCoursewareOrchestrator(
        repo=repo,
        commands=cmds,
        status_store=status_store,
        verifier=_ApiVerifier(),
        director=_ApiDirector(),
        judge=_ApiJudge(),
        renderer=ComponentSceneMediaRenderer(),
    )

    app = FastAPI()
    app.include_router(gc_api.router)
    app.dependency_overrides[current_guardian] = lambda: Principal(user_id=str(active_guardian[0]), role="guardian")
    app.dependency_overrides[gc_api.get_courseware_services] = lambda: (cmds, queries, orch)
    return TestClient(app)


def test_guardian_courseware_api_end_to_end_and_auth_isolation():
    g1, g2 = uuid4(), uuid4()
    active = [g1]
    client = _make_client(active)

    # Create courseware (BackgroundTasks runs synchronously inside TestClient)
    resp = client.post(
        "/guardian/courseware",
        json={"command_id": "create-1", "prompt_text": "将军饮马最短路径"},
    )
    assert resp.status_code == 202
    cid = resp.json()["courseware_id"]

    # Get view -> ready v1
    view = client.get(f"/guardian/courseware/{cid}")
    assert view.status_code == 200
    v1 = view.json()
    assert v1["status"] == "ready"
    assert v1["current_version"]["version_no"] == 1

    # Status endpoint
    st = client.get(f"/guardian/courseware/{cid}/status")
    assert st.status_code == 200
    assert st.json()["stage"] == "ready"

    # Cross-guardian access forbidden (403)
    active[0] = g2
    assert client.get(f"/guardian/courseware/{cid}").status_code == 403
    active[0] = g1

    # Revision -> v2
    rev = client.post(
        f"/guardian/courseware/{cid}/revisions",
        json={
            "command_id": "rev-1",
            "instruction": "补充小马喝水比喻",
            "base_version_no": 1,
            "expected_state_revision": v1["state_revision"],
            "target_step_id": "s1",
        },
    )
    assert rev.status_code == 202
    assert client.post(f"/guardian/courseware/{cid}/revisions", json={
        "command_id":"rev-1", "instruction":"另一条指令", "base_version_no":1,
        "expected_state_revision":v1["state_revision"], "target_step_id":"s1"}).status_code == 409
    assert client.post(f"/guardian/courseware/{cid}/undo", json={
        "command_id":"rev-1", "expected_state_revision":v1["state_revision"]}).status_code == 409
    v2 = client.get(f"/guardian/courseware/{cid}").json()
    assert v2["current_version"]["version_no"] == 2
    assert v2["history_controls"]["can_undo"] is True

    # Undo -> v1
    undo_res = client.post(
        f"/guardian/courseware/{cid}/undo",
        json={"command_id": "undo-1", "expected_state_revision": v2["state_revision"]},
    )
    assert undo_res.status_code == 200
    assert undo_res.json()["current_version"]["version_no"] == 1

    # Redo -> v2
    redo_res = client.post(
        f"/guardian/courseware/{cid}/redo",
        json={"command_id": "redo-1", "expected_state_revision": undo_res.json()["state_revision"]},
    )
    assert redo_res.status_code == 200
    assert redo_res.json()["current_version"]["version_no"] == 2

    # Stale Undo returns 409
    stale = client.post(
        f"/guardian/courseware/{cid}/undo",
        json={"command_id": "undo-stale", "expected_state_revision": 1},
    )
    assert stale.status_code == 409


def test_courseware_baseline_uses_mentor_solver_and_resolved_images(monkeypatch, db):
    from sqlalchemy.orm import sessionmaker
    monkeypatch.setattr("app.infrastructure.persistence.database.SessionLocal", sessionmaker(bind=db.get_bind()))
    from contextlib import nullcontext

    from app.application.tools.workflows.problem_solving.pipeline import VerifiedSolution
    from app.contexts.problem_solving.domain.dossier import StructuredStem
    from app.infrastructure.ai import mentor_courseware_adapters as adapters

    owner = uuid4()
    image_key = f"guardian/{owner}/experience/diagram.png"

    def resolve_image(guardian, key):
        assert (guardian, key) == (str(owner), image_key)
        return "data:image/png;base64,AA=="

    def solve(*, content, images, solver, bank_lookup):
        assert content == "最短路径" and images == ["data:image/png;base64,AA=="]
        return VerifiedSolution(
            stem=StructuredStem(subject="math", raw_text=content), tier="T1",
            status="ready", confidence="high", final_answers={"1": "√5"},
        )

    monkeypatch.setattr(adapters, "_image", resolve_image)
    monkeypatch.setattr(adapters, "_solve_for_mentor", solve)
    monkeypatch.setattr(adapters, "pin_release", nullcontext)
    baseline = adapters.ProblemSolvingAclAdapter().solve_and_verify(
        prompt_text="最短路径", attachment_keys=(image_key,), guardian_id=owner,
    )
    assert baseline.confidence == "high" and baseline.summary_answer == "√5"


def test_courseware_generation_uses_configured_model_client(monkeypatch):
    from contextlib import nullcontext

    from app.infrastructure.ai import components as configured_components
    from app.infrastructure.ai import mentor_courseware_adapters as adapters

    components = []

    def complete(**params):
        components.append(params["spec"].component_id)
        return {"html_document": "<h1>展开</h1>", "change_summary": "展开", "fallback_summary": "展开"}

    monkeypatch.setattr(adapters, "pin_release", nullcontext)
    monkeypatch.setattr(configured_components, "invoke_json_component", complete)
    baseline = VerificationBaseline.create(confidence="high", summary_answer="√5")
    draft = adapters.ModelDirectorAdapter().draft_initial(prompt_text="展开", baseline=baseline)
    assert components == ["courseware.author"]
    assert draft.html_document == "<h1>展开</h1>"


def test_saved_courseware_survives_reopen_and_is_owner_private(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from app.infrastructure.persistence.artifact_tables import artifacts as coursewares
    from app.infrastructure.persistence.artifact_tables import receipts, versions
    from app.infrastructure.persistence.pg_courseware import PgCoursewareRepository
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    coursewares.create(engine)
    versions.create(engine)
    receipts.create(engine)
    repo = PgCoursewareRepository(engine)
    monkeypatch.setattr(gc_api, "_repo", repo)
    monkeypatch.setattr(gc_api, "_commands", MentorCoursewareCommandService(repo))
    monkeypatch.setattr(gc_api, "_queries", MentorCoursewareQueryService(repo, InMemoryProductionStatusStore()))
    owner = uuid4()
    active = [owner]
    client = _make_client(active, repo)
    base = "/guardian/courseware"
    cid = client.post(base, json={"command_id":"initial", "prompt_text":"测试原题"}).json()["courseware_id"]
    path = f"{base}/{cid}"
    assert gc_api._queries.list_saved(active[0], None)["items"] == []
    view = client.get(path).json()
    save = {"command_id":"save", "expected_state_revision":view["state_revision"]}
    saved = client.post(path+"/save", json=save).json()
    assert saved["retention_status"] == "saved"
    assert saved["current_version"] == view["current_version"]
    assert client.post(path+"/save", json=save).json() == saved
    active[0] = uuid4()
    assert gc_api._queries.list_saved(active[0], None)["items"] == []
    assert client.patch(path,json=dict(save,title="越权")).status_code == 403
    active[0] = owner
    assert gc_api._queries.list_saved(active[0], None)["items"][0]["courseware_id"] == cid
    renamed = client.patch(path,json={"command_id":"rename","title":"备课","expected_state_revision":saved["state_revision"]}).json()
    assert renamed["title"] == "备课"
    assert gc_api._queries.list_saved(active[0], None)["items"][0]["question_text"] == "测试原题"
    assert client.request("DELETE",path,json={"command_id":"delete","expected_state_revision":renamed["state_revision"]}).status_code == 204
    assert gc_api._queries.list_saved(active[0], None)["items"] == []
    assert client.get(path).status_code == 404


def test_saved_photo_snapshot_is_independent_of_original(monkeypatch):
    import base64
    from io import BytesIO

    from PIL import Image
    data = BytesIO()
    Image.new("RGB", (180, 100)).save(data, "PNG")
    objects = {"question.png": data.getvalue()}
    monkeypatch.setattr(gc_api.storage, "read_limited", lambda key, limit: objects[key])
    photos, thumb = gc_api._load_photos(["question.png"])
    objects.clear()
    assert base64.b64decode(photos[0]) == data.getvalue()
    assert Image.open(BytesIO(base64.b64decode(thumb))).size == (96, 53)


def test_courseware_accept_persists_across_reopen_and_exposes_approaches(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from app.infrastructure.persistence.artifact_tables import artifacts as coursewares
    from app.infrastructure.persistence.artifact_tables import receipts, versions
    from app.infrastructure.persistence.models import ConversationThread, GuardianConversationTurn
    from app.infrastructure.persistence.pg_courseware import PgCoursewareRepository

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    coursewares.create(engine)
    versions.create(engine)
    receipts.create(engine)
    ConversationThread.__table__.create(engine)
    GuardianConversationTurn.__table__.create(engine)
    repo = PgCoursewareRepository(engine)
    monkeypatch.setattr(gc_api, "_repo", repo)
    monkeypatch.setattr(gc_api, "_commands", MentorCoursewareCommandService(repo))
    monkeypatch.setattr(gc_api, "_queries", MentorCoursewareQueryService(repo, InMemoryProductionStatusStore()))

    owner = uuid4()
    client = _make_client([owner], repo)
    cid = client.post(
        "/guardian/courseware",
        json={"command_id": "init-accept", "prompt_text": "求二次函数顶点坐标"},
    ).json()["courseware_id"]
    path = f"/guardian/courseware/{cid}"

    v1 = client.get(path).json()
    assert v1["accepted_version"] is None
    assert "approaches" in v1["verification_summary"]

    rev = client.post(
        f"{path}/revisions",
        json={
            "command_id": "rev-accept",
            "instruction": "重写播放引擎",
            "base_version_no": 1,
            "expected_state_revision": v1["state_revision"],
        },
    )
    assert rev.status_code == 202
    v2 = client.get(path).json()
    assert v2["current_version"]["version_no"] == 2
    assert v2["accepted_version"] is None

    # Stale accept fails with 409
    stale = client.post(
        f"{path}/accept",
        json={"command_id": "acc-stale", "expected_state_revision": 1},
    )
    assert stale.status_code == 409

    # Accept v2 persists across subsequent GETs and is idempotent by command_id
    acc_payload = {"command_id": "acc-v2", "expected_state_revision": v2["state_revision"]}
    accepted = client.post(f"{path}/accept", json=acc_payload)
    assert accepted.status_code == 200
    assert accepted.json()["accepted_version"] == 2
    assert client.post(f"{path}/accept", json=acc_payload).json()["accepted_version"] == 2
    reloaded = client.get(path).json()
    assert reloaded["accepted_version"] == 2
    assert reloaded["photo_count"] == 0


def test_temporary_courseware_photos_fallback_reads_attachment_keys(monkeypatch):
    import base64
    from io import BytesIO

    from PIL import Image
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from app.infrastructure.persistence.artifact_tables import artifacts as coursewares
    from app.infrastructure.persistence.artifact_tables import receipts, versions
    from app.infrastructure.persistence.pg_courseware import PgCoursewareRepository

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    coursewares.create(engine)
    versions.create(engine)
    receipts.create(engine)
    repo = PgCoursewareRepository(engine)
    monkeypatch.setattr(gc_api, "_repo", repo)
    monkeypatch.setattr(gc_api, "_commands", MentorCoursewareCommandService(repo))
    monkeypatch.setattr(gc_api, "_queries", MentorCoursewareQueryService(repo, InMemoryProductionStatusStore()))

    owner = uuid4()
    key = f"guardian/{owner}/experience/orig.png"
    buf = BytesIO()
    Image.new("RGB", (64, 48), color=(20, 120, 90)).save(buf, "PNG")
    raw_png = buf.getvalue()
    monkeypatch.setattr(gc_api.storage, "exists", lambda k: k == key)
    monkeypatch.setattr(gc_api.storage, "read_limited", lambda k, limit: raw_png if k == key else (_ for _ in ()).throw(OSError("missing")))

    client = _make_client([owner], repo)
    cid = client.post(
        "/guardian/courseware",
        json={"command_id": "init-photo", "prompt_text": "看图解题", "attachment_keys": [key]},
    ).json()["courseware_id"]

    view = client.get(f"/guardian/courseware/{cid}").json()
    assert view["photo_count"] == 1
    photos_res = client.get(f"/guardian/courseware/{cid}/photos")
    assert photos_res.status_code == 200
    photos = photos_res.json()["photos"]
    assert len(photos) == 1
    assert base64.b64decode(photos[0]) == raw_png


def test_revise_courseware_from_turn_does_not_mutate_conversation_version(monkeypatch):
    """Agent-turn revision must not bump thread.version or write a duplicate turn (avoids 409 self-conflict)."""
    from uuid import UUID

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.infrastructure.persistence.artifact_tables import artifacts as coursewares
    from app.infrastructure.persistence.artifact_tables import receipts, versions
    from app.infrastructure.persistence.models import (
        ConversationThread,
        GuardianConversationTurn,
    )
    from app.infrastructure.persistence.pg_courseware import PgCoursewareRepository

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    coursewares.create(engine)
    versions.create(engine)
    receipts.create(engine)
    ConversationThread.__table__.create(engine)
    GuardianConversationTurn.__table__.create(engine)
    repo = PgCoursewareRepository(engine)
    cmds = MentorCoursewareCommandService(repo)
    monkeypatch.setattr(gc_api, "_repo", repo)
    monkeypatch.setattr(gc_api, "_commands", cmds)
    monkeypatch.setattr(gc_api, "_queries", MentorCoursewareQueryService(repo, InMemoryProductionStatusStore()))

    owner = uuid4()
    thread_id = str(uuid4())
    with Session(engine) as db:
        db.add(ConversationThread(id=thread_id, guardian_id=str(owner), title="曹冲称象", version=2))
        db.commit()

    client = _make_client([owner], repo)
    cid = client.post(
        "/guardian/courseware",
        json={"command_id": "init-turn-rev", "prompt_text": "曹冲称象"},
    ).json()["courseware_id"]
    v1 = client.get(f"/guardian/courseware/{cid}").json()

    dispatched: list[dict] = []
    monkeypatch.setattr(gc_api, "_dispatch_revision", lambda **kwargs: dispatched.append(kwargs))

    result = gc_api.revise_courseware_from_turn(
        guardian_id=owner,
        courseware_id=UUID(cid),
        command_id="turn-rev-cmd-1",
        instruction="把操作步骤拆清晰",
        base_version_no=1,
        expected_state_revision=v1["state_revision"],
        thread_id=thread_id,
    )
    assert result["courseware_id"] == cid
    assert result["revision_id"]
    assert len(dispatched) == 1
    assert dispatched[0]["thread_id"] == thread_id

    # ConversationThread.version must remain unchanged (2) and no duplicate turn inserted
    with Session(engine) as db:
        thread = db.get(ConversationThread, thread_id)
        turns = db.query(GuardianConversationTurn).filter_by(thread_id=thread_id).all()
        assert thread.version == 2
        assert turns == []

    # Standalone POST /revisions with explicit conversation_id still writes the receipt turn
    cmds.fail_production(
        courseware_id=UUID(cid),
        revision_id=result["revision_id"],
        reason_code="model_timeout",
    )
    after_fail = client.get(f"/guardian/courseware/{cid}").json()
    standalone = client.post(
        f"/guardian/courseware/{cid}/revisions",
        json={
            "command_id": "standalone-rev-1",
            "instruction": "独立修订",
            "base_version_no": 1,
            "expected_state_revision": after_fail["state_revision"],
            "conversation_id": thread_id,
        },
    )
    assert standalone.status_code == 202
    with Session(engine) as db:
        thread = db.get(ConversationThread, thread_id)
        turns = db.query(GuardianConversationTurn).filter_by(thread_id=thread_id).all()
        assert thread.version == 3
        assert len(turns) == 1
        assert turns[0].content == "独立修订"
