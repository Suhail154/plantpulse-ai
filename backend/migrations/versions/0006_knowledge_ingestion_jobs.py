"""Add durable maintenance document ingestion jobs."""

from alembic import op
import sqlalchemy as sa

revision = "0006_knowledge_ingestion_jobs"
down_revision = "0005_pgvector_index"
branch_labels = None
depends_on = None


def upgrade():
    # The M1 baseline uses current model metadata and may already have created this table.
    if sa.inspect(op.get_bind()).has_table("knowledge_ingestion_jobs"):
        return
    op.create_table(
        "knowledge_ingestion_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("equipment_type", sa.String(length=80), nullable=True),
        sa.Column("equipment_code", sa.String(length=64), nullable=True),
        sa.Column("raw_content", sa.LargeBinary(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=1000), nullable=True),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["knowledge_documents.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_ingestion_jobs_status_created",
        "knowledge_ingestion_jobs",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_knowledge_ingestion_jobs_content_hash",
        "knowledge_ingestion_jobs",
        ["content_sha256"],
    )


def downgrade():
    op.drop_index("ix_knowledge_ingestion_jobs_content_hash", table_name="knowledge_ingestion_jobs")
    op.drop_index("ix_knowledge_ingestion_jobs_status_created", table_name="knowledge_ingestion_jobs")
    op.drop_table("knowledge_ingestion_jobs")
