"""Allow either verified contact on Guardian accounts."""
import sqlalchemy as sa
from alembic import op

revision = "20261129_51"
down_revision = "20261128_50"
branch_labels = depends_on = None


def upgrade():
    # Empty installations bootstrap with the current ORM schema before replaying migrations.
    columns = sa.inspect(op.get_bind()).get_columns("user_guardians")
    if any(column["name"] == "phone" for column in columns):
        return
    with op.batch_alter_table("user_guardians") as table:
        table.add_column(sa.Column("phone", sa.String(16), nullable=True))
        table.alter_column("email", existing_type=sa.String(255), nullable=True)
        table.create_unique_constraint("uq_guardian_phone", ["phone"])
        table.create_check_constraint("ck_guardian_contact", "email IS NOT NULL OR phone IS NOT NULL")


def downgrade():
    with op.batch_alter_table("user_guardians") as table:
        table.alter_column("email", existing_type=sa.String(255), nullable=False)
        table.drop_constraint("ck_guardian_contact", type_="check")
        table.drop_constraint("uq_guardian_phone", type_="unique")
        table.drop_column("phone")
