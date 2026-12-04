"""Add supplier and purchase-order receiving workflow."""
from alembic import op
import sqlalchemy as sa

revision = "0019_purchase_orders"
down_revision = "0018_parts_labor"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("suppliers"):
        op.create_table(
            "suppliers",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(180), nullable=False),
            sa.Column("contact_name", sa.String(160), nullable=True),
            sa.Column("email", sa.String(255), nullable=True),
            sa.Column("phone", sa.String(40), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("factory_id", "name", name="uq_suppliers_factory_name"),
        )
        op.create_index("ix_suppliers_factory_id", "suppliers", ["factory_id"])
        op.create_index("ix_suppliers_factory_active", "suppliers", ["factory_id", "is_active"])

    if not inspector.has_table("purchase_orders"):
        op.create_table(
            "purchase_orders",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("supplier_id", sa.Uuid(), sa.ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
            sa.Column("expected_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("notes", sa.String(2000), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_purchase_orders_factory_id", "purchase_orders", ["factory_id"])
        op.create_index("ix_purchase_orders_supplier_id", "purchase_orders", ["supplier_id"])
        op.create_index("ix_purchase_orders_factory_status_created", "purchase_orders", ["factory_id", "status", "created_at"])

    if not inspector.has_table("purchase_order_lines"):
        op.create_table(
            "purchase_order_lines",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("purchase_order_id", sa.Uuid(), sa.ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("part_id", sa.Uuid(), sa.ForeignKey("part_inventory.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("quantity_ordered", sa.Numeric(14, 3), nullable=False),
            sa.Column("quantity_received", sa.Numeric(14, 3), nullable=False, server_default="0"),
            sa.Column("unit_cost", sa.Numeric(12, 2), nullable=False),
            sa.UniqueConstraint("purchase_order_id", "part_id", name="uq_purchase_order_line_part"),
            sa.CheckConstraint("quantity_ordered > 0", name="ck_purchase_order_quantity_positive"),
            sa.CheckConstraint("quantity_received >= 0", name="ck_purchase_order_received_nonnegative"),
            sa.CheckConstraint("quantity_received <= quantity_ordered", name="ck_purchase_order_received_lte_ordered"),
            sa.CheckConstraint("unit_cost >= 0", name="ck_purchase_order_unit_cost_nonnegative"),
        )
        op.create_index("ix_purchase_order_lines_factory_id", "purchase_order_lines", ["factory_id"])
        op.create_index("ix_purchase_order_lines_purchase_order_id", "purchase_order_lines", ["purchase_order_id"])
        op.create_index("ix_purchase_order_lines_part_id", "purchase_order_lines", ["part_id"])
        op.create_index("ix_purchase_order_lines_factory_order", "purchase_order_lines", ["factory_id", "purchase_order_id"])


def downgrade():
    op.drop_table("purchase_order_lines")
    op.drop_table("purchase_orders")
    op.drop_table("suppliers")
