"""Allow administrators to exclude individual devices from aggregate health."""

import sqlalchemy as sa
from alembic import context, op

revision = "76ab13dd401e"
down_revision = "91be0c63dd72"
branch_labels = None
depends_on = None


def upgrade():
    if context.is_offline_mode() or "monitoring_enabled" not in {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("devices")
    }:
        op.add_column(
            "devices",
            sa.Column("monitoring_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        )


def downgrade():
    with op.batch_alter_table("devices") as batch:
        batch.drop_column("monitoring_enabled")
