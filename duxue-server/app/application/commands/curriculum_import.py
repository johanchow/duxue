"""Transform and idempotently import China Skill Taxonomy into Curriculum tables."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.infrastructure.persistence.models import (
    CurriculumMapping,
    CurriculumNode,
    CurriculumRelease,
    CurriculumRelation,
    now,
)

SUBJECT_CODE_MAP: dict[str, str] = {
    "数学": "math",
    "语文": "chinese",
    "英语": "english",
    "物理": "physics",
    "化学": "chemistry",
    "生物": "biology",
    "历史": "history",
    "地理": "geography",
    "科学": "science",
    "道德与法治": "morality_law",
    "思想政治": "politics",
    "技术": "technology",
}

SEMESTER_MAP: dict[str, str] = {
    "上": "fall",
    "下": "spring",
    "全": "full",
    "全一册": "full",
}

SOURCE_ATTRIBUTION = (
    "学阶图谱 · China Skill Taxonomy (ODbL 1.0 / CC BY-SA 4.0) "
    "https://github.com/goralcao/china-skill-taxonomy"
)


class CurriculumValidationError(ValueError):
    """Raised when a curriculum release violates domain invariants (e.g., DAG cycle)."""


class CurriculumVersionConflict(ValueError):
    """Raised when republishing an existing release_version with a different checksum."""


@dataclass(frozen=True)
class ImportSummary:
    release_version: str
    releases: int
    nodes_subject: int
    nodes_concept: int
    nodes_objective: int
    relations: int
    mappings: int
    skipped_subjects: int


def validate_requires_dag(edges: list[tuple[str, str]]) -> None:
    """Validate that `requires` prerequisite edges form a strict DAG (Kahn's algorithm)."""
    adj: dict[str, list[str]] = defaultdict(list)
    indegree: dict[str, int] = defaultdict(int)
    nodes: set[str] = set()
    for src, dst in edges:
        if src == dst:
            raise CurriculumValidationError(f"Self-loop detected in requires edge: {src}")
        adj[src].append(dst)
        indegree[dst] += 1
        nodes.add(src)
        nodes.add(dst)

    queue = deque(n for n in nodes if indegree[n] == 0)
    visited = 0
    while queue:
        cur = queue.popleft()
        visited += 1
        for nxt in adj[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if visited != len(nodes):
        cyclic = sorted(n for n in nodes if indegree[n] > 0)[:10]
        raise CurriculumValidationError(
            f"Cycle detected in requires prerequisite graph involving: {', '.join(cyclic)}"
        )


def _normalize_node_key(subject_code: str, raw_topic_id: str) -> str:
    clean = raw_topic_id.strip()
    if clean.startswith("mt_"):
        clean = clean[3:]
    clean = clean.replace("-", "_")
    return f"{subject_code}.{clean}"


def _build_textbook_lookup(
    textbooks_data: dict[str, Any],
) -> dict[tuple[str, str], dict[str, Any]]:
    """Index (edition_slug, book_slug) -> {grade, term, units}."""
    lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for ver in textbooks_data.get("versions") or []:
        slug = str(ver.get("slug") or "").strip()
        if not slug:
            continue
        for book in ver.get("books") or []:
            bslug = str(book.get("slug") or "").strip()
            if not bslug:
                continue
            grade = book.get("grade")
            if not isinstance(grade, int):
                m = re.match(r"(\d+)", bslug)
                grade = int(m.group(1)) if m else 0
            sem_raw = str(book.get("semester") or "").strip()
            if sem_raw in SEMESTER_MAP:
                term = SEMESTER_MAP[sem_raw]
            elif bslug.endswith("a"):
                term = "fall"
            elif bslug.endswith("b"):
                term = "spring"
            else:
                term = "full"
            lookup[(slug, bslug)] = {
                "grade": grade,
                "term": term,
                "units": list(book.get("units") or []),
            }
    return lookup


def _parse_textbook_ref(
    ref: str,
    tb_lookup: dict[tuple[str, str], dict[str, Any]],
    fallback_grade: int,
) -> dict[str, Any] | None:
    """Parse refs like 'pep-math:9a:u2' or 'pep-math-2024:3a#曹冲称象的故事'."""
    text = str(ref or "").strip()
    if not text or ":" not in text:
        return None
    parts = text.split(":")
    edition = parts[0].strip()
    if len(parts) >= 3:
        book_slug = parts[1].strip()
        unit_code = ":".join(parts[2:]).strip()
        explicit_title = None
    else:
        right = parts[1].strip()
        if "#" in right:
            book_slug, explicit_title = right.split("#", 1)
            book_slug = book_slug.strip()
            explicit_title = explicit_title.strip()
            unit_code = f"special:{explicit_title[:60]}"
        else:
            book_slug = right
            unit_code = "book"
            explicit_title = None

    # Lookup book metadata (also fallback from '-2024' suffix to base slug)
    meta = tb_lookup.get((edition, book_slug))
    if meta is None and edition.endswith("-2024"):
        meta = tb_lookup.get((edition[:-5], book_slug))

    if meta is not None:
        grade = int(meta["grade"] or fallback_grade)
        term = str(meta["term"])
        units = meta["units"]
    else:
        m = re.match(r"(\d+)", book_slug)
        grade = int(m.group(1)) if m else fallback_grade
        if book_slug.endswith("a"):
            term = "fall"
        elif book_slug.endswith("b"):
            term = "spring"
        else:
            term = "full"
        units = []

    sort_order = 0
    unit_title = explicit_title
    m_unit = re.fullmatch(r"u(\d+)", unit_code)
    if m_unit:
        idx = int(m_unit.group(1))
        sort_order = idx
        if unit_title is None and 1 <= idx <= len(units):
            unit_title = str(units[idx - 1])

    return {
        "edition": edition[:64],
        "grade": max(1, min(12, grade or fallback_grade or 1)),
        "term": term[:16],
        "unit_code": unit_code[:80],
        "unit_title": unit_title[:256] if unit_title else None,
        "sort_order": sort_order,
    }


def _file_sha256(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths, key=lambda x: x.name):
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()


def _guidance(raw: dict) -> dict:
    """Only public, sourced and reviewed material enters the published slice."""
    fields = {"definition", "conditions", "method_boundary", "source", "reviewed_by"}
    if (not isinstance(raw, dict) or set(raw) != fields or any(
        not isinstance(v, str) or not v.strip() or len(v) > 500 for v in raw.values()
    )):
        raise CurriculumValidationError("invalid teachingGuidance")
    return {k: v.strip() for k, v in raw.items()}


def import_china_skill_taxonomy(
    db: Session,
    data_dir: Path,
    *,
    release_version: str | None = None,
    subjects: set[str] | None = None,
) -> ImportSummary:
    """Import China Skill Taxonomy JSON files into the 4 Curriculum tables idempotently."""
    data_dir = Path(data_dir)
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    topics = json.loads((data_dir / "topics.json").read_text(encoding="utf-8"))["topics"]
    deps = json.loads((data_dir / "dependencies.json").read_text(encoding="utf-8"))["dependencies"]
    stds_raw = json.loads((data_dir / "curriculum-standards.json").read_text(encoding="utf-8"))["standards"]
    clusters_raw = json.loads((data_dir / "clusters.json").read_text(encoding="utf-8"))["clusters"]
    textbooks_raw = json.loads((data_dir / "textbooks.json").read_text(encoding="utf-8"))

    version = release_version or f"cst-{manifest.get('version', 'v1')}"
    checksum = _file_sha256(
        [
            data_dir / "topics.json",
            data_dir / "dependencies.json",
            data_dir / "curriculum-standards.json",
            data_dir / "textbooks.json",
        ]
    )

    std_by_code = {s["code"]: s for s in stds_raw if isinstance(s, dict) and s.get("code")}
    cluster_by_id = {c["id"]: c for c in clusters_raw if isinstance(c, dict) and c.get("id")}
    tb_lookup = _build_textbook_lookup(textbooks_raw)

    # Group topics by normalized subject code
    topics_by_subject: dict[str, list[dict[str, Any]]] = defaultdict(list)
    subject_cn_by_code: dict[str, str] = {}
    for t in topics:
        cn_subj = str(t.get("subject") or "").strip()
        code = SUBJECT_CODE_MAP.get(cn_subj)
        if not code:
            continue
        if subjects and code not in subjects and cn_subj not in subjects:
            continue
        topics_by_subject[code].append(t)
        subject_cn_by_code[code] = cn_subj

    # Map raw topicId -> (subject_code, node_key)
    raw_to_node: dict[str, tuple[str, str]] = {}
    for code, subj_topics in topics_by_subject.items():
        for t in subj_topics:
            raw_to_node[t["id"]] = (code, _normalize_node_key(code, t["id"]))

    # Validate requires DAG globally across all selected topics before writing anything
    requires_pairs: list[tuple[str, str]] = []
    valid_deps: list[tuple[str, str, str, str | None]] = []
    seen_rel: set[tuple[str, str, str]] = set()
    for d in deps:
        prereq_raw = d.get("prerequisiteId")
        target_raw = d.get("topicId")
        if prereq_raw not in raw_to_node or target_raw not in raw_to_node:
            continue
        _, src_key = raw_to_node[prereq_raw]
        _, dst_key = raw_to_node[target_raw]
        rel_id = (src_key, dst_key, "requires")
        if rel_id in seen_rel:
            continue
        seen_rel.add(rel_id)
        requires_pairs.append((src_key, dst_key))
        strength = d.get("strength") if d.get("strength") in ("hard", "soft") else None
        reason = str(d.get("reason") or "").strip() or None
        valid_deps.append((src_key, dst_key, strength or "soft", reason))

    validate_requires_dag(requires_pairs)

    releases_written = 0
    skipped_subjects = 0
    nodes_subject = 0
    nodes_concept = 0
    nodes_objective = 0
    relations_written = 0
    mappings_written = 0

    imported_subject_codes: set[str] = set()

    for code, subj_topics in sorted(topics_by_subject.items()):
        existing = db.get(CurriculumRelease, (version, code))
        if existing is not None:
            if existing.checksum == checksum:
                skipped_subjects += 1
                continue
            raise CurriculumVersionConflict(
                f"Release ({version}, {code}) already exists with different checksum"
            )

        imported_subject_codes.add(code)
        db.add(
            CurriculumRelease(
                release_version=version,
                subject=code,
                checksum=checksum,
                status="published",
                source_attribution=SOURCE_ATTRIBUTION,
                published_at=now(),
            )
        )
        releases_written += 1

        min_g = min(int(t.get("gradeRangeStart") or 1) for t in subj_topics)
        max_g = max(int(t.get("gradeRangeEnd") or 12) for t in subj_topics)
        db.add(
            CurriculumNode(
                release_version=version,
                node_key=code,
                subject=code,
                level="subject",
                primary_parent_key=None,
                title=subject_cn_by_code[code],
                description=f"中国大陆 K–12 {subject_cn_by_code[code]} 课程知识体系",
                grade_start=max(1, min(12, min_g)),
                grade_end=max(1, min(12, max_g)),
                status="active",
                aliases=[subject_cn_by_code[code], code],
                standard_ref={"source": "2022义务教育课标与普通高中课标"},
                assessment_rubric={},
                redirect_keys=[],
            )
        )
        nodes_subject += 1

        seen_mappings: set[tuple[str, int, str, str, str]] = set()
        for t in subj_topics:
            concept_key = _normalize_node_key(code, t["id"])
            g_start = max(1, min(12, int(t.get("gradeRangeStart") or 1)))
            g_end = max(g_start, min(12, int(t.get("gradeRangeEnd") or g_start)))

            std_codes = list(t.get("standards") or [])
            std_details = [
                {
                    "code": sc,
                    "curriculum": std_by_code[sc].get("curriculum"),
                    "stage": std_by_code[sc].get("stage"),
                    "domain": std_by_code[sc].get("domain"),
                    "theme": std_by_code[sc].get("theme"),
                }
                for sc in std_codes
                if sc in std_by_code
            ]
            cluster = cluster_by_id.get(t.get("clusterId") or "")
            aliases = [t["name"]]
            for extra in t.get("aliases") or []:
                if isinstance(extra, str) and extra.strip():
                    aliases.append(extra.strip())
            if t.get("domain"):
                aliases.append(str(t["domain"]))
            if cluster and cluster.get("domain"):
                aliases.append(str(cluster["domain"]))
            aliases = list(dict.fromkeys(a for a in aliases if a))

            evidences = [str(e).strip() for e in (t.get("evidence") or []) if str(e).strip()]
            db.add(
                CurriculumNode(
                    release_version=version,
                    node_key=concept_key,
                    subject=code,
                    level="concept",
                    primary_parent_key=code,
                    title=str(t["name"])[:256],
                    description=str(t.get("description") or "").strip() or None,
                    grade_start=g_start,
                    grade_end=g_end,
                    status="active",
                    aliases=aliases,
                    standard_ref={
                        "domain": t.get("domain"),
                        "stage": t.get("stage"),
                        "cluster_id": t.get("clusterId"),
                        "standards": std_details or std_codes,
                    },
                    assessment_rubric={
                        **({"teaching_guidance": _guidance(t["teachingGuidance"])}
                           if "teachingGuidance" in t else {}),
                        "topic_type": t.get("type"),
                        "evidence_items": evidences,
                        "assessment_prompt": t.get("assessmentPrompt"),
                    },
                    redirect_keys=[],
                )
            )
            nodes_concept += 1

            # Expand each observable evidence statement into an atomic Learning Objective
            # Use content-based stable hash (not array index) so upstream re-ordering never shifts LO semantics.
            for idx, ev_text in enumerate(evidences, start=1):
                stable_suffix = hashlib.sha1(ev_text.encode("utf-8")).hexdigest()[:8]
                lo_key = f"{concept_key}.lo_{stable_suffix}"
                db.add(
                    CurriculumNode(
                        release_version=version,
                        node_key=lo_key,
                        subject=code,
                        level="objective",
                        primary_parent_key=concept_key,
                        title=ev_text[:256],
                        description=ev_text,
                        grade_start=g_start,
                        grade_end=g_end,
                        status="active",
                        aliases=[ev_text[:64]],
                        standard_ref={
                            "domain": t.get("domain"),
                            "stage": t.get("stage"),
                            "standards": std_codes,
                            "source_evidence_index": idx,
                        },
                        assessment_rubric={
                            "observable_criterion": ev_text,
                            "parent_topic": t["name"],
                        },
                        redirect_keys=[],
                    )
                )
                nodes_objective += 1

            # Parse textbook mappings across textbooks, textbooks2024, textbooksAlt
            for field in ("textbooks", "textbooks2024", "textbooksAlt"):
                for ref in t.get(field) or []:
                    parsed = _parse_textbook_ref(ref, tb_lookup, g_start)
                    if parsed is None:
                        continue
                    dedup_key = (
                        parsed["edition"],
                        parsed["grade"],
                        parsed["term"],
                        parsed["unit_code"],
                        concept_key,
                    )
                    if dedup_key in seen_mappings:
                        continue
                    seen_mappings.add(dedup_key)
                    db.add(
                        CurriculumMapping(
                            release_version=version,
                            edition=parsed["edition"],
                            grade=parsed["grade"],
                            term=parsed["term"],
                            unit_code=parsed["unit_code"],
                            unit_title=parsed["unit_title"],
                            node_key=concept_key,
                            sort_order=parsed["sort_order"],
                        )
                    )
                    mappings_written += 1

    # Write prerequisite edges whose target subject was newly imported in this call
    for src_key, dst_key, strength, reason in valid_deps:
        dst_subject = dst_key.split(".", 1)[0]
        if dst_subject not in imported_subject_codes:
            continue
        db.add(
            CurriculumRelation(
                release_version=version,
                source_key=src_key,
                target_key=dst_key,
                relation_type="requires",
                strength=strength,
                reason=reason,
            )
        )
        relations_written += 1

    db.flush()
    return ImportSummary(
        release_version=version,
        releases=releases_written,
        nodes_subject=nodes_subject,
        nodes_concept=nodes_concept,
        nodes_objective=nodes_objective,
        relations=relations_written,
        mappings=mappings_written,
        skipped_subjects=skipped_subjects,
    )


@dataclass(frozen=True)
class GuidanceOverlaySummary:
    updated: int
    skipped: int
    total: int


def apply_curriculum_guidance(
    db: Session,
    guidance_file: Path,
    *,
    release_version: str | None = None,
) -> GuidanceOverlaySummary:
    """Idempotently overlay validated L1 teaching_guidance and aliases onto published concept nodes."""
    from sqlalchemy import select

    doc = json.loads(Path(guidance_file).read_text(encoding="utf-8"))
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        raise CurriculumValidationError("guidance file must contain non-empty entries list")

    latest_by_subject: dict[str, str] = {}
    if release_version is None:
        rels = db.scalars(
            select(CurriculumRelease)
            .where(CurriculumRelease.status == "published")
            .order_by(
                CurriculumRelease.published_at.desc(),
                CurriculumRelease.release_version.desc(),
            )
        ).all()
        for rel in rels:
            latest_by_subject.setdefault(rel.subject, rel.release_version)

    updated = 0
    skipped = 0
    seen_keys: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            raise CurriculumValidationError("guidance entry must be an object")
        node_key = str(item.get("node_key") or "").strip()
        if not node_key or "." not in node_key:
            raise CurriculumValidationError(f"invalid node_key: {node_key!r}")
        if node_key in seen_keys:
            raise CurriculumValidationError(f"duplicate node_key in guidance file: {node_key}")
        seen_keys.add(node_key)

        subject = node_key.split(".", 1)[0]
        target_version = release_version or latest_by_subject.get(subject)
        if not target_version:
            raise CurriculumValidationError(f"no published CurriculumRelease for subject: {subject}")

        node = db.get(CurriculumNode, (target_version, node_key))
        if node is None or node.status != "active" or node.level != "concept":
            raise CurriculumValidationError(
                f"active concept node not found: ({target_version}, {node_key})"
            )

        guidance = _guidance(item.get("teaching_guidance"))
        raw_aliases = item.get("aliases") or []
        if not isinstance(raw_aliases, list) or any(
            not isinstance(a, str) or len(a.strip()) < 2 or len(a.strip()) > 64
            for a in raw_aliases
        ):
            raise CurriculumValidationError(f"invalid aliases for {node_key}")

        merged_aliases = list(
            dict.fromkeys(
                [*(node.aliases or []), *(a.strip() for a in raw_aliases)]
            )
        )
        old_rubric = dict(node.assessment_rubric or {})
        if (
            old_rubric.get("teaching_guidance") == guidance
            and list(node.aliases or []) == merged_aliases
        ):
            skipped += 1
            continue

        node.aliases = merged_aliases
        node.assessment_rubric = {**old_rubric, "teaching_guidance": guidance}
        updated += 1

    db.flush()
    return GuidanceOverlaySummary(updated=updated, skipped=skipped, total=len(entries))
