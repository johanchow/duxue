"""Deterministic HTML & PDF web page fetcher with lossless pagination."""

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field
from typing_extensions import TypedDict

from app.agent_runtime.tool_definition import tool

FetchMode = Literal["overview", "full"]


class WebFetchArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    url: Annotated[str, Field(min_length=8, max_length=2048)]
    source_ref: Annotated[str, Field(min_length=6, max_length=64)]
    mode: FetchMode
    offset: Annotated[int, Field(ge=0)]
    limit: Annotated[int, Field(ge=500, le=16000)]
    focus_hint: Annotated[str, Field(max_length=300)]


@tool(
    "web.fetch",
    domain="infrastructure",
    description=(
        "读取公开网页 HTML 或公开文字 PDF 的完整正文（含公式保活与同域 outbound_links）；"
        "支持传 url 首次抓取或传 source_ref + offset 分段无损续读（不重复扣抓取预算）。"
    ),
    timeout_ms=18000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_web_fetch(args: WebFetchArgs, ctx) -> dict[str, Any]:
    from app.infrastructure.net.retrieval_context import RetrievalContext
    from app.infrastructure.net.web_fetcher import WebFetcher

    retrieval_ctx = ctx.extras.get("retrieval_context")
    if retrieval_ctx is None:
        tier = "student_explore" if ctx.actor_role == "ward" else "adult_deep"
        retrieval_ctx = RetrievalContext(tier=tier)
        ctx.extras["retrieval_context"] = retrieval_ctx
    fetcher = ctx.extras.get("web_fetcher")
    if fetcher is None:
        fetcher = WebFetcher()
        ctx.extras["web_fetcher"] = fetcher
    return fetcher.fetch(
        ctx=retrieval_ctx,
        url=args.get("url"),
        source_ref=args.get("source_ref"),
        mode=args.get("mode", "full"),
        offset=args.get("offset", 0),
        limit=args.get("limit", 12000),
    )
