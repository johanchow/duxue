"""Persist LiveTalk sessions and deduplicated dialogue events, never RTC tokens."""

import sqlalchemy as sa
from alembic import op

revision = "20261218_54"
down_revision = "20261216_53"
branch_labels = depends_on = None


def upgrade():
    # The historical UUID rebuild creates current ORM tables on a fresh database.
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("live_talk_sessions"):
        op.create_table(
            "live_talk_sessions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "thread_id",
                sa.Uuid(),
                sa.ForeignKey("conversation_threads.id"),
                nullable=False,
                index=True,
            ),
            sa.Column("request_id", sa.Uuid(), nullable=False),
            sa.Column("clear_version", sa.Integer(), nullable=False),
            sa.Column("objective", sa.Text(), nullable=False),
            sa.Column("instructions", sa.Text(), nullable=False),
            sa.Column("preview", sa.Text(), nullable=False),
            sa.Column("review_status", sa.String(24), nullable=False),
            sa.Column("review", sa.Text()),
            sa.Column("status", sa.String(24), nullable=False, index=True),
            sa.Column("instance_id", sa.String(128), unique=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deadline", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("thread_id", "request_id", name="uq_live_talk_request"),
        )
    if not inspector.has_table("live_talk_events"):
        op.create_table(
            "live_talk_events",
            sa.Column(
                "session_id",
                sa.Uuid(),
                sa.ForeignKey("live_talk_sessions.id"),
                primary_key=True,
            ),
            sa.Column("event_id", sa.String(128), primary_key=True),
            sa.Column("source", sa.String(24), nullable=False),
            sa.Column("speaker", sa.String(12), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade():
    op.drop_table("live_talk_events")
    op.drop_table("live_talk_sessions")
