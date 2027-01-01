"""Parameterized cross-tenant/cross-user authorization regression matrix.

1. Verifies that an authenticated actor (another Guardian or another Ward)
   cannot access or mutate another user's resources by ID (must return 403/404).
2. Enforces route registration completeness: any new parameterized HTTP route
   must either be added to the cross-user probe matrix or explicitly justified
   in `NON_OWNERSHIP_PARAMETERIZED_ROUTES`.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.bootstrap.app import app
from app.infrastructure.persistence.models import (
    CompanionCommand,
    CompanionMessage,
    ConversationThread,
    EduArtifact,
    Guardian,
    GuardianWard,
    InteractiveCourseware,
    Ward,
    WardCredential,
    uid,
)
from app.infrastructure.security.tokens import create_access_token


def _seed_two_families(db):
    g_a = Guardian(id=uid(), email="authz-a@example.com", name="Guardian A", role="guardian")
    g_b = Guardian(id=uid(), email="authz-b@example.com", name="Guardian B", role="guardian")
    w_a = Ward(id=uid(), display_name="Ward A")
    w_b = Ward(id=uid(), display_name="Ward B")
    db.add_all([g_a, g_b, w_a, w_b])
    db.flush()
    db.add_all([
        GuardianWard(guardian_id=g_a.id, ward_id=w_a.id),
        GuardianWard(guardian_id=g_b.id, ward_id=w_b.id),
        WardCredential(ward_id=w_a.id, session_version=1),
        WardCredential(ward_id=w_b.id, session_version=1),
    ])

    ward_thread = ConversationThread(id=uid(), ward_id=w_a.id, title="Ward A Thread")
    db.add(ward_thread)
    db.flush()
    cmd = CompanionCommand(id=uid(), ward_id=w_a.id, thread_id=ward_thread.id, payload_digest="authz")
    db.add(cmd)
    db.flush()
    ward_msg = CompanionMessage(
        id=uid(),
        ward_id=w_a.id,
        thread_id=ward_thread.id,
        command_id=cmd.id,
        thread_version=1,
        author_type="companion",
        content="hi",
    )
    db.add(ward_msg)

    g_thread = ConversationThread(id=uid(), guardian_id=g_a.id, title="Guardian A Conv")
    db.add(g_thread)

    artifact = EduArtifact(
        artifact_id=uid(),
        owner_id=g_a.id,
        owner_role="guardian",
        artifact_type="lesson_pack",
        container_kind="block_doc",
        title="Artifact A",
        state_revision=1,
        payload={},
    )
    db.add(artifact)

    courseware = InteractiveCourseware(
        artifact_id=uid(),
        owner_id=g_a.id,
        owner_role="guardian",
        container_kind="mathstage",
        title="Courseware A",
        state_revision=1,
        payload={},
    )
    db.add(courseware)
    db.commit()

    return {
        "guardian_b_headers": {
            "Authorization": f"Bearer {create_access_token(user_id=g_b.id, role='guardian')}"
        },
        "ward_b_headers": {
            "Authorization": f"Bearer {create_access_token(user_id=w_b.id, role='ward', ward_session_version=1)}"
        },
        "ward_a_id": w_a.id,
        "ward_thread_id": ward_thread.id,
        "ward_msg_id": ward_msg.id,
        "guardian_thread_id": g_thread.id,
        "artifact_id": artifact.id,
        "courseware_id": courseware.id,
        "random_id": str(uuid4()),
    }


# Routes whose path parameter is verified by signed token / non-ownership protocol
# rather than user-ID resource ownership.
NON_OWNERSHIP_PARAMETERIZED_ROUTES = {
    ("PUT", "/uploads/{key}"),  # Verified by HMAC signature + expiry in LocalStorage.verify
    ("GET", "/pronunciation-lessons/{lesson_ref}"),  # Sealed short-lived lesson token
    ("GET", "/pronunciation-lessons/{lesson_ref}/speech"),  # Sealed short-lived lesson token
    ("DELETE", "/wards/{ward_id}/guardian-members/me"),  # Self-membership leave (still scoped to actor)
    ("POST", "/guardian-invites/{invite_id}/accept"),  # Checked against invitee email/phone
}


# Every parameterized route must appear in either GUARDIAN_PROBES, WARD_PROBES,
# or NON_OWNERSHIP_PARAMETERIZED_ROUTES.
GUARDIAN_PROBES: list[tuple[str, str, dict | None]] = [
    # Ward-scoped routes
    ("PATCH", "/wards/{ward_id}", {"display_name": "hacked"}),
    ("DELETE", "/wards/{ward_id}/data", None),
    ("GET", "/wards/{ward_id}/devices", None),
    ("POST", "/wards/{ward_id}/devices/invite", None),
    ("POST", "/wards/{ward_id}/guardian-invites", {"email": "x@example.com"}),
    ("DELETE", "/wards/{ward_id}/guardian-invites/{invite_id}", None),
    ("DELETE", "/wards/{ward_id}/guardian-members/{guardian_id}", None),
    ("POST", "/wards/{ward_id}/login-invite", None),
    ("GET", "/wards/{ward_id}/observation-settings", None),
    ("PUT", "/wards/{ward_id}/observation-settings", {"enabled": True}),
    ("GET", "/wards/{ward_id}/tutoring-evidence", None),
    ("GET", "/wards/{ward_id}/tutoring-evidence/{problem_id}", None),
    ("GET", "/wards/{ward_id}/tutoring-evidence/{problem_id}/messages/{message_id}/images/{index}", None),
    # Device / AnalysisProfile routes
    ("DELETE", "/devices/{device_id}", None),
    ("GET", "/analysis-profiles/{profile_id}", None),
    ("PATCH", "/analysis-profiles/{profile_id}", {"name": "hacked"}),
    ("DELETE", "/analysis-profiles/{profile_id}", None),
    ("POST", "/analysis-profiles/{profile_id}/labels", {"name": "x", "category": "study"}),
    ("PATCH", "/analysis-profiles/{profile_id}/labels/{label_id}", {"name": "x"}),
    ("DELETE", "/analysis-profiles/{profile_id}/labels/{label_id}", None),
    # Guardian conversations & LiveTalk
    ("PATCH", "/v1/conversations/{thread_id}", {"title": "hacked"}),
    ("DELETE", "/v1/conversations/{thread_id}", None),
    ("POST", "/v1/conversations/{thread_id}/clear", None),
    ("GET", "/v1/conversations/{thread_id}/messages", None),
    ("GET", "/v1/conversations/{thread_id}/messages/{message_id}/images/{index}", None),
    ("POST", "/v1/conversations/{thread_id}/messages/{message_id}/report-error", {}),
    ("GET", "/v1/conversations/{thread_id}/ward-summary", None),
    ("POST", "/v1/conversations/{tid}/live-talk", {"objective": "test", "request_id": "r1"}),
    ("GET", "/v1/conversations/{tid}/live-talk/reports", None),
    ("GET", "/v1/conversations/{tid}/live-talk/{sid}", None),
    ("POST", "/v1/conversations/{tid}/live-talk/{sid}/answers", {"content": "x"}),
    ("GET", "/v1/conversations/{tid}/live-talk/{sid}/audio", None),
    ("POST", "/v1/conversations/{tid}/live-talk/{sid}/end", None),
    ("POST", "/v1/conversations/{tid}/live-talk/{sid}/join", None),
    ("POST", "/v1/conversations/{tid}/live-talk/{sid}/messages", {"content": "x"}),
    ("POST", "/v1/conversations/{tid}/live-talk/{sid}/report/save", None),
    ("POST", "/v1/conversations/{tid}/live-talk/{sid}/review/retry", None),
    # Artifacts & Materials
    ("GET", "/v1/agent/materials/{artifact_id}", None),
    ("GET", "/v1/agent/threads/{thread_id}/results/{command_id}", None),
    ("GET", "/v1/artifacts/issues/{issue_id}", None),
    ("GET", "/v1/artifacts/{artifact_id}", None),
    ("PATCH", "/v1/artifacts/{artifact_id}", {"title": "hacked"}),
    ("DELETE", "/v1/artifacts/{artifact_id}", None),
    ("GET", "/v1/artifacts/{artifact_id}/audio/{block_id}", None),
    ("POST", "/v1/artifacts/{artifact_id}/commands", {"command_id": "c1", "action": "save"}),
    ("GET", "/v1/artifacts/{artifact_id}/export", None),
    ("GET", "/v1/artifacts/{artifact_id}/images/{index}", None),
    ("POST", "/v1/artifacts/{artifact_id}/issues", {"message": "x"}),
    ("GET", "/v1/artifacts/{artifact_id}/media-events", None),
    ("GET", "/v1/artifacts/{artifact_id}/versions/{version}/delivery", None),
    ("GET", "/v1/artifacts/{artifact_id}/versions/{version}/delivery/export", None),
    # Guardian Courseware
    ("GET", "/guardian/courseware/{courseware_id}", None),
    ("PATCH", "/guardian/courseware/{courseware_id}", {"title": "hacked"}),
    ("DELETE", "/guardian/courseware/{courseware_id}", None),
    ("POST", "/guardian/courseware/{courseware_id}/accept", {"expected_state_revision": 1}),
    ("GET", "/guardian/courseware/{courseware_id}/photos", None),
    ("POST", "/guardian/courseware/{courseware_id}/redo", {"expected_state_revision": 1}),
    ("POST", "/guardian/courseware/{courseware_id}/revisions", {"command_id": "c1", "instruction": "x", "base_version_no": 1, "expected_state_revision": 1}),
    ("POST", "/guardian/courseware/{courseware_id}/save", {"expected_state_revision": 1}),
    ("GET", "/guardian/courseware/{courseware_id}/status", None),
    ("POST", "/guardian/courseware/{courseware_id}/undo", {"expected_state_revision": 1}),
    # Creative works & adult tasks
    ("GET", "/v1/creative-works/{work_id}", None),
    ("PATCH", "/v1/creative-works/{work_id}", {"title": "hacked"}),
    ("DELETE", "/v1/creative-works/{work_id}", None),
    ("POST", "/v1/creative-works/{work_id}/commands", {"command_id": "c1", "action": "save"}),
    ("PATCH", "/v1/tasks/{key}", {"title": "hacked"}),
    ("POST", "/v1/tasks/{key}/run-now", None),
    ("POST", "/v1/task-runs/{key}/{action}", None),
]

WARD_PROBES: list[tuple[str, str, dict | None]] = [
    ("GET", "/companion/messages/{message_id}/attachments/{index}", None),
    ("GET", "/companion/messages/{message_id}/speech", None),
    ("GET", "/companion/support-channels/{channel_id}/offer", None),
    ("POST", "/companion/support-channels/{channel_id}/receipts", {"status": "shown"}),
    ("GET", "/companion/threads/{thread_id}/messages", None),
    ("POST", "/sprints/{sprint_id}/commands", {"action": "pause"}),
    ("POST", "/start-cues/{cue_id}/commands", {"action": "dismiss"}),
    ("POST", "/study/help-offers/{offer_id}/responses", {"decision": "decline"}),
]


def _resolve_path(template: str, ids: dict) -> str:
    return template.format(
        ward_id=ids["ward_a_id"],
        thread_id=ids["guardian_thread_id"],
        tid=ids["guardian_thread_id"],
        sid=ids["random_id"],
        artifact_id=ids["artifact_id"],
        courseware_id=ids["courseware_id"],
        work_id=ids["artifact_id"],
        message_id=ids["ward_msg_id"],
        problem_id=ids["random_id"],
        device_id=ids["random_id"],
        profile_id=ids["random_id"],
        label_id=ids["random_id"],
        invite_id=ids["random_id"],
        guardian_id=ids["random_id"],
        command_id=ids["random_id"],
        issue_id=ids["random_id"],
        block_id="b1",
        version=1,
        index=0,
        key=ids["random_id"],
        action="cancel",
        channel_id=ids["random_id"],
        sprint_id=ids["random_id"],
        cue_id=ids["random_id"],
        offer_id=ids["random_id"],
    )


def test_every_parameterized_route_is_covered_by_authz_matrix():
    covered = {
        (method, path)
        for method, path, _ in (*GUARDIAN_PROBES, *WARD_PROBES)
    } | NON_OWNERSHIP_PARAMETERIZED_ROUTES

    discovered: set[tuple[str, str]] = set()
    for path, ops in app.openapi()["paths"].items():
        if "{" not in path:
            continue
        for method in ops:
            upper = method.upper()
            if upper in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                discovered.add((upper, path))

    uncovered = sorted(discovered - covered)
    assert uncovered == [], (
        "New parameterized route(s) missing from cross-user authorization matrix: "
        f"{uncovered}"
    )


@pytest.mark.parametrize("method,template,body", GUARDIAN_PROBES)
def test_other_guardian_cannot_access_foreign_resources(client, db, method, template, body):
    ids = _seed_two_families(db)
    path = _resolve_path(template, ids)
    resp = client.request(method, path, json=body, headers=ids["guardian_b_headers"])
    if (method, template) == ("DELETE", "/v1/conversations/{thread_id}") and resp.status_code == 204:
        # Idempotent DELETE returns 204 when no owned thread matches; verify foreign thread is untouched.
        db.expire_all()
        foreign = db.get(ConversationThread, ids["guardian_thread_id"])
        assert foreign is not None and foreign.deleted is False
        return
    allowed_statuses = {403, 404, 422}
    if "/live-talk/" in template:
        # In CI environments without LiveTalk provider credentials, endpoints fail closed with 503.
        allowed_statuses.add(503)
    assert resp.status_code in allowed_statuses, (
        f"Guardian B got unexpected {resp.status_code} on {method} {path}: {resp.text[:200]}"
    )


@pytest.mark.parametrize("method,template,body", WARD_PROBES)
def test_other_ward_cannot_access_foreign_resources(client, db, method, template, body):
    ids = _seed_two_families(db)
    path = template.format(
        message_id=ids["ward_msg_id"],
        thread_id=ids["ward_thread_id"],
        index=0,
        channel_id=ids["random_id"],
        sprint_id=ids["random_id"],
        cue_id=ids["random_id"],
        offer_id=ids["random_id"],
    )
    resp = client.request(method, path, json=body, headers=ids["ward_b_headers"])
    if (method, template) == ("GET", "/companion/support-channels/{channel_id}/offer") and resp.status_code == 200:
        assert resp.json() == {"offer": None}
        return
    assert resp.status_code in {403, 404, 422}, (
        f"Ward B got unexpected {resp.status_code} on {method} {path}: {resp.text[:200]}"
    )
