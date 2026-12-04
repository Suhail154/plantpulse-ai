"""Create maintenance knowledge documents and embedded chunks."""

from alembic import op
import sqlalchemy as sa

revision = "0004_maintenance_knowledge"
down_revision = "0003_anomaly_events"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_documents"):
        op.create_table(
            "knowledge_documents",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("title", sa.String(length=240), nullable=False),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("content_type", sa.String(length=100), nullable=False),
            sa.Column("equipment_type", sa.String(length=80), nullable=True),
            sa.Column("equipment_code", sa.String(length=64), nullable=True),
            sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("content_sha256"),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_chunks"):
        op.create_table(
            "knowledge_chunks",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("document_id", sa.Uuid(), nullable=False),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("page_number", sa.Integer(), nullable=True),
            sa.Column("content", sa.String(length=6000), nullable=False),
            sa.Column("embedding", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["knowledge_documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_knowledge_chunks_document_id",
            "knowledge_chunks",
            ["document_id"],
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("knowledge_chunks"):
        op.drop_index("ix_knowledge_chunks_document_id", table_name="knowledge_chunks")
        op.drop_table("knowledge_chunks")
    if sa.inspect(bind).has_table("knowledge_documents"):
        op.drop_table("knowledge_documents")
