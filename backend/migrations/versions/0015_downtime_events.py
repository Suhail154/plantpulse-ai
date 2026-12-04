"""Add factory-scoped downtime events."""
from alembic import op
import sqlalchemy as sa

revision = "0015_downtime_events"
down_revision = "0014_work_orders"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("downtime_events"):
        op.create_table(
            "downtime_events",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("equipment_id", sa.Uuid(), sa.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="SET NULL"), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("category", sa.String(64), nullable=False, server_default="unclassified"),
            sa.Column("description", sa.String(2000), nullable=True),
            sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_downtime_events_factory_id", "downtime_events", ["factory_id"])
        op.create_index("ix_downtime_events_equipment_id", "downtime_events", ["equipment_id"])
        op.create_index("ix_downtime_events_factory_started", "downtime_events", ["factory_id", "started_at"])
        op.create_index("uq_downtime_events_one_open_per_equipment", "downtime_events", ["equipment_id"], unique=True,
            postgresql_where=sa.text("restored_at IS NULL"), sqlite_where=sa.text("restored_at IS NULL"))


def downgrade():
    op.drop_table("downtime_events")
