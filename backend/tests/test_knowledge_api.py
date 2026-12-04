import io
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.routers import knowledge
from app import knowledge_ingestion
from app.models import KnowledgeIngestionJob


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()



def run_one_ingestion_job(monkeypatch):
    monkeypatch.setattr(knowledge_ingestion, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        return knowledge_ingestion.process_next_job(db)
    finally:
        db.close()


def test_upload_text_document_and_prevent_duplicate(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    content = ("Motor bearing lubrication and inspection procedure. " * 50).encode()
    first = client.post(
        "/api/v1/knowledge/documents",
        data={"title": "Motor maintenance guide", "equipment_type": "electric_motor"},
        files={"file": ("motor-guide.txt", io.BytesIO(content), "text/plain")},
    )
    assert first.status_code == 202
    assert first.json()["status"] == "queued"
    assert run_one_ingestion_job(monkeypatch) is True
    job_id = first.json()["job_id"]
    status = client.get(f"/api/v1/knowledge/ingestion-jobs/{job_id}")
    assert status.json()["status"] == "succeeded"
    document_id = status.json()["document_id"]

    second = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("motor-guide.txt", io.BytesIO(content), "text/plain")},
    )
    assert second.status_code == 202
    assert second.json()["duplicate"] is True
    assert second.json()["document_id"] == document_id


def test_ask_returns_citations_from_retrieved_document(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0]])
    monkeypatch.setattr(knowledge, "answer_with_sources", lambda question, blocks: "Inspect the bearing lubrication. [S1]")
    content = b"Inspect bearing lubrication at the maintenance interval specified by the manufacturer."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("bearing.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    response = client.post(
        "/api/v1/knowledge/ask",
        data={"question": "How should I inspect the bearing?"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is True
    assert "[S1]" in body["answer"]
    assert body["citations"][0]["document_title"] == "bearing.txt"
    assert body["citations"][0]["similarity"] == 1.0


def test_ask_declines_when_no_relevant_document_exists(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0]])
    response = client.post(
        "/api/v1/knowledge/ask",
        data={"question": "What is the bearing temperature limit?"},
    )
    assert response.status_code == 200
    assert response.json()["grounded"] is False
    assert response.json()["citations"] == []


def test_upload_rejects_unsupported_file_type(client):
    response = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("manual.exe", io.BytesIO(b"not a manual"), "application/octet-stream")},
    )
    assert response.status_code == 415


def test_ask_rejects_unknown_or_missing_citations(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0]])
    monkeypatch.setattr(knowledge, "answer_with_sources", lambda question, blocks: "The safe limit is 90 C [S99].")
    content = b"Inspect the bearing using the manufacturer maintenance procedure."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("bearing.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    unknown = client.post(
        "/api/v1/knowledge/ask",
        data={"question": "How do I inspect the bearing?"},
    )
    assert unknown.status_code == 200
    assert unknown.json()["grounded"] is False
    assert unknown.json()["citations"] == []
    assert "did not provide verifiable citations" in unknown.json()["answer"]

    monkeypatch.setattr(knowledge, "answer_with_sources", lambda question, blocks: "Inspect the bearing carefully.")
    missing = client.post(
        "/api/v1/knowledge/ask",
        data={"question": "How do I inspect the bearing?"},
    )
    assert missing.status_code == 200
    assert missing.json()["grounded"] is False
    assert missing.json()["citations"] == []


def test_delete_document_removes_its_chunks(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    content = b"Motor bearing lubrication and inspection instructions."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("motor.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    job_id = uploaded.json()["job_id"]
    job_status = client.get(f"/api/v1/knowledge/ingestion-jobs/{job_id}").json()
    document_id = job_status["document_id"]
    deleted = client.delete(f"/api/v1/knowledge/documents/{document_id}")
    assert deleted.status_code == 204
    assert client.get("/api/v1/knowledge/documents").json() == []

    response = client.post(
        "/api/v1/knowledge/ask",
        data={"question": "How should I inspect the motor bearing?"},
    )
    assert response.status_code == 200
    assert response.json()["grounded"] is False



def test_ingestion_job_retries_and_reports_terminal_failure(client, monkeypatch):
    content = b"Motor maintenance instructions that cannot currently be embedded."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("retry-guide.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    monkeypatch.setattr(
        knowledge_ingestion,
        "create_embeddings",
        lambda texts: (_ for _ in ()).throw(RuntimeError("provider unavailable")),
    )
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        for _ in range(3):
            assert knowledge_ingestion.process_next_job(db) is True
    finally:
        db.close()

    job_id = uploaded.json()["job_id"]
    status = client.get(f"/api/v1/knowledge/ingestion-jobs/{job_id}")
    assert status.status_code == 200
    assert status.json()["status"] == "failed"
    assert status.json()["attempts"] == 3
    assert "provider unavailable" in status.json()["error"]


def test_ingestion_job_status_returns_404_for_unknown_job(client):
    import uuid

    response = client.get(f"/api/v1/knowledge/ingestion-jobs/{uuid.uuid4()}")
    assert response.status_code == 404



def test_worker_recovers_stale_processing_job(client, monkeypatch):
    from datetime import datetime, timedelta, timezone

    content = b"Motor pump maintenance instructions for restart recovery."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("recovery.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    job_id = uploaded.json()["job_id"]

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        job = db.get(KnowledgeIngestionJob, uuid.UUID(job_id))
        job.status = "processing"
        job.started_at = datetime.now(timezone.utc) - timedelta(minutes=16)
        db.commit()
    finally:
        db.close()

    assert run_one_ingestion_job(monkeypatch) is True
    status = client.get(f"/api/v1/knowledge/ingestion-jobs/{job_id}")
    assert status.json()["status"] == "succeeded"
    assert status.json()["attempts"] == 1



def test_document_revision_preserves_history_and_uses_latest_for_rag(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    original = b"Motor manual revision one. Inspect bearing every 100 operating hours."
    first = client.post(
        "/api/v1/knowledge/documents",
        data={"title": "Motor maintenance manual", "equipment_type": "electric_motor", "equipment_code": "MTR-001"},
        files={"file": ("motor-v1.txt", io.BytesIO(original), "text/plain")},
    )
    assert first.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    first_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{first.json()['job_id']}").json()["document_id"]

    revised = b"Motor manual revision two. Inspect bearing every 50 operating hours."
    second = client.post(
        f"/api/v1/knowledge/documents/{first_id}/versions",
        data={"title": "Motor maintenance manual"},
        files={"file": ("motor-v2.txt", io.BytesIO(revised), "text/plain")},
    )
    assert second.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    second_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{second.json()['job_id']}").json()["document_id"]

    versions = client.get(f"/api/v1/knowledge/documents/{first_id}/versions").json()
    assert [item["version_number"] for item in versions] == [2, 1]
    assert [item["is_current"] for item in versions] == [True, False]
    current = client.get("/api/v1/knowledge/documents").json()
    assert len(current) == 1
    assert current[0]["id"] == second_id
    assert current[0]["version_number"] == 2

    stale_revision = client.post(
        f"/api/v1/knowledge/documents/{first_id}/versions",
        files={"file": ("motor-v3.txt", io.BytesIO(b"Revision three"), "text/plain")},
    )
    assert stale_revision.status_code == 409


def test_document_version_upload_rejects_missing_document(client):
    missing_id = uuid.uuid4()
    response = client.post(
        f"/api/v1/knowledge/documents/{missing_id}/versions",
        files={"file": ("manual.txt", io.BytesIO(b"new manual"), "text/plain")},
    )
    assert response.status_code == 404
