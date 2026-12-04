"""Add device credential expiry."""

from alembic import op
import sqlalchemy as sa

revision = "0013_device_expiry"
down_revision = "0012_device_signing_keys"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("device_credentials")}
    if "expires_at" not in columns:
        op.add_column("device_credentials", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    raise RuntimeError("Credential expiry history is security-sensitive; use a reviewed archival migration.")
