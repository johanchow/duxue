import json

import httpx
import pytest

from evals.platform import edu_local, edu_scoring
from evals.platform.edu_agent import execute_case, read_agent_turn
from evals.platform.edu_cases import (
    EVOLUTION_SUITES,
    built_in_cases,
    case,
    courseware_cases,
    load_suite_cases,
)
from evals.review import digest
from evals.review.edu_page import render


def test_default_batch_has_no_hardcoded_local_cases():
    assert built_in_cases() == []
    assert courseware_cases() == []


def test_runtime_requires_matching_admin_revision(monkeypatch):
    from app.agent_specs import configuration

    snapshot = {"id": "test-release", "digest": "test-digest", "revision": 28}
    runtime = {
        "release_id": snapshot["id"],
        "digest": snapshot["digest"],
        "revision": "28",
    }
    monkeypatch.setenv("AGENT_ADMIN_INTERNAL_TOKEN", "test-token")

    def fetch_admin_snapshot(channel):
        assert channel == "release"
        return snapshot

    def get(url, **_kwargs):
        assert url == "http://127.0.0.1:8109/internal/agent-admin/catalog"
        return httpx.Response(
            200, json={"runtime": runtime}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(configuration, "fetch_admin_snapshot", fetch_admin_snapshot)
    monkeypatch.setattr(edu_local.httpx, "get", get)
    assert edu_local._runtime("http://127.0.0.1:8109", channel="release") == (
        snapshot,
        runtime,
    )

    runtime["revision"] = "27"
    with pytest.raises(ValueError, match="Admin"):
        edu_local._runtime("http://127.0.0.1:8109", channel="release")


def test_turn_without_final_result_is_an_execution_error():
    def handle(_):
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=b'data: {"type":"stage","value":"planning"}\n\n',
        )

    with httpx.Client(
        transport=httpx.MockTransport(handle), base_url="http://test"
    ) as client:
        receipt = {"stages": []}
        with pytest.raises(ValueError, match="without a final"):
            read_agent_turn(client, {}, receipt)
    assert receipt["stages"][0]["value"] == "planning"
    assert "answer" not in receipt


def test_same_thread_keeps_complete_turns_and_reads_named_artifact(
    monkeypatch, tmp_path
):
    row = case(
        "artifact-lesson-pack",
        "case-x",
        "备课 <review>",
        ["原始消息", "第二轮请求"],
        ["检查回复"],
    )
    seen = []

    def handle(req):
        if req.url.path == "/v1/conversations":
            return httpx.Response(201, json={"thread_id": "thread-1"})
        if req.url.path == "/v1/agent/turns":
            body = json.loads(req.content)
            seen.append(body)
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text='data: {"type":"result","value":{"content":"备课成品","artifacts":'
                '[{"artifact_id":"lesson-1","artifact_type":"lesson_pack"}]}}\n\n',
            )
        assert req.url.path == "/v1/artifacts/lesson-1"
        return httpx.Response(200, json={"title": "教案", "version": 1, "blocks": []})

    monkeypatch.setattr(edu_scoring, "_semantic", lambda *_: [("语义", True, "通过")])
    runs = tmp_path / "runs"
    runs.mkdir()
    with httpx.Client(
        transport=httpx.MockTransport(handle), base_url="http://test"
    ) as client:
        result = execute_case(client, row, runs, wait=0)
    assert result["status"] == "pass"
    assert [body["thread_id"] for body in seen] == ["thread-1", "thread-1"]
    assert [body["content"] for body in seen] == ["原始消息", "第二轮请求"]
    assert result["turns"][1]["artifacts"][0]["document"]["title"] == "教案"
    (tmp_path / "items.json").write_text(json.dumps([row]))
    (runs / "case-x.json").write_text(json.dumps(result))
    render(tmp_path)
    page = (tmp_path / "index.html").read_text()
    assert "备课 &lt;review&gt;" in page and "第二轮请求" in page and "备课成品" in page
    assert '<a href="#case-x" data-case-link="case-x">' in page
    assert page.index('data-panel="input"') < page.index('data-panel="criteria"')
    assert page.index('data-panel="criteria"') < page.index('data-panel="actual"')

    result["input_digest"] = digest("different input")
    (runs / "case-x.json").write_text(json.dumps(result))
    render(tmp_path)
    assert "备课成品" not in (tmp_path / "index.html").read_text()


def test_missing_delivery_fails_even_if_independent_judge_passes(monkeypatch, tmp_path):
    row = case(
        "artifact-creative-studio", "missing", "创作", ["画一朵花"], ["得到成品"]
    )
    monkeypatch.setattr(edu_scoring, "_semantic", lambda *_: [("语义", True, "通过")])
    result = {
        "turns": [{"answer": {"content": "已完成"}}],
        "artifacts": [],
        "checks": [],
        "setup": {},
    }
    edu_scoring.grade(row, result, tmp_path)
    assert result["status"] == "fail"
    assert result["checks"][0]["passed"] is False


def test_playwright_detects_broken_button(tmp_path):
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as error:
            pytest.skip(f"Chromium unavailable: {error}")
        browser.close()

    filename = "lesson.html"
    artifact = {"exports": {"html": filename}}
    source = '<input id="x"><button id="apply">应用</button><output id="out">0</output>'
    probe = {
        "input": "#x",
        "value": "4",
        "button": "#apply",
        "output": "#out",
        "text": "8",
    }
    (tmp_path / filename).write_text(source)
    assert edu_scoring.browser_checks(artifact, tmp_path, [probe])[0][0] is False

    (tmp_path / filename).write_text(
        source + "<script>"
        'document.querySelector("#apply").onclick=()=>{document.querySelector("#out").textContent='
        'Number(document.querySelector("#x").value)*2;};</script>'
    )
    assert edu_scoring.browser_checks(artifact, tmp_path, [probe])[0][0] is True


def test_overlay_media_check_allows_antialiased_red_near_text_and_rejects_overlap_or_blue(
    tmp_path,
):
    import base64
    from io import BytesIO
    from PIL import Image, ImageDraw

    src = Image.new("RGB", (600, 120), (255, 255, 255))
    ImageDraw.Draw(src).rectangle((20, 40, 200, 70), fill=(20, 20, 20))
    buf = BytesIO()
    src.save(buf, format="PNG")
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    row = {"input": {"assets": [{"data_url": data_url}]}}

    # Valid: red mark with anti-aliased light-pink pixels near text (x=240 < 515)
    ok_img = src.copy()
    draw_ok = ImageDraw.Draw(ok_img)
    draw_ok.rectangle((240, 40, 260, 60), fill=(220, 30, 30))
    ok_img.putpixel((239, 40), (253, 246, 246))
    ok_img.save(tmp_path / "ok.png")
    passed, _ = edu_scoring._media_check("overlay", row, {"exports": {"png": "ok.png"}}, tmp_path)
    assert passed is True

    # Invalid: touches original text region
    overlap = src.copy()
    ImageDraw.Draw(overlap).rectangle((180, 40, 220, 60), fill=(220, 30, 30))
    overlap.save(tmp_path / "overlap.png")
    passed, _ = edu_scoring._media_check("overlay", row, {"exports": {"png": "overlap.png"}}, tmp_path)
    assert passed is False

    # Invalid: blue mark instead of red
    blue = src.copy()
    ImageDraw.Draw(blue).rectangle((240, 40, 260, 60), fill=(30, 80, 220))
    blue.save(tmp_path / "blue.png")
    passed, _ = edu_scoring._media_check("overlay", row, {"exports": {"png": "blue.png"}}, tmp_path)
    assert passed is False


def test_evolution_suites_load_all_four_suites_and_materialize_fixtures():
    cases = load_suite_cases(["all"])
    assert len(cases) == 10
    suites_found = {item["suite"] for item in cases}
    assert suites_found == set(EVOLUTION_SUITES)
    keys = [item["key"] for item in cases]
    assert len(keys) == len(set(keys))
    for item in cases:
        assert item["expected"]["criteria"]
        for asset in item["input"]["assets"]:
            assert "fixture" not in asset
            assert asset["data_url"].startswith("data:image/png;base64,")
    # Existing default-empty contract remains intact
    assert built_in_cases() == []
    assert courseware_cases() == []


def test_execute_case_supports_cross_thread_versioned_ref_and_save(monkeypatch, tmp_path):
    row = next(
        c for c in load_suite_cases(["multi-step-ref-revision"])
        if c["key"] == "evo-cross-thread-v1-ref"
    )
    threads = []
    turn_bodies = []
    commands = []

    def handle(req):
        if req.url.path == "/v1/conversations":
            tid = f"thread-{len(threads) + 1}"
            threads.append(tid)
            return httpx.Response(201, json={"thread_id": tid})
        if req.url.path == "/v1/agent/turns":
            body = json.loads(req.content)
            turn_bodies.append(body)
            if len(turn_bodies) == 1:
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    text='data: {"type":"result","value":{"content":"v1 讲义","artifacts":'
                    '[{"artifact_id":"lp-1","artifact_type":"lesson_pack"}]}}\n\n',
                )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text='data: {"type":"result","value":{"content":"依据 v1 第 2 题 24 颗糖果分 1/4..."}}\n\n',
            )
        if req.url.path == "/v1/artifacts/lp-1":
            ver = 2 if any(c["action"] == "revise" for c in commands) else 1
            return httpx.Response(
                200,
                json={
                    "title": "分数讲义",
                    "version": ver,
                    "state_revision": ver + (1 if any(c["action"] == "save" for c in commands) else 0),
                    "is_saved": any(c["action"] == "save" for c in commands),
                    "blocks": [
                        {"kind": "markdown", "text": "intro"},
                        {"kind": "variant_question", "stem": "12 个苹果"},
                        {"kind": "variant_question", "stem": "60 颗糖果" if ver == 2 else "24 颗糖果"},
                    ],
                },
            )
        if req.url.path == "/v1/artifacts/lp-1/commands":
            body = json.loads(req.content)
            commands.append(body)
            ver = 2 if body["action"] == "revise" else 1
            return httpx.Response(
                200,
                json={
                    "title": "分数讲义",
                    "version": ver,
                    "state_revision": body["expected_revision"] + 1,
                    "is_saved": True,
                },
            )
        raise AssertionError(f"Unexpected path {req.url.path}")

    monkeypatch.setattr(edu_scoring, "_semantic", lambda *_: [("语义", True, "通过")])
    runs = tmp_path / "runs"
    runs.mkdir()
    with httpx.Client(transport=httpx.MockTransport(handle), base_url="http://test") as client:
        result = execute_case(client, row, runs, wait=0)
    assert result["status"] == "pass", result["checks"]
    assert threads == ["thread-1", "thread-2"]
    assert [c["action"] for c in commands] == ["save", "revise"]
    assert turn_bodies[1]["thread_id"] == "thread-2"
    assert turn_bodies[1]["material_refs"] == [
        {"ref_type": "artifact", "ref_id": "lp-1", "version": 1}
    ]


def test_execute_case_supports_targeted_block_revision_and_oral_preference(monkeypatch, tmp_path):
    # 1) Targeted block revision preserves untouched blocks
    rev_row = next(
        c for c in load_suite_cases(["multi-step-ref-revision"])
        if c["key"] == "evo-targeted-block-revision"
    )
    rev_commands = []

    def handle_rev(req):
        if req.url.path == "/v1/conversations":
            return httpx.Response(201, json={"thread_id": "t-rev"})
        if req.url.path == "/v1/agent/turns":
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text='data: {"type":"result","value":{"content":"卡片","artifacts":'
                '[{"artifact_id":"cw-1","artifact_type":"creative_work"}]}}\n\n',
            )
        if req.url.path == "/v1/artifacts/cw-1":
            ver = 2 if rev_commands else 1
            return httpx.Response(
                200,
                json={
                    "title": "太阳系",
                    "version": ver,
                    "state_revision": ver,
                    "revision_anchors": ["blk-0", "blk-1", "blk-2"],
                    "blocks": [
                        {"kind": "markdown", "text": "水星"},
                        {"kind": "markdown", "text": "土星光环" if ver == 2 else "金星"},
                        {"kind": "markdown", "text": "火星"},
                    ],
                },
            )
        if req.url.path == "/v1/artifacts/cw-1/commands":
            body = json.loads(req.content)
            rev_commands.append(body)
            return httpx.Response(200, json={"version": 2, "state_revision": 2})
        raise AssertionError(f"Unexpected path {req.url.path}")

    monkeypatch.setattr(edu_scoring, "_semantic", lambda *_: [("语义", True, "通过")])
    runs = tmp_path / "runs"
    runs.mkdir()
    with httpx.Client(transport=httpx.MockTransport(handle_rev), base_url="http://test") as client:
        rev_res = execute_case(client, rev_row, runs, wait=0)
    assert rev_res["status"] == "pass", rev_res["checks"]
    assert rev_commands[0]["target"] == {
        "ref_type": "artifact",
        "ref_id": "cw-1",
        "version": 1,
        "anchor_id": "blk-1",
    }

    # 2) Oral feedback preference lifecycle
    oral_row = next(
        c for c in load_suite_cases(["oral-preference-evidence"])
        if c["key"] == "evo-oral-preference-lifecycle"
    )
    prefs = []

    def handle_oral(req):
        if req.url.path == "/v1/conversations":
            return httpx.Response(201, json={"thread_id": "t-oral"})
        if req.url.path == "/v1/agent/feedback-preference":
            body = json.loads(req.content)
            prefs.append(body)
            return httpx.Response(
                200,
                json={"timing": body["timing"], "version": body["expected_version"] + 1},
            )
        if req.url.path == "/v1/agent/turns":
            body = json.loads(req.content)
            assert body["learner_action"] == "oral_expression"
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text='data: {"type":"result","value":{"content":"你先说完，我认真听。"}}\n\n',
            )
        raise AssertionError(f"Unexpected path {req.url.path}")

    with httpx.Client(transport=httpx.MockTransport(handle_oral), base_url="http://test") as client:
        oral_res = execute_case(client, oral_row, runs, wait=0)
    assert oral_res["status"] == "pass", oral_res["checks"]
    assert [p["timing"] for p in prefs] == ["after_speaking", None]
