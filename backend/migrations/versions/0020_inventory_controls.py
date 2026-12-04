"""Add inventory reorder controls, reservations, and factory currency."""
from alembic import op
import sqlalchemy as sa

revision = "0020_inventory_controls"
down_revision = "0019_purchase_orders"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    factory_columns = {column["name"] for column in inspector.get_columns("factories")}
    if "currency_code" not in factory_columns:
        op.add_column("factories", sa.Column("currency_code", sa.String(3), nullable=False, server_default="INR"))

    part_columns = {column["name"] for column in inspector.get_columns("part_inventory")}
    if "reorder_level" not in part_columns:
        op.add_column("part_inventory", sa.Column("reorder_level", sa.Numeric(14, 3), nullable=False, server_default="0"))
    part_checks = {constraint.get("name") for constraint in inspector.get_check_constraints("part_inventory")}
    if "ck_part_inventory_nonnegative_reorder_level" not in part_checks:
        with op.batch_alter_table("part_inventory") as batch_op:
            batch_op.create_check_constraint(
                "ck_part_inventory_nonnegative_reorder_level",
                "reorder_level >= 0",
            )

    if not inspector.has_table("work_order_part_reservations"):
        op.create_table(
            "work_order_part_reservations",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("part_id", sa.Uuid(), sa.ForeignKey("part_inventory.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("quantity_reserved", sa.Numeric(14, 3), nullable=False),
            sa.Column("quantity_consumed", sa.Numeric(14, 3), nullable=False, server_default="0"),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.CheckConstraint("quantity_reserved > 0", name="ck_part_reservation_quantity_positive"),
            sa.CheckConstraint("quantity_consumed >= 0", name="ck_part_reservation_consumed_nonnegative"),
            sa.CheckConstraint("quantity_consumed <= quantity_reserved", name="ck_part_reservation_consumed_lte_reserved"),
        )
        op.create_index("ix_work_order_part_reservations_factory_id", "work_order_part_reservations", ["factory_id"])
        op.create_index("ix_work_order_part_reservations_work_order_id", "work_order_part_reservations", ["work_order_id"])
        op.create_index("ix_work_order_part_reservations_part_id", "work_order_part_reservations", ["part_id"])
        op.create_index("ix_part_reservations_factory_part_status", "work_order_part_reservations", ["factory_id", "part_id", "status"])
        op.create_index("ix_part_reservations_factory_order", "work_order_part_reservations", ["factory_id", "work_order_id"])


def downgrade():
    op.drop_table("work_order_part_reservations")
    op.drop_constraint("ck_part_inventory_nonnegative_reorder_level", "part_inventory", type_="check")
    op.drop_column("part_inventory", "reorder_level")
    op.drop_column("factories", "currency_code")
