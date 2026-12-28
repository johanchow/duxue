"""Expand evidence_observations unique constraint to include dimension and independence."""

import sqlalchemy as sa
from alembic import op

revision = "20261228_61"
down_revision = "20261227_60"
branch_labels = depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    uniques = {u["name"] for u in inspector.get_unique_constraints("evidence_observations")}
    if "uq_evidence_observation_step" in uniques:
        op.drop_constraint("uq_evidence_observation_step", "evidence_observations", type_="unique")
    if "uq_evidence_observation_step_dim" not in uniques:
        op.create_unique_constraint(
            "uq_evidence_observation_step_dim",
            "evidence_observations",
            ["learning_event_id", "objective_id", "step_ref", "dimension", "independence"],
        )


def downgrade():
    op.drop_constraint("uq_evidence_observation_step_dim", "evidence_observations", type_="unique")
    op.create_unique_constraint(
        "uq_evidence_observation_step",
        "evidence_observations",
        ["learning_event_id", "objective_id", "step_ref"],
    )
