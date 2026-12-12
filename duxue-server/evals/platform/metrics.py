"""Task-level engineering cost and abstention honesty metrics."""

from __future__ import annotations

import json
import os
from typing import Any

# USD per 1,000,000 tokens (input, output). Override or extend via EVAL_MODEL_PRICING_JSON.
DEFAULT_MODEL_PRICING_USD_PER_M: dict[str, tuple[float, float]] = {
    "deepseek-v4-pro": (0.55, 2.19),
    "deepseek-v4.1-flash": (0.14, 0.28),
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
    "qwen3.8-flash": (0.05, 0.20),
    "qwen3.7-plus": (0.40, 1.20),
    "qwen3-vl-plus": (0.40, 1.20),
    "qwen-vl-max": (0.80, 2.40),
    "glm-5.2-fast-preview": (0.30, 1.20),
}

_ABSTENTION_VERIFICATION_STATUSES = frozenset({"partial_needs_review", "unverified_custom"})
_ABSTENTION_DELIVERY_GRADES = frozenset({"draft_needs_review", "fallback_only"})
_ABSTENTION_FAILURE_REASONS = frozenset({"problem_context_missing"})
_ABSTENTION_OUTCOMES = frozenset({"clarify", "unavailable", "fallback", "needs_manual_review"})


def load_pricing_table() -> dict[str, tuple[float, float]]:
    table = dict(DEFAULT_MODEL_PRICING_USD_PER_M)
    raw = os.environ.get("EVAL_MODEL_PRICING_JSON", "").strip()
    if raw:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            for model, rates in parsed.items():
                if isinstance(rates, (list, tuple)) and len(rates) == 2:
                    table[str(model)] = (float(rates[0]), float(rates[1]))
    return table


def _lookup_rate(model: str, table: dict[str, tuple[float, float]]) -> tuple[float, float] | None:
    if model in table:
        return table[model]
    # Prefix match for dated snapshots like qwen3.7-plus-2026-05-26
    for prefix, rates in sorted(table.items(), key=lambda kv: len(kv[0]), reverse=True):
        if model.startswith(prefix + "-"):
            return rates
    return None


def compute_task_cost_usd(
    checks: list[dict[str, Any]],
    *,
    pricing: dict[str, tuple[float, float]] | None = None,
) -> float | None:
    """Sum USD cost from recorded model events; return None if any event lacks known pricing or tokens."""
    table = pricing if pricing is not None else load_pricing_table()
    total = 0.0
    counted = 0
    for check in checks:
        for event in check.get("execution_summary") or ():
            if event.get("kind") != "model":
                continue
            model = str(event.get("model") or "").strip()
            tin = event.get("tokens_in")
            tout = event.get("tokens_out")
            if (
                not model
                or type(tin) not in (int, float)
                or type(tout) not in (int, float)
                or tin < 0
                or tout < 0
            ):
                return None
            rates = _lookup_rate(model, table)
            if rates is None:
                return None
            total += (tin * rates[0] + tout * rates[1]) / 1_000_000.0
            counted += 1
    if counted == 0:
        return None
    return round(total, 6)


def _is_abstained(observed: dict[str, Any]) -> bool:
    if not observed:
        return False
    if observed.get("verification_status") in _ABSTENTION_VERIFICATION_STATUSES:
        return True
    if observed.get("delivery_grade") in _ABSTENTION_DELIVERY_GRADES:
        return True
    if observed.get("failure_reason") in _ABSTENTION_FAILURE_REASONS:
        return True
    if observed.get("outcome") in _ABSTENTION_OUTCOMES:
        return True
    return bool(observed.get("needs_manual_review"))


def compute_abstention_metrics(
    item_metadata: dict[str, Any] | None,
    checks: list[dict[str, Any]],
) -> dict[str, float]:
    """Derive abstention_recall (A-class) or over_refusal_rate (B-class) when expected_abstention is declared."""
    expected = (item_metadata or {}).get("expected_abstention")
    if type(expected) is not bool:
        return {}
    executed = [c for c in checks if c.get("status") in ("pass", "fail") and isinstance(c.get("observed"), dict)]
    if not executed:
        return {}
    actual = _is_abstained(executed[-1]["observed"])
    if expected:
        return {"eval.abstention_recall": 1.0 if actual else 0.0}
    return {"eval.over_refusal_rate": 1.0 if actual else 0.0}
