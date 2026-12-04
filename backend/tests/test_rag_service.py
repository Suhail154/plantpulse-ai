from io import BytesIO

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

    monkeypatch.setattr(rag_service.settings, "rag_provider", "openai")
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
    from sqlalchemy import JSON, select
    from pgvector.sqlalchemy import Vector

    embedding_type = EmbeddingVector(1536)
    assert isinstance(embedding_type.load_dialect_impl(sqlite.dialect()), JSON)
    assert isinstance(embedding_type.load_dialect_impl(postgresql.dialect()), Vector)

    expression = KnowledgeChunk.embedding.cosine_distance([0.0] * 1536)
    sql = str(select(expression).compile(dialect=postgresql.dialect()))
    assert "<=>" in sql


def test_extract_text_uses_ocr_for_scanned_pdf_pages(monkeypatch):
    import sys
    import types
    from pypdf import PdfWriter
    from app.config import settings
    from app.rag_service import extract_text

    pdf_buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(pdf_buffer)

    class FakeBitmap:
        def to_pil(self):
            return object()

        def close(self):
            pass

    class FakePage:
        def render(self, scale):
            assert scale == settings.rag_ocr_dpi / 72
            return FakeBitmap()

        def close(self):
            pass

    class FakePdfDocument:
        def __init__(self, raw):
            self.raw = raw

        def __getitem__(self, index):
            assert index == 0
            return FakePage()

        def close(self):
            pass

    fake_pdfium = types.SimpleNamespace(PdfDocument=FakePdfDocument)
    fake_tesseract = types.SimpleNamespace(
        image_to_string=lambda image, lang: "Scanned bearing maintenance procedure"
    )
    monkeypatch.setitem(sys.modules, "pypdfium2", fake_pdfium)
    monkeypatch.setitem(sys.modules, "pytesseract", fake_tesseract)
    monkeypatch.setattr(settings, "rag_ocr_enabled", True)

    extracted = extract_text("scanned-manual.pdf", "application/pdf", pdf_buffer.getvalue())
    assert extracted == [(1, "Scanned bearing maintenance procedure")]


def test_extract_text_skips_ocr_when_disabled(monkeypatch):
    from pypdf import PdfWriter
    from app.config import settings
    from app.rag_service import extract_text

    pdf_buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(pdf_buffer)
    monkeypatch.setattr(settings, "rag_ocr_enabled", False)

    import pytest
    with pytest.raises(ValueError, match="No extractable PDF text"):
        extract_text("scanned-manual.pdf", "application/pdf", pdf_buffer.getvalue())


def test_extract_text_uses_ocr_when_pdf_page_has_only_sparse_selectable_text(monkeypatch):
    import sys
    import types
    from pypdf import PdfWriter
    from app.config import settings
    from app import rag_service

    pdf_buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(pdf_buffer)

    class FakePage:
        def extract_text(self):
            return "HEADER"

    class FakeReader:
        def __init__(self, stream):
            self.pages = [FakePage()]

    class FakeBitmap:
        def to_pil(self):
            return object()
        def close(self):
            pass

    class FakePdfPage:
        def render(self, scale):
            return FakeBitmap()
        def close(self):
            pass

    class FakePdfDocument:
        def __init__(self, raw):
            pass
        def __getitem__(self, index):
            assert index == 0
            return FakePdfPage()
        def close(self):
            pass

    monkeypatch.setattr(rag_service, "PdfReader", FakeReader)
    monkeypatch.setitem(sys.modules, "pypdfium2", types.SimpleNamespace(PdfDocument=FakePdfDocument))
    monkeypatch.setitem(sys.modules, "pytesseract", types.SimpleNamespace(
        image_to_string=lambda image, lang: "Complete scanned motor bearing maintenance procedure"
    ))
    monkeypatch.setattr(settings, "rag_ocr_enabled", True)
    monkeypatch.setattr(settings, "rag_ocr_min_text_chars", 20)

    extracted = rag_service.extract_text("mixed-manual.pdf", "application/pdf", pdf_buffer.getvalue())
    assert extracted == [(1, "Complete scanned motor bearing maintenance procedure")]


def test_local_document_storage_is_atomic_and_factory_scoped(tmp_path, monkeypatch):
    import uuid
    from app.config import settings
    from app.document_storage import delete_document_file, resolve_document_path, store_document

    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path))
    factory_id = uuid.uuid4()
    raw = b"Local motor maintenance manual"
    path = store_document(factory_id, content_hash(raw), "motor.pdf", raw)
    stored = resolve_document_path(path)
    assert stored.read_bytes() == raw
    assert stored.parent.name == str(factory_id)
    assert store_document(factory_id, content_hash(raw), "motor.pdf", raw) == path
    delete_document_file(path)
    assert not stored.exists()


def test_local_document_storage_rejects_path_outside_root(tmp_path, monkeypatch):
    import pytest
    from app.config import settings
    from app.document_storage import resolve_document_path

    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "safe"))
    outside = tmp_path / "outside.txt"
    outside.write_text("not a PlantPulse document")
    with pytest.raises(FileNotFoundError):
        resolve_document_path(str(outside))



def test_local_embeddings_are_deterministic_normalized_and_offline(monkeypatch):
    from app import rag_service
    monkeypatch.setattr(rag_service.settings, "rag_provider", "local")
    vectors = rag_service.create_embeddings(["motor bearing vibration", "motor bearing vibration", "pump pressure"])
    assert vectors[0] == vectors[1]
    assert len(vectors[0]) == 1536
    assert abs(sum(value * value for value in vectors[0]) - 1.0) < 1e-9
    assert rag_service.cosine_similarity(vectors[0], vectors[2]) < 1.0


def test_local_rag_answer_is_extractive_and_cites_sources(monkeypatch):
    from app import rag_service
    monkeypatch.setattr(rag_service.settings, "rag_provider", "local")
    answer = rag_service.answer_with_sources("How to inspect?", [
        {"citation": "S1", "content": "Inspect the bearing housing for visible damage."},
        {"citation": "S2", "content": "Check lubrication records against the OEM schedule."},
    ])
    assert "[S1]" in answer and "[S2]" in answer
    assert "not a confirmed diagnosis" in answer



def test_local_bm25_retrieval_prefers_motor_bearing_passage():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    bearing_doc = SimpleNamespace(title="Motor service manual")
    pump_doc = SimpleNamespace(title="Pump service manual")
    rows = [
        (SimpleNamespace(content="Inspect motor bearing temperature and vibration. Replace bearing if wear exceeds limits."), bearing_doc),
        (SimpleNamespace(content="Check pump seal leakage and verify discharge pressure."), pump_doc),
        (SimpleNamespace(content="Motor lubrication schedule and bearing inspection procedure."), bearing_doc),
    ]
    ranked = rank_local_chunks("How do I inspect motor bearings?", rows, top_k=3)
    assert len(ranked) == 2
    assert all(row[2] is bearing_doc for row in ranked)
    assert ranked[0][0] >= ranked[1][0]


def test_local_bm25_returns_no_results_for_unmatched_query():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    rows = [(SimpleNamespace(content="Inspect pump seals and discharge pressure."), object())]
    assert rank_local_chunks("wireless network password", rows, top_k=5) == []


def test_local_retrieval_evaluation_reports_metrics():
    from app.rag_evaluation import evaluate_local_retrieval

    corpus = [
        {"document_id": "motor", "content": "Motor bearing vibration and temperature inspection."},
        {"document_id": "pump", "content": "Pump seal leakage and discharge pressure."},
    ]
    cases = [
        {"question": "motor bearing vibration", "relevant_document_ids": ["motor"]},
        {"question": "pump seal leakage", "relevant_document_ids": ["pump"]},
    ]
    result = evaluate_local_retrieval(cases, corpus, top_k=1)
    assert result["evaluated_queries"] == 2
    assert result["precision_at_k"] == 1.0
    assert result["recall_at_k"] == 1.0
    assert result["mean_reciprocal_rank"] == 1.0
    assert result["unanswerable_queries"] == 0
    assert result["false_positive_rate_on_unanswerable"] is None


def test_local_retrieval_evaluation_measures_abstention():
    from app.rag_evaluation import evaluate_local_retrieval

    corpus = [
        {"document_id": "motor", "content": "Motor bearing vibration and temperature inspection."},
        {"document_id": "pump", "content": "Pump seal leakage and discharge pressure."},
    ]
    cases = [
        {"question": "motor bearing vibration", "relevant_document_ids": ["motor"]},
        {"question": "wireless network password", "relevant_document_ids": []},
    ]
    result = evaluate_local_retrieval(cases, corpus, top_k=2)
    assert result["evaluated_queries"] == 1
    assert result["unanswerable_queries"] == 1
    assert result["false_positive_rate_on_unanswerable"] == 0.0
    assert result["correct_abstention_rate"] == 1.0


def test_local_retrieval_evaluation_supports_abstention_only_suite():
    from app.rag_evaluation import evaluate_local_retrieval

    result = evaluate_local_retrieval(
        [{"question": "unrelated router password", "relevant_document_ids": []}],
        [{"document_id": "motor", "content": "Motor bearing inspection."}],
    )
    assert result["evaluated_queries"] == 0
    assert result["precision_at_k"] is None
    assert result["recall_at_k"] is None
    assert result["mean_reciprocal_rank"] is None
    assert result["correct_abstention_rate"] == 1.0


def test_local_retrieval_evaluation_rejects_empty_labels():
    import pytest
    from app.rag_evaluation import evaluate_local_retrieval

    with pytest.raises(ValueError):
        evaluate_local_retrieval(
            [],
            [{"document_id": "motor", "content": "Motor bearing inspection."}],
        )


def test_local_bm25_matches_common_maintenance_synonyms():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    bearing_doc = SimpleNamespace(title="Motor bearing manual")
    unrelated_doc = SimpleNamespace(title="Pump seal manual")
    rows = [
        (SimpleNamespace(content="Motor bearing temperature and vibration inspection procedure."), bearing_doc),
        (SimpleNamespace(content="Pump mechanical seal leakage inspection."), unrelated_doc),
    ]
    # "overheating" and "shaking" should match "temperature" and "vibration".
    ranked = rank_local_chunks("motor bearing overheating and shaking", rows, top_k=2)
    assert ranked
    assert ranked[0][2] is bearing_doc


def test_local_bm25_matches_grease_to_lubrication():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    doc = SimpleNamespace(title="Motor maintenance manual")
    rows = [(SimpleNamespace(content="Motor lubrication interval and approved lubricant quantity."), doc)]
    ranked = rank_local_chunks("motor grease schedule", rows, top_k=1)
    assert len(ranked) == 1
    assert ranked[0][2] is doc


def test_local_bm25_expands_common_maintenance_abbreviations():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    doc = SimpleNamespace(title="Motor inspection")
    rows = [(
        SimpleNamespace(content="Inspect motor bearing vibration and temperature readings."),
        doc,
    )]
    ranked = rank_local_chunks("mot brg vib temp", rows, top_k=1)
    assert len(ranked) == 1
    assert ranked[0][2] is doc


def test_local_bm25_prefers_exact_equipment_manual_over_generic_copy():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    exact = SimpleNamespace(
        title="Motor MTR-204 manual",
        equipment_type="electric_motor",
        equipment_code="MTR-204",
    )
    generic = SimpleNamespace(
        title="Generic motor guide",
        equipment_type=None,
        equipment_code=None,
    )
    passage = "Motor bearing vibration inspection and lubrication procedure."
    rows = [
        (SimpleNamespace(content=passage), generic),
        (SimpleNamespace(content=passage), exact),
    ]
    ranked = rank_local_chunks(
        "motor bearing vibration inspection",
        rows,
        top_k=2,
        equipment_type="electric_motor",
        equipment_code="MTR-204",
    )
    assert ranked[0][2] is exact
    assert ranked[0][0] > ranked[1][0]


def test_local_bm25_prefers_matching_equipment_type():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    pump = SimpleNamespace(title="Pump guide", equipment_type="pump", equipment_code=None)
    generic = SimpleNamespace(title="General guide", equipment_type=None, equipment_code=None)
    passage = "Check seal leakage and discharge pressure."
    ranked = rank_local_chunks(
        "check seal leakage and discharge pressure",
        [
            (SimpleNamespace(content=passage), generic),
            (SimpleNamespace(content=passage), pump),
        ],
        top_k=2,
        equipment_type="pump",
    )
    assert ranked[0][2] is pump


def test_local_bm25_uses_manual_title_for_short_asset_questions():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    bearing_manual = SimpleNamespace(title="Motor bearing inspection manual", filename="bearing-guide.pdf")
    pump_manual = SimpleNamespace(title="Pump seal service manual", filename="pump-guide.pdf")
    rows = [
        (SimpleNamespace(content="Inspect the assembly and record condition."), bearing_manual),
        (SimpleNamespace(content="Inspect the assembly and record condition."), pump_manual),
    ]
    ranked = rank_local_chunks("bearing manual", rows, top_k=2)
    assert ranked[0][2] is bearing_manual



def test_local_bm25_prefers_exact_multiword_phrase_over_scattered_terms():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    exact = SimpleNamespace(title="Motor guide", filename="motor-guide.txt")
    scattered = SimpleNamespace(title="General guide", filename="general-guide.txt")
    rows = [
        (
            SimpleNamespace(content="Inspect motor bearing vibration during routine checks."),
            exact,
        ),
        (
            SimpleNamespace(content="Motor records are stored separately. Bearing parts are inspected. Vibration data is reviewed later."),
            scattered,
        ),
    ]
    ranked = rank_local_chunks(
        "motor bearing vibration",
        rows,
        top_k=2,
    )
    assert len(ranked) == 2
    assert ranked[0][2] is exact


def test_local_bm25_phrase_boost_does_not_replace_evidence_gate():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    doc = SimpleNamespace(title="Motor manual")
    rows = [(SimpleNamespace(content="Motor bearing procedure."), doc)]
    assert rank_local_chunks(
        "motor bearing vibration temperature lubrication pressure current leakage noise speed",
        rows,
        top_k=5,
    ) == []

def test_local_bm25_rejects_passage_matching_only_one_of_many_query_terms():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    doc = SimpleNamespace(title="Bearing guide")
    rows = [(
        SimpleNamespace(content="Bearing inspection procedure."),
        doc,
    )]
    # One matching token out of six is insufficient evidence to surface a passage.
    assert rank_local_chunks(
        "bearing motor pump vibration temperature lubrication",
        rows,
        top_k=5,
    ) == []


def test_local_bm25_keeps_passage_with_sufficient_query_term_coverage():
    from types import SimpleNamespace
    from app.rag_service import rank_local_chunks

    doc = SimpleNamespace(title="Motor bearing manual")
    rows = [(
        SimpleNamespace(content="Inspect motor bearing vibration and temperature."),
        doc,
    )]
    ranked = rank_local_chunks(
        "motor bearing vibration temperature lubrication schedule",
        rows,
        top_k=5,
    )
    assert len(ranked) == 1
    assert ranked[0][2] is doc



def test_potential_source_conflicts_flags_different_values_for_shared_topic():
    from app.rag_service import find_potential_source_conflicts

    blocks = [
        {
            "citation": "S1",
            "document_id": "manual-a",
            "content": "Motor bearing operating temperature limit is 80 C.",
        },
        {
            "citation": "S2",
            "document_id": "manual-b",
            "content": "Motor bearing operating temperature limit is 90 C.",
        },
    ]
    conflicts = find_potential_source_conflicts(blocks)
    assert len(conflicts) == 1
    assert conflicts[0]["citations"] == ["S1", "S2"]
    assert conflicts[0]["values"] == [80.0, 90.0]


def test_potential_source_conflicts_ignores_same_document_and_unrelated_topics():
    from app.rag_service import find_potential_source_conflicts

    blocks = [
        {"citation": "S1", "document_id": "manual-a", "content": "Motor bearing temperature limit is 80 C."},
        {"citation": "S2", "document_id": "manual-a", "content": "Motor bearing temperature limit is 90 C."},
        {"citation": "S3", "document_id": "manual-c", "content": "Pump discharge pressure limit is 90 C."},
    ]
    assert find_potential_source_conflicts(blocks) == []


def test_local_answer_identifies_sources_and_warns_about_possible_discrepancy(monkeypatch):
    from app.config import settings
    from app.rag_service import answer_with_sources

    monkeypatch.setattr(settings, "rag_provider", "local")
    answer = answer_with_sources("motor bearing temperature", [
        {
            "citation": "S1",
            "document_id": "manual-a",
            "document_title": "Motor manual A",
            "page_number": 4,
            "content": "Motor bearing operating temperature limit is 80 C.",
        },
        {
            "citation": "S2",
            "document_id": "manual-b",
            "document_title": "Motor manual B",
            "page_number": 8,
            "content": "Motor bearing operating temperature limit is 90 C.",
        },
    ])
    assert "Motor manual A, page 4" in answer
    assert "Potential source discrepancy detected" in answer
    assert "false positive" in answer
    assert "do not choose, combine, or average" in answer



def test_text_extraction_reports_diagnostics():
    from app.rag_service import extract_text_with_diagnostics

    pages, report = extract_text_with_diagnostics("manual.txt", "text/plain", b"Motor bearing inspection procedure.")
    assert pages == [(None, "Motor bearing inspection procedure.")]
    assert report["format"] == "text"
    assert report["text_pages"] == 1
    assert report["ocr_pages"] == 0
    assert report["pages"][0]["method"] == "text"
    assert report["pages"][0]["characters"] > 0
    assert report["quality_status"] == "review_recommended"
    assert any(check["code"] == "very_little_text" for check in report["quality_checks"])
    assert report["total_extracted_characters"] == len("Motor bearing inspection procedure.")


def test_pdf_extraction_reports_page_methods_and_ocr_attempts(monkeypatch):
    import sys
    import types
    from pypdf import PdfWriter
    from app.config import settings
    from app import rag_service

    buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(buffer)

    class FakePage:
        def extract_text(self):
            return "HEADER"

    class FakeReader:
        def __init__(self, stream):
            self.pages = [FakePage()]

    class FakeBitmap:
        def to_pil(self):
            return object()
        def close(self):
            pass

    class FakePdfPage:
        def render(self, scale):
            return FakeBitmap()
        def close(self):
            pass

    class FakePdfDocument:
        def __init__(self, raw):
            pass
        def __getitem__(self, index):
            return FakePdfPage()
        def close(self):
            pass

    monkeypatch.setattr(rag_service, "PdfReader", FakeReader)
    monkeypatch.setitem(sys.modules, "pypdfium2", types.SimpleNamespace(PdfDocument=FakePdfDocument))
    monkeypatch.setitem(sys.modules, "pytesseract", types.SimpleNamespace(
        image_to_string=lambda image, lang: "Scanned motor maintenance procedure with detailed bearing inspection"
    ))
    monkeypatch.setattr(settings, "rag_ocr_enabled", True)
    monkeypatch.setattr(settings, "rag_ocr_min_text_chars", 20)

    pages, report = rag_service.extract_text_with_diagnostics("manual.pdf", "application/pdf", buffer.getvalue())
    assert pages[0][0] == 1
    assert report["total_pages"] == 1
    assert report["ocr_pages"] == 1
    assert report["pages"][0]["method"] == "ocr"
    assert report["pages"][0]["ocr_attempted"] is True



def test_extraction_quality_check_does_not_flag_substantial_text():
    from app.rag_service import _add_extraction_quality_checks

    report = _add_extraction_quality_checks({
        "format": "text",
        "total_pages": 1,
        "text_pages": 1,
        "ocr_pages": 0,
        "empty_pages": 0,
        "pages": [{"page_number": None, "method": "text", "characters": 500, "ocr_attempted": False}],
    })
    assert report["quality_status"] == "no_obvious_extraction_issues"
    assert report["quality_checks"] == []


def test_extraction_quality_check_flags_empty_and_sparse_pdf_pages():
    from app.rag_service import _add_extraction_quality_checks

    report = _add_extraction_quality_checks({
        "format": "pdf",
        "total_pages": 2,
        "text_pages": 1,
        "ocr_pages": 0,
        "empty_pages": 1,
        "pages": [
            {"page_number": 1, "method": "text", "characters": 12, "ocr_attempted": False},
            {"page_number": 2, "method": "no_text", "characters": 0, "ocr_attempted": True},
        ],
    })
    codes = {check["code"] for check in report["quality_checks"]}
    assert codes == {"very_little_text", "empty_pages", "sparse_pages"}
    assert report["quality_status"] == "review_recommended"
