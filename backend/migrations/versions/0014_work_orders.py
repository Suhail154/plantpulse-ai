"""Add factory-scoped maintenance work orders."""

from alembic import op
import sqlalchemy as sa

revision = "0014_work_orders"
down_revision = "0013_device_expiry"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("work_orders"):
        op.create_table(
            "work_orders",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("equipment_id", sa.Uuid(), sa.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("assigned_to_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("description", sa.String(4000), nullable=True),
            sa.Column("priority", sa.String(16), nullable=False, server_default="medium"),
            sa.Column("status", sa.String(24), nullable=False, server_default="open"),
            sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_work_orders_factory_id", "work_orders", ["factory_id"])
        op.create_index("ix_work_orders_equipment_id", "work_orders", ["equipment_id"])
        op.create_index("ix_work_orders_factory_status_created", "work_orders", ["factory_id", "status", "created_at"])
        op.create_index("ix_work_orders_factory_assignee_status", "work_orders", ["factory_id", "assigned_to_user_id", "status"])


def downgrade():
    op.drop_table("work_orders")
