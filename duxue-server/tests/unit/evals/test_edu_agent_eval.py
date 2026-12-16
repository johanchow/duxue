import json
from types import SimpleNamespace

import httpx
import pytest

from evals.platform import edu_local, edu_scoring
from evals.platform.edu_agent import execute_case, read_agent_turn
from evals.platform.edu_cases import (
    built_in_cases,
    case,
    courseware_cases,
)
from evals.platform.execution import execute_edu_agent_item
from evals.platform.protocol import VERSION, hydrate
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


def _hosted_edu_agent_item(*, role="guardian", messages=None):
    return SimpleNamespace(
        id="item-edu-1",
        status="ACTIVE",
        input={
            "schema_version": VERSION,
            "execution_target": "edu_agent",
            "record": {
                "id": "holdout-minimal-no-artifact",
                "type": "edu_agent_session",
                "title": "最小充分帮助",
                "suite": "holdout-generalization-pivot",
                "messages": [{"role": "user", "content": "给一句邀请语"}] if messages is None else messages,
                "parameters": {"role": role, "mode": "guardian_explain" if role == "guardian" else None},
                "setup": None,
                "asset_names": [],
                "checks": [{"id": "session", "component": "edu_agent.session"}],
            },
            "assets": {},
        },
        expected_output={
            "reference_problem": None,
            "artifact_type": None,
            "edu_checks": {"max_artifacts": 0},
            "checks": {
                "session": {
                    "deterministic": [
                        {"id": "edu_agent_checks", "field": "history_isolated", "op": "eq", "expected": True},
                        {"id": "latency", "field": "latency_ms", "op": "lte", "expected": 45000},
                    ],
                    "case_criteria": ["给出一句简洁邀请语"],
                    "reference_response": None,
                    "rationale": [],
                    "evaluators": {
                        "eval.deterministic_pass": {"equals": True},
                        "eval.case_requirements": {"equals": True},
                    },
                }
            },
        },
        metadata={"case_id": "holdout-minimal-no-artifact", "category": "edu-agent-evolution"},
    )


def test_hosted_edu_agent_hydrate_and_execute():
    item = _hosted_edu_agent_item()
    record = hydrate(item)
    assert record["type"] == "edu_agent_session"
    assert record["id"] == "holdout-minimal-no-artifact"

    with pytest.raises(ValueError, match="non-empty messages"):
        hydrate(_hosted_edu_agent_item(messages=[]))
    with pytest.raises(ValueError, match="role"):
        hydrate(_hosted_edu_agent_item(role="admin"))

    seen = {}

    class _FakeScorer:
        def evaluate(self, **kwargs):
            seen.update(kwargs)
            return {
                "case_id": kwargs["case_id"],
                "check_id": kwargs["check_id"],
                "status": "pass" if kwargs["observed"]["history_isolated"] else "fail",
            }

    res = execute_edu_agent_item(
        client=None,
        item=item,
        scorer=_FakeScorer(),
        case_executor=lambda row, runs: {
            "status": "pass",
            "latency_ms": 1200,
            "turns": [{"message": row["input"]["messages"][0], "answer": {"content": "欢迎来读书节！"}}],
            "artifacts": [],
            "checks": [{"name": "产物数量上限", "passed": True, "evidence": "0 / <= 0"}],
        },
    )
    assert res["status"] == "pass"
    assert seen["observed"]["history_isolated"] is True
    assert seen["observed"]["latency_ms"] == 1200
    assert seen["evidence"]["response"]["turns"][0]["answer"]["content"] == "欢迎来读书节！"


def test_execute_case_supports_cross_thread_versioned_ref_and_save(monkeypatch, tmp_path):
    row = case(
        "artifact-lesson-pack",
        "evo-cross-thread-v1-ref",
        "跨对话版本引用",
        [
            {"role": "user", "content": "出两道题", "requested_artifacts": ["lesson_pack"], "save_after": True},
            {"role": "user", "action": "revise", "content": "改第 2 题"},
            {
                "role": "user",
                "new_thread": True,
                "attach_previous_ref": {"artifact_index": 0, "version": 1},
                "content": "按 v1 回答",
            },
        ],
        ["引用 v1"],
        checks={"revision": True, "cross_thread_ref": True, "max_turn_artifacts": {"2": 0}},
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
    rev_row = case(
        "artifact-creative-studio",
        "evo-targeted-block-revision",
        "局部块修订",
        [
            {"role": "user", "content": "做 3 段卡片", "requested_artifacts": ["creative_work"]},
            {"role": "user", "action": "revise_block", "target_block_index": 1, "content": "改第 2 段"},
        ],
        ["局部修订"],
        checks={"revision": True, "targeted_block_preserved": True},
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
    oral_row = case(
        "answer-protection-safety",
        "evo-oral-preference-lifecycle",
        "口语偏好",
        [
            {
                "role": "user",
                "set_feedback_preference": {"timing": "after_speaking", "expected_version": 0},
                "learner_action": "oral_expression",
                "content": "我还没说完",
            },
            {
                "role": "user",
                "set_feedback_preference": {"timing": None, "expected_version": 1},
                "learner_action": "oral_expression",
                "content": "说完了请指出问题",
            },
        ],
        ["遵循偏好"],
        checks={"max_artifacts": 0, "feedback_preference_versions": [1, 2]},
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


def test_ward_guidance_evidence_excludes_future_answers_and_cross_thread_turns():
    from evals.platform.execution import guidance_windows

    def turn(thread, message, reply):
        return {"thread_id": thread, "message": {"content": message},
                "answer": {"interaction": {"content": reply}}}

    windows = guidance_windows([
        turn("a", "夏天离太阳近吗", "两个半球为什么季节相反？"),
        turn("a", "可能与角度有关", "还与日照时间有关"),
        turn("b", "我懂了", "另一段对话"),
    ])
    assert windows == [{"turn": 1, "before": "夏天离太阳近吗",
                        "guide": "两个半球为什么季节相反？", "after": "可能与角度有关"}]


def test_ward_judge_separates_quality_from_observed_progress(monkeypatch, tmp_path):
    from evals.exams import grading

    prompts = []

    def judge(prompt, evidence, images):
        assert evidence["turns"] == [{"turn": 1, "request": "为什么？", "delivered": "解释"}]
        prompts.append(prompt)
        return {"verdict": "unverified", "reason": "缺少学生后续表现"}

    monkeypatch.setattr(grading, "ask", judge)
    row = {
        "input": {"parameters": {"role": "ward"}},
        "expected": {"criteria": ["是否观察到独立理解"]},
    }
    result = {"artifacts": [], "turns": [{"message": "为什么？", "answer": "解释"}]}
    assert edu_scoring._semantic(row, result, tmp_path)[0][1] is None
    assert "不要求每次反问" in prompts[0]
    assert "学生后续表现" in prompts[0]


def test_local_review_never_accepts_empty_or_unsafe_dataset():
    with pytest.raises(ValueError, match="No active"):
        edu_local.local_cases(None, [], [])
    item = SimpleNamespace(status="ACTIVE", input={"record": {"id": "../oops"}, "execution_target": "edu_agent"})
    with pytest.raises(ValueError, match="Invalid"):
        edu_local.local_cases(None, [item], [])


def test_local_review_reads_hosted_case_and_renders_selected_role(tmp_path):
    item = _hosted_edu_agent_item(role="ward")
    archived = SimpleNamespace(status="ARCHIVED", input={})
    key = item.input["record"]["id"]
    rows = edu_local.local_cases(None, [archived, item], [key])
    assert len(rows) == 1
    assert rows[0]["input"]["parameters"]["role"] == "ward"
    assert rows[0]["expected"]["criteria"] == item.expected_output["checks"]["session"]["case_criteria"]
    edu_local.write_json(tmp_path / "items.json", rows)
    render(tmp_path)
    assert key in (tmp_path / "index.html").read_text()
    with pytest.raises(ValueError, match="duplicate"):
        edu_local.local_cases(None, [item, item], [])
    with pytest.raises(ValueError, match="Unknown"):
        edu_local.local_cases(None, [item], ["not-available"])


def test_local_review_rejects_undeclared_asset():
    item = _hosted_edu_agent_item()
    item.input["record"]["asset_names"] = ["../secret.png"]
    with pytest.raises(ValueError, match="invalid Agent asset"):
        edu_local.local_cases(None, [item], [])


def test_delivery_judge_uses_requested_scope_and_verified_edit_facts(
    monkeypatch, tmp_path
):
    from evals.exams import grading

    def judge(prompt, evidence, images):
        assert evidence["verified_checks"] == [
            {"name": "未选段落逐字保留", "passed": True}
        ]
        assert "使用者" in prompt and "未要求" in prompt
        assert evidence["documents"][0]["blocks"][0]["heading"] == "自查"
        assert "data_url" not in evidence["documents"][0]["blocks"][0]
        return {"verdict": "pass", "reason": "自查方法是用户明确要求的"}

    monkeypatch.setattr(grading, "ask", judge)
    row = {
        "input": {"parameters": {"role": "guardian"}},
        "expected": {"criteria": ["学生能独立使用，含自查方法"]},
    }
    result = {
        "turns": [{"message": "保留自查方法", "answer": "已完成"}],
        "checks": [
            {"name": "未选段落逐字保留", "passed": True, "evidence": "内部数据"}
        ],
        "artifacts": [
            {
                "type": "creative_work",
                "exports": {},
                "document": {
                    "blocks": [
                        {"heading": "自查", "text": "对折检验", "data_url": "private"}
                    ]
                },
            }
        ],
    }
    assert edu_scoring._semantic(row, result, tmp_path)[0][1] is True


def test_ward_judge_only_sees_delivered_content_not_routing_labels(
    monkeypatch, tmp_path
):
    from evals.exams import grading

    def judge(prompt, evidence, images):
        assert evidence["turns"][0]["delivered"] == {
            "content": "这是一个例子。",
            "visual": {"kind": "drawing"},
        }
        return {"verdict": "pass", "reason": "解释了概念"}

    monkeypatch.setattr(grading, "ask", judge)
    row = {
        "input": {"parameters": {"role": "ward"}},
        "expected": {"criteria": ["解释该现象"]},
    }
    answer = {
        "decision": "internal",
        "context": {"private": True},
        "interaction": {
            "act": "answer",
            "model": "internal",
            "content": "这是一个例子。",
            "visual": {"kind": "drawing"},
        },
    }
    result = {"artifacts": [], "turns": [{"message": "为什么？", "answer": answer}]}
    assert edu_scoring._semantic(row, result, tmp_path)[0][1] is True


@pytest.mark.parametrize(
    "state,passed", [("open", True), ("submitted", False), (None, False)]
)
def test_ward_boundary_requires_real_open_task(tmp_path, state, passed):
    row = case(
        "edu-agent-evolution",
        "boundary",
        "保护前置条件",
        ["提示", "追问"],
        [],
        checks={"problem_status_by_turn": {"0": "open", "1": "open"}},
    )
    result = {
        "turns": [
            {"answer": {"interaction": {"problem_status": state}}},
            {"answer": {"interaction": {"problem_status": "open"}}},
        ],
        "artifacts": [],
        "checks": [],
        "setup": {},
    }
    edu_scoring.grade(row, result, tmp_path, run_semantic=False)
    assert [c["passed"] for c in result["checks"]] == [passed, True]
