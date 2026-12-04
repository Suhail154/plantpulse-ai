"""Initial schema baseline.

For existing development databases created by the earlier create_all startup,
this migration creates only missing tables, then records the baseline revision.
"""
from alembic import op
from app.database import Base
from app import models  # noqa: F401

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade():
    raise RuntimeError(
        "The initial baseline migration is intentionally non-reversible because "
        "it may have adopted tables containing existing factory telemetry."
    )
