"""Keep controller boots and heartbeat outages separately."""

import sqlalchemy as sa
from alembic import context, op

revision = "ee15db718be2"
down_revision = "af6b790ce441"
branch_labels = None
depends_on = None


def upgrade():
    existing = set() if context.is_offline_mode() else set(sa.inspect(op.get_bind()).get_table_names())
    if "device_runs" not in existing:
        op.create_table(
            "device_runs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("device_id", sa.Integer(), sa.ForeignKey("devices.id"), nullable=False),
            sa.Column("reported_at", sa.DateTime(), nullable=False),
            sa.Column("uptime_s", sa.Integer(), nullable=False),
            sa.Column("reset_reason", sa.String(64), nullable=False),
            sa.Column("restart_count", sa.Integer(), nullable=True),
        )
        op.create_index("ix_device_runs_device_id", "device_runs", ["device_id"])
    if "device_outages" not in existing:
        op.create_table(
            "device_outages",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("device_id", sa.Integer(), sa.ForeignKey("devices.id"), nullable=False),
            sa.Column("offline_at", sa.DateTime(), nullable=False),
            sa.Column("recovered_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_device_outages_device_id", "device_outages", ["device_id"])


def downgrade():
    op.drop_table("device_outages")
    op.drop_table("device_runs")
