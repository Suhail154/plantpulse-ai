"""Convert maintenance embeddings to pgvector and add HNSW cosine index."""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0005_pgvector_index"
down_revision = "0004_maintenance_knowledge"
branch_labels = None
depends_on = None

VECTOR_DIMENSIONS = 1536
INDEX_NAME = "ix_knowledge_chunks_embedding_hnsw"


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        # SQLite remains the lightweight unit-test dialect and stores vectors as JSON.
        return

    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_chunks"):
        return

    columns = {column["name"]: column for column in inspector.get_columns("knowledge_chunks")}
    embedding_column = columns.get("embedding")
    if embedding_column is None:
        raise RuntimeError("knowledge_chunks.embedding is missing; cannot enable pgvector.")

    if not isinstance(embedding_column["type"], Vector):
        op.alter_column(
            "knowledge_chunks",
            "embedding",
            existing_type=embedding_column["type"],
            type_=Vector(VECTOR_DIMENSIONS),
            existing_nullable=False,
            postgresql_using=f"embedding::text::vector({VECTOR_DIMENSIONS})",
        )

    existing_indexes = {item["name"] for item in sa.inspect(bind).get_indexes("knowledge_chunks")}
    if INDEX_NAME not in existing_indexes:
        op.execute(
            f"CREATE INDEX {INDEX_NAME} ON knowledge_chunks "
            f"USING hnsw (embedding vector_cosine_ops)"
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_chunks"):
        return

    existing_indexes = {item["name"] for item in inspector.get_indexes("knowledge_chunks")}
    if INDEX_NAME in existing_indexes:
        op.drop_index(INDEX_NAME, table_name="knowledge_chunks")

    columns = {column["name"]: column for column in sa.inspect(bind).get_columns("knowledge_chunks")}
    embedding_column = columns.get("embedding")
    if embedding_column and isinstance(embedding_column["type"], Vector):
        op.alter_column(
            "knowledge_chunks",
            "embedding",
            existing_type=Vector(VECTOR_DIMENSIONS),
            type_=sa.JSON(),
            existing_nullable=False,
            postgresql_using="embedding::text::json",
        )
