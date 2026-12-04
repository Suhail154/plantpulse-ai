"""Add human-reviewed anomaly triage and work-order linkage."""
from alembic import op
import sqlalchemy as sa

revision = "0024_anomaly_triage"
down_revision = "0023_preventive_maintenance"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    anomaly_columns = {c["name"] for c in inspector.get_columns("anomaly_events")}
    if "triage_status" not in anomaly_columns:
        op.add_column("anomaly_events", sa.Column("triage_status", sa.String(24), nullable=False, server_default="not_reviewed"))
    if "triage_recommendation" not in anomaly_columns:
        op.add_column("anomaly_events", sa.Column("triage_recommendation", sa.String(2000), nullable=True))
    if "triage_priority" not in anomaly_columns:
        op.add_column("anomaly_events", sa.Column("triage_priority", sa.String(16), nullable=True))
    if "triaged_by_user_id" not in anomaly_columns:
        op.add_column("anomaly_events", sa.Column("triaged_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    if "triaged_at" not in anomaly_columns:
        op.add_column("anomaly_events", sa.Column("triaged_at", sa.DateTime(timezone=True), nullable=True))

    work_order_columns = {c["name"] for c in inspector.get_columns("work_orders")}
    if "anomaly_event_id" not in work_order_columns:
        op.add_column("work_orders", sa.Column("anomaly_event_id", sa.Uuid(), sa.ForeignKey("anomaly_events.id", ondelete="SET NULL"), nullable=True))
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("work_orders")}
    if "ix_work_orders_anomaly_event_id" not in indexes:
        op.create_index("ix_work_orders_anomaly_event_id", "work_orders", ["anomaly_event_id"], unique=True)


def downgrade():
    op.drop_index("ix_work_orders_anomaly_event_id", table_name="work_orders")
    op.drop_column("work_orders", "anomaly_event_id")
    op.drop_column("anomaly_events", "triaged_at")
    op.drop_column("anomaly_events", "triaged_by_user_id")
    op.drop_column("anomaly_events", "triage_priority")
    op.drop_column("anomaly_events", "triage_recommendation")
    op.drop_column("anomaly_events", "triage_status")
