"""Artifact v2 foundation: explicit owner_role, container_kind, and edu_contents."""

import sqlalchemy as sa
from alembic import op

revision = "20261221_56"
down_revision = "20261219_55"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "edu_artifacts" in existing_tables:
        columns = {c["name"] for c in inspector.get_columns("edu_artifacts")}
        if "owner_role" not in columns:
            op.add_column(
                "edu_artifacts",
                sa.Column(
                    "owner_role",
                    sa.String(16),
                    nullable=False,
                    server_default="guardian",
                ),
            )
        if "container_kind" not in columns:
            op.add_column(
                "edu_artifacts",
                sa.Column(
                    "container_kind",
                    sa.String(24),
                    nullable=False,
                    server_default="block_doc",
                ),
            )
        op.execute(
            sa.text(
                "UPDATE edu_artifacts SET container_kind = 'interactive_stage' "
                "WHERE artifact_type = 'interactive_courseware'"
            )
        )
        indexes = {idx["name"] for idx in inspector.get_indexes("edu_artifacts")}
        if "ix_edu_artifact_library" in indexes:
            op.drop_index("ix_edu_artifact_library", table_name="edu_artifacts")
        op.create_index(
            "ix_edu_artifact_library",
            "edu_artifacts",
            ["owner_id", "owner_role", "retention_status", "updated_at", "artifact_id"],
        )

    if "edu_contents" not in existing_tables:
        op.create_table(
            "edu_contents",
            sa.Column("content_id", sa.Uuid(as_uuid=False), primary_key=True),
            sa.Column("version", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("kind", sa.String(32), nullable=False),
            sa.Column("body", sa.JSON(), nullable=False),
            sa.Column("source", sa.JSON(), nullable=False),
            sa.Column("verification", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_edu_content_owner_kind",
            "edu_contents",
            ["owner_id", "kind", "created_at"],
        )


def downgrade():
    op.drop_index("ix_edu_content_owner_kind", table_name="edu_contents")
    op.drop_table("edu_contents")
    op.drop_index("ix_edu_artifact_library", table_name="edu_artifacts")
    op.drop_column("edu_artifacts", "container_kind")
    op.drop_column("edu_artifacts", "owner_role")
    op.create_index(
        "ix_edu_artifact_library",
        "edu_artifacts",
        ["owner_id", "retention_status", "updated_at", "artifact_id"],
    )
