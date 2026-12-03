"""Add firmware release storage and device OTA state."""

import sqlalchemy as sa
from alembic import context, op

revision = "8d21f7a93c10"
down_revision = "7c95e3b2a014"
branch_labels = None
depends_on = None


def upgrade():
    offline = context.is_offline_mode()
    inspector = None if offline else sa.inspect(op.get_bind())
    columns = set() if offline else {c["name"] for c in inspector.get_columns("devices")}
    for name, kind in {
        "firmware_version": sa.String(), "firmware_build": sa.String(),
        "firmware_target": sa.String(), "firmware_config_id": sa.String(),
        "firmware_seen_at": sa.DateTime(), "update_release_id": sa.Integer(),
        "update_status": sa.String(), "update_error": sa.String(),
        "update_updated_at": sa.DateTime(),
    }.items():
        if name not in columns:
            op.add_column("devices", sa.Column(name, kind, nullable=True))
    if offline or "firmware_releases" not in inspector.get_table_names():
        op.create_table(
            "firmware_releases",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("version", sa.String(), nullable=False),
            sa.Column("build_id", sa.String(), nullable=False),
            sa.Column("target", sa.String(), nullable=False),
            sa.Column("config_id", sa.String(), nullable=False),
            sa.Column("sha256", sa.String(), nullable=False, unique=True),
            sa.Column("byte_size", sa.Integer(), nullable=False),
            sa.Column("signature", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_firmware_releases_build_id", "firmware_releases", ["build_id"], unique=True)


def downgrade():
    op.drop_table("firmware_releases")
    with op.batch_alter_table("devices") as batch:
        for name in ("firmware_version", "firmware_build", "firmware_target", "firmware_config_id",
                     "firmware_seen_at", "update_release_id", "update_status", "update_error",
                     "update_updated_at"):
            batch.drop_column(name)
