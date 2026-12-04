"""Add per-user notification preferences and SLA escalation schedule."""
from alembic import op
import sqlalchemy as sa

revision = "0022_notification_preferences"
down_revision = "0021_work_order_sla"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("work_orders"):
        columns = {c["name"] for c in inspector.get_columns("work_orders")}
        if "sla_escalation_at" not in columns:
            op.add_column("work_orders", sa.Column("sla_escalation_at", sa.DateTime(timezone=True), nullable=True))
    if inspector.has_table("work_order_sla_policies"):
        columns = {c["name"] for c in inspector.get_columns("work_order_sla_policies")}
        if "escalation_minutes" not in columns:
            with op.batch_alter_table("work_order_sla_policies") as batch:
                batch.add_column(sa.Column("escalation_minutes", sa.Integer(), nullable=False, server_default="60"))
                batch.create_check_constraint("ck_sla_escalation_minutes_positive", "escalation_minutes > 0")
    if inspector.has_table("email_outbox"):
        columns = {c["name"] for c in inspector.get_columns("email_outbox")}
        if "recipient_user_id" not in columns:
            op.add_column("email_outbox", sa.Column("recipient_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
            op.create_index("ix_email_outbox_recipient_user_id", "email_outbox", ["recipient_user_id"])
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("notifications")}
    if "uq_notifications_sla_breach_once" in indexes:
        op.drop_index("uq_notifications_sla_breach_once", table_name="notifications")
    op.create_index(
        "uq_notifications_sla_breach_once", "notifications",
        ["factory_id", "recipient_user_id", "resource_type", "resource_id", "event_type"],
        unique=True,
        postgresql_where=sa.text("event_type IN ('work_order.sla_response_breached', 'work_order.sla_resolution_breached', 'work_order.sla_escalated')"),
        sqlite_where=sa.text("event_type IN ('work_order.sla_response_breached', 'work_order.sla_resolution_breached', 'work_order.sla_escalated')"),
    )
    if not inspector.has_table("user_notification_preferences"):
        op.create_table(
            "user_notification_preferences",
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("email_event_types", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("quiet_hours_start", sa.String(5), nullable=True),
            sa.Column("quiet_hours_end", sa.String(5), nullable=True),
            sa.Column("timezone_name", sa.String(64), nullable=False, server_default="UTC"),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )


def downgrade():
    op.drop_table("user_notification_preferences")
    op.drop_index("ix_email_outbox_recipient_user_id", table_name="email_outbox")
    op.drop_column("email_outbox", "recipient_user_id")
    with op.batch_alter_table("work_order_sla_policies") as batch:
        batch.drop_constraint("ck_sla_escalation_minutes_positive", type_="check")
        batch.drop_column("escalation_minutes")
    op.drop_column("work_orders", "sla_escalation_at")
