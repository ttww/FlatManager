"""Add the last reported Wi-Fi SSID to devices."""

import sqlalchemy as sa
from alembic import context, op

revision = "0e128ac938f1"
down_revision = "8d21f7a93c10"
branch_labels = None
depends_on = None


def upgrade():
    if context.is_offline_mode() or "wifi_ssid" not in {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("devices")
    }:
        op.add_column("devices", sa.Column("wifi_ssid", sa.String(32), nullable=True))


def downgrade():
    with op.batch_alter_table("devices") as batch:
        batch.drop_column("wifi_ssid")
