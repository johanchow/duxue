from app.agent_specs.education_workspace import SkillChoice
from app.application.capabilities.workspace import education_workspace as ws
from app.infrastructure.security.experience_tokens import seal
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_guardian


def test_score_followup_shares_visible_history_across_skills(client, db, monkeypatch):
    adult = create_guardian(db)
    db.commit()
    headers = {
        "Authorization": "Bearer "
        + create_access_token(user_id=adult.id, role="guardian")
    }
    thread = client.post("/v1/conversations", headers=headers, json={}).json()[
        "thread_id"
    ]
    history = []
    domain_windows = []

    def choose(*, content, previous, **kwargs):
        history.append(previous)
        if content == "换成免费的":
            return SkillChoice(skill="general", answer="可以用《友谊地久天长》。")
        return SkillChoice(skill="general")

    def domain(**kwargs):
        domain_windows.append(kwargs["state"].get("window", []))
        if len(domain_windows) == 1:
            window = [
                {"turn_id": "first", "author": "ward", "text": kwargs["content"]},
                {"turn_id": "first", "author": "companion", "text": "可以换一首。"},
            ]
            return {
                "content": "可以换一首。",
                "mode": "guardian_explain",
                "state_token": seal(
                    adult.id, "conversation_mentor", {"window": window}
                ),
            }
        return {"content": "这是曲谱。", "mode": "guardian_explain"}

    monkeypatch.setattr(ws, "choose_skill", choose)
    monkeypatch.setattr("app.api.v1.guardian_experience.experience_turn", domain)
    for index, question in enumerate(
        ["给我卡萨布兰卡的谱子", "换成免费的", "给我曲谱"]
    ):
        payload = {
            "content": question,
            "command_id": str(index),
            "thread_id": thread,
            "mode": "guardian_explain",
        }
        if index == 0:
            payload["skill_hint"] = "edu.homework_tutoring"
        response = client.post("/v1/agent/turns", headers=headers, json=payload)
        assert response.status_code == 200, response.text
    assert [row["text"] for row in domain_windows[-1]] == [
        "给我卡萨布兰卡的谱子",
        "可以换一首。",
        "换成免费的",
        "可以用《友谊地久天长》。",
    ]
    assert history[-1]["window"] == [
        {"author": row["author"], "text": row["text"]} for row in domain_windows[-1]
    ]
