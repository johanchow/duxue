"""Bounded native function calls. Only independent reads can use this path."""

from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import dataclass, replace
from typing import Any

from app.agent_runtime.primitives import ToolResult

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="agent-read")
MAX_CALLS = 24


@dataclass(frozen=True)
class ReadCall:
    id: str
    tool_id: str
    arguments: dict[str, Any]


def execute_reads(calls, *, executor, ctx, policy, active_tools, timeout):
    """Preserve call order and partial results. A session never crosses threads."""
    if not 0 < len(calls) <= MAX_CALLS or len({c.id for c in calls}) != len(calls):
        raise ValueError("invalid native batch size or duplicate call id")
    if ctx.db is not None:
        raise ValueError("parallel read context must be detached")

    def invoke(call):
        spec = executor.registry.get_spec(call.tool_id)
        if (
            not spec
            or spec.access != "read"
            or call.tool_id not in {"image.inspect_crop", "math.compute", "web.search", "web.fetch"}
        ):
            return ToolResult(call.tool_id, "denied", error_code="tool_not_permitted")
        child_extras = {"source_images": ctx.extras.get("source_images", ())}
        for shared_key in ("retrieval_context", "web_search", "web_fetcher"):
            if shared_key in ctx.extras:
                child_extras[shared_key] = ctx.extras[shared_key]
        child = replace(ctx, extras=child_extras)
        return executor.execute(
            tool_id=call.tool_id,
            args=call.arguments,
            ctx=child,
            policy=policy,
            active_tools=active_tools,
        )

    jobs = [_pool.submit(copy_context().run, invoke, call) for call in calls]
    done, pending = wait(jobs, timeout=timeout)
    for job in pending:
        job.cancel()
    results = []
    for call, job in zip(calls, jobs):
        if job not in done:
            result = ToolResult(call.tool_id, "tool_error", error_code="tool_timeout")
        elif job.exception():
            result = ToolResult(
                call.tool_id, "tool_error", error_code="execution_failed"
            )
        else:
            result = job.result()
        results.append(replace(result, data={**result.data, "call_id": call.id}))
    return results
