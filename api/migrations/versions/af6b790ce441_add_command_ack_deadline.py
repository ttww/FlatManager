"""Record a separate acknowledgement deadline on delivery."""

import sqlalchemy as sa
from alembic import context, op

revision = "af6b790ce441"
down_revision = "76ab13dd401e"
branch_labels = None
depends_on = None


def upgrade():
    if context.is_offline_mode() or "ack_deadline" not in {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("door_commands")
    }:
        op.add_column("door_commands", sa.Column("ack_deadline", sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table("door_commands") as batch:
        batch.drop_column("ack_deadline")
