"""Short-TTL cache for verified mentor solving baselines across API and Celery workers.

Avoids repeating expensive dual-route ProblemSolving when a guardian follows an
explain turn with interactive courseware generation (or retries the same prompt).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from typing import Any, Sequence

from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
from app.infrastructure.persistence.mentor_courseware_store import _resolve_redis_url

logger = logging.getLogger(__name__)

BASELINE_CACHE_TTL_SECONDS = 30 * 60
_MAX_IN_MEMORY_ENTRIES = 64
_KEY_PREFIX = "mentor_baseline_cache:"

_lock = threading.Lock()
_memory_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_redis_client: Any = None
_redis_key_prefix: str = ""
_redis_initialized = False


def _get_redis():
    global _redis_client, _redis_key_prefix, _redis_initialized
    if _redis_initialized:
        return _redis_client
    with _lock:
        if _redis_initialized:
            return _redis_client
        url = _resolve_redis_url()
        if url:
            try:
                import redis  # type: ignore[import-untyped]

                client = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
                client.ping()
                from app.bootstrap.settings import settings

                _redis_key_prefix = settings.redis_key_prefix
                _redis_client = client
            except Exception:
                _redis_client = None
                _redis_key_prefix = ""
        _redis_initialized = True
        return _redis_client


def _prompt_key(owner, prompt_text):
    return _redis_key_prefix + _KEY_PREFIX + "invalid:" + hashlib.sha256(f"{owner}/{prompt_text.strip()}".encode()).hexdigest()


def invalidate_prompt(owner, prompt_text):
    # A short tombstone also covers image variants and worker-local memory.
    client = _get_redis()
    key = _prompt_key(owner, prompt_text)
    with _lock:
        if len(_memory_cache) >= _MAX_IN_MEMORY_ENTRIES:
            _memory_cache.pop(min(_memory_cache, key=lambda k: _memory_cache[k][0]))
        _memory_cache[key] = (time.monotonic() + BASELINE_CACHE_TTL_SECONDS, {})
    if client is not None:
        try:
            client.set(key, "1", ex=BASELINE_CACHE_TTL_SECONDS)
        except Exception:
            logger.warning("mentor cache invalidation unavailable")


def baseline_cache_key(*, owner: str, prompt_text: str, images: Sequence[str | bytes]) -> str:
    from app.agent_specs.solver_version import current_solver_version
    h = hashlib.sha256(current_solver_version().encode() + b"\0")
    h.update(str(owner).encode() + b"\0")
    h.update((prompt_text or "").strip().encode("utf-8"))
    for img in images:
        h.update(b"\x00")
        raw = img.encode("utf-8") if isinstance(img, str) else bytes(img)
        h.update(hashlib.sha256(raw).digest())
    return h.hexdigest()


def build_baseline_from_solution(*, prompt_text: str, verified: Any) -> VerificationBaseline:
    approaches = [
        a.to_dict() if hasattr(a, "to_dict") else dict(a)
        for a in (verified.approaches or [])
    ]
    raw_answers = verified.final_answers
    if isinstance(raw_answers, dict):
        final_answers = [
            f"{k}: {v}" if len(raw_answers) > 1 else str(v)
            for k, v in raw_answers.items()
        ]
    else:
        final_answers = [str(a) for a in (raw_answers or [])]
    summary = (
        "；".join(final_answers)
        if final_answers
        else (verified.stem.raw_text[:200] if verified.stem else prompt_text[:200])
    )
    stem = getattr(verified, "stem", None)
    confidence = verified.confidence if verified.confidence in {"high", "medium", "low"} else "low"
    scoring_points = getattr(verified, "scoring_points", None) or []
    missing_problem_context = bool(
        stem is not None
        and getattr(stem, "needs_student_confirmation", False)
        and not getattr(stem, "subproblems", None)
        and (not final_answers or (confidence == "low" and not scoring_points))
    )
    return VerificationBaseline.create(
        confidence=confidence,
        summary_answer=summary,
        stem_text=stem.raw_text if stem else prompt_text,
        subject=stem.subject if stem else "general",
        approaches=approaches,
        final_answers=final_answers,
        missing_problem_context=missing_problem_context,
    )


def get_cached_baseline(*, owner: str, prompt_text: str, images: Sequence[str | bytes]) -> VerificationBaseline | None:
    digest = baseline_cache_key(owner=owner, prompt_text=prompt_text, images=images)
    client = _get_redis()
    if client is not None:
        try:
            if client.get(_prompt_key(owner, prompt_text)):
                return None
            raw = client.get(_redis_key_prefix + _KEY_PREFIX + digest)
            if raw:
                return VerificationBaseline.from_dict(json.loads(raw))
        except Exception:
            logger.debug("Redis mentor baseline cache read failed", exc_info=True)
    now = time.monotonic()
    with _lock:
        if _memory_cache.get(_prompt_key(owner, prompt_text), (0,))[0] > now:
            return None
        entry = _memory_cache.get(digest)
        if entry is None or entry[0] <= now:
            _memory_cache.pop(digest, None)
            return None
        return VerificationBaseline.from_dict(entry[1])


def put_cached_baseline(
    *,
    owner: str,
    prompt_text: str,
    images: Sequence[str | bytes],
    baseline: VerificationBaseline,
    ttl_seconds: int = BASELINE_CACHE_TTL_SECONDS,
) -> None:
    if baseline.confidence != "high" or baseline.missing_problem_context:
        return
    digest = baseline_cache_key(owner=owner, prompt_text=prompt_text, images=images)
    payload = baseline.to_dict()
    client = _get_redis()
    if client is not None:
        try:
            client.set(_redis_key_prefix + _KEY_PREFIX + digest, json.dumps(payload, ensure_ascii=False), ex=ttl_seconds)
        except Exception:
            logger.debug("Redis mentor baseline cache write failed", exc_info=True)
    now = time.monotonic()
    with _lock:
        expired = [k for k, (exp, _) in _memory_cache.items() if exp <= now]
        for k in expired:
            _memory_cache.pop(k, None)
        if len(_memory_cache) >= _MAX_IN_MEMORY_ENTRIES:
            oldest = min(_memory_cache.items(), key=lambda item: item[1][0])[0]
            _memory_cache.pop(oldest, None)
        _memory_cache[digest] = (now + ttl_seconds, payload)


def clear_memory_baseline_cache() -> None:
    with _lock:
        _memory_cache.clear()
