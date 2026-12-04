"""Add configurable work-order SLAs and email delivery outbox."""
from alembic import op
import sqlalchemy as sa

revision = "0021_work_order_sla"
down_revision = "0020_inventory_controls"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    work_columns = {c["name"] for c in inspector.get_columns("work_orders")}
    for name in ("sla_response_due_at", "sla_resolution_due_at", "first_response_at"):
        if name not in work_columns:
            op.add_column("work_orders", sa.Column(name, sa.DateTime(timezone=True), nullable=True))

    if not inspector.has_table("work_order_sla_policies"):
        op.create_table(
            "work_order_sla_policies",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("priority", sa.String(16), nullable=False),
            sa.Column("response_minutes", sa.Integer(), nullable=False),
            sa.Column("resolution_minutes", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("factory_id", "priority", name="uq_work_order_sla_factory_priority"),
            sa.CheckConstraint("response_minutes > 0", name="ck_sla_response_minutes_positive"),
            sa.CheckConstraint("resolution_minutes > 0", name="ck_sla_resolution_minutes_positive"),
        )
        op.create_index("ix_work_order_sla_policies_factory_id", "work_order_sla_policies", ["factory_id"])

    if not inspector.has_table("email_outbox"):
        op.create_table(
            "email_outbox",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("notification_id", sa.Uuid(), sa.ForeignKey("notifications.id", ondelete="SET NULL"), nullable=True),
            sa.Column("recipient_email", sa.String(255), nullable=False),
            sa.Column("subject", sa.String(200), nullable=False),
            sa.Column("body", sa.String(4000), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("last_error", sa.String(1000), nullable=True),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.CheckConstraint("attempts >= 0", name="ck_email_outbox_attempts_nonnegative"),
        )
        op.create_index("ix_email_outbox_factory_id", "email_outbox", ["factory_id"])
        op.create_index("ix_email_outbox_notification_id", "email_outbox", ["notification_id"])
        op.create_index("ix_email_outbox_status_next_attempt", "email_outbox", ["status", "next_attempt_at"])

    indexes = {i["name"] for i in inspector.get_indexes("notifications")}
    if "uq_notifications_sla_breach_once" not in indexes:
        op.create_index(
            "uq_notifications_sla_breach_once", "notifications",
            ["factory_id", "recipient_user_id", "resource_type", "resource_id", "event_type"],
            unique=True,
            postgresql_where=sa.text("event_type IN ('work_order.sla_response_breached', 'work_order.sla_resolution_breached')"),
            sqlite_where=sa.text("event_type IN ('work_order.sla_response_breached', 'work_order.sla_resolution_breached')"),
        )


def downgrade():
    op.drop_index("uq_notifications_sla_breach_once", table_name="notifications")
    op.drop_table("email_outbox")
    op.drop_table("work_order_sla_policies")
    op.drop_column("work_orders", "first_response_at")
    op.drop_column("work_orders", "sla_resolution_due_at")
    op.drop_column("work_orders", "sla_response_due_at")
