"""Unit tests for K-12 Edu Deep Search (RetrievalBudget, RetrievalContext, WebFetcher, IQS)."""

from __future__ import annotations

from unittest.mock import patch

from app.agent_specs.web_search import CONTRACT as TUTORING_SEARCH_CONTRACT
from app.infrastructure.ai.learning_search import LearningSearch, _build_iqs_params
from app.infrastructure.net.retrieval_context import RetrievalBudget, RetrievalContext
from app.infrastructure.net.web_fetcher import WebFetcher, _preserve_formulas_and_parse


def test_tutoring_search_contract_stays_decoupled_four_fields():
    props = set(TUTORING_SEARCH_CONTRACT["input_schema"]["properties"].keys())
    assert props == {"query", "mode", "learning_purpose", "count"}


def test_retrieval_budget_counters_and_tiers():
    budget = RetrievalBudget(tier="adult_deep")
    assert budget.max_search == 15
    assert budget.max_fetch == 8
    assert budget.max_steps == 22
    assert budget.consume_search(5) == 5
    assert budget.consume_search(20) == 10
    assert budget.consume_search(1) == 0
    # Search exhausted, fetch still independent
    assert budget.has_read_budget() is True
    assert budget.consume_fetch(8) is True
    assert budget.consume_fetch(1) is False
    assert budget.has_read_budget() is False


def test_retrieval_context_citations_and_downstream_assembly():
    ctx = RetrievalContext(tier="adult_deep")
    rec = ctx.register_search_hit(
        url="https://app.gaokaozhitongche.com/newsexam/pc/7w9yO0Ow",
        title="2027百师联盟数学",
        published_time="2026-12-25",
        excerpt="已知复数 z 满足...",
    )
    resolved = ctx.resolve_citations([rec.source_ref, "src_fake_hallucinated"])
    assert len(resolved) == 1
    assert resolved[0]["url"] == "https://app.gaokaozhitongche.com/newsexam/pc/7w9yO0Ow"
    bundle = ctx.assemble_downstream_sources()
    assert len(bundle) == 1
    assert bundle[0]["source_ref"] == rec.source_ref


def test_html_formula_and_table_preservation():
    raw = """
    <html><head><title>2027百师联盟数学</title></head>
    <body>
      <article>
        <h1>一、选择题</h1>
        <p>1. 已知函数 <script type="math/tex">f(x)=x\\ln x</script>，求导数。</p>
        <p>2. 复数 <span data-latex="(1-i^{17})z=-4i">placeholder</span> 的模为？</p>
        <table>
          <tr><th>日期</th><th>科目</th></tr>
          <tr><td>12月15日</td><td>数学</td></tr>
        </table>
        <a href="/newsexam/pc/abc123">语文试题及参考答案汇总</a>
      </article>
    </body></html>
    """
    title, text, links = _preserve_formulas_and_parse(raw)
    assert title == "2027百师联盟数学"
    assert "$f(x)=x\\ln x$" in text
    assert "$(1-i^{17})z=-4i$" in text
    assert "| 日期 | 科目 |" in text
    assert any("语文试题" in link["text"] for link in links)


def test_web_fetcher_ssrf_and_lossless_pagination():
    ctx = RetrievalContext(tier="adult_deep")
    fetcher = WebFetcher()

    # SSRF block on loopback
    denied = fetcher.fetch(ctx=ctx, url="http://127.0.0.1/secret")
    assert denied["status"] == "denied"
    assert denied["reason_code"] == "non_public_destination"

    # Mock public HTML > 3000 chars and verify lossless pagination without double-charging budget
    long_html = (
        "<html><head><title>完整数学卷</title></head><body><article>"
        + "".join(f"<p>第{i}题：已知实数 x 满足方程 x^2 - {i}x + 1 = 0，求解过程如下。</p>" for i in range(1, 80))
        + "</article></body></html>"
    ).encode("utf-8")
    before_fetch = ctx.budget.fetch_used

    async def fake_download(url, *, timeout):
        return url, "text/html", long_html, 200

    with patch("app.infrastructure.net.web_fetcher._download_public", side_effect=fake_download):
        page1 = fetcher.fetch(
            ctx=ctx,
            url="https://example.edu.cn/exam/math-2027",
            mode="full",
            offset=0,
            limit=1000,
        )
        assert page1["status"] == "ok"
        assert page1["extractability"] == "full_text"
        assert page1["has_more"] is True
        assert ctx.budget.fetch_used == before_fetch + 1

        # Second slice via source_ref must NOT consume fetch budget
        page2 = fetcher.fetch(
            ctx=ctx,
            source_ref=page1["source_ref"],
            mode="full",
            offset=1000,
            limit=1000,
        )
        assert page2["status"] == "ok"
        assert page2["offset"] == 1000
        assert ctx.budget.fetch_used == before_fetch + 1
        assert "<external_source" in page2["content"]


def test_web_fetcher_detects_spa_empty_shell():
    ctx = RetrievalContext(tier="adult_deep")
    fetcher = WebFetcher()
    spa_html = ("<html><head><title>SPA</title></head><body><div id='app'></div>" + (" " * 25000) + "</body></html>").encode("utf-8")

    async def fake_download(url, *, timeout):
        return url, "text/html", spa_html, 200

    with patch("app.infrastructure.net.web_fetcher._download_public", side_effect=fake_download):
        res = fetcher.fetch(ctx=ctx, url="https://spa.example.com/exam/1")
        assert res["extractability"] == "restricted"
        assert res["reason_code"] == "dynamic_render_required"


def test_iqs_params_and_multi_group_fanout():
    params = _build_iqs_params(
        query="2027届 高三 联考 数学",
        mode="web",
        count=8,
        engine_type="CNAuto",
        time_range="month",
        allowed_domains=["zizzs.com", "gaokaozhitongche.com"],
        rich_contents=True,
    )
    assert params["engineType"] == "CNAuto"
    assert params["timeRange"] == "OneMonth"
    assert params["contents"]["markdownText"] is True
    assert params["advancedParams"]["includeSites"] == "zizzs.com,gaokaozhitongche.com"

    ctx = RetrievalContext(tier="adult_deep")
    searcher = LearningSearch(retrieval_context=ctx)

    async def fake_fetch(mode, body, token):
        q = body["query"]
        if "A" in q:
            return [
                {"link": "https://zizzs.com/1.html", "title": "华大联考", "markdownText": "华大完整正文" * 30, "rerankScore": 0.95},
                {"link": "https://zizzs.com/2.html", "title": "百师联盟", "snippet": "短摘要", "rerankScore": 0.90},
            ]
        return [
            {"link": "https://zizzs.com/1.html", "title": "华大联考", "markdownText": "华大完整正文" * 30, "rerankScore": 0.96},
            {"link": "https://gaokaozhitongche.com/3", "title": "T8联考", "mainText": "T8正文", "rerankScore": 0.92},
        ]

    from types import SimpleNamespace

    with (
        patch("app.infrastructure.ai.learning_search._fetch", side_effect=fake_fetch),
        patch("app.infrastructure.ai.learning_search.settings", SimpleNamespace(iqs_api_key="test-token", search_budget_ms=8000)),
    ):
        out = searcher.search(
            {
                "query": "高三联考",
                "mode": "web",
                "learning_purpose": "收集近期高三联考",
                "query_groups": ["组A 华大联考", "组B T8联考"],
                "time_range": "month",
                "count": 5,
            }
        )
    assert out["status"] == "found"
    assert len(out["results"]) == 3
    # Multi-hit URL ranks first and carries source_ref
    assert out["results"][0]["title"] == "华大联考"
    assert out["results"][0]["source_ref"].startswith("src_")
    assert ctx.budget.search_used == 2


def test_evaluate_deep_search_output_detects_grounded_and_hallucinated_urls():
    from evals.deep_search_eval import evaluate_deep_search_output

    ctx = RetrievalContext(tier="adult_deep")
    ctx.budget.consume_search(5)
    ctx.budget.consume_fetch(2)
    for i in range(6):
        ctx.register_search_hit(
            url=f"https://www.zizzs.com/gk/shitiku/{233000 + i}.html",
            title=f"联考{i}",
            excerpt="正文",
        )
    good = (
        "| 考试 | 链接 |\n|---|---|\n"
        "| 联考0 | https://www.zizzs.com/gk/shitiku/233000.html |"
    )
    res_ok = evaluate_deep_search_output(content=good, retrieval_ctx=ctx, latency_ms=20_000)
    assert res_ok["passed"] is True

    bad = good + "\n| 假联考 | https://fake.example.com/hallucinated |"
    res_bad = evaluate_deep_search_output(content=bad, retrieval_ctx=ctx, latency_ms=20_000)
    assert res_bad["passed"] is False
    assert res_bad["checks"]["urls_grounded_in_context"] is False
    assert res_bad["metrics"]["ungrounded_urls"] == ["https://fake.example.com/hallucinated"]
