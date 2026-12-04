from app.rag_service import content_hash, cosine_similarity, extract_text, split_into_chunks


def test_text_document_is_split_with_overlap_and_stable_hash():
    raw = ("Motor bearing inspection and lubrication procedure. " * 80).encode()
    pages = extract_text("manual.txt", "text/plain", raw)
    chunks = split_into_chunks(pages, chunk_size=180, overlap=30)
    assert len(chunks) > 1
    assert all(chunk["content"] for chunk in chunks)
    assert all(chunk["page_number"] is None for chunk in chunks)
    assert content_hash(raw) == content_hash(raw)
    assert content_hash(raw) != content_hash(b"different manual")


def test_cosine_similarity_ranks_matching_vectors():
    query = [1.0, 0.0, 0.0]
    assert cosine_similarity(query, [1.0, 0.0, 0.0]) == 1.0
    assert cosine_similarity(query, [0.0, 1.0, 0.0]) == 0.0
    assert cosine_similarity(query, [-1.0, 0.0, 0.0]) == -1.0


def test_cosine_similarity_handles_invalid_dimensions_and_zero_vectors():
    assert cosine_similarity([1.0], [1.0, 0.0]) == 0.0
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_text_extraction_rejects_non_utf8_content():
    import pytest

    with pytest.raises(ValueError, match="UTF-8"):
        extract_text("manual.txt", "text/plain", bytes([0xff, 0xfe]))


def test_embedding_requests_are_batched_and_ordered(monkeypatch):
    from types import SimpleNamespace
    from app import rag_service

    calls = []

    class FakeEmbeddings:
        def create(self, model, input):
            calls.append(len(input))
            # Return reverse order to verify ordering by provider index.
            return SimpleNamespace(data=[
                SimpleNamespace(index=index, embedding=[float(index)])
                for index in reversed(range(len(input)))
            ])

    class FakeClient:
        embeddings = FakeEmbeddings()

    monkeypatch.setattr(rag_service, "_client", lambda: FakeClient())
    vectors = rag_service.create_embeddings([f"text-{i}" for i in range(130)])
    assert calls == [64, 64, 2]
    assert vectors[0] == [0.0]
    assert vectors[-1] == [1.0]


def test_answer_citation_validation_requires_only_retrieved_sources():
    from app.rag_service import validate_answer_citations

    assert validate_answer_citations("Check the bearing [S1].", {"S1", "S2"})
    assert validate_answer_citations("Compare both readings [S1] and [S2].", {"S1", "S2"})
    assert not validate_answer_citations("Check the bearing [S3].", {"S1", "S2"})
    assert not validate_answer_citations("Check the bearing carefully.", {"S1", "S2"})
    assert not validate_answer_citations("No sources [S1] [S9].", {"S1", "S2"})


def test_embedding_vector_uses_json_for_sqlite_and_vector_for_postgres():
    from sqlalchemy.dialects import postgresql, sqlite
    from app.models import EmbeddingVector, KnowledgeChunk
    from sqlalchemy import select

    embedding_type = EmbeddingVector(1536)
    assert isinstance(embedding_type.load_dialect_impl(sqlite.dialect()), __import__("sqlalchemy").JSON)
    assert isinstance(embedding_type.load_dialect_impl(postgresql.dialect()), __import__("pgvector.sqlalchemy").sqlalchemy.Vector)

    expression = KnowledgeChunk.embedding.cosine_distance([0.0] * 1536)
    sql = str(select(expression).compile(dialect=postgresql.dialect()))
    assert "<=>" in sql
