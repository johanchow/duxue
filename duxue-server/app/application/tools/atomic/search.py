"""Public learning search and its shared input constraints."""

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field
from typing_extensions import Required, TypedDict

from app.agent_runtime.tool_definition import tool

SearchQuery = Annotated[str, Field(min_length=1, max_length=200)]
SearchMode = Literal["web", "image"]
LearningPurpose = Annotated[str, Field(min_length=1, max_length=180)]


class WebSearchArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    query: Required[SearchQuery]
    mode: Required[SearchMode]
    learning_purpose: Required[LearningPurpose]
    count: Annotated[int, Field(ge=1, le=10)]


@tool(
    "web.search",
    domain="infrastructure",
    description="只读联网检索网页资料（mode=web）或实拍图片（mode=image）；检索到的图片会直接内联展示在对话中，无需创建创作资源。",
    timeout_ms=8000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_web_search(args: WebSearchArgs, ctx) -> dict[str, Any]:
    searcher = ctx.extras.get("web_search")
    if searcher is None:
        from app.infrastructure.ai.learning_search import LearningSearch

        searcher = LearningSearch()
        ctx.extras["web_search"] = searcher
    return searcher.search(args)
