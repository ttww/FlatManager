"""Add bounded Wi-Fi discovery snapshots."""

import sqlalchemy as sa
from alembic import context, op

revision = "4a71c80fd219"
down_revision = "2f64a91bd830"
branch_labels = None
depends_on = None


def upgrade():
    if context.is_offline_mode() or "wifi_scans" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "wifi_scans",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("device_id", sa.Integer(), sa.ForeignKey("devices.id"), nullable=False),
            sa.Column("boot_id", sa.String(32), nullable=False),
            sa.Column("scan_id", sa.Integer(), nullable=False),
            sa.Column("received_at", sa.DateTime(), nullable=False),
            sa.Column("report_json", sa.Text(), nullable=False),
            sa.UniqueConstraint("device_id", "boot_id", "scan_id", name="uq_wifi_scan_identity"),
        )
        op.create_index("ix_wifi_scans_device_id", "wifi_scans", ["device_id"])


def downgrade():
    op.drop_table("wifi_scans")
