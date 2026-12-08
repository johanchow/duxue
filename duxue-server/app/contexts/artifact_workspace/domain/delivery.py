"""ArtifactWorkspace Domain value objects for delivery quality & failure honesty.

Pure domain module: zero dependencies on ORM, HTTP, Redis, Celery, or AI runtimes.
"""

from __future__ import annotations

from typing import Literal

DeliveryGrade = Literal["verified", "draft_needs_review", "fallback_only"]
DELIVERY_GRADES: frozenset[str] = frozenset(
    {"verified", "draft_needs_review", "fallback_only"}
)

ReviewWarningCode = Literal[
    "html_sandbox_failed",
    "pedagogical_review_failed",
    "delivery_review_warning",
    "partial_media_dropped",
    "review_unavailable",
    "budget_reached_with_draft",
]
REVIEW_WARNING_CODES: frozenset[str] = frozenset(
    {
        "html_sandbox_failed",
        "pedagogical_review_failed",
        "delivery_review_warning",
        "partial_media_dropped",
        "review_unavailable",
        "budget_reached_with_draft",
    }
)

ProductionFailureReason = Literal[
    "output_safety_blocked",
    "problem_context_missing",
    "output_length_truncated",
    "model_timeout",
    "model_output_invalid",
    "production_failed",
]
PRODUCTION_FAILURE_REASONS: frozenset[str] = frozenset(
    {
        "output_safety_blocked",
        "problem_context_missing",
        "output_length_truncated",
        "model_timeout",
        "model_output_invalid",
        "production_failed",
    }
)
