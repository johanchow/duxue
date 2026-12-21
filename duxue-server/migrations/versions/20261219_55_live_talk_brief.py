"""Persist LiveTalk preparation and frozen agreement."""

import sqlalchemy as sa
from alembic import op

revision = "20261219_55"
down_revision = "20261218_54"
branch_labels = depends_on = None


def upgrade():
    columns = {
        c["name"] for c in sa.inspect(op.get_bind()).get_columns("live_talk_sessions")
    }
    if "brief" not in columns:
        op.add_column(
            "live_talk_sessions", sa.Column("brief", sa.JSON(), nullable=True)
        )


def downgrade():
    op.drop_column("live_talk_sessions", "brief")
