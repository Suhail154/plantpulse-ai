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

    inspector = sa.inspect(bind)
    if inspector.has_table("sensor_readings"):
        columns = {column["name"] for column in inspector.get_columns("sensor_readings")}
        if "factory_id" not in columns:
            op.add_column("sensor_readings", sa.Column("factory_id", sa.Uuid(), nullable=True))
            op.execute(sa.text("UPDATE sensor_readings AS reading SET factory_id = equipment.factory_id FROM sensors AS sensor JOIN equipment ON equipment.id = sensor.equipment_id WHERE reading.sensor_id = sensor.id"))
            op.execute(sa.text("UPDATE sensor_readings SET factory_id = :factory_id WHERE factory_id IS NULL").bindparams(factory_id=LEGACY_FACTORY_ID))
            op.create_foreign_key("fk_sensor_readings_factory_id", "sensor_readings", "factories", ["factory_id"], ["id"], ondelete="CASCADE")
            op.alter_column("sensor_readings", "factory_id", nullable=False)
            op.create_index("ix_sensor_readings_factory_id", "sensor_readings", ["factory_id"])

        unique_constraints = sa.inspect(bind).get_unique_constraints("sensor_readings")
        legacy_event_constraint = next((item["name"] for item in unique_constraints if item.get("column_names") == ["event_id"]), None)
        if legacy_event_constraint:
            op.drop_constraint(legacy_event_constraint, "sensor_readings", type_="unique")
        if not any(item.get("column_names") == ["factory_id", "event_id"] for item in sa.inspect(bind).get_unique_constraints("sensor_readings")):
            op.create_unique_constraint("uq_sensor_readings_factory_event_id", "sensor_readings", ["factory_id", "event_id"])

def downgrade():
    raise RuntimeError(
        "Factory ownership is a data boundary. Use a reviewed data migration before downgrading."
    )
