"""Add OPC UA gateway connectivity status table.

The initial baseline migration uses current model metadata to adopt existing
installations. On a fresh database it may already create this table, so this
migration checks before creating it.
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_gateway_status"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("gateway_status"):
        op.create_table(
            "gateway_status",
            sa.Column("gateway_id", sa.String(length=100), primary_key=True),
            sa.Column("protocol", sa.String(length=32), nullable=False, server_default="opcua"),
            sa.Column("endpoint_url", sa.String(length=500), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="disconnected"),
            sa.Column("last_connected_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_read_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error", sa.String(length=500), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )


def downgrade():
    bind = op.get_bind()
    if sa.inspect(bind).has_table("gateway_status"):
        op.drop_table("gateway_status")
