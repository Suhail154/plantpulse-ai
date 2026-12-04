"""Add factory-scoped device credentials for MQTT telemetry sources."""

from alembic import op
import sqlalchemy as sa

revision = "0011_device_credentials"
down_revision = "0010_audit_logs"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("device_credentials"):
        op.create_table(
            "device_credentials",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("sensor_id", sa.Uuid(), sa.ForeignKey("sensors.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("device_code", sa.String(64), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("factory_id", "sensor_id", name="uq_device_credentials_factory_sensor"),
        )
        op.create_index("ix_device_credentials_factory_id", "device_credentials", ["factory_id"])
        op.create_index("ix_device_credentials_device_code", "device_credentials", ["device_code"])
        op.create_index("ix_device_credentials_factory_active", "device_credentials", ["factory_id", "is_active"])


def downgrade():
    raise RuntimeError("Device credential history is security-sensitive; use a reviewed archival migration.")
