"""Store document extraction diagnostics."""
from alembic import op
import sqlalchemy as sa

revision = "0026_document_extraction_diagnostics"
down_revision = "0025_local_document_storage"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("knowledge_documents")}
    if "extraction_diagnostics" not in columns:
        op.add_column("knowledge_documents", sa.Column("extraction_diagnostics", sa.JSON(), nullable=True))


def downgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("knowledge_documents")}
    if "extraction_diagnostics" in columns:
        op.drop_column("knowledge_documents", "extraction_diagnostics")
