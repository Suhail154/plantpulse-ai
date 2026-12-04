"""Add parts inventory, work-order parts usage, and labor entries."""
from alembic import op
import sqlalchemy as sa

revision = "0018_parts_labor"
down_revision = "0017_overdue_notification_guard"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("part_inventory"):
        op.create_table(
            "part_inventory",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("part_number", sa.String(80), nullable=False),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("description", sa.String(1000), nullable=True),
            sa.Column("unit", sa.String(24), nullable=False, server_default="each"),
            sa.Column("quantity_on_hand", sa.Numeric(14, 3), nullable=False, server_default="0"),
            sa.Column("unit_cost", sa.Numeric(12, 2), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("factory_id", "part_number", name="uq_part_inventory_factory_number"),
            sa.CheckConstraint("quantity_on_hand >= 0", name="ck_part_inventory_nonnegative_stock"),
            sa.CheckConstraint("unit_cost >= 0", name="ck_part_inventory_nonnegative_cost"),
        )
        op.create_index("ix_part_inventory_factory_id", "part_inventory", ["factory_id"])
        op.create_index("ix_part_inventory_factory_name", "part_inventory", ["factory_id", "name"])

    if not inspector.has_table("work_order_part_usage"):
        op.create_table(
            "work_order_part_usage",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("part_id", sa.Uuid(), sa.ForeignKey("part_inventory.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("quantity", sa.Numeric(14, 3), nullable=False),
            sa.Column("unit_cost_snapshot", sa.Numeric(12, 2), nullable=False),
            sa.Column("notes", sa.String(1000), nullable=True),
            sa.Column("recorded_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.CheckConstraint("quantity > 0", name="ck_work_order_part_quantity_positive"),
            sa.CheckConstraint("unit_cost_snapshot >= 0", name="ck_work_order_part_cost_nonnegative"),
        )
        op.create_index("ix_work_order_part_usage_factory_id", "work_order_part_usage", ["factory_id"])
        op.create_index("ix_work_order_part_usage_work_order_id", "work_order_part_usage", ["work_order_id"])
        op.create_index("ix_work_order_part_usage_part_id", "work_order_part_usage", ["part_id"])
        op.create_index("ix_work_order_part_usage_factory_order", "work_order_part_usage", ["factory_id", "work_order_id"])

    if not inspector.has_table("work_order_labor_entries"):
        op.create_table(
            "work_order_labor_entries",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("technician_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("hours", sa.Numeric(8, 2), nullable=False),
            sa.Column("hourly_rate", sa.Numeric(12, 2), nullable=False),
            sa.Column("notes", sa.String(1000), nullable=True),
            sa.Column("recorded_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("performed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.CheckConstraint("hours > 0", name="ck_work_order_labor_hours_positive"),
            sa.CheckConstraint("hourly_rate >= 0", name="ck_work_order_labor_rate_nonnegative"),
        )
        op.create_index("ix_work_order_labor_entries_factory_id", "work_order_labor_entries", ["factory_id"])
        op.create_index("ix_work_order_labor_entries_work_order_id", "work_order_labor_entries", ["work_order_id"])
        op.create_index("ix_work_order_labor_entries_technician_user_id", "work_order_labor_entries", ["technician_user_id"])
        op.create_index("ix_work_order_labor_factory_order", "work_order_labor_entries", ["factory_id", "work_order_id"])


def downgrade():
    op.drop_table("work_order_labor_entries")
    op.drop_table("work_order_part_usage")
    op.drop_table("part_inventory")
