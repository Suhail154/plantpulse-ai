import os

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.models import Factory, KnowledgeChunk, KnowledgeDocument


DATABASE_URL = os.getenv("PGVECTOR_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL pgvector integration database is not configured")


def test_postgres_pgvector_cosine_search_and_hnsw_index():
    engine = create_engine(DATABASE_URL)
    vector = [1.0] + [0.0] * 1535
    factory = Factory(name="pgvector integration fixture", slug="pgvector-ci-fixture")
    document = KnowledgeDocument(
        factory_id=None,
        title="pgvector integration fixture",
        filename="pgvector-fixture.txt",
        content_sha256="f" * 64,
        content_type="text/plain",
    )

    try:
        with Session(engine) as session:
            session.add(factory)
            session.flush()
            document.factory_id = factory.id
            session.add(document)
            session.flush()
            chunk = KnowledgeChunk(
                document_id=document.id,
                chunk_index=0,
                page_number=None,
                content="Test vector for PostgreSQL cosine retrieval.",
                embedding=vector,
            )
            session.add(chunk)
            session.commit()

            distance_expression = KnowledgeChunk.embedding.cosine_distance(vector)
            distance = session.execute(
                select(distance_expression).where(KnowledgeChunk.id == chunk.id)
            ).scalar_one()
            assert distance == pytest.approx(0.0, abs=1e-6)

            legacy_chunk = session.query(KnowledgeChunk).join(KnowledgeDocument).filter(
                KnowledgeDocument.title == "legacy-pgvector-migration-fixture"
            ).one()
            legacy_document = session.query(KnowledgeDocument).filter_by(
                title="legacy-pgvector-migration-fixture"
            ).one()
            assert legacy_document.document_series_id == legacy_document.id
            assert legacy_document.version_number == 1
            assert legacy_document.is_current is True

            legacy_distance = session.execute(
                select(KnowledgeChunk.embedding.cosine_distance(vector)).where(
                    KnowledgeChunk.id == legacy_chunk.id
                )
            ).scalar_one()
            assert legacy_distance == pytest.approx(0.0, abs=1e-6)

            indexes = session.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE tablename = 'knowledge_chunks' "
                    "AND indexname = 'ix_knowledge_chunks_embedding_hnsw'"
                )
            ).scalars().all()
            assert len(indexes) == 1
            assert "using hnsw" in indexes[0].lower()
    finally:
        with Session(engine) as session:
            existing = session.query(KnowledgeDocument).filter_by(
                content_sha256="f" * 64
            ).first()
            if existing is not None:
                session.delete(existing)
                session.commit()
            factory_row = session.query(Factory).filter_by(slug="pgvector-ci-fixture").first()
            if factory_row is not None:
                session.delete(factory_row)
                session.commit()
        engine.dispose()
