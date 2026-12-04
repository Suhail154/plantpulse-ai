"""Assign equipment and gateway records to a factory."""

import uuid

from alembic import op
import sqlalchemy as sa

revision = "0009_equipment_factory_scope"
down_revision = "0008_factory_auth"
branch_labels = None
depends_on = None

LEGACY_FACTORY_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


def _add_factory_scope(table_name: str, bind) -> None:
    inspector = sa.inspect(bind)
    if not inspector.has_table(table_name):
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "factory_id" in columns:
        return
    op.add_column(table_name, sa.Column("factory_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        f"fk_{table_name}_factory_id",
        table_name,
        "factories",
        ["factory_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.execute(
        sa.text(f"UPDATE {table_name} SET factory_id = :factory_id WHERE factory_id IS NULL")
        .bindparams(factory_id=LEGACY_FACTORY_ID)
    )
    op.alter_column(table_name, "factory_id", nullable=False)
    op.create_index(f"ix_{table_name}_factory_id", table_name, ["factory_id"])


def upgrade():
    bind = op.get_bind()
    _add_factory_scope("equipment", bind)
    _add_factory_scope("gateway_status", bind)


def downgrade():
    raise RuntimeError(
        "Factory ownership is a data boundary. Use a reviewed data migration before downgrading."
    )
