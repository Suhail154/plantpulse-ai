"""Add document version history and current-revision tracking."""

from alembic import op
import sqlalchemy as sa

revision = "0007_document_versioning"
down_revision = "0006_knowledge_ingestion_jobs"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_documents"):
        return

    columns = {column["name"] for column in inspector.get_columns("knowledge_documents")}
    if "document_series_id" not in columns:
        op.add_column("knowledge_documents", sa.Column("document_series_id", sa.Uuid(), nullable=True))
        op.add_column("knowledge_documents", sa.Column("version_number", sa.Integer(), nullable=True))
        op.add_column("knowledge_documents", sa.Column("is_current", sa.Boolean(), nullable=True))
        op.execute("UPDATE knowledge_documents SET document_series_id = id, version_number = 1, is_current = TRUE")
        op.alter_column("knowledge_documents", "document_series_id", nullable=False)
        op.alter_column("knowledge_documents", "version_number", nullable=False)
        op.alter_column("knowledge_documents", "is_current", nullable=False, server_default=sa.true())
        op.create_unique_constraint(
            "uq_knowledge_document_series_version", "knowledge_documents",
            ["document_series_id", "version_number"],
        )
        op.create_index(
            "ix_knowledge_documents_current", "knowledge_documents",
            ["document_series_id", "is_current"],
        )

    job_columns = {column["name"] for column in sa.inspect(bind).get_columns("knowledge_ingestion_jobs")}
    if "supersedes_document_id" not in job_columns:
        op.add_column(
            "knowledge_ingestion_jobs",
            sa.Column("supersedes_document_id", sa.Uuid(), nullable=True),
        )
        op.create_foreign_key(
            "fk_knowledge_ingestion_jobs_supersedes_document_id",
            "knowledge_ingestion_jobs", "knowledge_documents",
            ["supersedes_document_id"], ["id"], ondelete="SET NULL",
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("knowledge_ingestion_jobs"):
        columns = {column["name"] for column in inspector.get_columns("knowledge_ingestion_jobs")}
        if "supersedes_document_id" in columns:
            op.drop_constraint(
                "fk_knowledge_ingestion_jobs_supersedes_document_id",
                "knowledge_ingestion_jobs", type_="foreignkey",
            )
            op.drop_column("knowledge_ingestion_jobs", "supersedes_document_id")
    if inspector.has_table("knowledge_documents"):
        columns = {column["name"] for column in inspector.get_columns("knowledge_documents")}
        if "document_series_id" in columns:
            op.drop_index("ix_knowledge_documents_current", table_name="knowledge_documents")
            op.drop_constraint(
                "uq_knowledge_document_series_version",
                "knowledge_documents", type_="unique",
            )
            op.drop_column("knowledge_documents", "is_current")
            op.drop_column("knowledge_documents", "version_number")
            op.drop_column("knowledge_documents", "document_series_id")
