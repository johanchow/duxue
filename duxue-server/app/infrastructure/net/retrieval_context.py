"""Shared thread-safe retrieval budget and per-turn source context."""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

RetrievalTier = Literal["quick_check", "student_explore", "adult_standard", "adult_deep"]


@dataclass(frozen=True)
class TierLimits:
    search_requests: int
    fetch_requests: int
    ocr_pages: int
    budget_seconds: float
    max_steps: int


TIER_LIMITS: dict[RetrievalTier, TierLimits] = {
    "quick_check": TierLimits(
        search_requests=2, fetch_requests=0, ocr_pages=0, budget_seconds=8.0, max_steps=8
    ),
    "student_explore": TierLimits(
        search_requests=6, fetch_requests=2, ocr_pages=0, budget_seconds=15.0, max_steps=10
    ),
    "adult_standard": TierLimits(
        search_requests=10, fetch_requests=4, ocr_pages=2, budget_seconds=30.0, max_steps=14
    ),
    "adult_deep": TierLimits(
        search_requests=15, fetch_requests=8, ocr_pages=8, budget_seconds=75.0, max_steps=22
    ),
}


def normalize_url(url: str) -> str:
    """Normalize URL for stable deduplication while preserving meaningful query params."""
    parts = urlsplit(url.strip())
    scheme = "https" if parts.scheme in ("http", "https") else parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def make_source_ref(url: str) -> str:
    return "src_" + hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:10]


class RetrievalBudget:
    """Thread-safe 3-counter hard budget + wall-clock deadline."""

    def __init__(
        self,
        tier: RetrievalTier = "adult_deep",
        *,
        search_requests: int | None = None,
        fetch_requests: int | None = None,
        ocr_pages: int | None = None,
        budget_seconds: float | None = None,
    ) -> None:
        limits = TIER_LIMITS[tier]
        self.tier: RetrievalTier = tier
        self.max_search = limits.search_requests if search_requests is None else search_requests
        self.max_fetch = limits.fetch_requests if fetch_requests is None else fetch_requests
        self.max_ocr = limits.ocr_pages if ocr_pages is None else ocr_pages
        self.budget_seconds = limits.budget_seconds if budget_seconds is None else budget_seconds
        self.max_steps = limits.max_steps
        self._lock = threading.Lock()
        self._search_used = 0
        self._fetch_used = 0
        self._ocr_used = 0
        self._started_at: float | None = None

    def _ensure_started(self) -> float:
        now = time.monotonic()
        if self._started_at is None:
            self._started_at = now
        return now

    def remaining_seconds(self) -> float:
        with self._lock:
            if self._started_at is None:
                return self.budget_seconds
            return max(0.0, self.budget_seconds - (time.monotonic() - self._started_at))

    def consume_search(self, count: int = 1) -> int:
        """Consume up to `count` search requests; return the actually granted number."""
        if count <= 0:
            return 0
        with self._lock:
            now = self._ensure_started()
            if (now - self._started_at) >= self.budget_seconds:
                return 0
            available = max(0, self.max_search - self._search_used)
            granted = min(count, available)
            self._search_used += granted
            return granted

    def consume_fetch(self, count: int = 1) -> bool:
        if count <= 0:
            return True
        with self._lock:
            now = self._ensure_started()
            if (now - self._started_at) >= self.budget_seconds:
                return False
            if self._fetch_used + count > self.max_fetch:
                return False
            self._fetch_used += count
            return True

    def consume_ocr(self, pages: int = 1) -> bool:
        if pages <= 0:
            return True
        with self._lock:
            now = self._ensure_started()
            if (now - self._started_at) >= self.budget_seconds:
                return False
            if self._ocr_used + pages > self.max_ocr:
                return False
            self._ocr_used += pages
            return True

    @property
    def search_remaining(self) -> int:
        with self._lock:
            return max(0, self.max_search - self._search_used)

    @property
    def fetch_remaining(self) -> int:
        with self._lock:
            return max(0, self.max_fetch - self._fetch_used)

    @property
    def ocr_remaining(self) -> int:
        with self._lock:
            return max(0, self.max_ocr - self._ocr_used)

    @property
    def search_used(self) -> int:
        with self._lock:
            return self._search_used

    @property
    def fetch_used(self) -> int:
        with self._lock:
            return self._fetch_used

    def has_read_budget(self) -> bool:
        return self.remaining_seconds() > 0.2 and (
            self.search_remaining > 0 or self.fetch_remaining > 0
        )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "tier": self.tier,
                "search_used": self._search_used,
                "search_remaining": max(0, self.max_search - self._search_used),
                "fetch_used": self._fetch_used,
                "fetch_remaining": max(0, self.max_fetch - self._fetch_used),
                "ocr_used": self._ocr_used,
                "ocr_remaining": max(0, self.max_ocr - self._ocr_used),
                "remaining_seconds": round(
                    self.budget_seconds
                    if self._started_at is None
                    else max(0.0, self.budget_seconds - (time.monotonic() - self._started_at)),
                    2,
                ),
            }


@dataclass
class SourceRecord:
    source_ref: str
    url: str
    title: str
    published_time: str | None = None
    content_type: str = "html"
    extractability: str = "partial_or_preview"
    reason_code: str | None = None
    content: str = ""
    total_chars: int = 0
    outbound_links: list[dict[str, str]] = field(default_factory=list)
    page_meta: dict[str, Any] | None = None
    content_hash: str | None = None
    fetched: bool = False


class RetrievalContext:
    """Per-turn / per-run shared retrieval state (budget + source cache + citations)."""

    def __init__(self, tier: RetrievalTier = "adult_deep", *, budget: RetrievalBudget | None = None) -> None:
        self.tier: RetrievalTier = tier
        self.budget: RetrievalBudget = budget or RetrievalBudget(tier)
        self._lock = threading.Lock()
        self._sources: dict[str, SourceRecord] = {}
        self._url_to_ref: dict[str, str] = {}

    def register_search_hit(
        self,
        *,
        url: str,
        title: str,
        published_time: str | None = None,
        excerpt: str = "",
    ) -> SourceRecord:
        norm = normalize_url(url)
        ref = make_source_ref(norm)
        with self._lock:
            existing = self._sources.get(ref)
            if existing is not None:
                if title and not existing.title:
                    existing.title = title
                if published_time and not existing.published_time:
                    existing.published_time = published_time
                if excerpt and not existing.fetched and len(excerpt) > len(existing.content):
                    existing.content = excerpt
                    existing.total_chars = len(excerpt)
                return existing
            record = SourceRecord(
                source_ref=ref,
                url=url,
                title=title,
                published_time=published_time,
                content=excerpt,
                total_chars=len(excerpt),
                extractability="partial_or_preview",
                fetched=False,
            )
            self._sources[ref] = record
            self._url_to_ref[norm] = ref
            return record

    def store_fetched(self, record: SourceRecord) -> SourceRecord:
        norm = normalize_url(record.url)
        with self._lock:
            self._sources[record.source_ref] = record
            self._url_to_ref[norm] = record.source_ref
            return record

    def get_by_ref(self, source_ref: str) -> SourceRecord | None:
        with self._lock:
            return self._sources.get(source_ref)

    def get_by_url(self, url: str) -> SourceRecord | None:
        norm = normalize_url(url)
        with self._lock:
            ref = self._url_to_ref.get(norm)
            return self._sources.get(ref) if ref else None

    def all_sources(self) -> list[SourceRecord]:
        with self._lock:
            return list(self._sources.values())

    def resolve_citations(self, refs: list[str]) -> list[dict[str, Any]]:
        """Bind model-emitted source_refs back to verified server-owned URLs."""
        resolved: list[dict[str, Any]] = []
        seen: set[str] = set()
        with self._lock:
            for ref in refs:
                if not isinstance(ref, str) or ref in seen:
                    continue
                rec = self._sources.get(ref)
                if rec is None:
                    continue
                seen.add(ref)
                resolved.append(
                    {
                        "source_ref": rec.source_ref,
                        "url": rec.url,
                        "title": rec.title,
                        "published_time": rec.published_time,
                        "extractability": rec.extractability,
                    }
                )
        return resolved

    def assemble_downstream_sources(self, *, max_total_chars: int = 18000) -> list[dict[str, Any]]:
        """Pack fetched/high-value excerpts for downstream lesson_pack / courseware builders."""
        with self._lock:
            ordered = sorted(
                self._sources.values(),
                key=lambda r: (r.fetched, r.extractability == "full_text", r.total_chars),
                reverse=True,
            )
        bundle: list[dict[str, Any]] = []
        used = 0
        for rec in ordered:
            if not rec.content or used >= max_total_chars:
                continue
            budget_left = max_total_chars - used
            snippet = rec.content[: min(budget_left, 6000)]
            used += len(snippet)
            bundle.append(
                {
                    "source_ref": rec.source_ref,
                    "url": rec.url,
                    "title": rec.title,
                    "published_time": rec.published_time,
                    "extractability": rec.extractability,
                    "content": snippet,
                }
            )
        return bundle
