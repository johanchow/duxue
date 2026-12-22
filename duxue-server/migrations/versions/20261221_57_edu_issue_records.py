"""Add edu_issue_records to freeze issued worksheet versions and rubrics."""

import sqlalchemy as sa
from alembic import op

revision = "20261221_57"
down_revision = "20261221_56"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "edu_issue_records" not in set(inspector.get_table_names()):
        op.create_table(
            "edu_issue_records",
            sa.Column("issue_id", sa.Uuid(as_uuid=False), primary_key=True),
            sa.Column(
                "artifact_id",
                sa.Uuid(as_uuid=False),
                sa.ForeignKey("edu_artifacts.artifact_id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("version_no", sa.Integer(), nullable=False),
            sa.Column("owner_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("audience", sa.String(16), nullable=False, server_default="student"),
            sa.Column("title", sa.String(80), nullable=False),
            sa.Column("question_order", sa.JSON(), nullable=False),
            sa.Column("scoring_rubric", sa.JSON(), nullable=False),
            sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_edu_issue_owner",
            "edu_issue_records",
            ["owner_id", "artifact_id", "issued_at"],
        )


def downgrade():
    op.drop_index("ix_edu_issue_owner", table_name="edu_issue_records")
    op.drop_table("edu_issue_records")
