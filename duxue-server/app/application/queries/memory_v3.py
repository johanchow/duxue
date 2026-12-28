"""Memory v3.1 read-only L4 query facade: Wiki navigation, full evidence query, learning trajectory, and subject diagnosis."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.application.commands.memory import MemoryAccessDenied
from app.application.queries.curriculum import CurriculumQueryService
from app.infrastructure.persistence.models import (
    EvidenceObservation,
    GuardianWard,
    LearningEvent,
    MemoryWikiPage,
    WardClaim,
    WardObjectiveState,
    WardObjectiveStateHistory,
)

ActorRoleV3 = Literal["ward", "guardian", "teacher", "coach", "system"]

# Role-based domain and LearningEvent.visibility ceilings (MemoryAccessPolicy)
_ROLE_ALLOWED_DOMAINS: dict[str, frozenset[str]] = {
    "system": frozenset({"academic", "behavior", "interest", "preference"}),
    "ward": frozenset({"academic", "behavior", "interest", "preference"}),
    "guardian": frozenset({"academic", "behavior", "interest"}),
    "teacher": frozenset({"academic"}),
    "coach": frozenset({"academic", "behavior"}),
}

_ROLE_ALLOWED_VISIBILITY: dict[str, frozenset[str]] = {
    "system": frozenset({"system", "ward", "guardian"}),
    "ward": frozenset({"ward", "system"}),
    "guardian": frozenset({"guardian"}),
    "teacher": frozenset({"guardian"}),
    "coach": frozenset({"guardian"}),
}


def _filter_index_markdown_for_role(markdown: str, actor_role: str) -> str:
    """Redact disallowed domains (e.g. behavior/interest for teachers) from INDEX.md."""
    allowed_domains = _ROLE_ALLOWED_DOMAINS.get(actor_role, frozenset())
    if {"behavior", "interest"} <= allowed_domains:
        return markdown
    out_lines: list[str] = []
    skip_section4 = False
    for line in markdown.splitlines():
        if line.startswith("## 4."):
            skip_section4 = True
            continue
        if skip_section4 and line.startswith("## "):
            skip_section4 = False
        if skip_section4:
            continue
        if "`[interest]`" in line and "interest" not in allowed_domains:
            continue
        if "`[behavior]`" in line and "behavior" not in allowed_domains:
            continue
        out_lines.append(line)
    return "\n".join(out_lines)


class MemoryV3QueryService:
    """Authorized read-only L4 facade over L1 observations, L2 state/history, L3 Wiki, and Curriculum."""

    def __init__(self, db: Session):
        self.db = db
        self.curriculum = CurriculumQueryService(db)

    def _authorize(self, *, actor_id: str, actor_role: ActorRoleV3, ward_id: str) -> None:
        if actor_role == "system":
            return
        if actor_role == "ward":
            if actor_id == ward_id:
                return
            raise MemoryAccessDenied("学生无权访问其他学生的记忆数据")
        if actor_role in ("guardian", "teacher", "coach"):
            bound = (
                self.db.query(GuardianWard)
                .filter_by(guardian_id=actor_id, ward_id=ward_id)
                .one_or_none()
            )
            if bound is not None:
                return
            raise MemoryAccessDenied("未绑定该学生，无权读取其记忆数据")
        raise MemoryAccessDenied("未知角色，拒绝访问")

    @staticmethod
    def _is_page_invalidated(page: MemoryWikiPage) -> bool:
        if page.invalidated_at is None:
            return False
        if page.compiled_at is None:
            return True
        return page.invalidated_at >= page.compiled_at

    def read_wiki_index(
        self, *, actor_id: str, actor_role: ActorRoleV3, ward_id: str
    ) -> dict[str, Any]:
        self._authorize(actor_id=actor_id, actor_role=actor_role, ward_id=ward_id)
        page = (
            self.db.query(MemoryWikiPage)
            .filter_by(owner_id=ward_id, path="INDEX.md")
            .one_or_none()
        )
        if page is None or self._is_page_invalidated(page):
            # Fallback safely to live L2 structure instead of exposing stale/invalidated Wiki
            has_challenged = (
                self.db.query(WardClaim.id)
                .filter_by(owner_id=ward_id, status="challenged")
                .first()
                is not None
            )
            states = (
                self.db.query(WardObjectiveState)
                .filter_by(ward_id=ward_id)
                .order_by(WardObjectiveState.updated_at.desc())
                .limit(10)
                .all()
            )
            lines = ["# 学生记忆目录（实时 L2 回退）"]
            if has_challenged:
                lines.append(
                    "> 纠偏提示：学生已对历史学情结论提出异议，以下旧记录待重新核验，请以学生当前表现为准，切勿沿用旧薄弱标签。"
                )
            else:
                lines.extend(f"- {s.objective_id}: {s.presentation_summary}" for s in states)
            return {
                "path": "INDEX.md",
                "source": "l2_fallback",
                "invalidated": page is not None,
                "markdown": "\n".join(lines),
            }
        return {
            "path": page.path,
            "version": page.version,
            "source": "wiki",
            "invalidated": False,
            "frontmatter": page.frontmatter,
            "markdown": _filter_index_markdown_for_role(page.markdown, actor_role),
        }

    def _filter_visible_evidence_ids(
        self, evidence_ids: list[str], *, actor_role: str
    ) -> list[str]:
        if not evidence_ids:
            return []
        allowed_vis = _ROLE_ALLOWED_VISIBILITY.get(actor_role, frozenset())
        rows = (
            self.db.query(LearningEvent.id, LearningEvent.visibility)
            .filter(LearningEvent.id.in_(evidence_ids))
            .all()
        )
        allowed_set = {eid for eid, vis in rows if vis in allowed_vis}
        return [eid for eid in evidence_ids if eid in allowed_set]

    def open_wiki_pages(
        self,
        *,
        actor_id: str,
        actor_role: ActorRoleV3,
        ward_id: str,
        paths: list[str],
        token_budget: int = 2000,
    ) -> dict[str, Any]:
        self._authorize(actor_id=actor_id, actor_role=actor_role, ward_id=ward_id)
        allowed_domains = _ROLE_ALLOWED_DOMAINS.get(actor_role, frozenset())
        pages_out: list[dict[str, Any]] = []
        remaining = token_budget
        truncated = False
        for path in paths:
            page = (
                self.db.query(MemoryWikiPage)
                .filter_by(owner_id=ward_id, path=path)
                .one_or_none()
            )
            if page is None:
                continue
            if page.path != "INDEX.md" and page.domain not in allowed_domains:
                continue
            if self._is_page_invalidated(page):
                # Suppress invalidated Wiki content; if invalidated by a student challenge,
                # do NOT leak old weak labels back into context.
                has_challenged = (
                    self.db.query(WardClaim.id)
                    .filter_by(owner_id=ward_id, domain=page.domain, status="challenged")
                    .first()
                    is not None
                )
                if has_challenged:
                    fallback_md = "原页面已因学生异议或纠偏失效，请以当前对话表现重新确认，切勿沿用旧标签。"
                else:
                    fallback_summary = ""
                    if page.objective_id:
                        st = (
                            self.db.query(WardObjectiveState)
                            .filter_by(ward_id=ward_id, objective_id=page.objective_id)
                            .one_or_none()
                        )
                        if st is not None:
                            fallback_summary = st.presentation_summary
                    fallback_md = fallback_summary or "原页面已因纠偏或撤回失效，等待重新编译。"
                item = {
                    "path": page.path,
                    "source": "l2_fallback_invalidated",
                    "suppressed_stale_wiki": True,
                    "markdown": fallback_md,
                }
            else:
                md = (
                    _filter_index_markdown_for_role(page.markdown, actor_role)
                    if page.path == "INDEX.md"
                    else page.markdown
                )
                fm = dict(page.frontmatter or {})
                if "evidence_ids" in fm and isinstance(fm["evidence_ids"], list):
                    visible_eids = self._filter_visible_evidence_ids(
                        [str(x) for x in fm["evidence_ids"]], actor_role=actor_role
                    )
                    hidden = set(str(x) for x in fm["evidence_ids"]) - set(visible_eids)
                    fm["evidence_ids"] = visible_eids
                    for hid in hidden:
                        md = md.replace(f"[ev:{hid}]", "[受限证据已脱敏]")
                item = {
                    "path": page.path,
                    "version": page.version,
                    "source": "wiki",
                    "suppressed_stale_wiki": False,
                    "frontmatter": fm,
                    "markdown": md,
                }
            cost = max(1, len(str(item)) // 4)
            if cost > remaining:
                truncated = True
                break
            pages_out.append(item)
            remaining -= cost
        return {"pages": pages_out, "truncated": truncated, "read_only": actor_role != "ward"}

    def query_topic_with_evidence(
        self,
        *,
        actor_id: str,
        actor_role: ActorRoleV3,
        ward_id: str,
        topic_or_query: str,
        subject: str | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        include_evidence: bool = True,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Query topic state + full L1 EvidenceObservation records directly (never relying on compressed Wiki)."""
        self._authorize(actor_id=actor_id, actor_role=actor_role, ward_id=ward_id)
        matches = self.curriculum.resolve_topic_aliases(topic_or_query, subject=subject, limit=10)
        target_objectives: list[str] = []
        for m in matches:
            if m.level == "objective":
                target_objectives.append(m.node_key)
            elif m.level == "concept":
                for lo in self.curriculum.list_objectives_by_concept(m.node_key):
                    target_objectives.append(lo.node_key)
        if not target_objectives:
            # Allow direct objective_id or prefix lookup
            target_objectives = [topic_or_query]
        target_objectives = list(dict.fromkeys(target_objectives))

        states = (
            self.db.query(WardObjectiveState)
            .filter(
                WardObjectiveState.ward_id == ward_id,
                WardObjectiveState.objective_id.in_(target_objectives),
            )
            .all()
        )
        evidence_rows: list[dict[str, Any]] = []
        if include_evidence:
            allowed_vis = _ROLE_ALLOWED_VISIBILITY.get(actor_role, frozenset())
            oq = (
                self.db.query(EvidenceObservation, LearningEvent)
                .join(LearningEvent, LearningEvent.id == EvidenceObservation.learning_event_id)
                .filter(
                    EvidenceObservation.owner_id == ward_id,
                    EvidenceObservation.objective_id.in_(target_objectives),
                    LearningEvent.visibility.in_(list(allowed_vis)),
                )
            )
            if start_at is not None:
                oq = oq.filter(EvidenceObservation.occurred_at >= start_at)
            if end_at is not None:
                oq = oq.filter(EvidenceObservation.occurred_at <= end_at)
            for obs, ev in oq.order_by(EvidenceObservation.occurred_at.desc()).limit(limit).all():
                evidence_rows.append(
                    {
                        "observation_id": obs.id,
                        "evidence_id": ev.id,
                        "objective_id": obs.objective_id,
                        "step_ref": obs.step_ref,
                        "dimension": obs.dimension,
                        "independence": obs.independence,
                        "outcome": obs.outcome,
                        "misconception_code": obs.misconception_code,
                        "occurred_at": obs.occurred_at.isoformat(),
                        "event_type": ev.event_type,
                    }
                )
        return {
            "ward_id": ward_id,
            "matched_objectives": target_objectives,
            "states": [
                {
                    "objective_id": s.objective_id,
                    "observed_performance": s.observed_performance,
                    "estimated_mastery": s.estimated_mastery,
                    "coverage": s.coverage,
                    "presentation_summary": s.presentation_summary,
                }
                for s in states
            ],
            "evidences": evidence_rows,
            "read_only": True,
        }

    def get_learning_trajectory(
        self,
        *,
        actor_id: str,
        actor_role: ActorRoleV3,
        ward_id: str,
        objective_ids: list[str],
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        as_of: datetime | None = None,
    ) -> dict[str, Any]:
        """Return immutable As-Known-Then trajectory from ward_objective_state_history.

        When `as_of` is given, only history rows with `recorded_at <= as_of` are considered.
        For each `(objective_id, effective_at)`, returns the latest applicable revision.
        """
        self._authorize(actor_id=actor_id, actor_role=actor_role, ward_id=ward_id)
        q = self.db.query(WardObjectiveStateHistory).filter(
            WardObjectiveStateHistory.ward_id == ward_id,
            WardObjectiveStateHistory.objective_id.in_(objective_ids),
        )
        if start_at is not None:
            q = q.filter(WardObjectiveStateHistory.effective_at >= start_at)
        if end_at is not None:
            q = q.filter(WardObjectiveStateHistory.effective_at <= end_at)
        if as_of is not None:
            q = q.filter(WardObjectiveStateHistory.recorded_at <= as_of)
        rows = q.order_by(
            WardObjectiveStateHistory.objective_id,
            WardObjectiveStateHistory.effective_at.asc(),
            WardObjectiveStateHistory.recorded_at.asc(),
            WardObjectiveStateHistory.id.asc(),
        ).all()

        # Keep latest applicable revision per (objective_id, effective_at)
        latest_by_eff: dict[tuple[str, str], WardObjectiveStateHistory] = {}
        for r in rows:
            latest_by_eff[(r.objective_id, r.effective_at.isoformat())] = r

        by_obj: dict[str, list[dict[str, Any]]] = {oid: [] for oid in objective_ids}
        for (_, _), r in sorted(latest_by_eff.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            by_obj.setdefault(r.objective_id, []).append(
                {
                    "history_id": r.id,
                    "effective_at": r.effective_at.isoformat(),
                    "recorded_at": r.recorded_at.isoformat(),
                    "change_type": r.change_type,
                    "assessment_version": r.assessment_version,
                    "curriculum_version": r.curriculum_version,
                    "performance_snapshot": r.performance_snapshot,
                    "estimated_mastery_snapshot": r.estimated_mastery_snapshot,
                    "trigger_evidence_ids": self._filter_visible_evidence_ids(
                        [str(x) for x in (r.trigger_evidence_ids or [])], actor_role=actor_role
                    ),
                }
            )
        return {
            "ward_id": ward_id,
            "evaluation_mode": "as_known_then",
            "as_of": as_of.isoformat() if as_of else None,
            "trajectories": by_obj,
        }

    def diagnose_subject(
        self,
        *,
        actor_id: str,
        actor_role: ActorRoleV3,
        ward_id: str,
        subject: str,
        grade: int | None = None,
        cumulative: bool = False,
        edition: str | None = None,
        term: Literal["fall", "spring", "full"] | None = None,
    ) -> dict[str, Any]:
        """Overlay Curriculum slice + hard prerequisites with L2 WardObjectiveState & persisted hypotheses (strictly read-only)."""
        self._authorize(actor_id=actor_id, actor_role=actor_role, ward_id=ward_id)
        slice_view = self.curriculum.get_curriculum_slice(
            subject, grade=grade, cumulative=cumulative, edition=edition, term=term
        )
        scope_lo_keys = slice_view.objective_keys
        lo_title_map = {o.node_key: o.title for o in slice_view.objectives}

        states = (
            self.db.query(WardObjectiveState)
            .filter(
                WardObjectiveState.ward_id == ward_id,
                WardObjectiveState.objective_id.in_(scope_lo_keys),
            )
            .all()
            if scope_lo_keys
            else []
        )
        state_by_key = {s.objective_id: s for s in states}

        strengths: list[dict[str, Any]] = []
        needs_attention: list[dict[str, Any]] = []
        unobserved: list[str] = []
        hypotheses: list[dict[str, Any]] = []

        # Include already-persisted under_review diagnostic hypotheses
        persisted_hyps = (
            self.db.query(WardClaim)
            .filter(
                WardClaim.owner_id == ward_id,
                WardClaim.domain == "academic",
                WardClaim.claim_type == "diagnostic_hypothesis",
                WardClaim.status.in_(("candidate", "under_review")),
            )
            .all()
        )
        for h in persisted_hyps:
            hypotheses.append(
                {
                    "source": "persisted_claim",
                    "claim_id": h.id,
                    "status": h.status,
                    "statement": h.statement,
                    "value": h.value,
                }
            )

        for lo_key in scope_lo_keys:
            st = state_by_key.get(lo_key)
            if st is None:
                unobserved.append(lo_key)
                continue
            perf = st.observed_performance or {}
            ind = perf.get("independent") or {}
            ind_ok = int(ind.get("success") or 0)
            ind_eval = int(ind.get("evaluated") or 0)
            recent_err = int(perf.get("recent_unresolved_count") or 0)
            guided_cnt = int(perf.get("with_hint_count") or 0)

            # Objective factual grouping (no uncalibrated ad-hoc mastery percentage cutoffs)
            if ind_ok > 0 and recent_err == 0:
                strengths.append(
                    {
                        "objective_id": lo_key,
                        "title": lo_title_map.get(lo_key, lo_key),
                        "observed_performance": perf,
                        "coverage": st.coverage,
                        "summary": st.presentation_summary,
                    }
                )
            elif recent_err > 0 or (ind_eval == 0 and guided_cnt > 0):
                needs_attention.append(
                    {
                        "objective_id": lo_key,
                        "title": lo_title_map.get(lo_key, lo_key),
                        "observed_performance": perf,
                        "coverage": st.coverage,
                        "summary": st.presentation_summary,
                    }
                )
                # Generate candidate diagnostic hypotheses from hard prerequisites (never assert root cause directly)
                prereqs = self.curriculum.list_prerequisites(
                    lo_key,
                    release_version=slice_view.release_version or None,
                    max_depth=1,
                    strength="hard",
                )
                for edge in prereqs[:3]:
                    hypotheses.append(
                        {
                            "source": "curriculum_dag_candidate",
                            "status": "candidate",
                            "target_objective": lo_key,
                            "prerequisite_key": edge.source_key,
                            "prerequisite_title": edge.source_title,
                            "reason": edge.reason,
                            "suggested_action": f"在自然答疑中通过 1 个轻量微问题验证「{edge.source_title or edge.source_key}」是否构成真实卡因",
                        }
                    )

        playbooks = (
            self.db.query(WardClaim)
            .filter(
                WardClaim.owner_id == ward_id,
                WardClaim.claim_type == "intervention_playbook",
                WardClaim.status.in_(("active", "candidate")),
            )
            .all()
        )
        return {
            "ward_id": ward_id,
            "subject": subject,
            "curriculum_version": slice_view.release_version,
            "observed_objectives": len(states),
            "total_objectives_in_scope": len(scope_lo_keys),
            "coverage_ratio": round(len(states) / len(scope_lo_keys), 4) if scope_lo_keys else 0.0,
            "strengths": strengths,
            "needs_attention": needs_attention,
            "unobserved_count": len(unobserved),
            "unobserved_sample": unobserved[:15],
            "diagnostic_hypotheses": hypotheses,
            "effective_playbooks": [
                {
                    "statement": p.statement,
                    "validation_level": (p.value or {}).get("validation_level", "attempted"),
                }
                for p in playbooks
            ],
            "read_only": True,
        }
