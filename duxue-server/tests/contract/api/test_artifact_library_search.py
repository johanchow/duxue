from datetime import UTC, datetime, timedelta

from app.infrastructure.persistence.models import CreativeWork, LessonPack
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_guardian


def test_title_search_before_pagination_with_owner_and_type_scope(client, db):
    owner = create_guardian(db)
    other = create_guardian(db)
    headers = {
        "Authorization": "Bearer "
        + create_access_token(user_id=owner.id, role="guardian")
    }
    stamp = datetime.now(UTC)
    needle = "数学A%_/B"

    def add(title, *, account=owner, saved=True, role="guardian", model=LessonPack):
        db.add(
            model(
                owner_id=account.id,
                owner_role=role,
                title=title,
                saved=saved,
                branch=[1],
                cursor=0,
                payload={"question_text": needle},
                updated_at=stamp
                if title.startswith("近期")
                else stamp - timedelta(days=1),
            )
        )

    for i in range(30):
        add(f"近期数学Axx/B{i}")
    expected = {f"专题：{needle} 第{i}课" for i in range(31)}
    for title in expected:
        add(title)
    add(needle, account=other)
    add(needle, saved=False)
    add(needle, role="ward", model=CreativeWork)
    add(needle, model=CreativeWork)
    db.commit()

    def page(**params):
        response = client.get("/v1/artifacts", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    original = page()
    assert original == page(q="  ")
    assert len(original["items"]) == 30 and original["next_cursor"]
    assert all(item["title"].startswith("近期") for item in original["items"])
    params = {"q": f" {needle.lower()} ", "artifact_type": "lesson_pack"}
    first = page(**params)
    assert len(first["items"]) == 30 and first["next_cursor"]
    second = page(**params, cursor=first["next_cursor"])
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert {row["title"] for row in first["items"] + second["items"]} == expected
    works = page(q=needle, artifact_type="creative_work")
    assert [item["title"] for item in works["items"]] == [needle]
    assert not page(q=needle, container_kind="interactive_stage")["items"]
    assert client.get("/v1/artifacts", params={"q": needle}).status_code == 401
