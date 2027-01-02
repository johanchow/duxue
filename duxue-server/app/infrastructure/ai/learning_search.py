"""Bounded, turn-local retrieval backed by pluggable Aliyun IQS SearchProvider."""
from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import re
import socket
import time
from typing import Any

import httpx
from jsonschema import Draft202012Validator
from PIL import Image, ImageOps

from app.application.tools.atomic.search import (
    handle_web_search,
    restricted_video_result,
)
from app.infrastructure.ai.video_metadata import (
    VideoProbeResult,
    probe_video_batch,
)
from app.bootstrap.settings import settings
from app.infrastructure.net.retrieval_context import (
    RetrievalContext,
    normalize_url,
)

_TIME_RANGE_MAP = {
    "any": "NoLimit",
    "day": "OneDay",
    "week": "OneWeek",
    "month": "OneMonth",
    "year": "OneYear",
}

# Match only known video-detail URL formats. This does not verify playback or content.
_VIDEO_PAGES = {
    "tv.cctv.com": re.compile(r"/[0-9]{4}/[0-9]{2}/[0-9]{2}/VIDE[A-Za-z0-9]+[.]shtml"),
    "www.bilibili.com": re.compile(r"/video/(?:BV[A-Za-z0-9]{10}|av[0-9]+)/?"),
}


def _video_hosts(allowed: list[str] | None, blocked: list[str] | None) -> list[str]:
    def matches(host: str, domains: list[str]) -> bool:
        normalized = (item.strip().lower() for item in domains)
        return any(host == domain or host.endswith("." + domain) for domain in normalized)

    return [
        host for host in _VIDEO_PAGES
        if (not allowed or matches(host, allowed))
        and not matches(host, blocked or [])
    ]


_SEARCH_INPUT_SCHEMA = handle_web_search.tool_spec["input_schema"]


async def _fetch(mode: str, params: dict[str, Any], token: str) -> list[dict[str, Any]]:
    async with httpx.AsyncClient() as client:
        endpoint = "multimodal" if mode == "image" else "unified"
        response = await client.post(
            f"https://cloud-iqs.aliyuncs.com/search/{endpoint}",
            json=params,
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        body = response.json()
        field = "imageItems" if mode == "image" else "pageItems"
        if not isinstance(body, dict) or not isinstance(body.get(field), list):
            raise httpx.DecodingError("missing IQS results", request=response.request)
        return body[field]


def _https_url(value: Any) -> httpx.URL | None:
    if not isinstance(value, str) or len(value) > 8192:
        return None
    try:
        url = httpx.URL(value)
        if url.scheme in {"http", "https"} and url.host and not url.userinfo and url.port is None:
            return url.copy_with(scheme="https")
    except httpx.InvalidURL:
        pass
    return None


async def _download_image(url: str) -> bytearray:
    # Connect to the validated IP, keeping the original host for TLS and HTTP.
    # Each redirect gets its own client and DNS check.
    for _ in range(3):
        target = _https_url(url)
        if target is None:
            raise ValueError("invalid image URL")
        host = target.raw_host.decode("ascii")
        addresses = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(row[4][0]) for row in addresses]
        if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
            raise ValueError("non-public image destination")
        async with httpx.AsyncClient(trust_env=False) as client, client.stream(
            "GET",
            target.copy_with(host=str(ips[0])),
            headers={"Host": target.netloc.decode("ascii")},
            extensions={"sni_hostname": host},
        ) as response:
            if response.has_redirect_location:
                url = str(target.join(response.headers["location"]))
                continue
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 8 * 1024 * 1024:
                    raise ValueError("oversized image file")
            return data
    raise ValueError("too many image redirects")


async def _thumbnail(url: str) -> bytes:
    data = await _download_image(url)
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("oversized image")
        image.thumbnail((640, 640))
        output = io.BytesIO()
        ImageOps.exif_transpose(image).convert("RGB").save(output, format="JPEG", quality=82)
        return output.getvalue()


def _build_iqs_params(
    *,
    query: str,
    mode: str,
    count: int,
    engine_type: str,
    time_range: str | None = None,
    allowed_domains: list[str] | None = None,
    blocked_domains: list[str] | None = None,
    rich_contents: bool = True,
) -> dict[str, Any]:
    adv: dict[str, Any] = {"numResults": str(count)}
    if allowed_domains:
        adv["includeSites"] = ",".join(d.strip() for d in allowed_domains if d.strip())
    elif blocked_domains:
        adv["excludeSites"] = ",".join(d.strip() for d in blocked_domains if d.strip())
    params: dict[str, Any] = {
        "query": query,
        "advancedParams": adv,
        "engineType": "MultimodalSpeed" if mode == "image" else engine_type,
    }
    if mode in {"web", "video"}:
        if time_range and time_range in _TIME_RANGE_MAP:
            params["timeRange"] = _TIME_RANGE_MAP[time_range]
        if rich_contents and mode == "web":
            params["contents"] = {
                "mainText": True,
                "markdownText": True,
                "summary": False,
                "rerankScore": True,
            }
    return params


class LearningSearch:
    """Unified search gateway supporting both sync quick_check and deep multi-query fan-out."""

    def __init__(
        self,
        *,
        retrieval_context: RetrievalContext | None = None,
        engine_type: str | None = None,
    ) -> None:
        self.retrieval_context = retrieval_context
        self._engine_type_override = engine_type
        self.deadline: float | None = None
        self.image_requested = False
        self.calls = 0
        self.search_seconds = 0.0
        self.exclude_review_time = False
        self.photos: dict[str, tuple[str, str, str]] = {}
        self.photo_groups: dict[str, list[str]] = {}
        self.videos: dict[str, tuple[str, str, str]] = {}
        self.video_metas: dict[str, dict[str, Any]] = {}
        self.cached: dict[str, tuple[str, str, bytes]] = {}
        self.failed_photos: set[str] = set()

    def _effective_engine(self) -> str:
        if self._engine_type_override:
            return self._engine_type_override
        if self.retrieval_context is not None and self.retrieval_context.tier in (
            "adult_deep",
            "adult_standard",
        ):
            return "CNAuto"
        return "LiteAdvanced"

    def _excerpt_limit(self) -> int:
        if self.retrieval_context is not None and self.retrieval_context.tier in (
            "adult_deep",
            "adult_standard",
        ):
            return 1400
        return 450

    def search(self, args: dict[str, Any], *, adult_video: bool = False) -> dict[str, Any]:
        if not Draft202012Validator(_SEARCH_INPUT_SCHEMA).is_valid(args):
            return {"status": "invalid_request"}
        if not args["query"].strip() or not args["learning_purpose"].strip():
            return {"status": "invalid_request"}
        allowed_domains = args.get("allowed_domains")
        blocked_domains = args.get("blocked_domains")
        if allowed_domains and blocked_domains:
            return {"status": "invalid_request"}

        mode = args["mode"]
        if mode == "video" and not adult_video:
            return restricted_video_result()
        self.image_requested |= mode == "image"
        if not settings.iqs_api_key:
            return {"status": "unavailable"}

        effective_allowed_domains = allowed_domains

        raw_groups = [q.strip() for q in (args.get("query_groups") or ()) if isinstance(q, str) and q.strip()]
        queries = raw_groups if (raw_groups and mode in {"web", "video"}) else [args["query"].strip()]
        # Deduplicate queries preserving order
        dedup_queries: list[str] = []
        for q in queries:
            if q not in dedup_queries:
                dedup_queries.append(q)
        queries = dedup_queries[:5]

        now = time.monotonic()
        if self.retrieval_context is not None:
            granted = self.retrieval_context.budget.consume_search(len(queries))
            if granted <= 0:
                return {"status": "budget_exhausted", "budget": self.retrieval_context.budget.snapshot()}
            queries = queries[:granted]
            remaining = max(0.5, min(14.0, self.retrieval_context.budget.remaining_seconds()))
        else:
            if self.deadline is None:
                self.deadline = now + settings.search_budget_ms / 1000
            remaining = self.deadline - now
            if self.exclude_review_time:
                remaining = settings.search_budget_ms / 1000 - self.search_seconds
            if self.calls >= 2 or remaining <= 0 or (self.calls and remaining < 0.1):
                return {"status": "budget_exhausted"}
            queries = queries[:1]

        self.calls += len(queries)
        count = int(args.get("count", 5 if self.retrieval_context else 3))
        per_query_count = max(count, 6) if (self.retrieval_context and mode == "web") else count
        engine_type = self._effective_engine()
        rich_contents = self.retrieval_context is not None and mode == "web"
        time_range = args.get("time_range")

        async def _run_batch(domains: list[str] | None) -> tuple[list[list[dict[str, Any]]], bool]:
            tasks = [
                _fetch(
                    mode,
                    _build_iqs_params(
                        query=q,
                        mode=mode,
                        count=per_query_count,
                        engine_type=engine_type,
                        time_range=time_range,
                        allowed_domains=domains,
                        blocked_domains=blocked_domains,
                        rich_contents=rich_contents,
                    ),
                    settings.iqs_api_key,
                )
                for q in queries
            ]
            if len(tasks) == 1:
                return [await tasks[0]], False
            results = await asyncio.gather(*tasks, return_exceptions=True)
            rows_list: list[list[dict[str, Any]]] = []
            had_error = False
            for r in results:
                if isinstance(r, BaseException):
                    had_error = True
                else:
                    rows_list.append(r)
            return rows_list, had_error

        try:
            row_batches, had_partial_error = asyncio.run(
                asyncio.wait_for(_run_batch(effective_allowed_domains), remaining)
            )
        except (TimeoutError, httpx.TimeoutException):
            return {"status": "timeout"}
        except (httpx.HTTPError, ValueError):
            return {"status": "unavailable"}
        finally:
            self.search_seconds += time.monotonic() - now

        if not row_batches:
            return {"status": "unavailable"}

        excerpt_limit = self._excerpt_limit()
        merged: dict[str, dict[str, Any]] = {}
        hit_counts: dict[str, int] = {}
        scores: dict[str, float] = {}

        for batch in row_batches:
            for row in batch[:per_query_count]:
                if not isinstance(row, dict):
                    continue
                page = _https_url(row.get("hostPageUrl" if mode == "image" else "link"))
                title = str(row.get("title") or "")[:250]
                if not page or len(str(page)) > 2048 or not title:
                    continue
                if mode == "video":
                    host_l = page.host.lower()
                    if allowed_domains and not any(
                        host_l == d.strip().lower() or host_l.endswith("." + d.strip().lower())
                        for d in allowed_domains
                        if d.strip()
                    ):
                        continue
                    if blocked_domains and any(
                        host_l == d.strip().lower() or host_l.endswith("." + d.strip().lower())
                        for d in blocked_domains
                        if d.strip()
                    ):
                        continue
                    # Strip tracking parameters on Bilibili while preserving multi-part ?p=.
                    if host_l == "www.bilibili.com":
                        part = page.params.get("p", "")
                        page = httpx.URL(scheme="https", host=page.host, path=page.path)
                        if re.fullmatch(r"[1-9][0-9]{0,4}", part):
                            page = page.copy_set_param("p", part)
                source = str(page)
                norm = normalize_url(source)
                rich_text = str(row.get("markdownText") or row.get("mainText") or row.get("snippet") or "")
                excerpt = rich_text[:excerpt_limit]
                pub = str(row.get("publishedTime") or row.get("publishedDate") or "")[:64] or None
                score = float(row.get("rerankScore") or 0.0)

                item: dict[str, Any] = {"title": title, "source": source, "excerpt": excerpt}
                if pub:
                    item["published_time"] = pub
                if mode == "image":
                    image = _https_url(row.get("imageUrl"))
                    if image is None:
                        continue
                    url = str(image)
                    ref = hashlib.sha256((source + url).encode()).hexdigest()[:24]
                    self.photos[ref] = (url, source, title)
                    item["photo_ref"] = ref
                else:
                    if mode == "video":
                        domain = page.host
                        vref = hashlib.sha256(source.encode()).hexdigest()[:24]
                        item["video_ref"] = vref
                        item["source_domain"] = domain
                        item["media_type"] = "video"
                    if self.retrieval_context is not None:
                        rec = self.retrieval_context.register_search_hit(
                            url=source, title=title, published_time=pub, excerpt=rich_text[:8000]
                        )
                        item["source_ref"] = rec.source_ref
                        if mode == "web" and len(rich_text) >= 1200:
                            item["has_rich_text"] = True

                hit_counts[norm] = hit_counts.get(norm, 0) + 1
                prev = merged.get(norm)
                if prev is None or len(item["excerpt"]) > len(prev["excerpt"]):
                    merged[norm] = item
                scores[norm] = max(scores.get(norm, 0.0), score)

        ranked_keys = sorted(
            merged.keys(),
            key=lambda k: (
                hit_counts[k],
                round(scores[k], 3),
                len(merged[k]["excerpt"]),
            ),
            reverse=True,
        )
        matches = [merged[k] for k in ranked_keys[:count]]
        if mode == "video" and matches:
            probes: dict[str, VideoProbeResult] = {}
            try:
                probes = asyncio.run(
                    asyncio.wait_for(
                        probe_video_batch([item["source"] for item in matches]),
                        timeout=3.5,
                    )
                )
            except Exception:
                probes = {}
            verified_matches: list[dict[str, Any]] = []
            for item in matches:
                probe = probes.get(item["source"])
                if probe is None or not probe.reachable or not probe.is_video:
                    continue
                if probe.embed_url:
                    item["embed_url"] = probe.embed_url
                item["playable_inline"] = bool(probe.playable_inline and probe.embed_url)
                if probe.site_name:
                    item["source_site"] = probe.site_name
                self.videos[item["video_ref"]] = (item["source"], item["title"], item["source_domain"])
                self.video_metas[item["video_ref"]] = {
                    "url": item["source"],
                    "title": item["title"],
                    "domain": item["source_domain"],
                    "embed_url": item.get("embed_url"),
                    "playable_inline": bool(item["playable_inline"]),
                    "source_site": item.get("source_site"),
                }
                verified_matches.append(item)
            matches = verified_matches
        if mode == "image":
            refs = [item["photo_ref"] for item in matches]
            self.photo_groups.update((ref, refs) for ref in refs)
        status = "partial" if (had_partial_error and matches) else ("found" if matches else "no_match")
        result: dict[str, Any] = {"status": status, "results": matches}
        if self.retrieval_context is not None:
            result["budget"] = self.retrieval_context.budget.snapshot()
        return result

    def photo(self, ref: str) -> tuple[str, str, bytes]:
        if not isinstance(ref, str) or ref not in self.photos:
            raise ValueError("unknown photo_ref")
        if ref in self.failed_photos:
            raise ValueError("thumbnail unavailable")
        if ref not in self.cached:
            url, source, title = self.photos[ref]
            try:
                data = asyncio.run(asyncio.wait_for(_thumbnail(url), timeout=2.5))
            except (
                TimeoutError,
                httpx.HTTPError,
                httpx.InvalidURL,
                Image.DecompressionBombError,
                OSError,
                ValueError,
            ) as error:
                self.failed_photos.add(ref)
                raise ValueError("thumbnail unavailable") from error
            self.cached[ref] = (source, title, data)
        return self.cached[ref]

    def video(self, ref: str) -> tuple[str, str, str]:
        if not isinstance(ref, str) or ref not in self.videos:
            raise ValueError("unknown video_ref")
        return self.videos[ref]

    def video_meta(self, ref: str) -> dict[str, Any]:
        if not isinstance(ref, str) or ref not in self.videos:
            raise ValueError("unknown video_ref")
        if ref in self.video_metas:
            return dict(self.video_metas[ref])
        url, title, domain = self.videos[ref]
        return {"url": url, "title": title, "domain": domain, "playable_inline": False}
