"""Read-only Published Language query service for the Curriculum Supporting Domain."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from app.infrastructure.persistence.models import (
    CurriculumMapping,
    CurriculumNode,
    CurriculumRelation,
    CurriculumRelease,
)


@dataclass(frozen=True)
class CurriculumNodeView:
    release_version: str
    node_key: str
    subject: str
    level: str
    primary_parent_key: str | None
    title: str
    description: str | None
    grade_start: int
    grade_end: int
    status: str
    aliases: list[str]
    standard_ref: dict
    assessment_rubric: dict
    redirect_keys: list[str]


@dataclass(frozen=True)
class PrerequisiteEdgeView:
    source_key: str
    target_key: str
    depth: int
    strength: str | None
    reason: str | None
    source_title: str | None


@dataclass(frozen=True)
class CurriculumSliceView:
    subject: str
    release_version: str
    concepts: list[CurriculumNodeView]
    objectives: list[CurriculumNodeView]
    objective_keys: list[str]


@dataclass(frozen=True)
class TopicAliasMatch:
    node_key: str
    title: str
    level: str
    subject: str
    score: float


def _to_node_view(row: CurriculumNode) -> CurriculumNodeView:
    return CurriculumNodeView(
        release_version=row.release_version,
        node_key=row.node_key,
        subject=row.subject,
        level=row.level,
        primary_parent_key=row.primary_parent_key,
        title=row.title,
        description=row.description,
        grade_start=row.grade_start,
        grade_end=row.grade_end,
        status=row.status,
        aliases=list(row.aliases or []),
        standard_ref=dict(row.standard_ref or {}),
        assessment_rubric=dict(row.assessment_rubric or {}),
        redirect_keys=list(row.redirect_keys or []),
    )


class CurriculumQueryService:
    """Published Language read-only queries over versioned Curriculum snapshots."""

    def __init__(self, db: Session):
        self.db = db

    def get_latest_release_version(self, subject: str) -> str | None:
        row = (
            self.db.query(CurriculumRelease)
            .filter_by(subject=subject, status="published")
            .order_by(CurriculumRelease.published_at.desc(), CurriculumRelease.release_version.desc())
            .first()
        )
        return row.release_version if row else None

    def get_node(
        self,
        node_key: str,
        *,
        release_version: str | None = None,
        follow_redirect: bool = True,
    ) -> CurriculumNodeView | None:
        version = release_version
        if version is None:
            subject = node_key.split(".", 1)[0]
            version = self.get_latest_release_version(subject)
            if version is None:
                return None
        row = self.db.get(CurriculumNode, (version, node_key))
        if row is None:
            return None
        if follow_redirect and row.status == "deprecated" and row.redirect_keys:
            if len(row.redirect_keys) == 1:
                target = self.db.get(CurriculumNode, (version, row.redirect_keys[0]))
                if target is not None:
                    return _to_node_view(target)
        return _to_node_view(row)

    def list_prerequisites(
        self,
        node_key: str,
        *,
        release_version: str | None = None,
        max_depth: int = 2,
        strength: Literal["hard", "soft"] | None = None,
    ) -> list[PrerequisiteEdgeView]:
        """BFS traversal upstream along `relation_type='requires'` edges up to `max_depth`."""
        version = release_version
        if version is None:
            subject = node_key.split(".", 1)[0]
            version = self.get_latest_release_version(subject)
            if version is None:
                return []

        # If given an objective, also inspect prerequisites of its primary parent concept
        start_keys = [node_key]
        node = self.db.get(CurriculumNode, (version, node_key))
        if node is not None and node.level == "objective" and node.primary_parent_key:
            start_keys.append(node.primary_parent_key)

        visited: set[str] = set(start_keys)
        queue: deque[tuple[str, int]] = deque((k, 0) for k in start_keys)
        results: list[PrerequisiteEdgeView] = []
        seen_edges: set[tuple[str, str]] = set()

        while queue:
            cur_key, depth = queue.popleft()
            if depth >= max_depth:
                continue
            q = self.db.query(CurriculumRelation).filter_by(
                release_version=version,
                target_key=cur_key,
                relation_type="requires",
            )
            if strength is not None:
                q = q.filter(CurriculumRelation.strength == strength)
            for rel in q.all():
                edge_id = (rel.source_key, rel.target_key)
                if edge_id in seen_edges:
                    continue
                seen_edges.add(edge_id)
                src_node = self.db.get(CurriculumNode, (version, rel.source_key))
                results.append(
                    PrerequisiteEdgeView(
                        source_key=rel.source_key,
                        target_key=rel.target_key,
                        depth=depth + 1,
                        strength=rel.strength,
                        reason=rel.reason,
                        source_title=src_node.title if src_node else None,
                    )
                )
                if rel.source_key not in visited:
                    visited.add(rel.source_key)
                    queue.append((rel.source_key, depth + 1))
        return results

    def list_objectives_by_concept(
        self,
        concept_key: str,
        *,
        release_version: str | None = None,
    ) -> list[CurriculumNodeView]:
        version = release_version
        if version is None:
            subject = concept_key.split(".", 1)[0]
            version = self.get_latest_release_version(subject)
            if version is None:
                return []

        direct_rows = (
            self.db.query(CurriculumNode)
            .filter_by(
                release_version=version,
                primary_parent_key=concept_key,
                level="objective",
                status="active",
            )
            .order_by(CurriculumNode.node_key)
            .all()
        )
        by_key = {row.node_key: _to_node_view(row) for row in direct_rows}

        # Include many-to-many `assesses` objectives pointing to this concept
        rel_rows = (
            self.db.query(CurriculumRelation)
            .filter_by(
                release_version=version,
                target_key=concept_key,
                relation_type="assesses",
            )
            .all()
        )
        for rel in rel_rows:
            if rel.source_key not in by_key:
                lo = self.db.get(CurriculumNode, (version, rel.source_key))
                if lo is not None and lo.level == "objective" and lo.status == "active":
                    by_key[lo.node_key] = _to_node_view(lo)
        return [by_key[k] for k in sorted(by_key)]

    def get_curriculum_slice(
        self,
        subject: str,
        *,
        release_version: str | None = None,
        grade: int | None = None,
        cumulative: bool = False,
        edition: str | None = None,
        term: Literal["fall", "spring", "full"] | None = None,
    ) -> CurriculumSliceView:
        version = release_version or self.get_latest_release_version(subject)
        if version is None:
            return CurriculumSliceView(
                subject=subject,
                release_version="",
                concepts=[],
                objectives=[],
                objective_keys=[],
            )

        if edition is not None:
            mq = self.db.query(CurriculumMapping).filter_by(
                release_version=version, edition=edition
            )
            if grade is not None:
                mq = mq.filter(
                    CurriculumMapping.grade <= grade
                    if cumulative
                    else CurriculumMapping.grade == grade
                )
            if term is not None:
                mq = mq.filter(CurriculumMapping.term == term)
            mapped_keys = list(
                dict.fromkeys(
                    row.node_key
                    for row in mq.order_by(
                        CurriculumMapping.grade, CurriculumMapping.sort_order
                    ).all()
                )
            )
            if not mapped_keys:
                return CurriculumSliceView(
                    subject=subject,
                    release_version=version,
                    concepts=[],
                    objectives=[],
                    objective_keys=[],
                )
            concept_rows = (
                self.db.query(CurriculumNode)
                .filter(
                    CurriculumNode.release_version == version,
                    CurriculumNode.subject == subject,
                    CurriculumNode.status == "active",
                    CurriculumNode.node_key.in_(mapped_keys),
                )
                .all()
            )
            concept_by_key = {r.node_key: r for r in concept_rows}
            ordered_concepts = [
                _to_node_view(concept_by_key[k])
                for k in mapped_keys
                if k in concept_by_key and concept_by_key[k].level == "concept"
            ]
            lo_by_key: dict[str, CurriculumNodeView] = {}
            for k in mapped_keys:
                if k in concept_by_key and concept_by_key[k].level == "objective":
                    lo_by_key[k] = _to_node_view(concept_by_key[k])
            for c in ordered_concepts:
                for lo in self.list_objectives_by_concept(c.node_key, release_version=version):
                    lo_by_key.setdefault(lo.node_key, lo)
            objectives = [lo_by_key[k] for k in sorted(lo_by_key)]
            return CurriculumSliceView(
                subject=subject,
                release_version=version,
                concepts=ordered_concepts,
                objectives=objectives,
                objective_keys=list(sorted(lo_by_key)),
            )

        nq = self.db.query(CurriculumNode).filter_by(
            release_version=version,
            subject=subject,
            status="active",
        )
        if grade is not None:
            if cumulative:
                nq = nq.filter(CurriculumNode.grade_start <= grade)
            else:
                nq = nq.filter(
                    CurriculumNode.grade_start <= grade,
                    CurriculumNode.grade_end >= grade,
                )
        rows = nq.order_by(CurriculumNode.grade_start, CurriculumNode.node_key).all()
        concepts = [_to_node_view(r) for r in rows if r.level == "concept"]
        objectives = [_to_node_view(r) for r in rows if r.level == "objective"]
        return CurriculumSliceView(
            subject=subject,
            release_version=version,
            concepts=concepts,
            objectives=objectives,
            objective_keys=[o.node_key for o in objectives],
        )

    def resolve_topic_aliases(
        self,
        query_text: str,
        *,
        subject: str | None = None,
        release_version: str | None = None,
        limit: int = 5,
    ) -> list[TopicAliasMatch]:
        needle = str(query_text or "").strip().lower()
        if not needle:
            return []
        q = self.db.query(CurriculumNode).filter(
            CurriculumNode.status == "active",
            CurriculumNode.level.in_(("concept", "objective")),
        )
        if subject is not None:
            version = release_version or self.get_latest_release_version(subject)
            if version is None:
                return []
            q = q.filter(
                CurriculumNode.release_version == version,
                CurriculumNode.subject == subject,
            )
        elif release_version is not None:
            q = q.filter(CurriculumNode.release_version == release_version)

        scored: list[TopicAliasMatch] = []
        for row in q.all():
            title_l = row.title.lower()
            aliases_l = [str(a).lower() for a in (row.aliases or [])]
            score = 0.0
            if needle == title_l or needle == row.node_key.lower() or needle in aliases_l:
                score = 1.0
            elif needle in title_l:
                score = 0.85
            elif any(needle in a for a in aliases_l):
                score = 0.72
            elif title_l in needle:
                score = 0.65
            if score > 0.0:
                scored.append(
                    TopicAliasMatch(
                        node_key=row.node_key,
                        title=row.title,
                        level=row.level,
                        subject=row.subject,
                        score=score,
                    )
                )
        scored.sort(key=lambda m: (-m.score, 0 if m.level == "concept" else 1, m.node_key))
        return scored[:limit]
