from uuid import uuid4

import pytest

from app.agent_specs.creative_work import Story
from app.application.commands import creative_works
from app.infrastructure.ai.intent_classifier import parse_intent_payload
from app.infrastructure.persistence.models import OutboxEvent
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_ward

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 360"><circle cx="170" cy="100" r="60" fill="gold"/></svg>'


def story(*texts):
    return Story.model_validate(
        {
            "title": "看月亮",
            "pages": [
                {"text": t, "illustration": {"kind": "svg", "alt": "月亮", "svg": SVG}}
                for t in texts
            ],
        }
    )


@pytest.mark.parametrize("root",["/v1/creative-works","/v1/artifacts"])
def test_storybook_turn_versions_retries_and_saved_library(client, db, monkeypatch,root):
    from app.application.ports.companion import IntentProposal
    from app.infrastructure.ai.intent_classifier import ModelIntentClassifier

    monkeypatch.setattr(
        ModelIntentClassifier,
        "propose",
        lambda self, **kw: IntentProposal(
            intent="tutoring", teaching_policy="standard", creative_work=True
        ),
    )
    monkeypatch.setattr(
        creative_works, "generate", lambda payload: story("一条船。", "一轮月亮。")
    )

    def login():
        ward = create_ward(db)
        db.commit()
        token = create_access_token(
            user_id=ward.id, role="ward", ward_session_version=1
        )
        return {"Authorization": "Bearer " + token}

    h, other = login(), login()
    thread = client.post("/v1/conversations", headers=h, json={}).json()["thread_id"]
    body = {
        "content": "来做绘本",
        "thread_id": thread,
        "expected_thread_version": 0,
        "command_id": str(uuid4()),
    }
    r = client.post("/v1/agent/turns", headers=h, json=body)
    assert r.is_success, r.text
    result_url = f"/v1/agent/threads/{thread}/results/{body['command_id']}"
    assert client.get(result_url, headers=h).json() == r.json()
    assert client.get(result_url, headers=other).status_code == 404
    reply = r.json()["interaction"]
    assert reply["kind"] == "creative_work"
    assert (
        client.post("/v1/agent/turns", headers=h, json=body).json()["interaction"]
        == reply
    )
    path = root + "/" + reply["artifact_id"]
    assert client.get(path, headers=other).status_code == 404
    assert client.get("/v1/artifacts", headers=h).json() == {"items": [], "next_cursor": None}
    ref = client.get("/v1/conversations/" + thread + "/messages", headers=h).json()[
        "items"
    ][-1]
    assert ref["interaction_ref"]["artifact_id"] == reply["artifact_id"]
    initial = client.get(path, headers=h).json()
    first, unchanged = initial["pages"]
    update = {
        "action": "revise",
        "block_id": first["block_id"],
        "instruction": "小船加上帆",
        "expected_revision": 1,
        "command_id": "revise",
    }
    if root == "/v1/artifacts":
        update["target"]={"ref_type":"artifact","ref_id":reply["artifact_id"],"version":initial["version"],"anchor_id":update.pop("block_id")}
    monkeypatch.setattr(creative_works, "generate", lambda payload: None)
    assert client.post(path + "/commands", headers=h, json=update).status_code == 422
    from app.infrastructure.ai.errors import ModelGatewayError

    def unavailable(payload):
        raise ModelGatewayError("invalid_model_candidate")

    monkeypatch.setattr(creative_works, "generate", unavailable)
    assert client.post(path + "/commands", headers=h, json=update).status_code == 503
    assert client.get(path, headers=h).json()["state_revision"] == 1
    monkeypatch.setattr(creative_works, "generate", lambda payload: story("船有帆。"))

    def command(body):
        r = client.post(path + "/commands", headers=h, json=body)
        assert r.is_success, r.text
        return r.json()

    revised = command(update)
    assert command(update) == revised
    assert revised["pages"][0]["block_id"] == first["block_id"]
    assert revised["pages"][1] == unchanged
    assert (
        db.query(OutboxEvent)
        .filter_by(event_type="CreationFootprintRecorded.v1")
        .count()
        == 0
    )
    version = revised["state_revision"]
    for op, expected in (("undo", initial), ("redo", revised), ("save", revised)):
        state = command({"command_id": op, "action": op, "expected_revision": version})
        assert state["pages"] == expected["pages"]
        version = state["state_revision"]
    if "target" in update:
        update["target"]["version"] = revised["version"]
    after_save = command({**update, "command_id": "next", "expected_revision": version})
    assert after_save["version"] == 3
    assert client.delete("/v1/conversations/" + thread, headers=h).is_success
    assert client.get(result_url, headers=h).status_code == 404
    library = client.get("/v1/artifacts", headers=h, params={"artifact_type": "creative_work"}).json()
    assert library["items"][0]["artifact_id"] == reply["artifact_id"]
    assert library["items"][0]["artifact_type"] == "creative_work"
    assert not client.get("/v1/artifacts", headers=other).json()["items"]
    assert client.get(path, headers=h).json()["saved"]
    assert (
        db.query(OutboxEvent)
        .filter_by(event_type="CreationFootprintRecorded.v1")
        .count()
        == 2
    )


def test_homework_classification_cannot_grant_creation():
    assert not parse_intent_payload(
        '{"intent":"tutoring","teaching_policy":"homework","creative_work":true}'
    ).creative_work


def test_focus_reminder_follows_active_sprint_into_new_thread(db):
    from types import SimpleNamespace

    from app.infrastructure.persistence.models import ConversationThread, Sprint

    ward = create_ward(db)
    a, b = (ConversationThread(ward_id=ward.id) for _ in range(2))
    db.add_all(
        [
            a,
            b,
            Sprint(ward_id=ward.id, status="active", topic="数学", target_seconds=1200),
        ]
    )
    db.flush()
    assert creative_works.focus_reminder(db, SimpleNamespace(ward_id=ward.id, thread_id=a.id, turn={})) is None
    turn = {"off_topic_sprint_id": db.query(Sprint).filter_by(ward_id=ward.id).one().id}
    first = creative_works.focus_reminder(
        db, SimpleNamespace(ward_id=ward.id, thread_id=a.id, turn=turn)
    )
    second = creative_works.focus_reminder(
        db, SimpleNamespace(ward_id=ward.id, thread_id=b.id, turn=turn)
    )
    assert first == second and second["kind"] == "creative_focus_reminder"


def test_expiry_removes_only_temporary_story_versions(db):
    from datetime import timedelta

    from app.infrastructure.persistence.models import (
        ConversationThread,
        CreativeWork,
        CreativeWorkVersion,
        now,
    )

    ward = create_ward(db)
    thread = ConversationThread(ward_id=ward.id)
    db.add(thread)
    db.flush()
    for saved in (True, False):
        work = CreativeWork(
            ward_id=ward.id,
            source_thread_id=thread.id,
            title="月亮",
            expires_at=None if saved else now() - timedelta(hours=1),
            saved=saved,
        )
        db.add(work)
        db.flush()
        db.add(CreativeWorkVersion(work_id=work.id, number=1, pages=[]))
    db.commit()
    from app.application.commands.artifact_workspace import expire_temporary
    assert expire_temporary(db) == 1
    assert db.query(CreativeWork).one().saved
    assert db.query(CreativeWorkVersion).count() == 1


def test_independent_authorship_gate_stops_before_drawing(monkeypatch):
    from app.agent_specs.creative_work import GATE

    monkeypatch.setattr(creative_works.components.COMPONENTS, "get", lambda name: name)
    monkeypatch.setattr(creative_works, "build_context", lambda name, payload: payload)
    calls = []

    def judge(*, spec, user):
        calls.append(spec)
        assert user == {"instruction": "这是待交的作文"}
        return {"allow_creation": False}

    monkeypatch.setattr(creative_works.components, "invoke_json_component", judge)
    assert creative_works.generate({"instruction": "这是待交的作文"}) is None
    assert calls == [GATE]


def test_clear_revokes_temporary_story_access(client, db):
    from app.infrastructure.persistence.models import ConversationThread

    ward = create_ward(db)
    thread = ConversationThread(ward_id=ward.id)
    db.add(thread)
    db.flush()
    interaction = {"candidate": story("月亮升起来").model_dump()}
    creative_works.persist_candidate(db, thread, interaction)
    db.commit()
    token = create_access_token(user_id=ward.id, role="ward", ward_session_version=1)
    headers = {"Authorization": "Bearer " + token}
    path = "/v1/creative-works/" + interaction["artifact_id"]
    assert client.get(path, headers=headers).is_success
    assert client.post(f"/v1/conversations/{thread.id}/clear", headers=headers).is_success
    assert client.get(path, headers=headers).status_code == 404


def test_saved_work_rename_delete_and_undo_no_duplicate_outbox(client, db):
    from app.infrastructure.persistence.models import ConversationThread

    ward = create_ward(db)
    thread = ConversationThread(ward_id=ward.id)
    db.add(thread)
    db.flush()
    interaction = {"candidate": story("第一页", "第二页").model_dump()}
    creative_works.persist_candidate(db, thread, interaction)
    db.commit()
    token = create_access_token(user_id=ward.id, role="ward", ward_session_version=1)
    headers = {"Authorization": "Bearer " + token}
    path = "/v1/creative-works/" + interaction["artifact_id"]

    # Save emits 1 footprint event
    saved = client.post(
        path + "/commands",
        headers=headers,
        json={"action": "save", "expected_revision": 1, "command_id": "save-1"},
    )
    assert saved.is_success
    assert db.query(OutboxEvent).filter_by(event_type="CreationFootprintRecorded.v1").count() == 1

    # Rename works on saved work
    renamed = client.patch(path, headers=headers, json={"title": "我的月亮船"})
    assert renamed.is_success and renamed.json()["title"] == "我的月亮船"

    # Idempotent delete on work and conversation
    assert client.delete(path, headers=headers).status_code == 204
    assert client.delete(path, headers=headers).status_code == 204
    assert client.get(path, headers=headers).status_code == 404
    assert client.delete(f"/v1/conversations/{thread.id}", headers=headers).status_code == 204
    assert client.delete(f"/v1/conversations/{thread.id}", headers=headers).status_code == 204


def test_focus_reminder_only_triggers_for_active_sprint(db):
    from types import SimpleNamespace

    from app.infrastructure.persistence.models import (
        ConversationThread,
        StudySession,
        TutoringProblem,
        TutoringSession,
    )

    ward = create_ward(db)
    thread = ConversationThread(ward_id=ward.id)
    study = StudySession(ward_id=ward.id, status="active")
    db.add_all([thread, study])
    db.flush()
    sess = TutoringSession(ward_id=ward.id, study_session_id=study.id, status="active")
    db.add(sess)
    db.flush()
    db.add(TutoringProblem(tutoring_session_id=sess.id, status="open", summary="1+1"))
    db.flush()
    assert creative_works.focus_reminder(db, SimpleNamespace(ward_id=ward.id, thread_id=thread.id, turn={})) is None


def test_temporary_artifacts_follow_source_thread_lifecycle(db):
    import pytest
    from fastapi import HTTPException

    from app.application.commands import conversations, workspace_documents
    from app.application.commands.artifact_workspace import expire_temporary
    from app.infrastructure.persistence.models import (
        ArtifactVersion,
        ConversationThread,
        Guardian,
        LessonPack,
        User,
    )

    owner = str(uuid4())
    db.add(User(id=owner, type="guardian"))
    db.flush()
    db.add(Guardian(id=owner, name="老师", email=f"{owner}@example.org", role="guardian"))
    thread_del = ConversationThread(guardian_id=owner, history_generation=0)
    thread_clr = ConversationThread(guardian_id=owner, history_generation=0)
    db.add_all([thread_del, thread_clr])
    db.flush()

    temp_del = LessonPack(
        owner_id=owner,
        source_thread_id=thread_del.id,
        title="临时教案-删除对话",
        expires_at=None,
        payload={"generation": 0},
    )
    saved_del = LessonPack(
        owner_id=owner,
        source_thread_id=thread_del.id,
        title="已保存教案",
        saved=True,
        expires_at=None,
        payload={"generation": 0},
    )
    temp_clr = LessonPack(
        owner_id=owner,
        source_thread_id=thread_clr.id,
        title="临时教案-清空对话",
        expires_at=None,
        payload={"generation": 0},
    )
    db.add_all([temp_del, saved_del, temp_clr])
    db.flush()
    for art in (temp_del, saved_del, temp_clr):
        db.add(ArtifactVersion(artifact_id=art.id, version_no=1, payload={"title": art.title, "blocks": []}))
    db.commit()

    # Temporary artifacts with no expiry stay readable and are not reaped while their thread lives.
    assert workspace_documents.owned(db, owner, temp_del.id).id == temp_del.id
    assert workspace_documents.owned(db, owner, temp_clr.id).id == temp_clr.id
    assert expire_temporary(db) == 0

    # Deleting the source thread expires only its unsaved artifacts; saved ones survive.
    conversations.delete_thread(db, actor_id=owner, actor_role="guardian", thread_id=thread_del.id)
    with pytest.raises(HTTPException) as exc:
        workspace_documents.owned(db, owner, temp_del.id)
    assert exc.value.status_code == 404
    assert workspace_documents.owned(db, owner, saved_del.id).id == saved_del.id
    assert expire_temporary(db) == 1

    # Clearing the source thread also marks its unsaved artifacts expired for physical cleanup.
    conversations.clear_thread(db, actor_id=owner, actor_role="guardian", thread_id=thread_clr.id)
    with pytest.raises(HTTPException) as exc:
        workspace_documents.owned(db, owner, temp_clr.id)
    assert exc.value.status_code == 404
    assert expire_temporary(db) == 1
    assert workspace_documents.owned(db, owner, saved_del.id).id == saved_del.id


@pytest.mark.parametrize("main", [True, False])
@pytest.mark.parametrize("status, off_topic", [
    ("active", True), ("active", False), ("paused", True), ("ended", True),
])
def test_ward_image_creation_checks_focus_and_passes_picture(
    client, db, monkeypatch, main, status, off_topic
):
    from types import SimpleNamespace

    from app.agent_specs.education_workspace import MainAgentStep
    from app.application.agent_entry import companion_coordinator as entry
    from app.application.agent_entry import ward_routing
    from app.application.services.workspace import education_workspace as ws
    from app.application.ports.companion import IntentProposal
    from app.infrastructure.persistence.models import Sprint

    ward = create_ward(db)
    db.add(Sprint(ward_id=ward.id, status=status, topic="月亮", target_seconds=900))
    db.commit()
    headers = {"Authorization": "Bearer " + create_access_token(
        user_id=ward.id, role="ward", ward_session_version=1)}
    key = f"ward/{ward.id}/companion/moon.png"
    images = ["data:image/png;base64,YWJj"]
    monkeypatch.setattr("app.api.v1.companion.storage.exists", lambda _: True)
    monkeypatch.setattr(ward_routing, "current_turn_images", lambda *_: images)
    units = dict(ward_routing.load_definitions().units)
    schema = units["companion.intent"].output_schema
    units["companion.intent"] = SimpleNamespace(output_schema={
        **schema, "properties": {**schema["properties"], "off_sprint_topic": {"type": "boolean"}},
    })
    if main:
        units["edu.main-agent"] = object()
    else:
        units.pop("edu.main-agent", None)
    monkeypatch.setattr(ward_routing, "load_definitions", lambda: SimpleNamespace(units=units))
    topics = []
    def plan(**kwargs):
        topics.append(kwargs["previous"].get("sprint_topic"))
        return MainAgentStep(action="run_skill", skill="edu.creative_studio",
                             teaching_policy="standard", off_sprint_topic=off_topic)
    monkeypatch.setattr(ws, "run_main_step", plan)
    def classify(self, **kwargs):
        assert not main, "the main agent already evaluated Sprint relevance"
        topics.append(kwargs.get("sprint_topic"))
        return IntentProposal(intent="tutoring", teaching_policy="standard",
                              creative_work=True, off_sprint_topic=off_topic)
    monkeypatch.setattr(entry.ModelIntentClassifier, "propose", classify)
    received = []
    def generate(payload, *, images=None):
        received.append(images)
        return story("月球")
    monkeypatch.setattr(creative_works, "generate", generate)
    result = client.post("/v1/agent/turns", headers=headers, json={
        "content": "根据我的草图画月球", "attachment_keys": [key],
    })
    assert result.status_code == 200, result.text
    remind = status == "active" and off_topic
    assert result.json()["interaction"]["kind"] == ("creative_focus_reminder" if remind else "creative_work")
    assert received == ([] if remind else [images])
    assert ("月亮" in topics) == (status == "active")


def test_ward_image_must_reach_authorship_gate_before_author(monkeypatch):
    import json
    from pathlib import Path

    from app.agent_specs.admin_bundle import compile_bundle, contract_compatibility
    from app.agent_specs.creative_work import AUTHOR, GATE
    from app.agent_specs.definitions import use_definitions
    from scripts.upgrade_agent_execution import upgrade

    record = json.loads((Path(__file__).parents[2] / "fixtures/mathstage-admin.json").read_text())
    record.update(kind="release", revision=1)
    # The current Admin export already supports images. Recreate only the old
    # author capability so this migration regression stays independent of its revision.
    files = record["bundle"]["files"]
    files[f"agents/{AUTHOR}.json"]["accepts_images"] = False
    record["bundle"]["compatibility"] = contract_compatibility(files)
    legacy = compile_bundle(record["bundle"])
    record["digest"] = legacy.digest
    upgraded = upgrade(record)
    assert upgraded["digest"] != legacy.digest
    assert upgrade(upgraded)["digest"] == upgraded["digest"]
    image = "data:image/png;base64,YWJj"
    calls = []

    def judge(*, spec, user):
        calls.append(spec.component_id)
        assert user[-1]["image_url"]["url"] == image
        return {"allow_creation": False}

    monkeypatch.setattr(creative_works.components, "invoke_json_component", judge)
    with use_definitions(legacy.catalog):
        assert creative_works.generate({"instruction": "这是待交作业"}, images=[image]) is None
    assert not calls
    with use_definitions(compile_bundle(upgraded["bundle"]).catalog):
        assert creative_works.generate({"instruction": "这是待交作业"}, images=[image]) is None
    assert calls == [GATE]


def test_ward_catalog_and_explicit_requests_never_enter_adult_courseware(client, db, monkeypatch):
    from app.infrastructure.persistence.models import CompanionCommand

    ward = create_ward(db)
    db.commit()
    headers = {"Authorization": "Bearer " + create_access_token(
        user_id=ward.id, role="ward", ward_session_version=1)}
    monkeypatch.setattr("app.api.v1.guardian_courseware.start_courseware_from_turn",
                        lambda **kwargs: pytest.fail("unauthorized courseware write"))
    listing = client.get("/v1/agent/catalog", headers=headers)
    assert listing.status_code == 200
    assert {item["id"] for item in listing.json()["skills"]} == {
        "edu.homework_tutoring", "edu.creative_studio", "edu.worksheet_review",
    }
    response = client.post("/v1/agent/turns", headers=headers, json={
        "skill_hint": "edu.interactive_courseware", "content": "演示月相变化",
    })
    assert response.status_code == 501
    assert "暂时" in response.json()["detail"]
    assert not db.query(CompanionCommand).filter_by(ward_id=ward.id).count()


def test_ward_reference_resolves_only_selected_page_before_authorship(client, db, monkeypatch):
    from app.application.ports.companion import IntentProposal
    from app.infrastructure.ai.intent_classifier import ModelIntentClassifier
    from app.infrastructure.persistence.models import (
        CompanionMessage,
        ConversationThread,
    )

    ward = create_ward(db)
    old = ConversationThread(ward_id=ward.id)
    db.add(old)
    db.flush()
    source = {"candidate": story("不应进入模型", "月球反射太阳光").model_dump()}
    creative_works.persist_candidate(db, old, source)
    db.commit()
    token = create_access_token(user_id=ward.id, role="ward", ward_session_version=1)
    headers = {"Authorization": "Bearer " + token}
    thread = client.post("/v1/conversations", headers=headers, json={}).json()["thread_id"]
    path = "/v1/agent/materials/" + source["artifact_id"]
    parts = client.get(path, headers=headers).json()["parts"]
    ref = parts[1]["ref"]
    received = []
    monkeypatch.setattr(ModelIntentClassifier, "propose", lambda self, **kw: IntentProposal(
        intent="tutoring", teaching_policy="standard", creative_work=True))
    def generate(payload):
        received.append(payload["instruction"])
        return story("月光下的小船")
    monkeypatch.setattr(creative_works, "generate", generate)
    body = dict(thread_id=thread, command_id=str(uuid4()), expected_thread_version=0,
                content="参考这一页，画一条小船", material_refs=[ref])
    def send(**extra):
        return client.post("/v1/agent/turns", headers=headers, json={**body, **extra})
    answer = send()
    assert answer.is_success, answer.text
    target = answer.json()["interaction"]["artifact_id"]
    assert len(received) == 1 and "月球反射太阳光" in received[0] and "不应进入模型" not in received[0]
    assert send(material_refs=[ref, ref]).json() == answer.json()
    assert send(material_refs=[parts[0]["ref"]]).status_code == 409
    assert db.query(CompanionMessage).filter_by(thread_id=thread, author_type="ward").one().content == body["content"]
    assert client.post(f"/v1/conversations/{old.id}/clear", headers=headers).is_success
    assert client.get(path, headers=headers).status_code == send().status_code == 404
    assert client.get("/v1/agent/materials/" + target, headers=headers).json()["sources"] == [ref]


@pytest.mark.parametrize("mode", ["crop", "photo", "photo_only", "blocked_photo", "first_skill", "legacy_picture"])
def test_ward_main_read_results_and_first_skill(client, db, monkeypatch, mode):
    from types import SimpleNamespace

    from app.agent_specs.education_workspace import MainAgentStep
    from app.application.agent_entry import ward_routing
    from app.application.tools import registry as core_tools
    from app.application.tools.atomic import image_tools
    from app.application.services.workspace import education_workspace as ws
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
    from app.infrastructure.persistence.models import CompanionMessage

    ward = create_ward(db)
    db.commit()
    headers = {"Authorization": "Bearer " + create_access_token(
        user_id=ward.id, role="ward", ward_session_version=1)}
    units = {**ward_routing.load_definitions().units, "edu.main-agent": object()}
    monkeypatch.setattr(ward_routing, "load_definitions", lambda: SimpleNamespace(units=units))
    monkeypatch.setattr("app.api.v1.companion.storage.exists", lambda _: True)
    monkeypatch.setattr(ward_routing, "current_turn_images", lambda *_: ["data:image/png;base64,YWJj"])
    monkeypatch.setattr(QwenLeakJudge, "leaks", lambda *a, **kw: {"leaks": False, "answer_protected": False})
    monkeypatch.setattr(QwenLeakJudge, "visual_leaks", lambda *a, **kw: mode == "blocked_photo")
    saved = []
    monkeypatch.setattr("app.infrastructure.storage.object_storage.save_reviewed_photo",
                        lambda owner, raw: saved.append(raw) or "approved-key")
    from functools import wraps

    @wraps(core_tools.handle_web_search)
    def search(args, ctx):
        ctx.extras["web_search"] = SimpleNamespace(photo=lambda ref: ("https://example.org", "月面", b"photo"))
        return {"results": [{"photo_ref": "moon", "title": "月面"}]}
    monkeypatch.setattr(core_tools, "handle_web_search", search)
    @wraps(image_tools.handle_image_inspect_crop)
    def inspect_crop(args, ctx):
        return {"data_url": "data:image/png;base64,YWJk", "ok": True}

    monkeypatch.setattr(image_tools, "handle_image_inspect_crop", inspect_crop)
    def choose(**kw):
        if mode in {"first_skill", "legacy_picture"}:
            return MainAgentStep(action="run_skill", skill="edu.creative_studio", teaching_policy="standard")
        if not kw.get("tool_results"):
            if mode == "crop":
                return MainAgentStep(action="call_read_tool", teaching_policy="standard",
                                     inspect_crop={"image_ref": 0, "box": [0, 0, 1, 1]})
            return MainAgentStep(action="call_read_tool", teaching_policy="standard",
                                 search={"mode":"image", "query":"月面", "learning_purpose":"观察"})
        if mode == "crop":
            assert len(kw["preloaded_images"]) == 2
        return MainAgentStep(action="respond", answer=None if mode == "photo_only" else "月面有环形山。", teaching_policy="standard")
    monkeypatch.setattr(ws, "run_main_step", choose)
    if mode == "first_skill":
        monkeypatch.setattr(creative_works, "generate", lambda payload: story("月亮"))
    if mode == "legacy_picture":
        monkeypatch.setattr(creative_works.components.COMPONENTS, "get", lambda name: SimpleNamespace(accepts_images=False))
    body = {"content": "观察月亮"}
    if mode in {"crop", "legacy_picture"}:
        body["attachment_keys"] = [f"ward/{ward.id}/companion/moon.png"]
    if mode == "first_skill":
        body["skill_hint"] = "edu.creative_studio"
    result = client.post("/v1/agent/turns", headers=headers, json=body)
    assert result.is_success, result.text
    reply = result.json()["interaction"]
    if mode == "first_skill":
        assert reply["kind"] == "creative_work"
    elif mode == "legacy_picture":
        assert "图片" in reply["content"]
    else:
        if mode != "photo_only":
            assert reply["content"] == "月面有环形山。"
        if mode in {"photo", "photo_only"}:
            assert reply["kind"] == "text_visual" and saved == [b"photo"]
            assert db.query(CompanionMessage).filter_by(author_type="companion").one().attachment_refs == ["approved-key"]
        else:
            assert not saved and reply["kind"] == "text"


def test_ward_main_receives_previous_speaker_and_words(client, db, monkeypatch):
    from types import SimpleNamespace

    from app.agent_specs.education_workspace import MainAgentStep
    from app.application.agent_entry import ward_routing
    from app.application.services.workspace import education_workspace as ws

    ward = create_ward(db)
    db.commit()
    headers = {"Authorization": "Bearer " + create_access_token(
        user_id=ward.id, role="ward", ward_session_version=1)}
    units = {**ward_routing.load_definitions().units, "edu.main-agent": object()}
    monkeypatch.setattr(ward_routing, "load_definitions", lambda: SimpleNamespace(units=units))
    from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
    monkeypatch.setattr(QwenLeakJudge, "leaks", lambda self, **kw: {"leaks": False, "answer_protected": False})
    windows = []

    def choose(**kw):
        windows.append(kw["previous"]["window"])
        return MainAgentStep(action="respond", answer="小猫头鹰点亮了星星灯。", teaching_policy="standard")

    monkeypatch.setattr(ws, "run_main_step", choose)
    thread = client.post("/v1/conversations", headers=headers, json={}).json()["thread_id"]
    for message in ("讲一个故事", "这个故事是什么意思？"):
        result = client.post("/v1/agent/turns", headers=headers, json={"thread_id": thread, "command_id": str(uuid4()), "content": message})
        assert result.is_success, result.text
    assert windows[-1][-2:] == [
        {"role": "user", "content": "讲一个故事"},
        {"role": "assistant", "content": "小猫头鹰点亮了星星灯。"},
    ]
