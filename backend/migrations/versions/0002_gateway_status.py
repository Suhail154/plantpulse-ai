"""Add OPC UA gateway connectivity status table."""

from alembic import op
import sqlalchemy as sa

revision = "0002_gateway_status"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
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
    op.drop_table("gateway_status")
