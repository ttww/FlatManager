"""Add flat-scoped managers, sessions and audit history."""

import sqlalchemy as sa
from alembic import context, op

revision = "7c95e3b2a014"
down_revision = "e1f8b58da992"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing = set() if context.is_offline_mode() else set(sa.inspect(bind).get_table_names())
    if "managers" not in existing:
        op.create_table(
            "managers",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("apartment_id", sa.String(100), nullable=False),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("key_hash", sa.String(64), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("removed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("last_login_at", sa.DateTime()),
            sa.Column("last_activity_at", sa.DateTime()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_managers_apartment_id", "managers", ["apartment_id"])
        op.create_index("ix_managers_key_hash", "managers", ["key_hash"], unique=True)
        op.create_index("ix_managers_expires_at", "managers", ["expires_at"])
    if "manager_sessions" not in existing:
        op.create_table(
            "manager_sessions",
            sa.Column("token_hash", sa.String(64), primary_key=True),
            sa.Column("manager_id", sa.Integer(), sa.ForeignKey("managers.id"), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_manager_sessions_manager_id", "manager_sessions", ["manager_id"])
        op.create_index("ix_manager_sessions_expires_at", "manager_sessions", ["expires_at"])
    if "manager_audit" not in existing:
        op.create_table(
            "manager_audit",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("manager_id", sa.Integer(), nullable=False),
            sa.Column("apartment_id", sa.String(100), nullable=False),
            sa.Column("action", sa.String(64), nullable=False),
            sa.Column("resource_id", sa.Integer()),
            sa.Column("command_status", sa.String(32)),
            sa.Column("command_removed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        for column in ("manager_id", "apartment_id", "created_at"):
            op.create_index(f"ix_manager_audit_{column}", "manager_audit", [column])
    if "manager_auth_failures" not in existing:
        op.create_table(
            "manager_auth_failures",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("ip_address", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        for column in ("ip_address", "created_at"):
            op.create_index(f"ix_manager_auth_failures_{column}", "manager_auth_failures", [column])


def downgrade() -> None:
    op.drop_table("manager_auth_failures")
    op.drop_table("manager_audit")
    op.drop_table("manager_sessions")
    op.drop_table("managers")
