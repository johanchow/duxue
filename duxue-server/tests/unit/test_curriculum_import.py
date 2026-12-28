"""Unit tests for China Skill Taxonomy curriculum transform, DAG guard, and idempotent import."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.commands.curriculum_import import (
    CurriculumValidationError,
    CurriculumVersionConflict,
    import_china_skill_taxonomy,
    validate_requires_dag,
)
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import (
    CurriculumMapping,
    CurriculumNode,
    CurriculumRelease,
    CurriculumRelation,
)


def _write_mini_dataset(tmp_path: Path, *, cyclic: bool = False) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "manifest.json").write_text(
        json.dumps({"version": "v0.1-test"}), encoding="utf-8"
    )
    (tmp_path / "curriculum-standards.json").write_text(
        json.dumps(
            {
                "standards": [
                    {
                        "code": "math-2022:S4:NA:FN",
                        "curriculum": "义务教育数学课程标准（2022年版）",
                        "stage": "第四学段（7~9年级）",
                        "domain": "数与代数",
                        "theme": "函数",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "clusters.json").write_text(
        json.dumps(
            {
                "clusters": [
                    {"id": "cl-1", "subject": "数学", "domain": "数与代数", "stage": "第四学段（7~9年级）"}
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "textbooks.json").write_text(
        json.dumps(
            {
                "versions": [
                    {
                        "slug": "pep-math",
                        "name": "人教版数学",
                        "subject": "数学",
                        "books": [
                            {
                                "slug": "9a",
                                "grade": 9,
                                "semester": "上",
                                "units": ["一元二次方程", "二次函数"],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "topics.json").write_text(
        json.dumps(
            {
                "topics": [
                    {
                        "id": "mt_func",
                        "type": "CONCEPTUAL",
                        "subject": "数学",
                        "domain": "数与代数",
                        "name": "函数概念",
                        "description": "理解函数定义",
                        "gradeRangeStart": 8,
                        "gradeRangeEnd": 8,
                        "stage": "第四学段（7~9年级）",
                        "evidence": ["能判断给定关系是否为函数"],
                        "standards": ["math-2022:S4:NA:FN"],
                        "textbooks": ["pep-math:9a:u1"],
                        "textbooks2024": [],
                        "textbooksAlt": [],
                        "clusterId": "cl-1",
                    },
                    {
                        "id": "mt_quad",
                        "type": "CONCEPTUAL",
                        "subject": "数学",
                        "domain": "数与代数",
                        "name": "二次函数",
                        "description": "理解二次函数图像与性质",
                        "gradeRangeStart": 9,
                        "gradeRangeEnd": 9,
                        "stage": "第四学段（7~9年级）",
                        "evidence": ["会把一般式配方为顶点式", "能说出对称轴与顶点"],
                        "standards": ["math-2022:S4:NA:FN"],
                        "textbooks": ["pep-math:9a:u2"],
                        "textbooks2024": ["pep-math-2024:9a#探究最值"],
                        "textbooksAlt": [],
                        "clusterId": "cl-1",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    deps = [
        {"prerequisiteId": "mt_func", "topicId": "mt_quad", "strength": "hard", "reason": "二次函数是函数特例"}
    ]
    if cyclic:
        deps.append(
            {"prerequisiteId": "mt_quad", "topicId": "mt_func", "strength": "soft", "reason": "人为环路"}
        )
    (tmp_path / "dependencies.json").write_text(
        json.dumps({"dependencies": deps}), encoding="utf-8"
    )
    return tmp_path


def _sqlite_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_validate_requires_dag_rejects_cycle_and_self_loop():
    with pytest.raises(CurriculumValidationError):
        validate_requires_dag([("a", "b"), ("b", "a")])
    with pytest.raises(CurriculumValidationError):
        validate_requires_dag([("a", "a")])


def test_import_taxonomy_creates_three_levels_relations_mappings_and_is_idempotent(tmp_path: Path):
    data_dir = _write_mini_dataset(tmp_path)
    with _sqlite_session() as db:
        summary = import_china_skill_taxonomy(db, data_dir, release_version="cst-test-1")
        db.commit()
        assert summary.releases == 1
        assert summary.nodes_subject == 1
        assert summary.nodes_concept == 2
        assert summary.nodes_objective == 3
        assert summary.relations == 1
        assert summary.mappings == 3

        assert db.query(CurriculumRelease).count() == 1
        assert db.query(CurriculumNode).count() == 6
        assert db.query(CurriculumRelation).count() == 1
        assert db.query(CurriculumMapping).count() == 3

        quad_u2 = (
            db.query(CurriculumMapping)
            .filter_by(edition="pep-math", grade=9, term="fall", unit_code="u2")
            .one()
        )
        assert quad_u2.unit_title == "二次函数"
        assert quad_u2.node_key == "math.quad"

        # Idempotent second run with same checksum
        summary2 = import_china_skill_taxonomy(db, data_dir, release_version="cst-test-1")
        db.commit()
        assert summary2.releases == 0
        assert summary2.skipped_subjects == 1
        assert db.query(CurriculumNode).count() == 6


def test_import_rejects_cycle_and_checksum_conflict(tmp_path: Path):
    cyclic_dir = _write_mini_dataset(tmp_path / "cyclic", cyclic=True)
    with _sqlite_session() as db:
        with pytest.raises(CurriculumValidationError):
            import_china_skill_taxonomy(db, cyclic_dir, release_version="cst-cyclic")

    clean_dir = _write_mini_dataset(tmp_path / "clean", cyclic=False)
    with _sqlite_session() as db:
        import_china_skill_taxonomy(db, clean_dir, release_version="cst-v1")
        db.commit()
        # Mutate source file under same release_version -> conflict
        topics_path = clean_dir / "topics.json"
        topics_path.write_text(topics_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        with pytest.raises(CurriculumVersionConflict):
            import_china_skill_taxonomy(db, clean_dir, release_version="cst-v1")


def test_lo_keys_remain_stable_when_upstream_evidence_array_reorders(tmp_path: Path):
    dir1 = _write_mini_dataset(tmp_path / "v1")
    dir2 = _write_mini_dataset(tmp_path / "v2")
    # Prepend a new evidence item in v2 so old items shift index 1->2, 2->3
    t_path = dir2 / "topics.json"
    data = json.loads(t_path.read_text(encoding="utf-8"))
    for t in data["topics"]:
        if t["id"] == "mt_quad":
            t["evidence"].insert(0, "理解二次函数定义")
    t_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with _sqlite_session() as db:
        import_china_skill_taxonomy(db, dir1, release_version="v1")
        import_china_skill_taxonomy(db, dir2, release_version="v2")
        db.commit()
        v1_map = {
            n.title: n.node_key
            for n in db.query(CurriculumNode).filter_by(release_version="v1", level="objective").all()
        }
        v2_map = {
            n.title: n.node_key
            for n in db.query(CurriculumNode).filter_by(release_version="v2", level="objective").all()
        }
        for title, key in v1_map.items():
            assert v2_map[title] == key
