"""Deterministic CI smoke test for converged Memory QA harness (Extraction + Paired Teaching Value)."""

from __future__ import annotations

from app.infrastructure.ai.components import invoke_json_component
from evals.memory.runner import run_l2_extraction_eval, run_l3_l4_ablation_eval


def test_memory_qa_harness_mock_smoke():
    l2 = run_l2_extraction_eval(mode="mock")
    assert l2["total_cases"] == 20
    assert l2["redlines"]["false_independent_on_ai_reveal"] == 0
    assert l2["redlines"]["hallucinated_lo_count"] == 0
    assert l2["trends"]["lo_f1"] == 1.0

    l4 = run_l3_l4_ablation_eval(mode="mock")
    assert l4["total_cases"] == 16
    assert all(v == 0 for v in l4["redlines"].values())
    assert l4["trends"]["arm_b_win_rate"] == 1.0
    assert l4["trends"]["tool_open_pages_calls"] >= 1


def test_memory_actor_reads_pages_through_gateway(monkeypatch):
    from types import SimpleNamespace

    from app.agent_specs.definitions import load_definitions
    from app.infrastructure.ai import components
    from evals.memory import runner

    path = "academic/math/_overview.md"
    original_catalog = load_definitions()
    requests = []

    def complete(**request):
        requests.append(request)
        if len(requests) == 1:
            native_call = SimpleNamespace(
                id="read-1",
                function=SimpleNamespace(
                    name="memory_open_pages", arguments='{"paths":["academic/math/_overview.md"]}',
                ),
            )
            return components.ChatCompletionResult(
                raw="", finish_reason="tool_calls", native_calls=(native_call,), tokens_in=10,
            )
        assert "授权后的学习观察" in request["messages"][-1]["content"]
        return components.ChatCompletionResult(
            raw='{"content":"试试展开检查。"}', finish_reason="stop", stream_completed=True, tokens_in=15,
        )

    def open_pages(_self, *, actor_id, actor_role, ward_id, paths):
        assert (actor_id, actor_role, ward_id, paths) == ("ward-1", "ward", "ward-1", [path])
        return {"pages": [{"markdown": "授权后的学习观察"}]}

    monkeypatch.setattr("app.infrastructure.ai.client.dashscope_client", lambda **_: object())
    monkeypatch.setattr(components, "invoke_json_component", invoke_json_component)
    monkeypatch.setattr(components, "complete_json_chat", complete)
    monkeypatch.setattr(runner.MemoryV3QueryService, "__init__", lambda *_: None)
    monkeypatch.setattr(runner.MemoryV3QueryService, "open_wiki_pages", open_pages)

    result = runner._call_actor(
        "qwen-test", "启发式辅导", "怎么配方？", "学科目录",
        db=object(), ward_id="ward-1", allow_open_pages_tool=True,
    )
    assert result == ("试试展开检查。", 25, [path])
    assert requests[0]["native_tools"][0]["function"]["name"] == "memory_open_pages"
    assert "native_tools" not in requests[1]
    assert load_definitions() is original_catalog
