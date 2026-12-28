"""Create public Curriculum knowledge graph tables (releases, nodes, relations, mappings)."""

import sqlalchemy as sa
from alembic import op

revision = "20261227_59"
down_revision = "20261222_58"
branch_labels = depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())

    if "curriculum_releases" not in existing:
        op.create_table(
            "curriculum_releases",
            sa.Column("release_version", sa.String(64), nullable=False),
            sa.Column("subject", sa.String(40), nullable=False),
            sa.Column("checksum", sa.String(128), nullable=False),
            sa.Column("status", sa.String(24), nullable=False, server_default="published"),
            sa.Column("source_attribution", sa.String(256), nullable=True),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("release_version", "subject"),
        )

    if "curriculum_nodes" not in existing:
        op.create_table(
            "curriculum_nodes",
            sa.Column("release_version", sa.String(64), nullable=False),
            sa.Column("node_key", sa.String(160), nullable=False),
            sa.Column("subject", sa.String(40), nullable=False),
            sa.Column("level", sa.String(24), nullable=False),
            sa.Column("primary_parent_key", sa.String(160), nullable=True),
            sa.Column("title", sa.String(256), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("grade_start", sa.Integer(), nullable=False),
            sa.Column("grade_end", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(24), nullable=False, server_default="active"),
            sa.Column("aliases", sa.JSON(), nullable=False),
            sa.Column("standard_ref", sa.JSON(), nullable=False),
            sa.Column("assessment_rubric", sa.JSON(), nullable=False),
            sa.Column("redirect_keys", sa.JSON(), nullable=False),
            sa.PrimaryKeyConstraint("release_version", "node_key"),
        )
        op.create_index("ix_curriculum_nodes_subject", "curriculum_nodes", ["subject"])
        op.create_index("ix_curriculum_nodes_level", "curriculum_nodes", ["level"])
        op.create_index(
            "ix_curriculum_nodes_subj_grade",
            "curriculum_nodes",
            ["release_version", "subject", "grade_start", "grade_end"],
        )
        op.create_index(
            "ix_curriculum_nodes_parent",
            "curriculum_nodes",
            ["release_version", "primary_parent_key"],
        )

    if "curriculum_relations" not in existing:
        op.create_table(
            "curriculum_relations",
            sa.Column("release_version", sa.String(64), nullable=False),
            sa.Column("source_key", sa.String(160), nullable=False),
            sa.Column("target_key", sa.String(160), nullable=False),
            sa.Column("relation_type", sa.String(24), nullable=False),
            sa.Column("strength", sa.String(16), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.PrimaryKeyConstraint(
                "release_version", "source_key", "target_key", "relation_type"
            ),
        )
        op.create_index(
            "ix_curriculum_relations_target",
            "curriculum_relations",
            ["release_version", "target_key", "relation_type"],
        )

    if "curriculum_mappings" not in existing:
        op.create_table(
            "curriculum_mappings",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("release_version", sa.String(64), nullable=False),
            sa.Column("edition", sa.String(64), nullable=False),
            sa.Column("grade", sa.Integer(), nullable=False),
            sa.Column("term", sa.String(16), nullable=False),
            sa.Column("unit_code", sa.String(80), nullable=False),
            sa.Column("unit_title", sa.String(256), nullable=True),
            sa.Column("node_key", sa.String(160), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "release_version",
                "edition",
                "grade",
                "term",
                "unit_code",
                "node_key",
                name="uq_curriculum_mapping_entry",
            ),
        )
        op.create_index(
            "ix_curriculum_mappings_lookup",
            "curriculum_mappings",
            ["release_version", "edition", "grade", "term"],
        )
        op.create_index(
            "ix_curriculum_mappings_node",
            "curriculum_mappings",
            ["release_version", "node_key"],
        )


def downgrade():
    op.drop_table("curriculum_mappings")
    op.drop_table("curriculum_relations")
    op.drop_table("curriculum_nodes")
    op.drop_table("curriculum_releases")
