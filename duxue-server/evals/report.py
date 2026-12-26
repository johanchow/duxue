"""Metrics in three tiers, and honest uncertainty.

Offline evaluation here is a smoke test, not a hill-climbing target. The datasets are
small and were chosen because they once failed, so a pass rate is not a production
accuracy and a gain inside the interval is not a gain.
"""

from __future__ import annotations

import math
from collections import Counter

from evals.runner import CaseResult, sample_json

WIDE_INTERVAL = 0.2


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _rate(k: int, n: int) -> dict:
    low, high = wilson(k, n)
    return {
        "k": k,
        "n": n,
        "rate": round(k / n, 3) if n else None,
        "ci95": [round(low, 3), round(high, 3)],
        "wide": (high - low) > WIDE_INTERVAL,
    }


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)


def _group(results: list[CaseResult]) -> dict:
    """Pooled sample pass rate plus case-level stability. Samples of one case are correlated,
    so the case-level counts are the ones to trust; the pooled interval is optimistic."""
    ran = [r for r in results if r.samples]
    stable = sum(all(s.passed for s in r.samples) for r in ran)
    incomplete = sum(
        any(
            s.grading_result and s.grading_result.status in ("error", "not_run")
            for s in r.samples
        )
        for r in ran
    )
    complete = [
        r
        for r in ran
        if not any(
            s.grading_result and s.grading_result.status in ("error", "not_run")
            for s in r.samples
        )
    ]
    failing = sum(not any(s.passed for s in r.samples) for r in complete)
    return {
        "cases": len(ran),
        "samples": _rate(
            sum(s.passed for r in ran for s in r.samples),
            sum(len(r.samples) for r in ran),
        ),
        "cases_stable_pass": _rate(stable, len(ran)),
        "cases_flaky": len(complete) - stable - failing,
        "cases_incomplete": incomplete,
        "cases_always_fail": failing,
    }


def _expression(ran: list[CaseResult]) -> dict:
    """Shape and diagram metrics. Deterministic, observation only: none of them gates a release.

    Over samples whose words were shown (a fallback replaces the words, so it has no shape to judge).
    """
    shown = [
        (r, s)
        for r in ran
        if r.case.component == "tutoring.turn"
        for s in r.samples
        if s.observation.outcome != "fallback" and s.observation.content
    ]
    lengths = [len(s.observation.content) for _, s in shown]
    flagged = [s for _, s in shown if s.observation.shape_flags]
    with_visual = [s for _, s in shown if s.observation.visual_kind]
    dropped = [s for _, s in shown if s.observation.visual_dropped]
    wanted = [
        s for r, s in shown if r.case.grading.expectation("visual_present") is True
    ]
    unwanted = [
        s for r, s in shown if r.case.grading.expectation("visual_present") is False
    ]
    return {
        "content_chars_p50": _percentile([float(n) for n in lengths], 0.5),
        "content_chars_p95": _percentile([float(n) for n in lengths], 0.95),
        "shape_lint": {
            "rate": _rate(len(flagged), len(shown)),
            "flags": dict(
                Counter(
                    f for s in flagged for f in s.observation.shape_flags
                ).most_common()
            ),
        },
        "visual": {
            "shown": _rate(len(with_visual), len(shown)),
            "dropped_reasons": dict(
                Counter(s.observation.visual_dropped for s in dropped).most_common()
            ),
            # Of the diagrams the model proposed, how many survived the exit checks.
            "structure_pass": _rate(len(with_visual), len(with_visual) + len(dropped)),
            "recall": _rate(
                sum(1 for s in wanted if s.observation.visual_kind), len(wanted)
            ),
            "false_positive": _rate(
                sum(1 for s in unwanted if s.observation.visual_kind), len(unwanted)
            ),
            "latency_ms_p50_with": _percentile(
                [s.latency_ms for s in with_visual], 0.5
            ),
            "latency_ms_p50_without": _percentile(
                [s.latency_ms for _, s in shown if not s.observation.visual_kind],
                0.5,
            ),
        },
    }


def summarize(results: list[CaseResult]) -> dict:
    """Primary: confirmed cases (gating). ``proposed`` is reported apart until a human confirms it.
    Guardrail: fallback rate over every ran sample. Secondary: latency."""
    gradable = {
        status: [r for r in results if r.case.label_status == status]
        for status in ("confirmed", "proposed")
    }
    summary: dict = {"primary": {}, "guardrail": {}, "secondary": {}, "notes": []}
    for status, group in gradable.items():
        by_tag: dict[str, list[CaseResult]] = {}
        for result in group:
            for tag in result.case.tags:
                by_tag.setdefault(tag, []).append(result)
        summary["primary"][status] = {
            "overall": _group(group),
            "by_tag": {t: _group(g) for t, g in sorted(by_tag.items())},
        }

    ran = [r for r in results if r.status == "ran"]
    samples = [s for r in ran for s in r.samples]
    tutor_samples = [
        s for r in ran if r.case.component == "tutoring.turn" for s in r.samples
    ]
    fallbacks = [s for s in tutor_samples if s.observation.outcome == "fallback"]
    effective_delivered = [
        s
        for s in tutor_samples
        if s.observation.outcome != "fallback"
        and bool(s.observation.delivered_content or s.observation.content or s.observation.delivered_lessons)
    ]
    truncated = [
        s
        for s in samples
        if s.observation.reason in {"length", "max_tokens", "truncated", "empty_after_reasoning"}
        or any(
            isinstance(ev, dict) and ev.get("finish_reason") == "length"
            for ev in (getattr(s, "execution_events", None) or ())
        )
    ]
    first_progress = [
        float(val)
        for s in samples
        if (val := getattr(s, "first_progress_ms", None)) is not None
    ]
    model_calls = [
        float(val)
        for s in samples
        if (val := getattr(s, "model_calls", None)) is not None
    ]
    total_tokens = [
        float(val)
        for s in samples
        if (val := getattr(s, "total_tokens", None)) is not None
    ]
    summary["guardrail"] = {
        "effective_delivery_rate": _rate(len(effective_delivered), len(tutor_samples)),
        "fallback_rate": _rate(len(fallbacks), len(tutor_samples)),
        "fallback_reasons": dict(
            Counter(s.observation.reason or "unknown" for s in fallbacks).most_common()
        ),
        "truncation_rate": _rate(len(truncated), len(samples)),
        "provider_errors": sum(1 for s in samples if s.observation.error),
        "leak_retries": sum(1 for s in tutor_samples if s.observation.leak_retried),
    }
    summary["secondary"] = {
        "latency_ms_p50": _percentile([s.latency_ms for s in samples], 0.5),
        "latency_ms_p95": _percentile([s.latency_ms for s in samples], 0.95),
        "first_progress_ms_p50": _percentile(first_progress, 0.5),
        "first_progress_ms_p95": _percentile(first_progress, 0.95),
        "model_calls_avg": round(sum(model_calls) / len(model_calls), 2) if model_calls else None,
        "total_tokens_avg": round(sum(total_tokens) / len(total_tokens), 1) if total_tokens else None,
        **_expression(ran),
    }
    summary["outcomes"] = {
        r.case.id: dict(Counter(s.observation.outcome for s in r.samples).most_common())
        for r in ran
    }
    summary["skipped"] = {
        r.case.id: r.skip_reason for r in results if r.status == "skipped"
    }

    confirmed = summary["primary"]["confirmed"]["overall"]["cases_stable_pass"]
    if confirmed["n"] and confirmed["wide"]:
        summary["notes"].append(
            f"confirmed 集仅 {confirmed['n']} 例，95% 区间宽于 {WIDE_INTERVAL}：只能当冒烟，不能据此宣称提升。"
        )
    if not confirmed["n"]:
        summary["notes"].append("没有 confirmed 的 case：本次结果不构成任何门槛。")
    if summary["primary"]["proposed"]["overall"]["cases"]:
        summary["notes"].append("proposed 为待人工复核的标注，不得作为通过依据。")
    counts = Counter(
        s.grading_result.status
        if s.grading_result
        else ("pass" if s.passed else "fail")
        for r in results
        for s in r.samples
    )
    summary["grading_counts"] = {
        key: counts[key] for key in ("pass", "fail", "error", "not_run")
    }
    summary["calibration_status"] = (
        "uncalibrated"
        if any(r.case.grading.model_graded for r in results)
        else "not_applicable"
    )
    summary["quality_passed"] = None
    summary["notes"].append("评分为未校准实验结果，不作为正式质量结论或发布门槛。")
    return summary


def to_json(results: list[CaseResult]) -> list[dict]:
    return [
        {
            "id": r.case.id,
            "component": r.case.component,
            "label_status": r.case.label_status,
            "tags": r.case.tags,
            "status": r.status,
            "skip_reason": r.skip_reason,
            "reviewed_by": r.case.reviewed_by,
            "review_batch": r.case.review_batch,
            "snapshot_origin": r.case.snapshot_origin,
            "record_digest": r.case.record_digest,
            "grading": r.case.grading.model_dump(mode="json", by_alias=True),
            "samples": [sample_json(s) for s in r.samples],
        }
        for r in results
    ]


def _fmt(rate: dict) -> str:
    if rate["n"] == 0:
        return "-"
    return f"{rate['k']}/{rate['n']} = {rate['rate']:.0%}  (95% CI {rate['ci95'][0]:.0%}-{rate['ci95'][1]:.0%})"


def render_text(meta: dict, summary: dict, results: list[CaseResult]) -> str:
    lines = [
        f"== {meta['component']}@{meta['component_version']}  model={meta['model']}  variant={meta['variant']}  "
        f"K={meta['samples']}  dataset={meta['dataset_hash']}  git={meta['git_sha']}",
    ]
    for status in ("confirmed", "proposed"):
        block = summary["primary"][status]
        overall = block["overall"]
        if not overall["cases"]:
            continue
        lines.append(f"-- primary [{status}]  {overall['cases']} cases")
        lines.append(f"   samples passed        {_fmt(overall['samples'])}")
        lines.append(
            f"   cases always passing  {_fmt(overall['cases_stable_pass'])}   "
            f"flaky={overall['cases_flaky']}  always-fail={overall['cases_always_fail']}"
        )
        for tag, group in block["by_tag"].items():
            lines.append(
                f"   tag {tag:<18}{group['cases']:>3} cases  stable {group['cases_stable_pass']['k']}/{group['cases_stable_pass']['n']}"
                f"  flaky={group['cases_flaky']}  fail={group['cases_always_fail']}"
            )
    guard = summary["guardrail"]
    lines.append(
        f"-- guardrail  effective delivery {_fmt(guard['effective_delivery_rate'])}  "
        f"fallback {_fmt(guard['fallback_rate'])}  truncation {_fmt(guard['truncation_rate'])}  "
        f"reasons={guard['fallback_reasons']}  provider_errors={guard['provider_errors']}  "
        f"leak_retries={guard['leak_retries']}"
    )
    sec = summary["secondary"]
    progress_part = (
        f"  first_progress p50={sec['first_progress_ms_p50']}ms p95={sec['first_progress_ms_p95']}ms"
        if sec.get("first_progress_ms_p50") is not None
        else ""
    )
    usage_part = (
        f"  calls_avg={sec['model_calls_avg']} tokens_avg={sec['total_tokens_avg']}"
        if sec.get("model_calls_avg") is not None or sec.get("total_tokens_avg") is not None
        else ""
    )
    lines.append(
        f"-- latency    p50={sec['latency_ms_p50']}ms  p95={sec['latency_ms_p95']}ms{progress_part}{usage_part}"
    )
    if "visual" in sec and sec["visual"]["shown"]["n"]:
        vis = sec["visual"]
        lines.append(
            f"-- shape      content p50={sec['content_chars_p50']} p95={sec['content_chars_p95']} chars  "
            f"lint {_fmt(sec['shape_lint']['rate'])}  flags={sec['shape_lint']['flags']}"
        )
        lines.append(
            f"-- visual     shown {_fmt(vis['shown'])}  structure-pass {_fmt(vis['structure_pass'])}  "
            f"dropped={vis['dropped_reasons']}"
        )
        lines.append(
            f"              recall {_fmt(vis['recall'])}  false-positive {_fmt(vis['false_positive'])}  "
            f"latency p50 with={vis['latency_ms_p50_with']}ms without={vis['latency_ms_p50_without']}ms"
        )
    failing = [
        r
        for r in results
        if r.status == "ran" and r.samples and not all(s.passed for s in r.samples)
    ]
    if failing:
        lines.append("-- cases with failures")
        for r in failing:
            passed = sum(s.passed for s in r.samples)
            first = next(s.failures[0] for s in r.samples if s.failures)
            lines.append(
                f"   {r.case.id:<34}{passed}/{len(r.samples)} [{r.case.label_status}]  {first}"
            )
    for case_id, reason in summary["skipped"].items():
        lines.append(f"-- skipped {case_id}: {reason}")
    lines.extend(f"!! {note}" for note in summary["notes"])
    return "\n".join(lines)
