"""Add the reported application type and local Wi-Fi IP to devices."""

import sqlalchemy as sa
from alembic import context, op

revision = "2f64a91bd830"
down_revision = "0e128ac938f1"
branch_labels = None
depends_on = None


def upgrade():
    columns = (
        set()
        if context.is_offline_mode()
        else {column["name"] for column in sa.inspect(op.get_bind()).get_columns("devices")}
    )
    for name, length in [("application_type", 32), ("wifi_ip", 45)]:
        if name not in columns:
            op.add_column("devices", sa.Column(name, sa.String(length), nullable=True))


def downgrade():
    with op.batch_alter_table("devices") as batch:
        batch.drop_column("wifi_ip")
        batch.drop_column("application_type")
