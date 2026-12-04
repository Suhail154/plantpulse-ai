"""Create immutable-style factory audit log records."""

from alembic import op
import sqlalchemy as sa

revision = "0010_audit_logs"
down_revision = "0009_equipment_factory_scope"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("audit_logs"):
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("action", sa.String(80), nullable=False),
            sa.Column("resource_type", sa.String(80), nullable=False),
            sa.Column("resource_id", sa.String(100), nullable=True),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_audit_logs_factory_id", "audit_logs", ["factory_id"])
        op.create_index("ix_audit_logs_factory_created", "audit_logs", ["factory_id", "created_at"])


def downgrade():
    raise RuntimeError("Audit history must be retained; use a reviewed archival migration.")
