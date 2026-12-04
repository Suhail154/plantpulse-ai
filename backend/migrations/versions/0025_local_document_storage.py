"""Persist local paths for original knowledge documents."""
from alembic import op
import sqlalchemy as sa

revision = "0025_local_document_storage"
down_revision = "0024_anomaly_triage"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("knowledge_documents")}
    if "storage_path" not in columns:
        op.add_column("knowledge_documents", sa.Column("storage_path", sa.String(length=1000), nullable=True))


def downgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("knowledge_documents")}
    if "storage_path" in columns:
        op.drop_column("knowledge_documents", "storage_path")
