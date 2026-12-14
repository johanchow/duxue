"""Add nullable ui_locale/timezone on users and curriculum on user_wards."""
import sqlalchemy as sa
from alembic import op

revision = "20261214_52"
down_revision = "20261129_51"
branch_labels = depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    user_cols = {col["name"] for col in inspector.get_columns("users")}
    with op.batch_alter_table("users") as table:
        if "ui_locale" not in user_cols:
            table.add_column(sa.Column("ui_locale", sa.String(20), nullable=True))
        if "timezone" not in user_cols:
            table.add_column(sa.Column("timezone", sa.String(64), nullable=True))

    ward_cols = {col["name"] for col in inspector.get_columns("user_wards")}
    if "curriculum" not in ward_cols:
        with op.batch_alter_table("user_wards") as table:
            table.add_column(sa.Column("curriculum", sa.String(32), nullable=True))


def downgrade():
    with op.batch_alter_table("user_wards") as table:
        table.drop_column("curriculum")
    with op.batch_alter_table("users") as table:
        table.drop_column("timezone")
        table.drop_column("ui_locale")
