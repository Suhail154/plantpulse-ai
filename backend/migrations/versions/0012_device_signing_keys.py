"""Add Ed25519 public keys for signed device telemetry."""

from alembic import op
import sqlalchemy as sa

revision = "0012_device_signing_keys"
down_revision = "0011_device_credentials"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("device_credentials")}
    if "public_key_pem" not in columns:
        op.add_column("device_credentials", sa.Column("public_key_pem", sa.String(length=2000), nullable=True))


def downgrade():
    raise RuntimeError("Device signing identity history is security-sensitive; use a reviewed archival migration.")
