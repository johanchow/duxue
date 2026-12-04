"""Unified problem classification taxonomy and verification routing policy.

Pure domain module (zero ORM/HTTP/LLM dependencies) shared across ProblemSolving,
Tutoring, ArtifactWorkspace (lesson packs & worksheet grading), and Evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

DifficultyTier = Literal["T0", "T1", "T2", "T3"]
VerifiabilityKind = Literal["deterministic", "objective_semantic", "open_rubric"]
QuestionForm = Literal[
    "calculation",
    "choice",
    "fill_blank",
    "problem_solving",
    "reading_writing",
    "activity",
]
VerificationRoute = Literal[
    "skip_open",
    "deterministic_only",
    "single_route_t1",
    "dual_route_t2",
]
AnswerComparisonMode = Literal[
    "deterministic_only",
    "deterministic_then_semantic",
    "rubric_only",
]

VALID_VERIFIABILITY: frozenset[str] = frozenset(
    {"deterministic", "objective_semantic", "open_rubric"}
)
VALID_QUESTION_FORMS: frozenset[str] = frozenset(
    {
        "calculation",
        "choice",
        "fill_blank",
        "problem_solving",
        "reading_writing",
        "activity",
    }
)
VALID_TIERS: frozenset[str] = frozenset({"T0", "T1", "T2", "T3"})

# Pure arithmetic expression (digits, operators, parentheses, fractions, optional trailing '=')
_PURE_ARITH_RE = re.compile(
    r"^[\s0-9.,+\-*/×÷xX()（）=＝\[\]\{\}]+$"
)
_HAS_OPERATOR_RE = re.compile(r"[+\-*/×÷xX]")
_HAS_DIGIT_RE = re.compile(r"\d")

# Classroom hands-on activities or open-ended non-numeric prompts that have no unique
# single numeric ground truth and must not be forced through T2 symbolic solving.
_OPEN_ACTIVITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(折一折|涂出|涂色|画一画|摆一摆|同桌|同伴|说给.*听|小组讨论|动手操作)"),
    re.compile(r"(写一篇|作文|日记|读后感|续写|仿写|自由发挥)"),
)
_EXPLICIT_COMPUTE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(计算|求它的|求这|求平均|解方程|等于多少|是多少|周长|面积|体积|几分之几|通分|改正|平均每人)"),
)


def normalize_arithmetic_expression(text: str) -> str:
    """Normalize common elementary/K12 multiplication & division symbols for the math engine."""
    expr = text.strip()
    if expr.endswith(("=", "＝")):
        expr = expr[:-1].strip()
    expr = expr.replace("×", "*").replace("÷", "/").replace("−", "-")
    expr = expr.replace("（", "(").replace("）", ")")
    # Replace 'x'/'X' used as multiplication sign between numbers/parentheses (e.g. '6 x 7')
    expr = re.sub(r"(?<=[\d)])\s*[xX]\s*(?=[\d(])", " * ", expr)
    return expr.strip()


@dataclass(frozen=True)
class ProblemProfile:
    """Unified, orthogonal problem classification shared by all education workflows."""

    subject: str = "general"
    tier: DifficultyTier = "T1"
    verifiability: VerifiabilityKind = "objective_semantic"
    question_form: QuestionForm = "problem_solving"

    def to_dict(self) -> dict[str, str]:
        return {
            "subject": self.subject,
            "tier": self.tier,
            "verifiability": self.verifiability,
            "question_form": self.question_form,
        }

    @classmethod
    def from_dict(cls, raw: dict | None) -> ProblemProfile | None:
        if not isinstance(raw, dict):
            return None
        subject = str(raw.get("subject") or "general").strip()[:32] or "general"
        tier_raw = str(raw.get("tier") or "T1").strip()
        tier: DifficultyTier = tier_raw if tier_raw in VALID_TIERS else "T1"  # type: ignore[assignment]
        ver_raw = str(raw.get("verifiability") or "objective_semantic").strip()
        verifiability: VerifiabilityKind = (
            ver_raw if ver_raw in VALID_VERIFIABILITY else "objective_semantic"  # type: ignore[assignment]
        )
        form_raw = str(raw.get("question_form") or "problem_solving").strip()
        question_form: QuestionForm = (
            form_raw if form_raw in VALID_QUESTION_FORMS else "problem_solving"  # type: ignore[assignment]
        )
        return cls(
            subject=subject,
            tier=tier,
            verifiability=verifiability,
            question_form=question_form,
        )

    @classmethod
    def infer_from_text(
        cls,
        text: str,
        *,
        subject: str = "general",
        tier: DifficultyTier = "T1",
    ) -> ProblemProfile:
        """Deterministic fallback classifier when upstream did not attach an explicit profile."""
        cleaned = (text or "").strip()
        if (
            cleaned
            and _PURE_ARITH_RE.match(cleaned)
            and _HAS_DIGIT_RE.search(cleaned)
            and _HAS_OPERATOR_RE.search(cleaned)
        ):
            return cls(
                subject="math" if subject == "general" else subject,
                tier="T1",
                verifiability="deterministic",
                question_form="calculation",
            )
        has_open_activity = any(p.search(cleaned) for p in _OPEN_ACTIVITY_PATTERNS)
        has_explicit_compute = any(p.search(cleaned) for p in _EXPLICIT_COMPUTE_PATTERNS)
        if has_open_activity and not has_explicit_compute:
            form: QuestionForm = (
                "reading_writing"
                if re.search(r"(写一篇|作文|日记|读后感|续写|仿写)", cleaned)
                else "activity"
            )
            return cls(
                subject=subject,
                tier="T0",
                verifiability="open_rubric",
                question_form=form,
            )
        return cls(
            subject=subject,
            tier=tier,
            verifiability="objective_semantic",
            question_form="problem_solving",
        )


class VerificationRoutingPolicy:
    """Single source of truth mapping a unified ProblemProfile to verification & comparison modes."""

    @staticmethod
    def decide_route(
        profile: ProblemProfile,
        *,
        require_independent_baseline: bool = True,
    ) -> VerificationRoute:
        if profile.verifiability == "open_rubric":
            return "skip_open"
        if profile.verifiability == "deterministic" and profile.tier in {"T0", "T1"}:
            return "deterministic_only" if not require_independent_baseline else "dual_route_t2"
        if require_independent_baseline or profile.tier in {"T2", "T3"}:
            return "dual_route_t2"
        return "single_route_t1"

    @staticmethod
    def decide_comparison_mode(profile: ProblemProfile) -> AnswerComparisonMode:
        if profile.verifiability == "open_rubric":
            return "rubric_only"
        if profile.verifiability == "deterministic":
            return "deterministic_only"
        return "deterministic_then_semantic"
