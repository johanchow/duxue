"""Deterministic CI smoke test for converged Memory QA harness (Extraction + Paired Teaching Value)."""

from __future__ import annotations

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
