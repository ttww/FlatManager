"""Store the latest controller health report."""

import sqlalchemy as sa
from alembic import context, op

revision = "91be0c63dd72"
down_revision = "4a71c80fd219"
branch_labels = None
depends_on = None


def upgrade():
    if context.is_offline_mode() or "diagnostics" not in {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("devices")
    }:
        op.add_column("devices", sa.Column("diagnostics", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("devices") as batch:
        batch.drop_column("diagnostics")
