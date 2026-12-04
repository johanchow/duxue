import json
from collections import Counter

import httpx
import pytest

from evals.platform import edu_scoring
from evals.platform.edu_agent import execute_case, read_agent_turn
from evals.platform.edu_cases import (
    ARTIFACT_TYPES,
    built_in_cases,
    case,
    courseware_cases,
)
from evals.review import digest
from evals.review.edu_page import render


def test_first_batch_five_distinct_cases_per_new_dataset():
    first = built_in_cases()
    assert len(first) == 20
    assert sorted(Counter(row["dataset"] for row in first).values()) == [5, 5, 5, 5]
    all_cases = first + courseware_cases()
    assert len({row["id"] for row in all_cases}) == 22
    assert len({row["input"]["messages"][0]["content"] for row in all_cases}) == 22
    assert {
        row["expected"]["artifact_type"]
        for row in all_cases
        if row["expected"]["artifact_type"]
    } == set(ARTIFACT_TYPES.values())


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
