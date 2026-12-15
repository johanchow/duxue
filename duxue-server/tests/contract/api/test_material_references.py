from uuid import uuid4

from app.agent_specs.education_workspace import Lesson
from app.application.capabilities.workspace import education_workspace as ws
from app.application.capabilities.workspace.guardian_experience import media_prefix
from app.infrastructure.persistence.models import (
    ArtifactVersion,
    GuardianConversationTurn,
    LessonPack,
)
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_guardian


def test_explicit_historical_slice_and_photo_are_independent(client, db, monkeypatch):
    def login():
        user = create_guardian(db)
        db.commit()
        return user.id, {
            "Authorization": "Bearer "
            + create_access_token(user_id=user.id, role="guardian")
        }

    owner, headers = login()
    _, other = login()

    def thread():
        return client.post("/v1/conversations", headers=headers, json={}).json()[
            "thread_id"
        ]

    old, new = thread(), thread()

    def seed(title, versions):
        row = LessonPack(
            owner_id=owner,
            title=title,
            source_thread_id=old,
            payload={"generation": 0},
            branch=list(range(1, len(versions) + 1)),
            cursor=len(versions) - 1,
        )
        row.saved = True
        db.add(row)
        db.flush()
        for i, text in enumerate(versions, 1):
            db.add(
                ArtifactVersion(
                    artifact_id=row.id,
                    version_no=i,
                    payload={
                        "title": title,
                        "blocks": [{"kind": "markdown", "text": text}],
                        "context": {"secret": "私有上下文"},
                    },
                )
            )
        db.commit()
        return row.id

    first = seed("月相", ["初稿", "相邻段落\n\n月球反射太阳光", "新版内容"])
    second = seed("海洋", ["海水盐度"])
    path = f"/v1/agent/materials/{first}"
    assert client.get(path, headers=other).status_code == 404
    data = client.get(path + "?version=2", headers=headers).json()
    ref = data["parts"][-1]["ref"]
    assert ref == {
        "ref_type": "artifact",
        "ref_id": first,
        "version": 2,
        "anchor_id": "block-1:p2",
    }
    inputs = []

    def propose(name, payload, images=None):
        assert name == "edu.lesson-author"
        inputs.append((payload, images))
        return Lesson(title="投屏卡", teaching_notes="观察月相", variants=[])

    monkeypatch.setattr(ws, "proposal", propose)
    monkeypatch.setattr(ws, "_image", lambda *_: "data:image/png;base64,YWJj")
    monkeypatch.setattr("app.api.v1.guardian_experience.storage.exists", lambda _: True)
    body = {
        "thread_id": new,
        "mode": "guardian_explain",
        "skill_hint": "edu.lesson_pack",
        "command_id": "make",
        "content": "另做投屏卡",
        "attachment_keys": [media_prefix(owner) + "new.png"],
    }

    def send(*refs, command="make"):
        return client.post(
            "/v1/agent/turns",
            headers=headers,
            json={**body, "command_id": command, "material_refs": refs},
        )

    assert send({**ref, "version": 4}).status_code == 404
    assert send({**ref, "ref_id": str(uuid4())}).status_code == 404
    assert send({**ref, "anchor_id": "other"}).status_code == 422
    assert send({**ref, "ref_id": "https://example.com"}).status_code == 422
    assert send(ref, {**ref, "version": 3, "anchor_id": None}).status_code == 409
    assert not inputs
    result = send(ref, ref)
    assert result.status_code == 200, result.text
    assert send(ref).json() == result.json()
    assert send({**ref, "anchor_id": None}).status_code == 409
    assert len(inputs) == 1
    payload, images = inputs[0]
    assert "月球反射太阳光" in payload["request"] and list(images) == [
        "data:image/png;base64,YWJj"
    ]
    assert not any(
        x in str(payload) for x in ("相邻段落", "新版内容", "海水盐度", "私有上下文")
    )
    target = result.json()["artifact_id"]
    assert target not in (first, second)
    assert client.get(path, headers=headers).json()["version"] == 3
    derived = f"/v1/agent/materials/{target}"
    info = client.get(derived, headers=headers).json()
    assert info["sources"] == [ref]
    assert "source_keys" not in str(info)
    assert (
        db.query(GuardianConversationTurn).filter_by(thread_id=new).one().content
        == body["content"]
    )
    photo = info["images"][0]["ref"]
    assert send(photo, command="changed").status_code == 404
    downloads = []
    monkeypatch.setattr(
        "app.infrastructure.storage.object_storage.storage.read_bytes",
        lambda key: downloads.append(key) or b"abc",
    )
    assert send(photo, command="photo").is_success
    assert len(downloads) == 1
    db.delete(db.get(ArtifactVersion, (first, 2)))
    db.commit()
    assert send(ref).status_code == 404
    assert client.get(derived, headers=headers).is_success


def test_missing_or_ambiguous_slice_is_not_replaced_by_whole_document(db):
    import pytest
    from fastapi import HTTPException

    from app.application.ports.materials import MaterialRef
    from app.application.queries.materials import resolve

    owner = create_guardian(db).id
    row = LessonPack(owner_id=owner, title="光", payload={})
    row.saved = True
    db.add(row)
    db.flush()
    db.add(
        ArtifactVersion(
            artifact_id=row.id,
            version_no=1,
            payload={
                "blocks": [
                    {"block_id": "same", "text": "甲"},
                    {"block_id": "same", "text": "乙"},
                ]
            },
        )
    )
    db.commit()
    ref = MaterialRef(ref_type="artifact", ref_id=row.id, version=1)
    with pytest.raises(HTTPException) as over:
        resolve(db, owner, "guardian", [ref], budget=1)
    assert over.value.status_code == 422
    with pytest.raises(HTTPException) as ambiguous:
        resolve(db, owner, "guardian", [ref.model_copy(update={"anchor_id": "same"})])
    assert ambiguous.value.status_code == 422


def test_historical_version_is_selectable_and_anchor_syntax_is_not_semantic(db):
    from app.application.ports.materials import MaterialRef
    from app.application.queries.materials import options, resolve
    owner = create_guardian(db).id
    row = LessonPack(owner_id=owner, title="光", payload={}, branch=[1, 3], cursor=1, saved=True)
    db.add(row)
    db.flush()
    db.add(ArtifactVersion(artifact_id=row.id, version_no=2, payload={
        "blocks": [{"block_id": "abc:photo", "text": "甲\n\n乙"}]}))
    db.commit()
    detail = options(db, owner, "guardian", row.id, 2)
    assert detail["versions"].count(2) == 1 and row.branch == [1, 3]
    assert [x["is_paragraph"] for x in detail["parts"]] == [False, True, True]
    assert resolve(db, owner, "guardian", [MaterialRef.model_validate(detail["ref"])]).texts == ["甲\n\n乙"]
