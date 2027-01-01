"""Public learning search (Aliyun IQS provider) and its shared input constraints."""

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field
from typing_extensions import Required, TypedDict

from app.agent_runtime.tool_definition import tool
from app.application.agent_entry.role_policy import ADULT_ROLES

WARD_VIDEO_NOTICE = "学生端暂不支持搜索视频。可以请家长或老师在家长端或教师端搜索视频。我也可以用图文或互动演示继续讲解。"


def restricted_video_result() -> dict[str, Any]:
    return {"status": "restricted", "message": WARD_VIDEO_NOTICE, "results": []}


SearchQuery = Annotated[str, Field(min_length=1, max_length=200)]
SearchMode = Literal["web", "image", "video"]
LearningPurpose = Annotated[str, Field(min_length=1, max_length=180)]
TimeRange = Literal["any", "day", "week", "month", "year"]
DomainItem = Annotated[str, Field(min_length=3, max_length=120)]


class WebSearchArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    query: Required[SearchQuery]
    mode: Required[SearchMode]
    learning_purpose: Required[LearningPurpose]
    query_groups: Annotated[list[SearchQuery], Field(max_length=5)]
    allowed_domains: Annotated[list[DomainItem], Field(max_length=8)]
    blocked_domains: Annotated[list[DomainItem], Field(max_length=8)]
    time_range: TimeRange
    count: Annotated[int, Field(ge=1, le=10)]


@tool(
    "web.search",
    domain="infrastructure",
    description=(
        "只读联网检索公开网页资料（mode=web，支持多组关键词 query_groups、时效 time_range 与域名筛选）、"
        "实拍图片（mode=image）或仅成人可检索的教学/实操视频候选页（mode=video，未验证内容和可播放性，返回 video_ref、标题、来源域名与摘要）；"
        "每条网页/视频结果返回 source_ref，网页可交由 web.fetch 读取完整正文。"
    ),
    timeout_ms=15000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_web_search(args: WebSearchArgs, ctx) -> dict[str, Any]:
    if args.get("mode") == "video" and ctx.actor_role not in ADULT_ROLES:
        return restricted_video_result()
    searcher = ctx.extras.get("web_search")
    retrieval_ctx = ctx.extras.get("retrieval_context")
    if searcher is None:
        from app.infrastructure.ai.learning_search import LearningSearch

        searcher = LearningSearch(retrieval_context=retrieval_ctx)
        ctx.extras["web_search"] = searcher
    elif retrieval_ctx is not None and getattr(searcher, "retrieval_context", None) is None:
        searcher.retrieval_context = retrieval_ctx
    if args.get("mode") == "video":
        return searcher.search(args, adult_video=True)
    return searcher.search(args)
