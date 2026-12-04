"""Add preventive maintenance plans, generated runs, and work-order checklists."""
from alembic import op
import sqlalchemy as sa

revision = "0023_preventive_maintenance"
down_revision = "0022_notification_preferences"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("preventive_maintenance_plans"):
        op.create_table(
            "preventive_maintenance_plans",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("equipment_id", sa.Uuid(), sa.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("assigned_to_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("description", sa.String(2000), nullable=True),
            sa.Column("priority", sa.String(16), nullable=False, server_default="medium"),
            sa.Column("interval_days", sa.Integer(), nullable=True),
            sa.Column("interval_runtime_hours", sa.Float(), nullable=True),
            sa.Column("runtime_sensor_id", sa.Uuid(), sa.ForeignKey("sensors.id", ondelete="SET NULL"), nullable=True),
            sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("next_due_runtime_hours", sa.Float(), nullable=True),
            sa.Column("checklist", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("last_generated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.CheckConstraint("interval_days IS NULL OR interval_days > 0", name="ck_preventive_interval_days_positive"),
            sa.CheckConstraint("interval_runtime_hours IS NULL OR interval_runtime_hours > 0", name="ck_preventive_interval_runtime_positive"),
        )
        op.create_index("ix_preventive_plans_factory_active_due", "preventive_maintenance_plans", ["factory_id", "is_active", "next_due_at"])
        op.create_index("ix_preventive_maintenance_plans_factory_id", "preventive_maintenance_plans", ["factory_id"])
        op.create_index("ix_preventive_maintenance_plans_equipment_id", "preventive_maintenance_plans", ["equipment_id"])
    if inspector.has_table("work_orders"):
        columns = {c["name"] for c in sa.inspect(bind).get_columns("work_orders")}
        if "preventive_plan_id" not in columns:
            op.add_column("work_orders", sa.Column("preventive_plan_id", sa.Uuid(), sa.ForeignKey("preventive_maintenance_plans.id", ondelete="SET NULL"), nullable=True))
            op.create_index("ix_work_orders_preventive_plan_id", "work_orders", ["preventive_plan_id"])
        if "maintenance_checklist" not in columns:
            op.add_column("work_orders", sa.Column("maintenance_checklist", sa.JSON(), nullable=False, server_default="[]"))
        if "maintenance_checklist_completed_items" not in columns:
            op.add_column("work_orders", sa.Column("maintenance_checklist_completed_items", sa.JSON(), nullable=False, server_default="[]"))
        if "maintenance_checklist_notes" not in columns:
            op.add_column("work_orders", sa.Column("maintenance_checklist_notes", sa.String(1000), nullable=True))
    if not inspector.has_table("preventive_maintenance_runs"):
        op.create_table(
            "preventive_maintenance_runs",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("preventive_maintenance_plans.id", ondelete="CASCADE"), nullable=False),
            sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("cycle_key", sa.String(120), nullable=False),
            sa.Column("trigger_type", sa.String(24), nullable=False),
            sa.Column("measured_runtime_hours", sa.Float(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("plan_id", "cycle_key", name="uq_preventive_run_plan_cycle"),
        )
        op.create_index("ix_preventive_runs_factory_created", "preventive_maintenance_runs", ["factory_id", "created_at"])
        op.create_index("ix_preventive_maintenance_runs_factory_id", "preventive_maintenance_runs", ["factory_id"])
        op.create_index("ix_preventive_maintenance_runs_plan_id", "preventive_maintenance_runs", ["plan_id"])


def downgrade():
    op.drop_table("preventive_maintenance_runs")
    op.drop_index("ix_work_orders_preventive_plan_id", table_name="work_orders")
    op.drop_column("work_orders", "maintenance_checklist_notes")
    op.drop_column("work_orders", "maintenance_checklist_completed_items")
    op.drop_column("work_orders", "maintenance_checklist")
    op.drop_column("work_orders", "preventive_plan_id")
    op.drop_table("preventive_maintenance_plans")
