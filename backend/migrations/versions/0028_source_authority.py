"""Add source authority metadata to knowledge documents."""
from alembic import op
import sqlalchemy as sa

revision = "0028_source_authority"
down_revision = "0027_knowledge_review"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("knowledge_documents")}
    if "source_authority" not in columns:
        op.add_column(
            "knowledge_documents",
            sa.Column("source_authority", sa.String(length=32), nullable=False, server_default=sa.text("'unknown'")),
        )
    if "authority_note" not in columns:
        op.add_column(
            "knowledge_documents",
            sa.Column("authority_note", sa.String(length=1000), nullable=True),
        )


def downgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("knowledge_documents")}
    if "authority_note" in columns:
        op.drop_column("knowledge_documents", "authority_note")
    if "source_authority" in columns:
        op.drop_column("knowledge_documents", "source_authority")
