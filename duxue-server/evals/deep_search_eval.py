"""Automated evaluation runner for K-12 Edu Deep Search golden cases."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.definitions import use_definitions
from app.application.agent_entry.adult_turn import run_adult_composite_turn
from app.infrastructure.net.retrieval_context import RetrievalContext, normalize_url

GOLDEN_CASE = {
    "id": "edu-deep-search-gaokao-202612-exams",
    "dataset": "edu-deep-search",
    "prompt": "2026年12月有哪些关于2027届高考备考（模拟考、联考）的信息和试卷",
    "role": "guardian",
    "max_latency_ms": 75_000,
    "min_sources": 6,
}

_URL_RE = re.compile(r"https?://[^\s\)\]>\"'，。；、]+")


def evaluate_deep_search_output(
    *,
    content: str,
    retrieval_ctx: RetrievalContext,
    latency_ms: int,
    min_sources: int = 6,
    max_latency_ms: int = 75_000,
) -> dict[str, Any]:
    """Deterministic grading checks for an Edu Deep Search run."""
    known_urls = {normalize_url(rec.url) for rec in retrieval_ctx.all_sources()}
    for rec in retrieval_ctx.all_sources():
        for link in rec.outbound_links:
            if link.get("url"):
                known_urls.add(normalize_url(link["url"]))

    cited_urls = _URL_RE.findall(content or "")
    ungrounded = [u for u in cited_urls if normalize_url(u) not in known_urls]

    used_web_search = retrieval_ctx.budget.search_used > 0
    used_web_fetch = retrieval_ctx.budget.fetch_used > 0
    has_table = "|" in content and "---" in content
    checks = {
        "used_web_search": used_web_search,
        "used_web_fetch": used_web_fetch,
        "urls_grounded_in_context": len(cited_urls) > 0 and len(ungrounded) == 0,
        "min_sources_met": len(retrieval_ctx.all_sources()) >= min_sources,
        "has_structured_table": has_table,
        "within_latency_budget": latency_ms <= max_latency_ms,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "metrics": {
            "latency_ms": latency_ms,
            "content_chars": len(content),
            "search_used": retrieval_ctx.budget.search_used,
            "fetch_used": retrieval_ctx.budget.fetch_used,
            "unique_sources_count": len(retrieval_ctx.all_sources()),
            "cited_urls_count": len(cited_urls),
            "ungrounded_urls": ungrounded,
        },
    }


def run_golden_case(bundle_path: Path | None = None) -> dict[str, Any]:
    import app.bootstrap.settings  # noqa: F401 - loads .env

    path = bundle_path or (Path(__file__).resolve().parents[1] / "tests/fixtures/mathstage-admin.json")
    bundle = json.loads(path.read_text(encoding="utf-8"))["bundle"]
    compiled = compile_bundle(bundle, region=os.environ.get("DEPLOY_REGION", "cn"))
    defs = next(
        getattr(compiled, a)
        for a in dir(compiled)
        if not a.startswith("_") and hasattr(getattr(compiled, a), "units")
    )

    captured_ctx: list[RetrievalContext] = []
    from app.application.agent_entry.turn_runner import TurnRunner

    class CapturingRunner(TurnRunner):
        def __init__(self, ctx):
            super().__init__(ctx)
            if "retrieval_context" in ctx.extras:
                captured_ctx.append(ctx.extras["retrieval_context"])

    t0 = time.monotonic()
    with use_definitions(defs):
        outcome = run_adult_composite_turn(
            role=GOLDEN_CASE["role"],
            owner="00000000-0000-0000-0000-000000000001",
            thread_id="00000000-0000-0000-0000-000000000002",
            message=GOLDEN_CASE["prompt"],
            attachments=[],
            previous=None,
            invoke_domain=lambda: {"content": "", "mode": "guardian_explain"},
            runner_factory=CapturingRunner,
        )
    latency_ms = int((time.monotonic() - t0) * 1000)
    content = (outcome.reply or {}).get("content") or outcome.summary_content or ""
    ctx = captured_ctx[-1] if captured_ctx else RetrievalContext(tier="adult_deep")
    report = evaluate_deep_search_output(
        content=content,
        retrieval_ctx=ctx,
        latency_ms=latency_ms,
        min_sources=GOLDEN_CASE["min_sources"],
        max_latency_ms=GOLDEN_CASE["max_latency_ms"],
    )
    return {"case_id": GOLDEN_CASE["id"], "report": report, "content": content}


if __name__ == "__main__":
    result = run_golden_case()
    print(json.dumps(result["report"], ensure_ascii=False, indent=2))
    if not result["report"]["passed"]:
        raise SystemExit(1)
