"""Link delivered guidance and versioned assessment to their source messages."""

import sqlalchemy as sa
from alembic import op

revision = "20261216_53"
down_revision = "20261214_52"
branch_labels = depends_on = None


def upgrade():
    if "assessment_context" not in {
        c["name"] for c in sa.inspect(op.get_bind()).get_columns("tutoring_messages")
    }:
        op.add_column(
            "tutoring_messages",
            sa.Column("assessment_context", sa.JSON(), nullable=True),
        )


def downgrade():
    op.drop_column("tutoring_messages", "assessment_context")
