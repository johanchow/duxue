"""Memory v3.1 write-side commands: LO observations, objective state/history, claims, and deterministic Wiki compiler."""

from __future__ import annotations

import difflib
import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.application.commands.memory import MemoryAccessDenied, _record_learning_evidence
from app.application.queries.curriculum import CurriculumQueryService
from app.infrastructure.persistence.models import (
    EvidenceObservation,
    LearningEvent,
    MemoryWikiPage,
    MemoryWikiRevision,
    WardClaim,
    WardClaimEvidence,
    WardObjectiveState,
    WardObjectiveStateHistory,
    now,
)

DomainType = Literal["academic", "behavior", "interest", "preference"]
ChannelType = Literal[
    "independent_performance",
    "intervention_process",
    "behavior_observation",
    "explicit_preference",
    "ward_challenge",
]
DimensionType = Literal["independence", "understanding", "transfer", "retention"]
IndependenceType = Literal["independent", "guided", "unobserved"]
OutcomeType = Literal["correct", "incorrect", "partial"]
ClaimType = Literal[
    "misconception",
    "diagnostic_hypothesis",
    "intervention_playbook",
    "behavior_rhythm",
    "interest_topic",
    "explicit_preference",
]

_EVIDENCE_REF_RE = re.compile(r"\[ev:([0-9a-fA-F-]{8,64})\]")


class DomainIsolationError(ValueError):
    """Raised when an operation attempts cross-domain contamination (e.g., interest -> academic)."""


class WikiLintError(ValueError):
    """Raised when a staged Wiki draft fails deterministic integrity or domain-isolation lint."""


class ObservationInput(BaseModel):
    """Explicit per-LO observation; independence and outcome are strictly required (no unsafe defaults)."""

    objective_id: str
    independence: IndependenceType
    outcome: OutcomeType
    step_ref: str = "main"
    dimension: DimensionType = "independence"
    misconception_code: str | None = None
    curriculum_version: str | None = None


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _summarize_observed_performance(
    perf: dict[str, Any], coverage: dict[str, Any]
) -> str:
    ind = perf.get("independent") or {}
    ind_ok = int(ind.get("success") or 0)
    ind_eval = int(ind.get("evaluated") or 0)
    guided = int(perf.get("with_hint_count") or 0)
    recent_err = int(perf.get("recent_unresolved_count") or 0)
    days = int(coverage.get("distinct_days") or 0)

    if ind_eval == 0 and guided == 0 and recent_err == 0:
        return "暂无观察证据"
    if ind_eval == 0 and guided > 0:
        return f"已观察到 {guided} 次引导后完成，尚缺少独立尝试证据"
    if ind_ok == 0 and ind_eval > 0:
        return f"已观察到 {ind_eval} 次独立尝试未通过，需针对性定位卡点"
    if ind_ok == 1 and ind_eval == 1:
        return "已有 1 次独立完成记录（样本尚少，待更多独立任务验证）"
    return (
        f"跨 {days} 天独立尝试 {ind_eval} 次、独立完成 {ind_ok} 次"
        + (f"，另有 {guided} 次提示后完成" if guided else "")
    )


def _aggregate_observations(
    rows: list[tuple[EvidenceObservation, LearningEvent]],
    *,
    global_max_ver_by_source: dict[tuple[str, str, str], int] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], datetime | None]:
    """Deterministically aggregate effective observations (deduplicated by global highest source_version per source)."""
    # 1. Determine highest source_version per (source_type, source_id, event_type).
    # Using global_max_ver_by_source ensures cross-LO revisions or empty-observation retractions
    # properly invalidate observations from superseded versions of the same source.
    if global_max_ver_by_source is not None:
        max_ver_by_source = global_max_ver_by_source
    else:
        max_ver_by_source = {}
        for _, ev in rows:
            key = (ev.source_type, ev.source_id, ev.event_type)
            cur = max_ver_by_source.get(key, -1)
            if ev.source_version > cur:
                max_ver_by_source[key] = ev.source_version

    effective: list[tuple[EvidenceObservation, LearningEvent]] = [
        (ob, ev)
        for ob, ev in rows
        if ev.source_version == max_ver_by_source.get((ev.source_type, ev.source_id, ev.event_type), ev.source_version)
    ]
    effective.sort(key=lambda pair: (_as_utc(pair[0].occurred_at), pair[0].id))

    ind_ok = ind_eval = 0
    exp_ok = exp_eval = 0
    tr_ok = tr_eval = 0
    ret_ok = ret_eval = 0
    with_hint = 0
    historical_errors = 0
    days: set[str] = set()
    tasks: set[tuple[str, str]] = set()
    last_verified: datetime | None = None
    ind_outcomes_chrono: list[str] = []

    for ob, ev in effective:
        ob_ts = _as_utc(ob.occurred_at)
        days.add(ob_ts.date().isoformat())
        tasks.add((ev.source_type, ev.source_id))
        if ob.independence == "independent":
            if ob.dimension == "independence":
                ind_eval += 1
                ind_outcomes_chrono.append(ob.outcome)
                if ob.outcome == "correct":
                    ind_ok += 1
                    last_verified = max(last_verified, ob_ts) if last_verified else ob_ts
                elif ob.outcome == "incorrect":
                    historical_errors += 1
            elif ob.dimension == "understanding":
                exp_eval += 1
                if ob.outcome == "correct":
                    exp_ok += 1
                    last_verified = max(last_verified, ob_ts) if last_verified else ob_ts
            elif ob.dimension == "transfer":
                tr_eval += 1
                if ob.outcome == "correct":
                    tr_ok += 1
                    last_verified = max(last_verified, ob_ts) if last_verified else ob_ts
            elif ob.dimension == "retention":
                ret_eval += 1
                if ob.outcome == "correct":
                    ret_ok += 1
                    last_verified = max(last_verified, ob_ts) if last_verified else ob_ts
        elif ob.independence == "guided":
            if ob.outcome == "correct":
                with_hint += 1
            elif ob.outcome == "incorrect":
                historical_errors += 1

    # Recent unresolved count tracks only trailing unrecovered errors (last 3 independent attempts)
    # so a single historical error followed by 100 successes never permanently flags a student.
    recent_window = ind_outcomes_chrono[-3:]
    recent_unresolved = sum(1 for o in recent_window if o == "incorrect")
    if ind_outcomes_chrono and ind_outcomes_chrono[-2:] == ["correct", "correct"]:
        recent_unresolved = 0

    observed_perf = {
        "independent": {"success": ind_ok, "evaluated": ind_eval},
        "understanding": {"success": exp_ok, "evaluated": exp_eval},
        "transfer": {"success": tr_ok, "evaluated": tr_eval},
        "retention": {"success": ret_ok, "evaluated": ret_eval},
        "with_hint_count": with_hint,
        "historical_error_count": historical_errors,
        "recent_unresolved_count": recent_unresolved,
    }
    coverage = {
        "distinct_days": len(days),
        "distinct_tasks": len(tasks),
        "retention_status": "fresh" if last_verified is not None else "unverified",
    }
    return observed_perf, coverage, last_verified


def lint_wiki_draft(
    db: Session,
    *,
    owner_id: str,
    domain: str,
    frontmatter: dict[str, Any],
    markdown: str,
    expected_frontmatter: dict[str, Any],
) -> list[str]:
    """Deterministic Wiki Lint Gate: verify evidence provenance, domain isolation, and untampered frontmatter."""
    errors: list[str] = []
    if not markdown.strip():
        errors.append("Wiki 正文不能为空")
    if len(markdown) > 24_000:
        errors.append("Wiki 正文超出长度上限")

    # 1. Verify frontmatter numerical stats match code-computed values
    for key in ("owner_id", "domain", "level", "objective_id"):
        if key in expected_frontmatter and frontmatter.get(key) != expected_frontmatter.get(key):
            errors.append(f"Frontmatter 字段 {key} 不允许篡改")

    # 2. Collect all evidence IDs referenced in frontmatter and markdown body
    cited_ids: set[str] = set(str(e) for e in (frontmatter.get("evidence_ids") or []) if e)
    cited_ids.update(_EVIDENCE_REF_RE.findall(markdown))

    if cited_ids:
        rows = (
            db.query(LearningEvent)
            .filter(LearningEvent.id.in_(list(cited_ids)))
            .all()
        )
        by_id = {r.id: r for r in rows}
        for eid in sorted(cited_ids):
            ev = by_id.get(eid)
            if ev is None:
                errors.append(f"引用了不存在的证据 ID: {eid}")
                continue
            if ev.ward_id != owner_id:
                errors.append(f"越权引用其他主体证据 ID: {eid}")
                continue
            ev_domain = (ev.scope or {}).get("domain") or _infer_event_domain(ev.event_type)
            if domain == "academic" and ev_domain == "interest":
                errors.append(f"academic 页面严禁引用 interest 域证据: {eid}")
    return errors


def _infer_event_domain(event_type: str) -> str:
    et = (event_type or "").lower()
    if et.startswith("creation.") or "interest" in et or "curiosity" in et:
        return "interest"
    if et.startswith("camera_") or et.startswith("observation.") or "focus" in et:
        return "behavior"
    if "feedback" in et or "preference" in et:
        return "preference"
    return "academic"


class MemoryV3CommandService:
    """Write-side application service for Memory v3.1 (L1 Observations -> L2 State/Claims -> L3 Wiki)."""

    def __init__(self, db: Session):
        self.db = db
        self.curriculum = CurriculumQueryService(db)

    def record_evidence_observations(
        self,
        *,
        ward_id: str,
        event_type: str,
        source_type: str,
        source_id: str,
        source_version: int = 1,
        occurred_at: datetime | None = None,
        source: str = "system",
        domain: DomainType = "academic",
        channel: ChannelType = "independent_performance",
        observations: list[ObservationInput] | None = None,
        payload: dict[str, Any] | None = None,
        evidence_refs: list[Any] | None = None,
        visibility: str = "system",
        confidence: float | None = None,
    ) -> tuple[LearningEvent, list[EvidenceObservation]]:
        """Idempotently record L1 event + per-LO observations and update affected L2 objective states."""
        ts = occurred_at or now()
        scope = {"domain": domain, "channel": channel}
        event = _record_learning_evidence(
            self.db,
            ward_id=ward_id,
            event_type=event_type,
            source_type=source_type,
            source_id=source_id,
            source_version=source_version,
            occurred_at=ts,
            source=source,
            confidence=confidence,
            scope=scope,
            payload=payload or {},
            evidence_refs=evidence_refs or [],
            visibility=visibility,
        )

        created_obs: list[EvidenceObservation] = []
        touched_objectives: set[tuple[str, str]] = set()

        # Also collect objectives from any prior versions of the same (source_type, source_id, event_type)
        # so cross-LO re-attribution or empty-observation retraction properly recalculates old LOs.
        prior_event_ids = [
            row[0]
            for row in self.db.query(LearningEvent.id)
            .filter_by(
                ward_id=ward_id,
                source_type=source_type,
                source_id=source_id,
                event_type=event_type,
            )
            .all()
            if row[0] != event.id
        ]
        if prior_event_ids:
            for prior_obs in (
                self.db.query(EvidenceObservation)
                .filter(EvidenceObservation.learning_event_id.in_(prior_event_ids))
                .all()
            ):
                touched_objectives.add((prior_obs.objective_id, prior_obs.curriculum_version))

        for item in observations or []:
            if domain != "academic":
                raise DomainIsolationError("非 academic 域事件严禁写入学习目标观测 EvidenceObservation")
            existing_obs = (
                self.db.query(EvidenceObservation)
                .filter_by(
                    learning_event_id=event.id,
                    objective_id=item.objective_id,
                    step_ref=item.step_ref,
                    dimension=item.dimension,
                    independence=item.independence,
                )
                .one_or_none()
            )
            if existing_obs is not None:
                created_obs.append(existing_obs)
                continue

            subj = item.objective_id.split(".", 1)[0]
            curr_ver = item.curriculum_version or self.curriculum.get_latest_release_version(subj) or ""
            obs_row = EvidenceObservation(
                learning_event_id=event.id,
                owner_id=ward_id,
                objective_id=item.objective_id,
                curriculum_version=curr_ver,
                step_ref=item.step_ref,
                dimension=item.dimension,
                independence=item.independence,
                outcome=item.outcome,
                misconception_code=item.misconception_code,
                occurred_at=ts,
            )
            self.db.add(obs_row)
            self.db.flush()
            created_obs.append(obs_row)
            touched_objectives.add((item.objective_id, curr_ver))

        for obj_id, curr_ver in sorted(touched_objectives):
            self.update_objective_state(
                ward_id=ward_id,
                objective_id=obj_id,
                curriculum_version=curr_ver,
                effective_at=ts,
                trigger_evidence_id=event.id,
            )

        return event, created_obs

    def _global_max_source_versions(
        self, ward_id: str, *, up_to: datetime | None = None
    ) -> dict[tuple[str, str, str], int]:
        """Compute highest source_version per (source_type, source_id, event_type) across ALL ward events."""
        rows = (
            self.db.query(
                LearningEvent.source_type,
                LearningEvent.source_id,
                LearningEvent.event_type,
                LearningEvent.source_version,
                LearningEvent.occurred_at,
            )
            .filter_by(ward_id=ward_id)
            .all()
        )
        max_ver: dict[tuple[str, str, str], int] = {}
        for stype, sid, etype, sver, occ in rows:
            if up_to is not None and _as_utc(occ) > up_to:
                continue
            key = (stype, sid, etype)
            if sver > max_ver.get(key, -1):
                max_ver[key] = sver
        return max_ver

    def update_objective_state(
        self,
        *,
        ward_id: str,
        objective_id: str,
        curriculum_version: str = "",
        effective_at: datetime | None = None,
        trigger_evidence_id: str | None = None,
        change_type: str = "new_observation",
    ) -> WardObjectiveState:
        """Recompute L2 objective state with global source_version dedup and immutable append-only history."""
        all_rows = (
            self.db.query(EvidenceObservation, LearningEvent)
            .join(LearningEvent, LearningEvent.id == EvidenceObservation.learning_event_id)
            .filter(
                EvidenceObservation.owner_id == ward_id,
                EvidenceObservation.objective_id == objective_id,
            )
            .all()
        )
        eff_utc = _as_utc(effective_at or now())
        rec_ts = now()

        # Global max source_version across ALL events of this ward (handles cross-LO re-attribution & retraction)
        global_max_all = self._global_max_source_versions(ward_id)
        observed_perf, coverage, last_verified = _aggregate_observations(
            all_rows, global_max_ver_by_source=global_max_all
        )

        # Historical snapshot for `effective_at`: only observations occurred_at <= effective_at
        global_max_eff = self._global_max_source_versions(ward_id, up_to=eff_utc)
        rows_up_to_eff = [
            (ob, ev) for ob, ev in all_rows if _as_utc(ob.occurred_at) <= eff_utc
        ]
        hist_perf, _, _ = _aggregate_observations(
            rows_up_to_eff, global_max_ver_by_source=global_max_eff
        )

        estimated_mastery = {
            "model_name": None,
            "probability": None,
            "status": "uncalibrated",
            "parameter_version": None,
        }
        summary = _summarize_observed_performance(observed_perf, coverage)
        subject = objective_id.split(".", 1)[0]

        state = (
            self.db.query(WardObjectiveState)
            .filter_by(ward_id=ward_id, objective_id=objective_id)
            .one_or_none()
        )
        if state is None:
            state = WardObjectiveState(
                ward_id=ward_id,
                subject=subject,
                objective_id=objective_id,
                curriculum_version=curriculum_version,
                state_version=1,
                observed_performance=observed_perf,
                estimated_mastery=estimated_mastery,
                coverage=coverage,
                presentation_summary=summary,
                last_verified_at=last_verified,
            )
            self.db.add(state)
            self.db.flush()
        else:
            state.state_version = (state.state_version or 0) + 1
            if curriculum_version:
                state.curriculum_version = curriculum_version
            state.observed_performance = observed_perf
            state.estimated_mastery = estimated_mastery
            state.coverage = coverage
            state.presentation_summary = summary
            state.last_verified_at = last_verified
            state.updated_at = rec_ts

        # Capture existing later effective_at timestamps BEFORE appending, then append immutable late_revision rows
        # instead of mutating prior history rows (preserves true immutable as_known_then audit semantics).
        existing_later_effs = sorted(
            {
                _as_utc(row[0])
                for row in self.db.query(WardObjectiveStateHistory.effective_at)
                .filter_by(ward_id=ward_id, objective_id=objective_id)
                .all()
                if _as_utc(row[0]) > eff_utc
            }
        )

        self.db.add(
            WardObjectiveStateHistory(
                state_id=state.id,
                ward_id=ward_id,
                objective_id=objective_id,
                effective_at=eff_utc,
                recorded_at=rec_ts,
                change_type=change_type,
                assessment_version="v0-observed-only",
                curriculum_version=state.curriculum_version,
                performance_snapshot=hist_perf,
                estimated_mastery_snapshot=estimated_mastery,
                trigger_evidence_ids=[trigger_evidence_id] if trigger_evidence_id else [],
            )
        )

        for later_eff in existing_later_effs:
            later_max = self._global_max_source_versions(ward_id, up_to=later_eff)
            sub_rows = [
                (ob, ev) for ob, ev in all_rows if _as_utc(ob.occurred_at) <= later_eff
            ]
            sub_perf, _, _ = _aggregate_observations(
                sub_rows, global_max_ver_by_source=later_max
            )
            self.db.add(
                WardObjectiveStateHistory(
                    state_id=state.id,
                    ward_id=ward_id,
                    objective_id=objective_id,
                    effective_at=later_eff,
                    recorded_at=rec_ts,
                    change_type="late_revision",
                    assessment_version="v0-observed-only",
                    curriculum_version=state.curriculum_version,
                    performance_snapshot=sub_perf,
                    estimated_mastery_snapshot=estimated_mastery,
                    trigger_evidence_ids=[trigger_evidence_id] if trigger_evidence_id else [],
                )
            )

        self._mark_wiki_dirty(ward_id, f"academic/{subject}/{objective_id}.md", domain="academic", level="objective", objective_id=objective_id)
        self._mark_wiki_dirty(ward_id, f"academic/{subject}/_overview.md", domain="academic", level="subject")
        self._mark_wiki_dirty(ward_id, "INDEX.md", domain="academic", level="index")
        self.db.flush()
        return state

    def upsert_claim(
        self,
        *,
        owner_id: str,
        domain: DomainType,
        claim_type: ClaimType,
        claim_key: str,
        statement: str,
        value: dict[str, Any],
        evidence_event_ids: list[str],
        status: str = "candidate",
        confidence: float = 0.6,
        owner_type: str = "ward",
    ) -> WardClaim:
        """Create or update a WardClaim while enforcing strict domain isolation on supporting evidence."""
        if not evidence_event_ids:
            raise ValueError("WardClaim 必须关联至少一条客观证据")
        events = (
            self.db.query(LearningEvent)
            .filter(LearningEvent.id.in_(evidence_event_ids), LearningEvent.ward_id == owner_id)
            .all()
        )
        if len({e.id for e in events}) != len(set(evidence_event_ids)):
            raise MemoryAccessDenied("证据不存在或不属于该主体")

        # Hard domain isolation guard
        for ev in events:
            ev_domain = (ev.scope or {}).get("domain") or _infer_event_domain(ev.event_type)
            if domain == "academic" and ev_domain == "interest":
                raise DomainIsolationError("严禁使用 interest 域证据写入 academic 主张")

        claim = (
            self.db.query(WardClaim)
            .filter_by(
                owner_id=owner_id,
                domain=domain,
                claim_type=claim_type,
                claim_key=claim_key,
            )
            .one_or_none()
        )
        if claim is None:
            claim = WardClaim(
                owner_id=owner_id,
                owner_type=owner_type,
                domain=domain,
                claim_type=claim_type,
                claim_key=claim_key,
                status=status,
                statement=statement,
                value=value,
                confidence=confidence,
            )
            self.db.add(claim)
            self.db.flush()
        else:
            claim.statement = statement
            claim.value = value
            claim.confidence = confidence
            if claim.status != "challenged":
                claim.status = status
            claim.updated_at = now()

        for ev in events:
            exists = (
                self.db.query(WardClaimEvidence)
                .filter_by(claim_id=claim.id, learning_event_id=ev.id, role="support")
                .one_or_none()
            )
            if exists is None:
                self.db.add(
                    WardClaimEvidence(
                        claim_id=claim.id,
                        learning_event_id=ev.id,
                        role="support",
                    )
                )

        if domain == "interest":
            self._mark_wiki_dirty(owner_id, "interest/_overview.md", domain="interest", level="subject")
        elif domain == "behavior":
            self._mark_wiki_dirty(owner_id, "behavior/focus_rhythm.md", domain="behavior", level="subject")
        elif claim_type == "intervention_playbook":
            self._mark_wiki_dirty(owner_id, "playbooks/tutoring_playbook.md", domain="academic", level="playbook")
        self._mark_wiki_dirty(owner_id, "INDEX.md", domain="academic", level="index")
        self.db.flush()
        return claim

    def resolve_diagnostic_hypothesis(
        self,
        *,
        claim_id: str,
        ward_id: str,
        resolution: Literal["under_review", "supported", "refuted", "expired"],
        evidence_event_id: str | None = None,
    ) -> WardClaim:
        claim = self.db.get(WardClaim, claim_id)
        if claim is None or claim.owner_id != ward_id or claim.claim_type != "diagnostic_hypothesis":
            raise MemoryAccessDenied("诊断假设不存在或无权访问")
        if evidence_event_id is not None:
            ev = self.db.get(LearningEvent, evidence_event_id)
            if ev is None or ev.ward_id != ward_id:
                raise MemoryAccessDenied("证据不属于该学生")
            role = "counterevidence" if resolution == "refuted" else "support"
            if (
                self.db.query(WardClaimEvidence)
                .filter_by(claim_id=claim.id, learning_event_id=ev.id, role=role)
                .one_or_none()
                is None
            ):
                self.db.add(
                    WardClaimEvidence(
                        claim_id=claim.id, learning_event_id=ev.id, role=role
                    )
                )
        claim.status = resolution
        claim.updated_at = now()
        self.db.flush()
        return claim

    def challenge_claim(self, *, claim_id: str, ward_id: str, statement: str) -> WardClaim:
        """Record counterevidence, mark claim challenged, and immediately invalidate affected Wiki pages."""
        claim = self.db.get(WardClaim, claim_id)
        if claim is None or claim.owner_id != ward_id:
            raise MemoryAccessDenied("主张不存在或不属于该学生")
        ev = _record_learning_evidence(
            self.db,
            ward_id=ward_id,
            event_type="claim.ward_challenged",
            source_type="ward_claim",
            source_id=claim.id,
            source_version=1,
            source="ward",
            scope={"domain": claim.domain, "channel": "ward_challenge"},
            payload={"statement": statement},
            visibility="ward",
        )
        if (
            self.db.query(WardClaimEvidence)
            .filter_by(claim_id=claim.id, learning_event_id=ev.id, role="counterevidence")
            .one_or_none()
            is None
        ):
            self.db.add(
                WardClaimEvidence(
                    claim_id=claim.id,
                    learning_event_id=ev.id,
                    role="counterevidence",
                )
            )
        claim.status = "challenged"
        claim.updated_at = now()

        # Immediately invalidate affected Wiki pages so stale conclusions are suppressed
        ts = now()
        pages = (
            self.db.query(MemoryWikiPage)
            .filter(
                MemoryWikiPage.owner_id == ward_id,
                (MemoryWikiPage.domain == claim.domain) | (MemoryWikiPage.path == "INDEX.md"),
            )
            .all()
        )
        for p in pages:
            p.invalidated_at = ts
            p.dirty = True
        self.db.flush()
        return claim

    def _mark_wiki_dirty(
        self,
        owner_id: str,
        path: str,
        *,
        domain: str,
        level: str,
        objective_id: str | None = None,
    ) -> MemoryWikiPage:
        page = (
            self.db.query(MemoryWikiPage)
            .filter_by(owner_id=owner_id, path=path)
            .one_or_none()
        )
        if page is None:
            page = MemoryWikiPage(
                owner_id=owner_id,
                path=path,
                domain=domain,
                level=level,
                objective_id=objective_id,
                frontmatter={"owner_id": owner_id, "domain": domain, "level": level},
                markdown="",
                version=0,
                source_state_version=0,
                dirty=True,
            )
            self.db.add(page)
            self.db.flush()
        else:
            page.dirty = True
        return page

    def compile_wiki_page(
        self,
        owner_id: str,
        path: str,
        *,
        trigger_reason: str = "compile",
        custom_markdown: str | None = None,
    ) -> MemoryWikiPage:
        """Deterministically compile (or lint-validate) a single Wiki page and record unified diff revision."""
        page = (
            self.db.query(MemoryWikiPage)
            .filter_by(owner_id=owner_id, path=path)
            .one_or_none()
        )
        if page is None:
            raise ValueError(f"Wiki 页面不存在: {path}")

        frontmatter, rendered_md, src_ver, evidence_ids = self._render_page_content(owner_id, page)
        body = custom_markdown if custom_markdown is not None else rendered_md

        lint_errors = lint_wiki_draft(
            self.db,
            owner_id=owner_id,
            domain=page.domain,
            frontmatter=frontmatter,
            markdown=body,
            expected_frontmatter=frontmatter,
        )
        if lint_errors:
            raise WikiLintError("；".join(lint_errors))

        old_md = page.markdown or ""
        diff_lines = list(
            difflib.unified_diff(
                old_md.splitlines(keepends=True),
                body.splitlines(keepends=True),
                fromfile=f"a/{path}@v{page.version}",
                tofile=f"b/{path}@v{page.version + 1}",
            )
        )
        new_version = (page.version or 0) + 1
        page.frontmatter = frontmatter
        page.markdown = body
        page.version = new_version
        page.source_state_version = src_ver
        page.dirty = False
        page.invalidated_at = None
        page.compiled_at = now()

        self.db.add(
            MemoryWikiRevision(
                page_id=page.id,
                version=new_version,
                unified_diff="".join(diff_lines),
                trigger_reason=trigger_reason,
                trigger_evidence_ids=evidence_ids[:32],
            )
        )
        self.db.flush()
        return page

    def compile_dirty_wiki_pages(self, owner_id: str) -> list[str]:
        """Compile all dirty pages for an owner (objectives -> subjects -> playbooks -> INDEX)."""
        dirty_pages = (
            self.db.query(MemoryWikiPage)
            .filter_by(owner_id=owner_id, dirty=True)
            .all()
        )
        order = {"objective": 0, "playbook": 1, "subject": 2, "index": 3}
        dirty_pages.sort(key=lambda p: (order.get(p.level, 1), p.path))
        compiled: list[str] = []
        for p in dirty_pages:
            self.compile_wiki_page(owner_id, p.path, trigger_reason="dirty_batch")
            compiled.append(p.path)
        return compiled

    def _render_page_content(
        self, owner_id: str, page: MemoryWikiPage
    ) -> tuple[dict[str, Any], str, int, list[str]]:
        if page.level == "objective" and page.objective_id:
            state = (
                self.db.query(WardObjectiveState)
                .filter_by(ward_id=owner_id, objective_id=page.objective_id)
                .one_or_none()
            )
            obs_rows = (
                self.db.query(EvidenceObservation)
                .filter_by(owner_id=owner_id, objective_id=page.objective_id)
                .order_by(EvidenceObservation.occurred_at.desc())
                .limit(20)
                .all()
            )
            eids = list(dict.fromkeys(r.learning_event_id for r in obs_rows))
            node = self.curriculum.get_node(
                page.objective_id,
                release_version=(state.curriculum_version or None) if state else None,
            )
            title = node.title if node else page.objective_id
            perf = state.observed_performance if state else {}
            cov = state.coverage if state else {}
            fm = {
                "owner_id": owner_id,
                "domain": "academic",
                "level": "objective",
                "objective_id": page.objective_id,
                "curriculum_version": state.curriculum_version if state else "",
                "observed_performance": perf,
                "estimated_mastery": state.estimated_mastery if state else {"status": "uncalibrated"},
                "coverage": cov,
                "evidence_ids": eids,
            }
            misconceptions = sorted({r.misconception_code for r in obs_rows if r.misconception_code})
            lines = [
                f"# {title}",
                "",
                "## 客观表现摘要",
                f"- {state.presentation_summary if state else '暂无观察证据'}",
                f"- 覆盖度：跨 {cov.get('distinct_days', 0)} 天、{cov.get('distinct_tasks', 0)} 次任务（置信度：{cov.get('confidence', 'low')}）",
                "",
                "## 观察到的典型错因",
                *(
                    [f"- `{mc}`" for mc in misconceptions]
                    if misconceptions
                    else ["- 暂未记录重复错因"]
                ),
                "",
                "## 代表性证据引用",
                *([f"- `[ev:{eid}]`" for eid in eids[:8]] if eids else ["- 暂无"]),
            ]
            return fm, "\n".join(lines), (state.state_version if state else 0), eids

        if page.level == "subject" and page.path.startswith("academic/"):
            subject = page.path.split("/")[1]
            states = (
                self.db.query(WardObjectiveState)
                .filter_by(ward_id=owner_id, subject=subject)
                .order_by(WardObjectiveState.updated_at.desc())
                .all()
            )
            slice_view = self.curriculum.get_curriculum_slice(subject)
            total_lo = len(slice_view.objective_keys)
            src_ver = sum(s.state_version for s in states)
            fm = {
                "owner_id": owner_id,
                "domain": "academic",
                "level": "subject",
                "subject": subject,
                "observed_objectives": len(states),
                "total_objectives_in_scope": total_lo,
                "evidence_ids": [],
            }
            lines = [
                f"# {subject} 学科总结",
                "",
                f"- 已观察学习目标：{len(states)}" + (f" / {total_lo}" if total_lo else ""),
                "",
                "## 已观察目标列表",
            ]
            for s in states[:25]:
                lines.append(f"- [[academic/{subject}/{s.objective_id}.md]]：{s.presentation_summary}")
            if not states:
                lines.append("- 暂无观察记录")
            return fm, "\n".join(lines), src_ver, []

        if page.level == "playbook":
            claims = (
                self.db.query(WardClaim)
                .filter(
                    WardClaim.owner_id == owner_id,
                    WardClaim.claim_type == "intervention_playbook",
                    WardClaim.status.in_(("active", "candidate")),
                )
                .order_by(WardClaim.updated_at.desc())
                .all()
            )
            fm = {"owner_id": owner_id, "domain": page.domain, "level": "playbook", "evidence_ids": []}
            lines = ["# 个性化教学经验（Playbook）", ""]
            for c in claims:
                grade = (c.value or {}).get("validation_level", "attempted")
                lines.append(f"- [{grade}] {c.statement}")
            if not claims:
                lines.append("- 暂无已记录的教学干预经验")
            return fm, "\n".join(lines), len(claims), []

        if page.domain == "interest":
            claims = (
                self.db.query(WardClaim)
                .filter(
                    WardClaim.owner_id == owner_id,
                    WardClaim.domain == "interest",
                    WardClaim.status.in_(("active", "candidate")),
                )
                .order_by(WardClaim.updated_at.desc())
                .all()
            )
            fm = {"owner_id": owner_id, "domain": "interest", "level": "subject", "evidence_ids": []}
            lines = ["# 好奇心与自由创作兴趣（与学业隔离）", ""]
            for c in claims:
                lines.append(f"- {c.statement}")
            if not claims:
                lines.append("- 暂无兴趣足迹")
            return fm, "\n".join(lines), len(claims), []

        # Default: INDEX.md — bounded O(1) 4-section navigation map (<= ~600 tokens regardless of total LOs)
        subject_pages = (
            self.db.query(MemoryWikiPage)
            .filter_by(owner_id=owner_id, domain="academic", level="subject")
            .order_by(MemoryWikiPage.path)
            .limit(12)
            .all()
        )
        hot_states = (
            self.db.query(WardObjectiveState)
            .filter_by(ward_id=owner_id)
            .order_by(WardObjectiveState.updated_at.desc())
            .limit(8)
            .all()
        )
        other_pages = (
            self.db.query(MemoryWikiPage)
            .filter(
                MemoryWikiPage.owner_id == owner_id,
                MemoryWikiPage.level.in_(("playbook", "subject")),
                MemoryWikiPage.domain.in_(("behavior", "interest", "preference")),
            )
            .order_by(MemoryWikiPage.domain, MemoryWikiPage.path)
            .limit(6)
            .all()
        )
        playbook_pages = (
            self.db.query(MemoryWikiPage)
            .filter_by(owner_id=owner_id, level="playbook")
            .order_by(MemoryWikiPage.path)
            .limit(4)
            .all()
        )
        fm = {
            "owner_id": owner_id,
            "domain": "academic",
            "level": "index",
            "subject_count": len(subject_pages),
            "hot_objective_count": len(hot_states),
            "evidence_ids": [],
        }
        lines = ["# 学生记忆地图（INDEX）", "", "## 1. 学科总览"]
        for p in subject_pages:
            obs_n = (p.frontmatter or {}).get("observed_objectives", 0)
            tot_n = (p.frontmatter or {}).get("total_objectives_in_scope", 0)
            cov_txt = f"已观察 {obs_n}/{tot_n}" if tot_n else f"已观察 {obs_n}"
            lines.append(f"- [[{p.path}]]：{cov_txt}")
        if not subject_pages:
            lines.append("- 暂无学科观察记录")

        lines.extend(["", "## 2. 近期优先关注目标（Top 8）"])
        for st in hot_states:
            lines.append(f"- [[academic/{st.subject}/{st.objective_id}.md]]：{st.presentation_summary}")
        if not hot_states:
            lines.append("- 暂无活跃目标")

        if playbook_pages:
            lines.extend(["", "## 3. 教学 Playbook 与偏好"])
            for p in playbook_pages:
                lines.append(f"- [[{p.path}]] (v{p.version})")

        if other_pages:
            lines.extend(["", "## 4. 行为节律与兴趣（与学业隔离）"])
            for p in other_pages:
                lines.append(f"- `[{p.domain}]` [[{p.path}]] (v{p.version})")

        src_ver = sum(p.version for p in subject_pages) + sum(st.state_version for st in hot_states)
        rendered = "\n".join(lines)
        # Hard character budget guard (~600 tokens ceiling)
        max_index_chars = 2400
        if len(rendered) > max_index_chars:
            rendered = rendered[: max_index_chars - 24].rstrip() + "\n...(INDEX 已按预算截断)"
        return fm, rendered, src_ver, []

    def purge_ward_memory(self, ward_id: str) -> dict[str, int]:
        """Right to be forgotten: physically erase L3 -> L2 -> L1 records for a Ward."""
        page_ids = [
            row[0]
            for row in self.db.query(MemoryWikiPage.id).filter_by(owner_id=ward_id).all()
        ]
        revs_del = (
            self.db.query(MemoryWikiRevision)
            .filter(MemoryWikiRevision.page_id.in_(page_ids))
            .delete(synchronize_session=False)
            if page_ids
            else 0
        )
        pages_del = (
            self.db.query(MemoryWikiPage)
            .filter_by(owner_id=ward_id)
            .delete(synchronize_session=False)
        )
        claim_ids = [
            row[0]
            for row in self.db.query(WardClaim.id).filter_by(owner_id=ward_id).all()
        ]
        claim_ev_del = (
            self.db.query(WardClaimEvidence)
            .filter(WardClaimEvidence.claim_id.in_(claim_ids))
            .delete(synchronize_session=False)
            if claim_ids
            else 0
        )
        claims_del = (
            self.db.query(WardClaim)
            .filter_by(owner_id=ward_id)
            .delete(synchronize_session=False)
        )
        hist_del = (
            self.db.query(WardObjectiveStateHistory)
            .filter_by(ward_id=ward_id)
            .delete(synchronize_session=False)
        )
        states_del = (
            self.db.query(WardObjectiveState)
            .filter_by(ward_id=ward_id)
            .delete(synchronize_session=False)
        )
        obs_del = (
            self.db.query(EvidenceObservation)
            .filter_by(owner_id=ward_id)
            .delete(synchronize_session=False)
        )
        events_del = (
            self.db.query(LearningEvent)
            .filter_by(ward_id=ward_id)
            .delete(synchronize_session=False)
        )
        self.db.flush()
        return {
            "wiki_revisions": revs_del,
            "wiki_pages": pages_del,
            "claim_evidences": claim_ev_del,
            "claims": claims_del,
            "state_history": hist_del,
            "objective_states": states_del,
            "evidence_observations": obs_del,
            "learning_events": events_del,
        }
