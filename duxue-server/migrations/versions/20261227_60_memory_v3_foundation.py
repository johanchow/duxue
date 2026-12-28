"""Create Memory v3.1 tables (evidence observations, objective states/history, claims, wiki pages/revisions)."""

import sqlalchemy as sa
from alembic import op

revision = "20261227_60"
down_revision = "20261227_59"
branch_labels = depends_on = None


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())

    if "evidence_observations" not in existing:
        op.create_table(
            "evidence_observations",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("learning_event_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("owner_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("objective_id", sa.String(160), nullable=False),
            sa.Column("curriculum_version", sa.String(64), nullable=False, server_default=""),
            sa.Column("step_ref", sa.String(80), nullable=False, server_default="main"),
            sa.Column("dimension", sa.String(32), nullable=False, server_default="independence"),
            sa.Column("independence", sa.String(24), nullable=False, server_default="independent"),
            sa.Column("outcome", sa.String(24), nullable=False, server_default="correct"),
            sa.Column("misconception_code", sa.String(120), nullable=True),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["learning_event_id"], ["learning_events.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "learning_event_id",
                "objective_id",
                "step_ref",
                name="uq_evidence_observation_step",
            ),
        )
        op.create_index("ix_evidence_observations_learning_event_id", "evidence_observations", ["learning_event_id"])
        op.create_index(
            "ix_evidence_obs_owner_obj_time",
            "evidence_observations",
            ["owner_id", "objective_id", "occurred_at"],
        )

    if "ward_objective_states" not in existing:
        op.create_table(
            "ward_objective_states",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("ward_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("subject", sa.String(40), nullable=False, server_default="math"),
            sa.Column("objective_id", sa.String(160), nullable=False),
            sa.Column("curriculum_version", sa.String(64), nullable=False, server_default=""),
            sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("observed_performance", sa.JSON(), nullable=False),
            sa.Column("estimated_mastery", sa.JSON(), nullable=False),
            sa.Column("coverage", sa.JSON(), nullable=False),
            sa.Column("presentation_summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["ward_id"], ["user_wards.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("ward_id", "objective_id", name="uq_ward_objective_state"),
        )
        op.create_index("ix_ward_obj_state_ward_subj", "ward_objective_states", ["ward_id", "subject"])

    if "ward_objective_state_history" not in existing:
        op.create_table(
            "ward_objective_state_history",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("state_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("ward_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("objective_id", sa.String(160), nullable=False),
            sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("change_type", sa.String(32), nullable=False, server_default="new_observation"),
            sa.Column("assessment_version", sa.String(40), nullable=False, server_default="v0-observed-only"),
            sa.Column("curriculum_version", sa.String(64), nullable=False, server_default=""),
            sa.Column("performance_snapshot", sa.JSON(), nullable=False),
            sa.Column("estimated_mastery_snapshot", sa.JSON(), nullable=False),
            sa.Column("trigger_evidence_ids", sa.JSON(), nullable=False),
            sa.ForeignKeyConstraint(["state_id"], ["ward_objective_states.id"]),
            sa.ForeignKeyConstraint(["ward_id"], ["user_wards.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_ward_obj_hist_ward_obj_eff",
            "ward_objective_state_history",
            ["ward_id", "objective_id", "effective_at"],
        )

    if "ward_claims" not in existing:
        op.create_table(
            "ward_claims",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("owner_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("owner_type", sa.String(24), nullable=False, server_default="ward"),
            sa.Column("domain", sa.String(24), nullable=False),
            sa.Column("claim_type", sa.String(40), nullable=False),
            sa.Column("claim_key", sa.String(160), nullable=False),
            sa.Column("status", sa.String(24), nullable=False, server_default="candidate"),
            sa.Column("statement", sa.Text(), nullable=False),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0.5"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "owner_id",
                "domain",
                "claim_type",
                "claim_key",
                name="uq_ward_claim_identity",
            ),
        )
        op.create_index(
            "ix_ward_claims_owner_domain_status",
            "ward_claims",
            ["owner_id", "domain", "status"],
        )

    if "ward_claim_evidences" not in existing:
        op.create_table(
            "ward_claim_evidences",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("claim_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("learning_event_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("role", sa.String(24), nullable=False, server_default="support"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["claim_id"], ["ward_claims.id"]),
            sa.ForeignKeyConstraint(["learning_event_id"], ["learning_events.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "claim_id",
                "learning_event_id",
                "role",
                name="uq_ward_claim_evidence_role",
            ),
        )

    if "memory_wiki_pages" not in existing:
        op.create_table(
            "memory_wiki_pages",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("owner_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("path", sa.String(240), nullable=False),
            sa.Column("domain", sa.String(24), nullable=False),
            sa.Column("level", sa.String(24), nullable=False),
            sa.Column("objective_id", sa.String(160), nullable=True),
            sa.Column("frontmatter", sa.JSON(), nullable=False),
            sa.Column("markdown", sa.Text(), nullable=False, server_default=""),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("source_state_version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("dirty", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("compiled_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("owner_id", "path", name="uq_memory_wiki_owner_path"),
        )
        op.create_index("ix_memory_wiki_owner_dirty", "memory_wiki_pages", ["owner_id", "dirty"])

    if "memory_wiki_revisions" not in existing:
        op.create_table(
            "memory_wiki_revisions",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("page_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("unified_diff", sa.Text(), nullable=False, server_default=""),
            sa.Column("trigger_reason", sa.String(120), nullable=False, server_default="compile"),
            sa.Column("trigger_evidence_ids", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["page_id"], ["memory_wiki_pages.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("page_id", "version", name="uq_memory_wiki_revision_ver"),
        )


def downgrade():
    op.drop_table("memory_wiki_revisions")
    op.drop_table("memory_wiki_pages")
    op.drop_table("ward_claim_evidences")
    op.drop_table("ward_claims")
    op.drop_table("ward_objective_state_history")
    op.drop_table("ward_objective_states")
    op.drop_table("evidence_observations")
