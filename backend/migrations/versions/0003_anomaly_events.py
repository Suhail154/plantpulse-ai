"""Create persistent anomaly events."""

from alembic import op
import sqlalchemy as sa

revision = "0003_anomaly_events"
down_revision = "0002_gateway_status"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("anomaly_events"):
        op.create_table(
            "anomaly_events",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("reading_id", sa.Uuid(), nullable=False),
            sa.Column("sensor_id", sa.Uuid(), nullable=False),
            sa.Column("observed_value", sa.Float(), nullable=False),
            sa.Column("baseline_median", sa.Float(), nullable=False),
            sa.Column("baseline_scale", sa.Float(), nullable=False),
            sa.Column("robust_z_score", sa.Float(), nullable=False),
            sa.Column("threshold", sa.Float(), nullable=False),
            sa.Column("severity", sa.String(length=16), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
            sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["reading_id"], ["sensor_readings.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["sensor_id"], ["sensors.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("reading_id", name="uq_anomaly_events_reading_id"),
        )
        op.create_index(
            "ix_anomaly_events_sensor_detected",
            "anomaly_events",
            ["sensor_id", "detected_at"],
        )


def downgrade():
    bind = op.get_bind()
    if sa.inspect(bind).has_table("anomaly_events"):
        op.drop_index("ix_anomaly_events_sensor_detected", table_name="anomaly_events")
        op.drop_table("anomaly_events")
