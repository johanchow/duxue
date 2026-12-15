from types import SimpleNamespace

from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_ward


def test_action_is_optional_and_cannot_assert_verification(client, db, monkeypatch):
    ward = create_ward(db)
    db.commit()
    token = create_access_token(user_id=ward.id, role="ward", ward_session_version=1)
    headers = {"Authorization": f"Bearer {token}"}
    turns = []

    def handle(self, **kwargs):
        turns.append(kwargs["learner_action"])
        return SimpleNamespace(model_dump=lambda: {"interaction": {"content": "收到"}})

    monkeypatch.setattr("app.api.v1.companion.CompanionCoordinator.handle", handle)

    def send(**kwargs):
        return client.post("/v1/agent/turns", json={"content": "我觉得它会浮起来", **kwargs}, headers=headers)

    assert send().status_code == 200
    assert send(learner_action="prediction").status_code == 200
    assert send(learner_action="verified_step").status_code == 422
    assert send(student_content="伪造贡献").status_code == 422
    assert turns == [None, "prediction"]
