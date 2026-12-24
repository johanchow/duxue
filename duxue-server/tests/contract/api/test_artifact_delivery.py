import json
from pathlib import Path

import pymupdf
import pytest

from app.infrastructure.persistence.models import ArtifactVersion, LessonPack
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_guardian, create_ward


def login(db, ward=False):
    user = create_ward(db) if ward else create_guardian(db)
    db.commit()
    token = create_access_token(
        user_id=user.id,
        role="ward" if ward else "guardian",
        **({"ward_session_version": 1} if ward else {}),
    )
    return user.id, {"Authorization": "Bearer " + token}


@pytest.fixture
def paper(db):
    owner, headers = login(db)
    doc = json.loads(
        (
            Path(__file__).resolve().parents[4]
            / "contracts/render/delivery-example.json"
        ).read_text()
    )
    row = LessonPack(
        owner_id=owner, title="PrivateTitle", branch=[2, 3], cursor=1, payload={}
    )
    row.saved = True
    db.add(row)
    db.flush()
    for number, payload in [
        (2, doc),
        (3, {"title": "Newest", "blocks": [{"kind": "markdown", "text": "Newest"}]}),
    ]:
        db.add(ArtifactVersion(artifact_id=row.id, version_no=number, payload=payload))
    db.commit()
    return headers, f"/v1/artifacts/{row.id}/versions/2/delivery", row


def test_student_print_uses_reviewed_version_and_never_editor_fields(client, paper, db):
    headers, url, row = paper
    preview = client.get(url + "?audience=teacher&mode=prepare", headers=headers)
    assert preview.is_success, preview.text
    candidates = preview.json()["candidates"]
    assert [x["text"] for x in candidates] == [
        "PublicInterview",
        "PrivateMixed",
        "PublicStem",
    ]
    approvals = ",".join(x["id"] for x in candidates if x["text"].startswith("Public"))
    params = {"audience": "student", "mode": "print", "approved": approvals}
    result = client.get(url, headers=headers, params=params)
    assert result.is_success and "no-store" in result.headers["cache-control"]
    assert "Private" not in result.text and "Newest" not in result.text
    assert result.json()["version"] == 2 and "PublicInterview" in result.text
    assert "PublicStem" in result.text and "write_space" in result.text
    assert (
        client.get(
            url.replace("/2/", "/3/"), headers=headers, params=params
        ).status_code
        == 409
    )
    teacher = client.get(
        url, headers=headers, params={"audience": "teacher", "mode": "print"}
    )
    for value in ("PrivateNotes", "PrivateKey", "PrivateExplanation"):
        assert value in teacher.text
    for role, query in [
        ("student", params),
        ("teacher", {"audience": "teacher", "mode": "print"}),
    ]:
        pdf = client.get(url + "/export", headers=headers, params=query)
        assert pdf.is_success, pdf.content[:200]
        with pymupdf.open(stream=pdf.content, filetype="pdf") as doc:
            text = "".join(page.get_text() for page in doc)
        assert "PublicStem" in text and "Newest" not in text
        if role == "student":
            assert (
                "Private" not in text
                and "Private" not in pdf.headers["content-disposition"]
            )
            key = pdf.headers["x-export-cache-key"]
        else:
            assert "PrivateKey" in text and "PrivateNotes" in text
            assert pdf.headers["x-export-cache-key"] != key
    row = db.get(LessonPack, row.id)
    assert row.cursor == 1 and row.revision == 1
    assert (
        client.get(
            url, headers=headers, params={"audience": "student", "mode": "study"}
        ).json()["delivery_grade"]
        == "blocked"
    )
    assert (
        client.get(
            url + "/export",
            headers=headers,
            params={"audience": "student", "mode": "print"},
        ).status_code
        == 422
    )
    for fmt in ("svg", "pptx", "docx"):
        assert (
            client.get(
                url + "/export", headers=headers, params={**params, "format": fmt}
            ).status_code
            == 422
        )


def test_authorization_cannot_be_widened_by_delivery_query(client, db, paper):
    headers, url, _ = paper
    for ward in (False, True):
        _, other = login(db, ward)
        for path in (url, url + "/export"):
            for audience in ("student", "teacher"):
                resp = client.get(
                    path, headers=other, params={"audience": audience, "mode": "print"}
                )
                assert resp.status_code in (403, 404) and "Private" not in resp.text
    assert (
        client.get(
            url, headers=headers, params={"audience": "student", "mode": "prepare"}
        ).status_code
        == 422
    )
    assert (
        client.get(
            url.replace("/2/", "/99/"),
            headers=headers,
            params={"audience": "student", "mode": "study"},
        ).status_code
        == 404
    )


def test_project_steps_means_no_html_and_explicit_reveal(client, db):
    from app.infrastructure.persistence.models import InteractiveCourseware

    owner, headers = login(db)
    row = InteractiveCourseware(
        owner_id=owner,
        title="PrivateName",
        payload={
            "baselines": {"h": {"stem_text": "Discuss", "summary_answer": "PrivateKey"}}
        },
    )
    db.add(row)
    db.flush()
    db.add(
        ArtifactVersion(
            artifact_id=row.id,
            version_no=1,
            payload={
                "baseline_hash": "h",
                "html_document": "PrivateScript",
                "fallback_summary": "PrivateFallback",
                "steps": [
                    {
                        "title": "First",
                        "action_what": "Observe",
                        "thinking_why": "PrivateReason",
                    },
                    {"title": "Next", "action_what": "Compare"},
                ],
            },
        )
    )
    db.commit()
    url = f"/v1/artifacts/{row.id}/versions/1/delivery"
    review = client.get(url + "?audience=teacher&mode=prepare", headers=headers).json()
    assert "PrivateKey" in str(review["blocks"])
    ids = ",".join(item["id"] for item in review["candidates"])
    for n in range(3):
        res = client.get(
            url,
            headers=headers,
            params={
                "audience": "student",
                "mode": "present",
                "approved": ids,
                "reveal": n,
            },
        )
        assert res.is_success and "Private" not in res.text
        assert (
            "Discuss" in res.text
            and ("Observe" in res.text) == (n > 0)
            and ("Compare" in res.text) == (n > 1)
        )
        assert ("reveal_next" in res.json()["allowed_actions"]) == (n < 2)


def test_ward_study_only_their_visible_story(client, db):
    from app.infrastructure.persistence.models import ConversationThread, CreativeWork

    owner, headers = login(db, True)
    thread = ConversationThread(ward_id=owner)
    db.add(thread)
    db.flush()
    row = CreativeWork(
        owner_id=owner, source_thread_id=thread.id, title="Private", payload={}
    )
    db.add(row)
    db.flush()
    db.add(
        ArtifactVersion(
            artifact_id=row.id,
            version_no=1,
            payload=[{"text": "Story", "illustration": {"svg": "Private"}}],
        )
    )
    db.commit()
    url = f"/v1/artifacts/{row.id}/versions/1/delivery"
    study = url + "?audience=student&mode=study"
    view = client.get(study, headers=headers)
    assert view.is_success and "Story" in view.text and "Private" not in view.text
    assert (
        client.get(url + "?audience=teacher&mode=prepare", headers=headers).status_code
        == 403
    )
    assert client.get(study + "&approved=anything", headers=headers).status_code == 403
    assert client.post(
        f"/v1/conversations/{thread.id}/clear", headers=headers
    ).is_success
    assert client.get(study, headers=headers).status_code == 404


def test_media_review_and_print_layout(client, db, paper):
    import base64
    from io import BytesIO

    from PIL import Image, PngImagePlugin

    headers, url, row = paper
    buf = BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Description", "PrivateMetadata")
    Image.new("RGB", (180, 60), "black").save(buf, format="PNG", pnginfo=meta)
    src = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    doc = {
        "blocks": [
            {"kind": "markdown", "text": "Context line\n" * 110},
            {"kind": "markdown", "text": "ObserveDiagram"},
            {
                "kind": "image_asset",
                "data_url": src,
                "alt": "PrivateName",
                "caption": "PrivateCaption",
            },
            {"kind": "image_asset", "source_op": "image_annotate", "data_url": src},
            {"kind": "photo", "data_url": src},
            {"kind": "variant_question", "stem": "DiscussTogether"},
        ]
    }
    db.add(ArtifactVersion(artifact_id=row.id, version_no=4, payload=doc))
    db.commit()
    url = url.replace("/2/", "/4/")
    preview = client.get(url + "?audience=teacher&mode=prepare", headers=headers).json()
    assert len(preview["candidates"]) == 4
    params = {
        "audience": "student",
        "mode": "print",
        "approved": ",".join(x["id"] for x in preview["candidates"]),
    }
    view = client.get(url, headers=headers, params=params)
    assert "Private" not in view.text
    blocks = view.json()["blocks"]
    assert [b["kind"] for b in blocks] == [
        "text",
        "text",
        "image_asset",
        "text",
        "write_space",
    ]
    data = base64.b64decode(blocks[2]["data_url"].split(",")[1])
    assert b"PrivateMetadata" not in data
    pdf = client.get(url + "/export", headers=headers, params=params)
    with pymupdf.open(stream=pdf.content, filetype="pdf") as printed:
        assert len(printed) > 1
        pages = [p for p in printed if "ObserveDiagram" in p.get_text()]
        assert len(pages) == 1 and pages[0].get_image_info()
        assert "DiscussTogether" in pages[0].get_text()
        gray = pages[0].get_pixmap(colorspace=pymupdf.csGRAY)
        assert min(gray.samples) < 40 and max(gray.samples) == 255
    png = client.get(
        url + "/export", headers=headers, params={**params, "format": "png"}
    )
    assert png.content.startswith(b"\x89PNG") and b"Private" not in png.content


@pytest.mark.parametrize(
    "critical",
    [
        {"kind": "unregistered", "text": "PrivateUnknown", "required": True},
        {
            "kind": "image_asset",
            "data_url": "data:image/png;base64,AAAA",
            "required": True,
        },
        {
            "kind": "diagram",
            "source": "<svg><script>PrivateScript</script></svg>",
            "required": True,
        },
    ],
)
def test_missing_required_material_blocks_even_teacher_print(
    client, db, paper, critical
):
    headers, url, row = paper
    db.add(
        ArtifactVersion(
            artifact_id=row.id,
            version_no=4,
            payload={"blocks": [{"kind": "text", "text": "Context"}, critical]},
        )
    )
    db.commit()
    url = url.replace("/2/", "/4/")
    params = {"mode": "print", "audience": "teacher"}
    res = client.get(url, headers=headers, params=params)
    assert res.json()["delivery_grade"] == "blocked"
    assert res.json()["blocks"] == [] and res.json()["allowed_actions"] == []
    assert (
        client.get(url + "/export", headers=headers, params=params).status_code == 422
    )


def test_editor_links_and_original_media_do_not_grant_access(client, db, paper):
    headers, url, row = paper
    row.photos = ["data:image/png;base64,UHJpdmF0ZQ=="]
    db.commit()
    root = url.split("/versions/")[0]
    assert client.get(root + "/images/0", headers=headers).content == b"Private"
    assert (
        client.get(root + "/export?audience=student", headers=headers).status_code
        == 422
    )
    assert client.get(root + "/export?mode=study", headers=headers).status_code == 422
    for ward in (True, False):
        _, other = login(db, ward)
        for suffix in (
            "/images/0",
            "/audio/00000000-0000-0000-0000-000000000001?version=2",
            "/export?version=2",
        ):
            resp = client.get(root + suffix, headers=other)
            assert (
                resp.status_code == (401 if ward else 404)
                and b"Private" not in resp.content
            )


def test_diagrams_render_after_release_only_for_selected_and_once(
    client, db, paper, monkeypatch, tmp_path
):
    from io import BytesIO

    from PIL import Image

    from app.application.queries import artifact_delivery as delivery

    headers, url, row = paper
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="var(--dx-primary)"/></svg>'
    db.get(ArtifactVersion, (row.id, 2)).payload = {
        "title": "Demo",
        "blocks": [
            {"kind": "markdown", "text": "观察"},
            {"kind": "diagram", "source": svg},
            {"kind": "diagram", "source": svg},
        ]
    }
    db.commit()
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    calls = []

    def render(source):
        assert 'fill="#' in source and "--dx-" not in source
        calls.append(db.in_transaction())
        buf = BytesIO()
        Image.new("RGB", (10, 10)).save(buf, "PNG")
        return buf.getvalue()

    monkeypatch.setattr(delivery, "_render_svg_to_png_bytes", render)
    editor = client.get(f"/v1/artifacts/{row.id}?version=2", headers=headers)
    assert 'fill="#' in editor.json()["blocks"][1]["source"]
    assert db.get(ArtifactVersion, (row.id, 2)).payload["blocks"][1]["source"] == svg
    assert client.get(url + "?audience=student&mode=study", headers=headers).is_success
    assert calls == []
    preview = client.get(url + "?audience=teacher&mode=prepare", headers=headers).json()
    assert len(preview["candidates"]) == 3
    for _ in range(2):
        result = client.get(
            url,
            headers=headers,
            params={
                "audience": "student",
                "mode": "study",
                "approved": preview["candidates"][1]["id"],
            },
        )
        assert result.json()["blocks"] == [preview["blocks"][1]]
    assert calls == [False]


def test_cache_coalesces_concurrent_renders_and_retries_failures(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.infrastructure.media.diagram_cache import raster

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    key = "ab" * 32
    with pytest.raises(ValueError):
        raster(key, lambda: None)
    barrier = Barrier(4)
    calls = []

    def request(_):
        barrier.wait(timeout=5)
        return raster(key, lambda: calls.append(1) or b"png")

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(request, range(4))) == [b"png"] * 4
    assert len(calls) == 1


def test_heading_stays_with_each_reviewed_paragraph_and_only_approved_pdf(client, db):
    owner, headers = login(db)
    row = LessonPack(
        owner_id=owner, title="PrivateTitle", branch=[1], cursor=0, payload={}
    )
    row.saved = True
    db.add(row)
    db.flush()
    db.add(
        ArtifactVersion(
            artifact_id=row.id,
            version_no=1,
            payload={
                "blocks": [
                    {
                        "kind": "markdown",
                        "heading": "TeacherOnly",
                        "text": "PrivateTotals",
                    },
                    {
                        "kind": "markdown",
                        "heading": "Observe",
                        "text": "FirstLine\n\nSecondLine",
                    },
                    {"kind": "markdown", "heading": "Unused", "text": " "},
                    {
                        "kind": "teaching_notes",
                        "heading": "Secret",
                        "text": "PrivateNotes",
                    },
                ]
            },
        )
    )
    db.commit()
    url = f"/v1/artifacts/{row.id}/versions/1/delivery"
    review = client.get(
        url, headers=headers, params={"audience": "teacher", "mode": "prepare"}
    )
    choices = review.json()["candidates"]
    assert [item["text"] for item in choices] == [
        "TeacherOnly\nPrivateTotals",
        "Observe\nFirstLine",
        "Observe\nSecondLine",
    ]
    params = {"audience": "student", "mode": "print", "approved": choices[2]["id"]}
    preview = client.get(url, headers=headers, params=params).json()
    assert [item["text"] for item in preview["blocks"]] == ["Observe\nSecondLine"]
    pdf = client.get(url + "/export", headers=headers, params=params)
    with pymupdf.open(stream=pdf.content, filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
    assert "Observe" in text and "SecondLine" in text
    assert all(
        word not in text for word in ("TeacherOnly", "Private", "FirstLine", "Unused")
    )
    params["approved"] = ",".join(item["id"] for item in choices[1:])
    together = client.get(url, headers=headers, params=params).json()
    assert [item["text"] for item in together["blocks"]] == [
        "Observe\nFirstLine",
        "SecondLine",
    ]


def test_long_teaching_notes_start_on_title_page():
    from app.application.capabilities.creative.creative_tools import (
        compile_artifact_bytes,
    )

    notes = "\n".join(f"Observation {i}" for i in range(90))
    content, _ = compile_artifact_bytes(
        title="Workshop", blocks=[{"kind": "text", "text": notes}], fmt="pdf"
    )
    with pymupdf.open(stream=content, filetype="pdf") as doc:
        assert "Observation 0" in doc[0].get_text()
        assert "Observation 89" in doc[-1].get_text()


def test_legacy_verified_stage_without_steps_never_projects_author_request(client, db):
    from app.infrastructure.persistence.models import InteractiveCourseware

    owner, headers = login(db)
    baseline = {
        "baseline_hash": "h",
        "subject": "数学",
        "stem_text": "PrivateRequest",
        "summary_answer": "PrivateSummary",
        "final_answers": [],
        "approaches": [],
    }
    row = InteractiveCourseware(
        owner_id=owner, title="Demo", branch=[1, 2], cursor=1, saved=True,
        payload={"baselines": {"h": baseline}},
    )
    db.add(row)
    db.flush()
    source = {
        "version_no": 2,
        "parent_version_no": 1,
        "baseline_hash": "h",
        "verification_status": "verified",
        "html_document": "<html><head></head><body><button>Play</button></body></html>",
        "runtime_libs": [],
        "fallback_screenshot": "PrivateScreenshot",
        "fallback_summary": "PrivateFallback",
        "steps": [],
    }
    aid = row.id
    db.add(ArtifactVersion(artifact_id=aid, version_no=2, payload=source))
    db.commit()

    def get(mode, **params):
        return client.get(
            f"/v1/artifacts/{aid}/versions/2/delivery",
            headers=headers,
            params={"mode": mode, "audience": "teacher" if mode == "prepare" else "student", **params},
        )

    review = get("prepare").json()
    assert review.get("stage_available") is True
    assert review["candidates"] == [] and review["blocks"] == []
    for view in (review, get("present").json(), get("print").json()):
        assert view["delivery_grade"] == "blocked"
        assert "Private" not in str(view)
        assert any("静态步骤" in warning and "没有" in warning for warning in view["warnings"])
    stage = get("prepare", stage="preview").json()["stage"]
    assert "Play" in stage["html"]
    assert get("present", stage=stage["id"]).json()["stage"] == stage
    assert get("present", stage="0" * 64).status_code == 409
    for patch in (
        {"delivery_grade": "draft_needs_review"},
        {"delivery_grade": "fallback_only"},
        {"delivery_grade": None},
        {"delivery_grade": "unknown"},
        {"verification_status": "low_confidence"},
        {"review_warnings": ["pending"]},
        {"baseline_hash": "missing"},
        {"version_no": 1},
    ):
        db.get(ArtifactVersion, (aid, 2)).payload = {**source, **patch}
        db.commit()
        unavailable = get("prepare", stage="preview")
        assert unavailable.status_code == 409
        assert "没有可展示的静态步骤" in unavailable.text
        assert get("present", stage=stage["id"]).status_code == 409


def test_stage_requires_exact_review_and_verified_version(client, db, monkeypatch):
    from app.infrastructure.persistence.models import InteractiveCourseware
    from app.presentation import artifact

    owner, headers = login(db)
    row = InteractiveCourseware(owner_id=owner, title="Private", payload={}, branch=[1])
    db.add(row)
    db.flush()
    item = ArtifactVersion(
        artifact_id=row.id,
        version_no=1,
        payload={
            "html_document": "<html><head></head><body class=dx-stage><button>Play</button></body></html>",
            "verification_status": "verified",
            "delivery_grade": "verified",
            "steps": [{"title": "Demo", "thinking_why": "Secret"}],
        },
    )
    db.add(item)
    db.commit()
    url = f"/v1/artifacts/{row.id}/versions/1/delivery"

    def get(mode="present", stage="", auth=headers):
        return client.get(
            url,
            headers=auth,
            params={
                "mode": mode,
                "audience": "teacher" if mode == "prepare" else "student",
                "stage": stage,
            },
        )

    assert "html" not in get("prepare").text
    review = get("prepare", "preview").json()["stage"]
    assert "Content-Security-Policy" in review["html"]
    assert "data-dx-theme" in review["html"]
    assert "Play" in review["html"] and "Secret" not in review["html"]
    assert get(stage="preview").status_code == 422
    key = review["id"]
    presented = get(stage=key)
    assert presented.json()["stage"] == review
    with monkeypatch.context() as changed:
        changed.setattr(artifact, "_CSS", artifact._CSS + "button { padding: 1em }")
        assert get(stage=key).status_code == 409
    assert "Private" not in presented.text and "Secret" not in presented.text
    assert get("study", key).status_code == 422
    assert get(stage=key, auth=login(db)[1]).status_code == 404
    assert get(stage=key, auth=login(db, True)[1]).status_code == 403
    db.add(item)
    item.payload = {
        **item.payload,
        "html_document": "<html><body>changed</body></html>",
    }
    db.commit()
    assert get(stage=key).status_code == 409
    db.add(item)
    item.payload = {**item.payload, "delivery_grade": "draft_needs_review"}
    db.commit()
    assert get("prepare", "preview").status_code == 409
    assert "stage" not in get("prepare").json()


def test_queue_order_only_accepts_permutation_of_owned_versions(
    client, paper, monkeypatch
):
    from types import SimpleNamespace

    from app.application.capabilities.workspace import education_workspace as ws

    headers, _, row = paper
    items = [{"id": row.id, "version": v} for v in (2, 3)]
    calls = []

    def order(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(action="respond", answer="[2,1]")

    monkeypatch.setattr(ws, "run_main_step", order)

    def post(items):
        return client.post(
            "/v1/artifacts/delivery-order",
            headers=headers,
            json={"items": items, "instruction": "由浅入深"},
        )

    assert post(items).json() == {"items": items[::-1]}
    assert "Newest" in str(calls) and "PrivateMixed" not in str(calls)
    assert post([items[0], items[0]]).status_code == 422
    assert post([items[0], dict(items[1], version=9)]).status_code == 404
    assert len(calls) == 1
    monkeypatch.setattr(
        ws,
        "run_main_step",
        lambda **kw: SimpleNamespace(action="respond", answer="[1,1]"),
    )
    assert post(items).status_code == 502


def test_ward_stage_snapshot_requires_exact_visible_approved_version(
    db, client, monkeypatch
):
    from uuid import uuid4

    from fastapi import HTTPException

    from app.application.ports.stage_observation import StageObservation
    from app.application.queries.stage_observation import resolve_observation
    from app.infrastructure.persistence.models import (
        CompanionCommand,
        CompanionMessage,
        ConversationThread,
        InteractiveCourseware,
    )

    owner, headers = login(db, ward=True)
    other, foreign = login(db, ward=True)
    thread = ConversationThread(ward_id=owner, version=1)
    db.add(thread)
    db.flush()
    tid = thread.id
    row = InteractiveCourseware(
        owner_id=owner,
        source_thread_id=tid,
        title="倾角",
        branch=[1],
        payload={"owner_role": "ward"},
        saved=False,
    )
    command = CompanionCommand(
        id=str(uuid4()), ward_id=owner, thread_id=tid, payload_digest="a" * 64
    )
    db.add_all([row, command])
    db.flush()
    aid = row.id
    source = {
        "html_document": '<input type="range" data-dx-param="angle" data-dx-unit="deg" min="0" max="90"><span data-dx-output="total">382</span>',
        "verification_status": "verified",
        "delivery_grade": "verified",
    }
    item = ArtifactVersion(artifact_id=aid, version_no=1, payload=source)
    db.add_all(
        [
            item,
            CompanionMessage(
                ward_id=owner,
                thread_id=tid,
                thread_version=1,
                author_type="companion",
                command_id=command.id,
                content="看看",
                interaction_ref={
                    "artifact_type": "interactive_courseware",
                    "artifact_id": aid,
                    "version": 1,
                },
            ),
        ]
    )
    db.commit()
    url = f"/v1/artifacts/{aid}/versions/1/delivery?mode=study&audience=student&stage=study"
    assert client.get(url, headers=headers).status_code == 404
    db.get(ArtifactVersion, (aid, 1)).payload = dict(source, ward_approved=True)
    db.commit()
    result = client.get(url, headers=headers)
    assert result.status_code == 200, result.text
    assert "__DX_STAGE_STATE__" in result.json()["stage"]["html"]
    assert client.get(url, headers=foreign).status_code == 404
    obs = StageObservation(
        thread_id=tid, artifact_id=aid, version=1, parameters={"angle": 0}, observations={"total": 382}
    )
    assert resolve_observation(db, owner, "ward", tid, obs)["parameters"] == {
        "angle": {"value": 0, "unit": "deg"}
    }
    for actor, role, thread_id, patch, status in [
        (owner, "guardian", tid, {}, 404),
        (other, "ward", tid, {}, 404),
        (owner, "ward", str(uuid4()), {}, 404),
        (owner, "ward", tid, {"version": 2}, 404),
        (owner, "ward", tid, {"parameters": {"angle": 91}}, 422),
        (owner, "ward", tid, {"parameters": {"forged": 1}}, 422),
    ]:
        with pytest.raises(HTTPException) as exc:
            resolve_observation(
                db, actor, role, thread_id, obs.model_copy(update=patch)
            )
        assert exc.value.status_code == status
    from types import SimpleNamespace

    from app.agent_specs.education_workspace import MainAgentStep
    from app.application.agent_entry import companion_coordinator as entry
    from app.application.capabilities.workspace import education_workspace as ws

    units = {**entry.load_definitions().units, "edu.main-agent": object()}
    monkeypatch.setattr(entry, "load_definitions", lambda: SimpleNamespace(units=units))
    calls = []

    def respond(**kw):
        calls.append(kw)
        return MainAgentStep(
            action="respond", answer="倾角为零。", teaching_policy="standard"
        )

    monkeypatch.setattr(ws, "run_main_step", respond)
    question = "现在为什么两边一样？"
    result = client.post(
        "/v1/agent/turns",
        headers=headers,
        json={
            "content": question,
            "thread_id": tid,
            "stage_observation": obs.model_dump(mode="json"),
        },
    )
    assert result.is_success, result.text
    assert (
        calls[0]["previous"]["stage_observation"]["parameters"]["angle"]["value"] == 0
    )
    assert calls[0]["previous"]["stage_observation"]["observations"]["total"]["value"] == 382
    assert calls[0]["content"] == question
    assert (
        db.query(CompanionMessage)
        .filter_by(thread_id=tid, author_type="ward")
        .one()
        .content
        == question
    )
    db.get(ConversationThread, tid).clear_version = 1
    db.commit()
    assert client.get(url, headers=headers).status_code == 404


def test_guardian_stage_observation_scoped_to_conversation(db, client, monkeypatch):

    from app.api.v1 import guardian_experience
    from app.infrastructure.persistence.models import (
        ConversationThread,
        GuardianConversationTurn,
        InteractiveCourseware,
    )

    owner, headers = login(db)
    thread = ConversationThread(guardian_id=owner, version=1)
    other = ConversationThread(guardian_id=owner)
    row = InteractiveCourseware(
        owner_id=owner, title="倾角", branch=[1], payload={}, saved=True
    )
    db.add_all([thread, other, row])
    db.flush()
    aid, tid, wrong = row.id, thread.id, other.id
    db.add_all(
        [
            GuardianConversationTurn(
                thread_id=tid,
                generation=0,
                position=1,
                command_id="prev",
                mode="guardian_explain",
                content="演示",
                attachments=[],
                reply={"courseware_id": aid, "content": "请看"},
                continuation={},
            ),
            ArtifactVersion(
                artifact_id=aid,
                version_no=1,
                payload={
                    "html_document": '<input data-dx-param="tilt" type="range" data-dx-unit="deg"><span data-dx-output="slope">未定义</span>'
                },
            ),
        ]
    )
    db.commit()
    seen = []

    def explain(**args):
        assert args["content"] == "为什么？"
        assert args["stage_observation"] == seen[-1]
        return {"content":"读数","mode":"guardian_explain"}

    monkeypatch.setattr("app.application.capabilities.workspace.guardian_experience.explain_for_guardian",explain)
    def invoke(**args):
        seen.append(args["previous"]["stage_observation"])
        assert args["invoke_domain"]()["content"]=="读数"
        from app.application.agent_entry.selected_skill import CompositeTurnOutcome
        return CompositeTurnOutcome(summary_content="读数")

    monkeypatch.setattr(guardian_experience, "run_adult_composite_turn", invoke)

    def send(thread_id, tilt, field="slope"):
        return client.post(
            "/v1/agent/turns",
            headers=headers,
            json={
                "thread_id": thread_id,
                "content": "为什么？",
                "mode": "guardian_explain",
                "command_id": "ask-stage",
                "stage_observation": {
                    "thread_id": thread_id,
                    "artifact_id": aid,
                    "version": 1,
                    "parameters": {"tilt": tilt},
                    "observations": {field: None},
                },
            },
        )

    assert send(wrong, 0).status_code == 404
    assert send(tid, 101).status_code == 422
    assert send(tid, 0, "unknown").status_code == 422
    result = send(tid, 0)
    assert result.status_code == 200, result.text
    assert seen[0]["observations"] == {"slope": {"value": None, "unit": ""}}
    assert seen[0]["parameters"] == {"tilt": {"value": 0, "unit": "deg"}}
    assert send(tid, 0).status_code == 200
    assert len(seen) == 1
    assert send(tid, 1).status_code == 409


def test_grading_outbox_and_message_share_one_command(db, client, monkeypatch):
    from sqlalchemy.orm import sessionmaker

    from app.application.capabilities.workspace.guardian_experience import media_prefix
    from app.application.commands import grading_jobs
    from app.infrastructure.persistence.models import ConversationThread, OutboxEvent

    owner, headers = login(db)
    thread = ConversationThread(guardian_id=owner)
    db.add(thread)
    db.commit()
    tid = thread.id
    payload = {
        "command_id": "grade-pages",
        "mode": "guardian_explain",
        "thread_id": tid,
        "requested_artifacts": ["grading_report"],
        "content": "批改三页",
        "attachment_keys": [media_prefix(owner) + str(i) + ".jpg" for i in range(3)],
    }

    def send():
        res = client.post("/v1/agent/turns", headers=headers, json=payload)
        assert res.status_code == 200, res.text
        return res.json()

    monkeypatch.setattr("app.api.v1.guardian_experience.storage.exists", lambda key: True)
    pending = send()
    assert pending["grading_status"] == "pending"
    assert send() == pending
    assert db.query(OutboxEvent).filter_by(event_type=grading_jobs.EVENT).count() == 1
    monkeypatch.setattr(grading_jobs.ws, "_image", lambda owner, key: key)
    monkeypatch.setattr(grading_jobs.ws, "proposal", lambda *args: None)
    factory = sessionmaker(db.get_bind())
    assert [grading_jobs.grade_next(factory) for _ in range(3)] == ["progress", "progress", "published"]
    db.expire_all()
    ready = send()
    assert ready["grading_status"] == "ready" and ready["message_id"] == pending["message_id"]
    page = client.get(f"/v1/conversations/{tid}/messages", headers=headers).json()
    assert page["items"][-1]["artifacts"][0]["artifact_id"] == ready["artifact_id"]
