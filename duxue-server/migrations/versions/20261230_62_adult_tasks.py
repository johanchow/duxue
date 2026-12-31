"""Adult scheduled instructions and durable executions."""

from alembic import op
import sqlalchemy as sa

revision = "20261230_62"
down_revision = "20261228_61"
branch_labels = depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())

    if "agent_tasks" not in existing:
        op.create_table(
            "agent_tasks",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("owner_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("command_id", sa.String(length=100), nullable=False),
            sa.Column("plan", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("state_revision", sa.Integer(), nullable=False),
            sa.Column("state_checkpoint_json", sa.JSON(), nullable=False),
            sa.Column("failures", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status in ('active','paused','auto_paused','completed','archived')"
            ),
            sa.ForeignKeyConstraint(
                ["owner_id"],
                ["user_guardians.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("id", "owner_id"),
            sa.UniqueConstraint("owner_id", "command_id"),
        )
    task_indexes = {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes("agent_tasks")}
    if "ix_agent_tasks_due" not in task_indexes:
        op.create_index(
            "ix_agent_tasks_due", "agent_tasks", ["status", "next_run_at"], unique=False
        )

    if "agent_task_runs" not in existing:
        op.create_table(
            "agent_task_runs",
            sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("owner_id", sa.Uuid(as_uuid=False), nullable=False),
            sa.Column("task_id", sa.Uuid(as_uuid=False), nullable=True),
            sa.Column("command_id", sa.String(length=160), nullable=False),
            sa.Column("trigger", sa.String(length=20), nullable=False),
            sa.Column("snapshot", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("lease_token", sa.Uuid(as_uuid=False), nullable=True),
            sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("result", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint(
                "status in ('queued','running','succeeded','partial','failed','cancelled','skipped')"
            ),
            sa.ForeignKeyConstraint(
                ["owner_id"],
                ["user_guardians.id"],
            ),
            sa.ForeignKeyConstraint(
                ["task_id", "owner_id"],
                ["agent_tasks.id", "agent_tasks.owner_id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("owner_id", "command_id"),
        )
    run_indexes = {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes("agent_task_runs")}
    if "ix_task_run_lease" not in run_indexes:
        op.create_index(
            "ix_task_run_lease", "agent_task_runs", ["status", "lease_until"], unique=False
        )
    if "ix_task_run_owner" not in run_indexes:
        op.create_index(
            "ix_task_run_owner", "agent_task_runs", ["owner_id", "created_at"], unique=False
        )
    if "uq_task_active_run" not in run_indexes:
        op.create_index(
            "uq_task_active_run",
            "agent_task_runs",
            ["task_id"],
            unique=True,
            postgresql_where=sa.text("status IN ('queued','running')"),
            sqlite_where=sa.text("status IN ('queued','running')"),
        )


def downgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "agent_task_runs" in existing:
        op.drop_table("agent_task_runs")
    if "agent_tasks" in existing:
        op.drop_table("agent_tasks")
