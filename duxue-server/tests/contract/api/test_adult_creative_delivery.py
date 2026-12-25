import asyncio
import base64
import json
from io import BytesIO
from uuid import uuid4

import pymupdf
import pytest
from PIL import Image
from sqlalchemy.orm import Session

from app.agent_specs.education_workspace import SkillChoice
from app.application.services.creative import creative_studio as studio
from app.application.services.workspace import education_workspace as ws
from app.application.commands import artifact_media_async as media
from app.infrastructure.security.tokens import create_access_token
from tests.support.factories import create_guardian


@pytest.fixture
def adult_session(client, db):
    owner = create_guardian(db)
    db.commit()
    headers = {
        "Authorization": "Bearer "
        + create_access_token(user_id=owner.id, role="guardian")
    }
    thread = client.post("/v1/conversations", headers=headers, json={}).json()[
        "thread_id"
    ]

    def send(content, **kwargs):
        return client.post(
            "/v1/agent/turns",
            headers=headers,
            json={
                "thread_id": thread,
                "command_id": str(uuid4()),
                "mode": "guardian_explain",
                "content": content,
                **kwargs,
            },
        )

    return headers, send


def test_wrong_form_is_delivered_as_a_reviewable_draft_after_one_repair(
    client, adult_session, monkeypatch
):
    headers, send = adult_session
    attempts = []

    def draft(**args):
        attempts.append(args["repair_feedback"])
        return {"title": "曲谱", "blocks": [{"kind": "markdown", "text": "只有简介"}]}

    monkeypatch.setattr(studio, "generate_creative_payload", draft)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: "缺少选定曲目的谱面")
    r = send("给我曲谱", skill_hint="edu.creative_studio")
    assert r.status_code == 200, r.text
    assert attempts == [None, "缺少选定曲目的谱面"]
    reply = r.json()
    assert reply["artifact_type"] == "creative_work"
    artifact = client.get(f"/v1/artifacts/{reply['artifact_id']}", headers=headers)
    assert artifact.status_code == 200, artifact.text
    assert [(block["kind"], block["text"]) for block in artifact.json()["blocks"]] == [
        ("markdown", "只有简介"),
        ("markdown", "草稿待核对：缺少选定曲目的谱面"),
    ]


def test_export_contains_verified_answer_and_enforces_owner(
    client, db, adult_session, monkeypatch
):
    headers, send = adult_session
    from app.agent_specs.education_workspace import Lesson

    monkeypatch.setattr(
        ws,
        "proposal",
        lambda *args: Lesson(
            title="Division", teaching_notes="Notes", variants=["84 / 7"]
        ),
    )
    monkeypatch.setattr(ws, "verify", lambda stem: {"main": "12"})
    r = send("出题", skill_hint="edu.lesson_pack")
    assert r.status_code == 200, r.text
    url = "/v1/artifacts/" + r.json()["artifact_id"] + "/export"
    pdf = client.get(url, headers=headers)
    assert pdf.status_code == 200
    with pymupdf.open(stream=pdf.content, filetype="pdf") as document:
        text = "".join(page.get_text() for page in document)
    assert "84 / 7" in text and "12" in text and "main" not in text
    other = create_guardian(db)
    db.commit()
    other_headers = {
        "Authorization": "Bearer "
        + create_access_token(user_id=other.id, role="guardian")
    }
    assert client.get(url, headers=other_headers).status_code == 404


@pytest.mark.parametrize("show_report", [False, True])
def test_intermediate_evidence_is_available_but_delivery_is_explicit(
    adult_session, monkeypatch, show_report
):
    from app.application.services.workspace.education_workspace import Document

    _, send = adult_session
    choices = iter(
        [
            SkillChoice(
                action="run_skill",
                skill="edu.worksheet_review",
                intermediate_only=not show_report,
            ),
            SkillChoice(action="run_skill", skill="edu.creative_studio"),
            SkillChoice(action="finish", skill="general", answer="完成"),
        ]
    )
    monkeypatch.setattr(ws, "choose_skill", lambda **kw: next(choices))
    original = ws.build_document

    def build(**kwargs):
        if kwargs["skill"] == "edu.worksheet_review":
            item = {
                "kind": "grading_item",
                "stem": "84/7",
                "status": "incorrect",
                "needs_manual_review": False,
                "reference_answers": {"main": "12"},
            }
            return Document(
                "grading_report", "批改", [item], (), (ws.evidence_digest(item),)
            )
        assert (
            kwargs["previous"]["completed_steps"][0]["summary"]["wrong_items"][0][
                "stem"
            ]
            == "84/7"
        )
        return original(**kwargs)

    monkeypatch.setattr(ws, "build_document", build)
    monkeypatch.setattr(ws, "_image", lambda *_: "data:image/png;base64,aW1n")
    monkeypatch.setattr("app.api.v1.guardian_experience.owns_image", lambda *_: True)
    monkeypatch.setattr(
        "app.api.v1.guardian_experience.storage.exists", lambda *_: True
    )

    def draft(**kwargs):
        assert kwargs["images"] == ("data:image/png;base64,aW1n",)
        return {"title": "复习卡", "blocks": [{"kind": "markdown", "text": "84/7=12"}]}

    monkeypatch.setattr(studio, "generate_creative_payload", draft)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    res = send("做一张错因复习卡", attachment_keys=["source.png"])
    assert res.status_code == 200, res.text
    types = [item["artifact_type"] for item in res.json()["artifacts"]]
    assert types == (
        ["grading_report", "creative_work"] if show_report else ["creative_work"]
    )


@pytest.mark.parametrize("provider_ok", [True, False])
def test_illustration_request_to_worker_and_refresh(
    client, db, adult_session, monkeypatch, provider_ok
):
    from app.workers.celery_tasks import render_creative_illustrations

    headers, send = adult_session
    queued = []
    monkeypatch.setattr(
        render_creative_illustrations, "delay", lambda *args: queued.append(args)
    )
    monkeypatch.setattr(
        studio,
        "generate_creative_payload",
        lambda **kwargs: {
            "title": "海洋",
            "blocks": [
                {"kind": "illustration", "prompt": "蓝色海洋", "caption": "海洋"}
            ],
        },
    )
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    calls = []
    image = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(image, format="PNG")

    from functools import wraps

    from app.application.tools.atomic import creative_tools

    @wraps(creative_tools.handle_media_generate_image)
    def provider(args, ctx):
        calls.append(ctx.extras["idempotency_key"])
        if not provider_ok:
            return {"status": "unavailable", "message": "未配置生图服务"}
        return {
            "status": "ok",
            "data_url": "data:image/png;base64,"
            + base64.b64encode(image.getvalue()).decode(),
        }

    monkeypatch.setattr(creative_tools, "handle_media_generate_image", provider)
    res = send("画海洋插图", skill_hint="edu.creative_studio")
    assert res.status_code == 200, res.text
    assert len(queued) == 1
    artifact_id, job_id = queued[0]
    url = "/v1/artifacts/" + artifact_id
    assert client.get(url, headers=headers).json()["media_status"] == "queued"
    from app.api.deps import Principal
    from app.api.v1.artifacts import media_events
    from app.infrastructure.persistence.models import EduArtifact

    owner = db.get(EduArtifact, artifact_id).owner_id
    stream = media_events(artifact_id, Principal(owner, "guardian"), db).body_iterator
    if provider_ok:
        saved = client.post(
            url + "/commands",
            headers=headers,
            json={
                "action": "save",
                "command_id": "retain-while-queued",
                "expected_revision": 1,
            },
        )
        assert saved.status_code == 200, saved.text
        renamed = client.post(
            url + "/commands",
            headers=headers,
            json={
                "action": "rename",
                "command_id": "rename-while-queued",
                "expected_revision": saved.json()["state_revision"],
                "instruction": "我的海洋插图",
            },
        )
        assert renamed.status_code == 200, renamed.text
    with Session(db.get_bind()) as worker:
        status = media.render_illustrations(worker, artifact_id, job_id)
        assert status == ("published" if provider_ok else "failed")
        assert media.render_illustrations(worker, artifact_id, job_id) == "skipped"
    assert len(calls) == 1

    async def progress():
        return [
            json.loads(event.removeprefix("data: "))["status"] async for event in stream
        ]

    terminal = "refresh" if provider_ok else "failed"
    assert asyncio.run(progress()) == ["queued", terminal]
    response = client.get(url + "/media-events", headers=headers)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert json.loads(response.text.removeprefix("data: "))["status"] == terminal
    view = client.get(url, headers=headers).json()
    if provider_ok:
        assert view["version"] == 2
        db.expire_all()
        assert db.get(EduArtifact, artifact_id).title == view["title"] == "我的海洋插图"
        assert view["blocks"][0]["data_url"].startswith("data:image/png;base64,")
    else:
        assert view["version"] == 1 and "未配置" in view["media_message"]


def test_browser_revises_then_downloads_via_authenticated_proxy(
    client, adult_session, monkeypatch, tmp_path
):
    """Opt-in with CREATIVE_WEB_E2E=1 after npm run build in duxue-web."""
    import json
    import os
    import socket
    import subprocess
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from pathlib import Path
    from threading import Thread
    from time import monotonic, sleep
    from urllib.request import urlopen

    from playwright.sync_api import sync_playwright

    if os.environ.get("CREATIVE_WEB_E2E") != "1":
        pytest.skip("requires the built Guardian Web app")
    web = Path(__file__).resolve().parents[4] / "duxue-web"
    required_node = (web / ".nvmrc").read_text().strip().removeprefix("v")
    node_version = subprocess.check_output(["node", "-v"], text=True).strip()
    assert node_version == f"v{required_node}", (
        f"启用浏览器验收前请切换至 Node {required_node}（当前 {node_version}）"
    )
    headers, send = adult_session

    def generate(*, previous, **kwargs):
        if previous.get("blocks"):
            return {
                "title": "Test Diagram",
                "blocks": [
                    {
                        "kind": "markdown",
                        "block_id": previous["blocks"][1]["block_id"],
                        "text": "Changed caption",
                    }
                ],
            }
        return {
            "title": "Test Diagram",
            "blocks": [
                {
                    "kind": "diagram",
                    "format": "svg",
                    "source": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 60"><circle cx="30" cy="30" r="20"/></svg>',
                },
                {"kind": "markdown", "text": "Original caption"},
            ],
        }

    monkeypatch.setattr(studio, "generate_creative_payload", generate)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    artifact_id = send("生成结构图", skill_hint="edu.creative_studio").json()[
        "artifact_id"
    ]
    assert (
        client.post(
            f"/v1/artifacts/{artifact_id}/commands",
            headers=headers,
            json={"action": "save", "command_id": "library", "expected_revision": 1},
        ).status_code
        == 200
    )

    class Upstream(BaseHTTPRequestHandler):
        def proxy(self):
            if self.path == "/auth/login":
                body = json.dumps(
                    {
                        "access_token": headers["Authorization"][7:],
                        "refresh_token": "test",
                    }
                ).encode()
                status, content_type = 200, "application/json"
            else:
                body_length = int(self.headers.get("content-length", 0))
                r = client.request(
                    self.command,
                    self.path,
                    content=self.rfile.read(body_length),
                    headers={
                        "Authorization": self.headers.get("Authorization", ""),
                        "Content-Type": "application/json",
                    },
                )
                status, body, content_type = (
                    r.status_code,
                    r.content,
                    r.headers.get("content-type", "application/json"),
                )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = proxy

    upstream = HTTPServer(("127.0.0.1", 0), Upstream)
    thread = Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            "node",
            "node_modules/next/dist/bin/next",
            "start",
            "-H",
            "127.0.0.1",
            "-p",
            str(port),
        ],
        cwd=web,
        env={**os.environ, "DUXUE_API_URL": f"http://127.0.0.1:{upstream.server_port}"},
    )
    try:
        deadline = monotonic() + 15
        while monotonic() < deadline:
            assert process.poll() is None, "Guardian Web 测试进程启动失败"
            try:
                with urlopen(url, timeout=1):
                    break
            except OSError:
                sleep(0.1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(locale="zh-CN")
            assert page.request.post(
                url + "/api/auth/login",
                headers={"Origin": url},
                data={"email": "fixture@example.test", "password": "fixture"},
            ).ok
            page.goto(url)
            page.get_by_role("button", name="资源库", exact=True).click()
            page.get_by_role("button", name="Test Diagram", exact=False).click()
            page.get_by_role("button", name="只改第 2 段", exact=True).click()
            page.locator(".material-chip").click()
            page.get_by_role("button", name="只改第 2 段", exact=True).click()
            page.get_by_label("教学任务").fill("修改说明")
            with page.expect_request(
                lambda r: r.url.endswith("/commands") and r.method == "POST"
            ) as sent:
                page.get_by_role("button", name="提交修订").click()
            assert sent.value.post_data_json["target"]["version"] == 1
            assert sent.value.post_data_json["target"]["ref_id"] == artifact_id
            page.get_by_text("Changed caption", exact=True).first.wait_for()
            assert page.locator("figure.creative-diagram img").count() > 0
            for action, caption in [
                ("撤销", "Original caption"),
                ("重做", "Changed caption"),
            ]:
                page.get_by_label("更多产物操作").click()
                page.get_by_role("button", name=action, exact=True).click()
                page.locator(".paper").get_by_text(caption, exact=True).first.wait_for()
            page.get_by_label("更多产物操作").click()
            with page.expect_download() as download:
                page.get_by_role("link", name="教师原稿 PDF").click()
            target = tmp_path / "download.pdf"
            download.value.save_as(target)
            with pymupdf.open(target) as doc:
                assert "Changed caption" in doc[0].get_text()
                assert "Original caption" not in doc[0].get_text()
            page.get_by_label("更多产物操作").click()
            page.get_by_role("button", name="打印 / PDF").click()
            page.get_by_label("Changed caption").check()
            page.locator(".delivery-review input").first.check()
            page.get_by_role("button", name="学生打印预览").click()
            with page.expect_download() as download:
                page.get_by_role("link", name="下载 PDF").click()
            filtered = tmp_path / "student.pdf"
            download.value.save_as(filtered)
            with pymupdf.open(filtered) as doc:
                assert "Changed caption" in doc[0].get_text()
                assert "Test Diagram" not in doc[0].get_text()
                assert doc[0].get_image_info()
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
        upstream.shutdown()
        upstream.server_close()
        thread.join()


def test_catalog_and_explicit_requests_observe_same_active_skill_set(
    client, adult_session, monkeypatch
):
    headers, send = adult_session
    monkeypatch.setattr(
        "app.api.v1.agent.planner_allowed_skills", lambda: {"edu.lesson_pack"}
    )
    listing = client.get("/v1/agent/catalog", headers=headers)
    assert [s["id"] for s in listing.json()["skills"]] == ["edu.lesson_pack"]
    assert send("绘图", skill_hint="edu.creative_studio").status_code == 403
    assert send("绘图", requested_artifacts=["creative_work"]).status_code == 403
    assert (
        send(
            "制作全部",
            requested_artifacts=[
                "grading_report",
                "creative_work",
                "lesson_pack",
                "interactive_courseware",
            ],
        ).status_code
        == 422
    )


def test_audio_delivery_addresses_are_versioned_and_authorized(
    client, db, adult_session, monkeypatch,
):
    from app.infrastructure.storage.object_storage import storage

    headers, send = adult_session
    blobs = {}
    monkeypatch.setattr(storage, "write_generated_audio", blobs.__setitem__)
    monkeypatch.setattr(storage, "read_limited", lambda key, maximum: blobs[key])
    monkeypatch.setattr(studio, "review_delivery", lambda *_: None)

    async def synth(text, **_):
        return text.encode()

    monkeypatch.setattr("app.infrastructure.ai.speech_task.creative_audio", synth)

    def author(*, previous, **_):
        blocks = previous.get("blocks", [])
        audio_text = "summer" if blocks else "spring"
        results = previous.get("loop_tool_results", [])
        if not results:
            return {"action": "call_tool", "tool_call": {
                "tool_id": "media.generate_audio", "args": {"text": audio_text},
            }}
        text = {"kind": "markdown", "text": audio_text}
        audio = {"kind": "audio_asset", "asset_key": results[-1]["data"]["asset_key"], "title": "朗读"}
        if blocks:
            text["block_id"] = blocks[0]["block_id"]
            audio["block_id"] = blocks[1]["block_id"]
        return {"title": "四季朗读", "blocks": [text, audio]}

    monkeypatch.setattr(studio, "generate_creative_payload", author)
    response = send("读出 spring", skill_hint="edu.creative_studio")
    assert response.status_code == 200, response.text
    reply = response.json()
    [inline] = reply["media"]
    assert inline["kind"] == "audio"
    artifact = f"/v1/artifacts/{reply['artifact_id']}"
    first = client.get(artifact, headers=headers).json()
    assert first["blocks"][1]["data_url"] == inline["url"]
    old_url = inline["url"].removeprefix("/api")
    playback = client.get(old_url, headers={**headers, "Range": "bytes=1-3"})
    assert playback.status_code == 206
    assert playback.headers["Content-Range"] == "bytes 1-3/6"
    assert playback.content == b"pri"
    download = client.get(old_url + "&download=true", headers=headers)
    assert download.content == b"spring"
    assert download.headers["Content-Type"] == "audio/mpeg"
    assert download.headers["Content-Disposition"].endswith(".mp3")

    revision = client.post(
        artifact + "/commands", headers=headers,
        json={"action": "revise", "instruction": "换成 summer，并重新朗读",
              "command_id": str(uuid4()), "expected_revision": first["state_revision"]},
    )
    assert revision.status_code == 200, revision.text
    new_url = revision.json()["blocks"][1]["data_url"].removeprefix("/api")
    assert new_url != old_url
    assert client.get(new_url, headers=headers).content == b"summer"
    assert client.get(old_url, headers=headers).content == b"spring"

    other = create_guardian(db)
    db.commit()
    other_headers = {"Authorization": "Bearer " + create_access_token(user_id=other.id, role="guardian")}
    assert client.get(old_url, headers=other_headers).status_code == 404


@pytest.mark.parametrize("fail_after_first", [False, True])
def test_repeated_creative_skill_commits_once_per_output(
    db, adult_session, monkeypatch, fail_after_first
):
    from app.infrastructure.ai.errors import ModelGatewayError
    from app.infrastructure.persistence.models import CreativeWork

    _, send = adult_session
    created = []
    def choose(**kwargs):
        steps = kwargs.get("completed_steps", [])
        if steps and fail_after_first:
            raise ModelGatewayError("model_unavailable")
        if len(steps) == 2:
            return SkillChoice(action="finish", skill="general", answer="已完成")
        return SkillChoice(action="run_skill", skill="edu.creative_studio",
                           sub_goal=["工人", "工厂主"][len(steps)])

    def generate(content, **kwargs):
        created.append(content)
        return {"title": content, "blocks": [{"kind": "markdown", "text": content}]}

    monkeypatch.setattr(ws, "has_main_agent", lambda: False)
    monkeypatch.setattr(ws, "choose_skill", choose)
    monkeypatch.setattr(studio, "generate_creative_payload", generate)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    initial = db.query(CreativeWork).count()
    response = send("制作两张角色卡", command_id="two-cards")
    assert response.status_code == 200, response.text
    reply = response.json()
    assert send("制作两张角色卡", command_id="two-cards").json() == reply
    assert bool(reply.get("partial_failure")) is fail_after_first
    assert created == (["工人"] if fail_after_first else ["工人", "工厂主"])
    assert len({a["artifact_id"] for a in reply["artifacts"]}) == len(created)
    assert db.query(CreativeWork).count() - initial == len(created)


def test_overlapping_turns_recheck_receipt_before_creating_documents(
    db, adult_session, monkeypatch
):
    """Finish the retry between the original request's read and write transactions."""
    from app.infrastructure.persistence.models import CreativeWork

    _, send = adult_session
    winner = []
    attempts = []
    def request():
        return send("绘制月相", command_id="overlap", skill_hint="edu.creative_studio")

    def generate(**kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            winner.append(request().json())
        return {"title": "月相", "blocks": [{"kind": "markdown", "text": "月相变化"}]}

    monkeypatch.setattr(studio, "generate_creative_payload", generate)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    initial = db.query(CreativeWork).count()
    reply = request()
    assert reply.status_code == 200, reply.text
    assert reply.json() == winner[0]
    assert db.query(CreativeWork).count() == initial + 1


def test_targeted_revision_is_versioned_and_atomic(client, adult_session, monkeypatch):
    headers, send = adult_session
    draft = {
        "title": "访谈",
        "blocks": [
            {"kind": "markdown", "text": "开场"},
            {"kind": "markdown", "text": "讨论"},
        ],
    }
    monkeypatch.setattr(studio, "generate_creative_payload", lambda **kw: draft)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)

    def create():
        return send("制作访谈提纲", skill_hint="edu.creative_studio").json()[
            "artifact_id"
        ]

    identifier, source = create(), create()
    path = "/v1/artifacts/" + identifier

    def current():
        return client.get(path, headers=headers).json()

    old = current()
    first, second = [b["block_id"] for b in old["blocks"]]
    target = {
        "ref_type": "artifact",
        "ref_id": identifier,
        "version": 1,
        "anchor_id": first,
    }
    ref = {"ref_type": "artifact", "ref_id": source, "version": 1}
    command = {
        "command_id": "local",
        "action": "revise",
        "expected_revision": 1,
        "instruction": "改为口语",
        "target": target,
        "material_refs": [ref],
    }

    def post(**changes):
        return client.post(
            path + "/commands", headers=headers, json={**command, **changes}
        )

    draft["blocks"] = [{"kind": "markdown", "text": "你好", "block_id": first}]
    assert post(target={**target, "version": 2}).status_code == 409
    assert post(target={**target, "anchor_id": "missing"}).status_code == 422
    assert post(target={**target, "ref_id": source}).status_code == 422
    assert post(target=None).status_code == 422
    draft["blocks"].append({"kind": "markdown", "text": "越界", "block_id": second})
    assert post().status_code == 422
    assert current() == old
    draft["blocks"].pop()
    monkeypatch.setattr(studio, "review_delivery", lambda *args: "关联图示需要修改")
    assert post().status_code == 422
    assert current() == old
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    result = post()
    assert result.is_success, result.text
    doc = result.json()
    assert doc["blocks"][1] == old["blocks"][1] and doc["blocks"][0]["text"] == "你好"
    assert doc["block_sources"] == {first: [ref]}
    assert post().json() == doc
    assert post(target={**target, "anchor_id": second}).status_code == 409
    assert post(material_refs=[]).status_code == 409
    for n, action in enumerate(("undo", "redo"), 2):
        res = client.post(
            path + "/commands",
            headers=headers,
            json={"command_id": action, "action": action, "expected_revision": n},
        )
        assert res.json()["blocks"] == (old if action == "undo" else doc)["blocks"]
    assert current()["block_sources"] == doc["block_sources"]
    draft["blocks"][0]["text"] = "第二次改写"
    revised = post(command_id="rewrite", expected_revision=4, target={**target, "version": 2}, material_refs=[])
    assert revised.is_success, revised.text
    assert first not in (revised.json().get("block_sources") or {})
    assert (
        client.get(path + "?version=1", headers=headers).json()["blocks"]
        == old["blocks"]
    )


def test_compose_authorized_step_fragments(client, adult_session, monkeypatch):
    headers, send = adult_session
    choices = iter(
        [
            SkillChoice(
                action="run_skill", skill="edu.lesson_pack", intermediate_only=True
            ),
            SkillChoice(action="run_skill", skill="edu.creative_studio"),
            SkillChoice(action="finish", skill="general", answer="完成"),
        ]
    )
    monkeypatch.setattr(ws, "choose_skill", lambda **kw: next(choices))
    original = ws.build_document
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 60"><circle cx="30" cy="30" r="20"/></svg>'

    def build(**kw):
        if kw["skill"] == "edu.lesson_pack":
            return ws.Document(
                "lesson_pack",
                "观察",
                [
                    {"kind": "teaching_notes", "text": "私人备注"},
                    {"kind": "diagram", "format": "svg", "source": svg},
                ],
            )
        return original(**kw)

    monkeypatch.setattr(ws, "build_document", build)

    def generate(**kw):
        fragments = kw["previous"]["available_fragments"]
        assert len(fragments) == 1 and "私人备注" not in str(fragments)
        return {
            "title": "讨论",
            "blocks": [
                {"kind": "markdown", "text": "观察"},
                {
                    "kind": "diagram",
                    "fragment_ref": fragments[0]["ref"],
                    "source": "伪造",
                },
                {"kind": "markdown", "text": "交流"},
            ],
        }

    monkeypatch.setattr(studio, "generate_creative_payload", generate)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    res = send("把图示和讨论提示做成一份活动材料")
    assert res.is_success, res.text
    data = res.json()
    doc = client.get("/v1/artifacts/" + data["artifact_id"], headers=headers).json()
    assert len(doc["blocks"]) == 3 and doc["blocks"][1]["source"] == svg
    assert "私人备注" not in str(doc)
    assert (
        doc["fragment_origins"][doc["blocks"][1]["block_id"]]["skill"]
        == "edu.lesson_pack"
    )
    identifier = data["artifact_id"]
    path = "/v1/artifacts/" + identifier
    anchor = doc["blocks"][2]["block_id"]
    monkeypatch.setattr(
        studio,
        "generate_creative_payload",
        lambda **kw: {
            "title": "讨论",
            "blocks": [
                {"kind": "markdown", "text": "交换角色后再讨论", "block_id": anchor}
            ],
        },
    )
    result = client.post(
        path + "/commands",
        headers=headers,
        json={
            "action": "revise",
            "command_id": "adjust",
            "expected_revision": 1,
            "instruction": "补充角色交换",
            "target": {
                "ref_type": "artifact",
                "ref_id": identifier,
                "version": 1,
                "anchor_id": anchor,
            },
        },
    )
    assert result.is_success, result.text
    updated = result.json()
    assert updated["fragment_origins"] == doc["fragment_origins"]
    assert updated["blocks"][:2] == doc["blocks"][:2]
    url = path + "/versions/2/delivery"
    review = client.get(url + "?audience=teacher&mode=prepare", headers=headers).json()
    answers = client.get(
        url,
        headers=headers,
        params={
            "audience": "student",
            "mode": "print",
            "approved": review["candidates"][2]["id"],
        },
    )
    assert answers.is_success and "交换角色" in answers.text
    assert "fragment_origins" not in answers.text and "私人备注" not in answers.text
    assert client.get(path, headers=headers).json()["version"] == 2


@pytest.mark.parametrize("conflict", ["source", "target"])
def test_recheck_authorization_and_version_before_publishing(
    client, db, adult_session, monkeypatch, conflict
):
    from app.infrastructure.persistence.models import EduArtifact

    headers, send = adult_session
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)

    def generate(**kwargs):
        previous = kwargs["previous"]
        if not previous.get("revision_target"):
            return {"title": "访谈", "blocks": [{"kind": "markdown", "text": "开场"}]}
        assert "用户选取的只读参考材料" in kwargs["content"]
        row = db.get(EduArtifact, source if conflict == "source" else identifier)
        if conflict == "source":
            db.delete(row)
        else:
            row.revision += 1
        db.commit()
        return {
            "title": "原稿",
            "blocks": [
                {
                    "kind": "markdown",
                    "text": "不应写入",
                    "block_id": previous["revision_target"]["block_id"],
                }
            ],
        }

    monkeypatch.setattr(studio, "generate_creative_payload", generate)
    identifier, source = [
        send("访谈提纲", skill_hint="edu.creative_studio").json()["artifact_id"]
        for _ in range(2)
    ]
    path = "/v1/artifacts/" + identifier
    anchor = client.get(path, headers=headers).json()["revision_anchors"][0]
    result = client.post(
        path + "/commands",
        headers=headers,
        json={
            "action": "revise",
            "instruction": "参考补充材料",
            "command_id": "race",
            "expected_revision": 1,
            "target": {
                "ref_type": "artifact",
                "ref_id": identifier,
                "version": 1,
                "anchor_id": anchor,
            },
            "material_refs": [{"ref_type": "artifact", "ref_id": source, "version": 1}],
        },
    )
    assert result.status_code == (404 if conflict == "source" else 409), result.text
    assert client.get(path, headers=headers).json()["version"] == 1


def test_revision_does_not_persist_view_urls():
    from app.contexts.artifact_workspace.domain.revision import (
        checked_replacement,
        revision_anchors,
    )

    audio = {"kind": "audio_asset", "asset_key": "original", "block_id": "sound"}
    old = {"kind": "markdown", "text": "old", "block_id": "opening"}
    new = {**old, "text": "new"}
    visible = [old, {**audio, "data_url": "/audio/sound?version=1"}]
    assert checked_replacement([old, audio], visible, [new, audio], 0) == [new, audio]
    assert revision_anchors([old, old]) == [None, None]
    with pytest.raises(ValueError):
        checked_replacement(
            [old, audio], visible, [new, {**audio, "asset_key": "wrong"}], 0
        )


def test_invalid_fragment_cannot_inject_content(adult_session, monkeypatch):
    _, send = adult_session
    monkeypatch.setattr(
        studio,
        "generate_creative_payload",
        lambda **kw: {
            "title": "访谈",
            "blocks": [
                {"kind": "markdown", "fragment_ref": "step-1-block-1", "text": "伪造"}
            ],
        },
    )
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    assert send("整理访谈", skill_hint="edu.creative_studio").status_code == 422


def test_notes_revision_reviews_dependencies_and_retains_original(
    client, adult_session, monkeypatch
):
    from app.agent_specs.education_workspace import Lesson

    headers, send = adult_session
    monkeypatch.setattr(
        ws,
        "proposal",
        lambda unit, payload, images: Lesson(
            title="访谈", teaching_notes=payload["request"], variants=[]
        ),
    )
    result = send("角色说明", skill_hint="edu.lesson_pack")
    assert result.is_success, result.text
    identifier = result.json()["artifact_id"]
    path = "/v1/artifacts/" + identifier
    command = {
        "action": "revise",
        "command_id": "only",
        "expected_revision": 1,
        "instruction": "更换时代背景",
        "target": {
            "ref_type": "artifact",
            "ref_id": identifier,
            "version": 1,
            "anchor_id": "block-1",
        },
    }
    monkeypatch.setattr(studio, "review_delivery", lambda *args: "需要调整相关图示")
    rejected = client.post(path + "/commands", headers=headers, json=command)
    assert rejected.status_code == 422 and "相关图示" in rejected.text
    assert client.get(path, headers=headers).json()["version"] == 1
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    accepted = client.post(
        path + "/commands",
        headers=headers,
        json={**command, "instruction": "简化角色说明"},
    )
    assert accepted.is_success, accepted.text
    assert accepted.json()["blocks"][0]["text"] == "简化角色说明"


def test_fragment_catalog_excludes_private_media_and_drafts():
    from app.application.services.workspace.fragments import collect

    doc = ws.Document(
        "creative_work",
        "访谈",
        [
            {"kind": "image_asset", "asset_key": "guardian/other/creative/image.png"},
            {
                "kind": "audio_asset",
                "asset_key": "guardian/other/creative/" + "a" * 64 + ".mp3",
            },
            {
                "kind": "image_asset",
                "asset_key": "guardian/me/creative/image.png",
                "source_op": "image_annotate",
            },
            {"kind": "markdown", "text": "讨论"},
            {
                "kind": "audio_asset",
                "asset_key": "guardian/me/creative/" + "b" * 64 + ".mp3",
            },
        ],
    )
    fragments = collect(doc, "edu.creative_studio", 1, "me")
    assert list(fragments) == ["step-1-block-4", "step-1-block-5"]
    assert "asset_key" not in str(
        [item.describe(ref) for ref, item in fragments.items()]
    )
    assert not collect(
        ws.Document("creative_work", "访谈", doc.blocks, delivery_note="草稿"),
        "edu.creative_studio",
        1,
        "me",
    )


def test_pre_selection_receipt_still_replays(client, db, adult_session, monkeypatch):
    from hashlib import sha256

    from app.infrastructure.persistence.models import ArtifactCommand

    headers, send = adult_session
    monkeypatch.setattr(
        studio,
        "generate_creative_payload",
        lambda **kw: {
            "title": "访谈",
            "blocks": [{"kind": "markdown", "text": "开场"}],
        },
    )
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    identifier = send("整理访谈", skill_hint="edu.creative_studio").json()[
        "artifact_id"
    ]
    original = '{"action":"revise","command_id":"old","expected_revision":1,"instruction":"简化"}'
    db.add(
        ArtifactCommand(
            artifact_id=identifier,
            command_id="old",
            digest=sha256(original.encode()).hexdigest(),
            result={"version": 1, "receipt": "old"},
        )
    )
    db.commit()
    reply = client.post(
        f"/v1/artifacts/{identifier}/commands",
        headers=headers,
        json=json.loads(original),
    )
    assert reply.json() == {"version": 1, "receipt": "old"}


def test_selected_hydrated_media_is_not_a_change():
    from app.contexts.artifact_workspace.domain.revision import checked_replacement
    for kind in ("photo", "illustration"):
        stored = {"kind": kind, "block_id": "a", "asset_key": "ref"}
        shown = {**stored, "data_url": "display"}
        with pytest.raises(ValueError, match="未能"):
            checked_replacement([stored], [shown], [stored], 0)


def test_null_fragment_is_an_ordinary_block(adult_session, monkeypatch):
    _, send = adult_session
    monkeypatch.setattr(studio, "generate_creative_payload", lambda **kw: {
        "title": "观察", "blocks": [{"kind": "markdown", "text": "天空", "fragment_ref": None}]})
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    result = send("制作讲义", skill_hint="edu.creative_studio")
    assert result.is_success and result.json().get("artifact_id"), result.text


def test_local_revision_reads_referenced_photo_once_outside_write_lock(client, db, adult_session, monkeypatch):
    from app.application.services.workspace.guardian_experience import media_prefix
    from app.infrastructure.persistence.models import EduArtifact

    headers, send = adult_session
    draft = {"title": "记录", "blocks": [{"kind": "markdown", "text": "观察"}]}
    monkeypatch.setattr(studio, "generate_creative_payload", lambda **kw: draft)
    monkeypatch.setattr(studio, "review_delivery", lambda *args: None)
    identifier, source = [send("写一段", skill_hint="edu.creative_studio").json()["artifact_id"] for _ in range(2)]
    row = db.get(EduArtifact, source)
    row.payload = {**row.payload, "source_keys": [media_prefix(row.owner_id) + "old.png"]}
    row.photos = ["data:image/png;base64,YWJj"]
    db.commit()
    ref = client.get("/v1/agent/materials/" + source, headers=headers).json()["images"][0]["ref"]
    path = "/v1/artifacts/" + identifier
    block = client.get(path, headers=headers).json()["blocks"][0]["block_id"]
    calls = []
    monkeypatch.setattr("app.infrastructure.storage.object_storage.storage.read_bytes",
                        lambda key: calls.append(key) or b"abc")
    draft["blocks"] = [{"kind": "markdown", "text": "新的观察", "block_id": block}]
    result = client.post(path + "/commands", headers=headers, json={
        "action": "revise", "command_id": "replace", "expected_revision": 1,
        "instruction": "引用原图", "material_refs": [ref],
        "target": {"ref_type": "artifact", "ref_id": identifier, "version": 1, "anchor_id": block}})
    assert result.is_success, result.text
    assert len(calls) == 1
