"""Persist LiveTalk full-audio recording scope and private OSS reference."""

import sqlalchemy as sa
from alembic import op

revision = "20261222_58"
down_revision = "20261221_57"
branch_labels = depends_on = None


def upgrade():
    columns = {
        c["name"] for c in sa.inspect(op.get_bind()).get_columns("live_talk_sessions")
    }
    if "recording_scope" not in columns:
        op.add_column(
            "live_talk_sessions",
            sa.Column(
                "recording_scope",
                sa.String(24),
                nullable=False,
                server_default="none",
            ),
        )
    if "audio_bucket" not in columns:
        op.add_column(
            "live_talk_sessions",
            sa.Column("audio_bucket", sa.String(128), nullable=True),
        )
    if "audio_object_key" not in columns:
        op.add_column(
            "live_talk_sessions",
            sa.Column("audio_object_key", sa.String(512), nullable=True),
        )
    if "audio_duration_sec" not in columns:
        op.add_column(
            "live_talk_sessions",
            sa.Column("audio_duration_sec", sa.Integer(), nullable=True),
        )
    if "audio_recorded_at" not in columns:
        op.add_column(
            "live_talk_sessions",
            sa.Column("audio_recorded_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade():
    op.drop_column("live_talk_sessions", "audio_recorded_at")
    op.drop_column("live_talk_sessions", "audio_duration_sec")
    op.drop_column("live_talk_sessions", "audio_object_key")
    op.drop_column("live_talk_sessions", "audio_bucket")
    op.drop_column("live_talk_sessions", "recording_scope")
