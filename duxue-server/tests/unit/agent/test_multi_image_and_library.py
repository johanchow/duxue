"""Tests for multi-image grading (up to 8 images) and artifact library version projection."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.guardian_experience import ExperienceTurnRequest
from app.application.capabilities.workspace import education_workspace as ws
from app.application.queries.artifact_library import saved_artifacts
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import EduArtifact


def test_experience_turn_request_accepts_eight_attachments_and_rejects_nine():
    req = ExperienceTurnRequest(
        content="帮我批改这八页作业",
        attachment_keys=[f"guardian/u1/p{i}.jpg" for i in range(8)],
    )
    assert len(req.attachment_keys) == 8

    with pytest.raises(ValidationError):
        ExperienceTurnRequest(
            content="九页超限",
            attachment_keys=[f"guardian/u1/p{i}.jpg" for i in range(9)],
        )


def test_worksheet_grading_handles_six_pages_in_order():
    keys = [f"guardian/u1/page_{i}.jpg" for i in range(1, 7)]
    fake_images = tuple(f"data:image/jpeg;base64,img{i}" for i in range(1, 7))

    def fake_proposal(unit_name, payload, images):
        assert unit_name == "edu.worksheet-page"
        page_no = payload["page"]
        q = SimpleNamespace(
            model_dump=lambda: {
                "label": f"第{page_no}题",
                "stem": f"{page_no} + 1 = ?",
                "legible": True,
                "student_answer": str(page_no + 1),
            }
        )
        return SimpleNamespace(questions=[q], complete=True)

    def fake_verified(items, *, request=""):
        return items, {"verified": True}

    with (
        patch.object(ws, "proposal", side_effect=fake_proposal),
        patch.object(ws, "verified_blocks", side_effect=fake_verified),
    ):
        doc = ws.build_document(
            owner="u1",
            content="批改全部六页作业",
            keys=keys,
            skill="edu.worksheet_grading",
            previous={},
            source_images=fake_images,
        )

    assert doc.kind == "grading_report"
    assert len(doc.blocks) == 6
    assert [b["page"] for b in doc.blocks] == [1, 2, 3, 4, 5, 6]
    assert len(doc.source_images) == 6


def test_saved_artifacts_includes_current_version():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        row = EduArtifact(
            owner_id="00000000-0000-4000-8000-000000000010",
            artifact_type="lesson_pack",
            title="分式方程讲义",
            retention_status="saved",
            payload={},
            branch=[1, 2, 3],
            cursor=1,
            state_revision=2,
        )
        db.add(row)
        db.commit()

        result = saved_artifacts(
            db,
            owner_id="00000000-0000-4000-8000-000000000010",
            role="guardian",
            artifact_type=None,
            cursor=None,
        )
        assert len(result["items"]) == 1
        assert result["items"][0]["version"] == 2
