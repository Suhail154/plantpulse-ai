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
