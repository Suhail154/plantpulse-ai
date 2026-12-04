"""Add idempotency guard for overdue work-order notifications."""
from alembic import op
import sqlalchemy as sa

revision = "0017_overdue_notification_guard"
down_revision = "0016_notifications"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("notifications") and not inspector.has_index(
        "notifications", "uq_notifications_overdue_recipient_resource"
    ):
        op.create_index(
            "uq_notifications_overdue_recipient_resource",
            "notifications",
            ["factory_id", "recipient_user_id", "resource_type", "resource_id"],
            unique=True,
            postgresql_where=sa.text("event_type = 'work_order.overdue'"),
            sqlite_where=sa.text("event_type = 'work_order.overdue'"),
        )


def downgrade():
    op.drop_index(
        "uq_notifications_overdue_recipient_resource",
        table_name="notifications",
    )
