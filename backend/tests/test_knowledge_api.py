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
from app.models import AnomalyEvent, AuditLog, KnowledgeIngestionJob, Sensor, SensorReading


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
        registered = test_client.post("/api/v1/auth/register", json={
            "factory_name": "Test Factory",
            "full_name": "Test Admin",
            "email": "admin@testfactory.example",
            "password": "Strong-Test-Password-123!",
        })
        assert registered.status_code == 201
        test_client.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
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
    library = client.get("/api/v1/knowledge/documents")
    assert library.status_code == 200
    report = library.json()[0]["extraction_diagnostics"]
    assert report["format"] == "text"
    assert report["text_pages"] == 1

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
    document_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}").json()["document_id"]
    assert client.post(f"/api/v1/knowledge/documents/{document_id}/review", data={"status": "approved"}).status_code == 200

    response = client.post(
        "/api/v1/knowledge/ask",
        data={"question": "How should I inspect the bearing?"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is True
    assert "[S1]" in body["answer"]
    assert body["citations"][0]["document_title"] == "bearing.txt"
    assert body["citations"][0]["retrieval_score"] > 0
    assert body["citations"][0]["score_type"] == "bm25"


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
        data={"question": "How do I inspect the bearing?", "include_unapproved": "true"},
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


def test_delete_document_requires_non_current_archived_version(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    content = b"Motor bearing lubrication and inspection instructions."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("motor.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    document_id = client.get(
        f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}"
    ).json()["document_id"]

    blocked = client.delete(f"/api/v1/knowledge/documents/{document_id}")
    assert blocked.status_code == 409

    archived = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "archived", "note": "Withdrawn before replacement."},
    )
    assert archived.status_code == 200
    revision = client.post(
        f"/api/v1/knowledge/documents/{document_id}/versions",
        files={"file": ("motor-revision.txt", io.BytesIO(b"Updated motor bearing maintenance instructions."), "text/plain")},
    )
    assert revision.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    purged = client.delete(f"/api/v1/knowledge/documents/{document_id}")
    assert purged.status_code == 204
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
    asset = client.post("/api/v1/equipment", json={
        "equipment_code": "MTR-001", "name": "Revision test motor", "equipment_type": "electric_motor"
    })
    assert asset.status_code == 201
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


def test_knowledge_endpoints_require_authentication(client):
    client.headers.pop("Authorization", None)
    response = client.get("/api/v1/knowledge/documents")
    assert response.status_code == 401


def test_factory_documents_are_isolated(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    content = b"Factory A confidential motor maintenance procedure."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("private.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    job_id = uploaded.json()["job_id"]
    document_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{job_id}").json()["document_id"]

    other = TestClient(app)
    second_factory = other.post("/api/v1/auth/register", json={
        "factory_name": "Other Factory",
        "full_name": "Other Admin",
        "email": "admin@otherfactory.example",
        "password": "Another-Strong-Password-123!",
    })
    assert second_factory.status_code == 201
    other.headers["Authorization"] = "Bearer " + second_factory.json()["access_token"]
    assert other.get("/api/v1/knowledge/documents").json() == []
    # Identical bytes in separate factories are separate tenant-owned documents.
    other_upload = other.post(
        "/api/v1/knowledge/documents",
        files={"file": ("private.txt", io.BytesIO(content), "text/plain")},
    )
    assert other_upload.status_code == 202
    assert other_upload.json()["duplicate"] is False
    assert other.get(f"/api/v1/knowledge/documents/{document_id}/versions").status_code == 404
    assert other.get(f"/api/v1/knowledge/ingestion-jobs/{job_id}").status_code == 404
    other.close()


def test_factory_admin_can_create_limited_role_user(client):
    created = client.post("/api/v1/auth/users", json={
        "full_name": "Maintenance Engineer",
        "email": "engineer@testfactory.example",
        "password": "Engineer-Strong-Password-123!",
        "role": "maintenance_engineer",
    })
    assert created.status_code == 201
    assert created.json()["role"] == "maintenance_engineer"
    assert created.json()["factory_id"] == client.get("/api/v1/auth/me").json()["factory_id"]


def test_technician_cannot_upload_knowledge_documents(client):
    created = client.post("/api/v1/auth/users", json={
        "full_name": "Technician",
        "email": "technician@testfactory.example",
        "password": "Technician-Strong-Password-123!",
        "role": "technician",
    })
    assert created.status_code == 201
    login = client.post("/api/v1/auth/token", data={
        "username": "technician@testfactory.example",
        "password": "Technician-Strong-Password-123!",
    })
    assert login.status_code == 200
    original = client.headers["Authorization"]
    client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    denied = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("manual.txt", io.BytesIO(b"Maintenance content"), "text/plain")},
    )
    assert denied.status_code == 403
    client.headers["Authorization"] = original



def test_original_document_can_be_downloaded_and_deleted_from_local_storage(client, monkeypatch, tmp_path):
    from app.config import settings
    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "knowledge"))
    monkeypatch.setattr(knowledge_ingestion, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    content = b"Original pump maintenance manual with inspection guidance."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("pump-manual.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    job = client.get(f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}").json()
    document_id = job["document_id"]

    downloaded = client.get(f"/api/v1/knowledge/documents/{document_id}/download")
    assert downloaded.status_code == 200
    assert downloaded.content == content
    assert "pump-manual.txt" in downloaded.headers["content-disposition"]

    blocked = client.delete(f"/api/v1/knowledge/documents/{document_id}")
    assert blocked.status_code == 409

    archived = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "archived", "note": "Withdrawn before replacement."},
    )
    assert archived.status_code == 200
    revision = client.post(
        f"/api/v1/knowledge/documents/{document_id}/versions",
        files={"file": ("pump-manual-v2.txt", io.BytesIO(b"Updated pump maintenance manual with inspection guidance."), "text/plain")},
    )
    assert revision.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    deleted = client.delete(f"/api/v1/knowledge/documents/{document_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/knowledge/documents/{document_id}/download").status_code == 404


def test_original_document_download_rejects_modified_storage_and_audits_failure(client, monkeypatch, tmp_path):
    from app.config import settings
    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "knowledge"))
    monkeypatch.setattr(knowledge_ingestion, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("integrity.txt", io.BytesIO(b"Original maintenance content."), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    document_id = client.get(
        f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}"
    ).json()["document_id"]

    stored_files = [path for path in (tmp_path / "knowledge").rglob("*") if path.is_file()]
    assert len(stored_files) == 1
    stored_files[0].write_bytes(b"Modified content that no longer matches the original hash.")

    response = client.get(f"/api/v1/knowledge/documents/{document_id}/download")
    assert response.status_code == 409
    assert "SHA-256 integrity check" in response.json()["detail"]

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        event = db.scalar(
            select(AuditLog).where(
                AuditLog.action == "knowledge_document.integrity_check_failed",
                AuditLog.resource_id == document_id,
            )
        )
        assert event is not None
        assert event.details["expected_sha256"] != event.details["actual_sha256"]
    finally:
        db.close()


def test_original_document_download_is_factory_scoped(client, monkeypatch, tmp_path):
    from app.config import settings
    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "knowledge"))
    monkeypatch.setattr(knowledge_ingestion, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("private.txt", io.BytesIO(b"Factory-specific maintenance manual."), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    document_id = client.get(
        f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}"
    ).json()["document_id"]

    other = TestClient(app)
    registration = other.post("/api/v1/auth/register", json={
        "factory_name": "Another Factory",
        "full_name": "Another Admin",
        "email": "other-download@testfactory.example",
        "password": "Another-Strong-Password-123!",
    })
    assert registration.status_code == 201
    other.headers["Authorization"] = "Bearer " + registration.json()["access_token"]
    assert other.get(f"/api/v1/knowledge/documents/{document_id}/download").status_code == 404
    other.close()


def test_ask_scopes_results_to_selected_equipment_and_returns_revision_metadata(client, monkeypatch):
    motor_asset = client.post("/api/v1/equipment", json={
        "equipment_code": "MTR-101", "name": "Scope test motor", "equipment_type": "electric_motor"
    })
    pump_asset = client.post("/api/v1/equipment", json={
        "equipment_code": "PMP-201", "name": "Scope test pump", "equipment_type": "pump"
    })
    assert motor_asset.status_code == 201
    assert pump_asset.status_code == 201
    motor_content = b"Inspect motor bearing vibration and temperature using approved procedure."
    pump_content = b"Inspect pump bearing vibration and temperature using approved procedure."
    motor = client.post(
        "/api/v1/knowledge/documents",
        data={"title": "Motor MTR-101 manual", "equipment_type": "electric_motor", "equipment_code": "MTR-101"},
        files={"file": ("motor.txt", io.BytesIO(motor_content), "text/plain")},
    )
    pump = client.post(
        "/api/v1/knowledge/documents",
        data={"title": "Pump PMP-201 manual", "equipment_type": "pump", "equipment_code": "PMP-201"},
        files={"file": ("pump.txt", io.BytesIO(pump_content), "text/plain")},
    )
    assert motor.status_code == 202
    assert pump.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    assert run_one_ingestion_job(monkeypatch) is True
    motor_doc_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{motor.json()['job_id']}").json()["document_id"]
    pump_doc_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{pump.json()['job_id']}").json()["document_id"]
    assert client.post(f"/api/v1/knowledge/documents/{motor_doc_id}/review", data={"status": "approved"}).status_code == 200
    assert client.post(f"/api/v1/knowledge/documents/{pump_doc_id}/review", data={"status": "approved"}).status_code == 200

    response = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": "Inspect bearing vibration and temperature",
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-101",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is True
    assert body["citations"]
    assert all(item["equipment_code"] in {"MTR-101", None} for item in body["citations"])
    assert all(item["equipment_type"] in {"electric_motor", None} for item in body["citations"])
    motor_citation = next(item for item in body["citations"] if item["equipment_code"] == "MTR-101")
    assert motor_citation["document_version"] == 1


def test_document_upload_validates_equipment_scope_against_factory_asset(client):
    created = client.post("/api/v1/equipment", json={
        "equipment_code": "MTR-SCOPE-01",
        "name": "Scope test motor",
        "equipment_type": "electric_motor",
    })
    assert created.status_code == 201

    missing = client.post(
        "/api/v1/knowledge/documents",
        data={"equipment_type": "electric_motor", "equipment_code": "UNKNOWN-01"},
        files={"file": ("manual.txt", io.BytesIO(b"Motor manual contents"), "text/plain")},
    )
    assert missing.status_code == 404

    mismatch = client.post(
        "/api/v1/knowledge/documents",
        data={"equipment_type": "pump", "equipment_code": "MTR-SCOPE-01"},
        files={"file": ("manual.txt", io.BytesIO(b"Another motor manual"), "text/plain")},
    )
    assert mismatch.status_code == 422


def test_duplicate_document_cannot_be_silently_retagged_to_an_asset(client, monkeypatch):
    created = client.post("/api/v1/equipment", json={
        "equipment_code": "MTR-DUP-01",
        "name": "Duplicate scope motor",
        "equipment_type": "electric_motor",
    })
    assert created.status_code == 201
    content = b"Shared maintenance document contents for scope validation."
    first = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("shared.txt", io.BytesIO(content), "text/plain")},
    )
    assert first.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    retagged = client.post(
        "/api/v1/knowledge/documents",
        data={"equipment_type": "electric_motor", "equipment_code": "MTR-DUP-01"},
        files={"file": ("shared.txt", io.BytesIO(content), "text/plain")},
    )
    assert retagged.status_code == 409



def test_local_rag_evaluation_endpoint_returns_synthetic_fixture_metrics(client):
    response = client.get("/api/v1/knowledge/evaluation/local")
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == "synthetic_fixture"
    assert body["metrics"]["evaluated_queries"] > 0
    assert body["metrics"]["unanswerable_queries"] > 0
    assert "false_positive_rate_on_unanswerable" in body["metrics"]
    assert "correct_abstention_rate" in body["metrics"]


def test_knowledge_document_review_lifecycle_and_admin_permissions(client, monkeypatch):
    from app import knowledge_ingestion
    monkeypatch.setattr(knowledge_ingestion, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("review-manual.txt", io.BytesIO(b"Motor bearing maintenance inspection procedure."), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    job = client.get(f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}").json()
    document_id = job["document_id"]

    library = client.get("/api/v1/knowledge/documents")
    document = next(item for item in library.json() if item["id"] == document_id)
    assert document["lifecycle_status"] == "pending_review"

    approved = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "approved", "note": "Checked against current OEM revision."},
    )
    assert approved.status_code == 200
    assert approved.json()["lifecycle_status"] == "approved"
    assert approved.json()["review_note"] == "Checked against current OEM revision."

    versions = client.get(f"/api/v1/knowledge/documents/{document_id}/versions")
    assert versions.status_code == 200
    assert versions.json()[0]["lifecycle_status"] == "approved"
    assert versions.json()[0]["reviewed_at"] is not None
    assert versions.json()[0]["reviewed_by_name"] or versions.json()[0]["reviewed_by_email"]
    assert versions.json()[0]["review_note"] == "Checked against current OEM revision."

    archived = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "archived", "note": "Manual withdrawn."},
    )
    assert archived.status_code == 200
    assert archived.json()["lifecycle_status"] == "archived"

    reactivation = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "approved"},
    )
    assert reactivation.status_code == 409


def test_only_factory_admin_can_approve_knowledge_documents(client, monkeypatch):
    from app import knowledge_ingestion
    monkeypatch.setattr(knowledge_ingestion, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("engineer-review.txt", io.BytesIO(b"Pump maintenance inspection instructions."), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    document_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}").json()["document_id"]

    created = client.post("/api/v1/auth/users", json={
        "full_name": "Review Engineer",
        "email": "review-engineer@testfactory.example",
        "password": "Review-Engineer-Strong-123!",
        "role": "maintenance_engineer",
    })
    assert created.status_code == 201
    login = client.post("/api/v1/auth/token", data={
        "username": "review-engineer@testfactory.example",
        "password": "Review-Engineer-Strong-123!",
    })
    original = client.headers["Authorization"]
    client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    denied = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "approved"},
    )
    assert denied.status_code == 403
    client.headers["Authorization"] = original


def test_default_rag_uses_approved_only_and_review_mode_excludes_archived(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(knowledge, "answer_with_sources", lambda question, blocks: "Review the motor bearing. [S1]")
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("pending-guide.txt", io.BytesIO(b"Motor bearing inspection and lubrication procedure."), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    document_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}").json()["document_id"]

    standard = client.post("/api/v1/knowledge/ask", data={"question": "How to inspect motor bearing?"})
    assert standard.status_code == 200
    assert standard.json()["grounded"] is False

    review = client.post("/api/v1/knowledge/ask", data={
        "question": "How to inspect motor bearing?", "include_unapproved": "true"
    })
    assert review.status_code == 200
    assert review.json()["grounded"] is True
    assert review.json()["citations"][0]["document_status"] == "pending_review"
    assert "REVIEW NOTICE" in review.json()["answer"]

    archived = client.post(f"/api/v1/knowledge/documents/{document_id}/review", data={"status": "archived"})
    assert archived.status_code == 200
    archived_review = client.post("/api/v1/knowledge/ask", data={
        "question": "How to inspect motor bearing?", "include_unapproved": "true"
    })
    assert archived_review.status_code == 200
    assert archived_review.json()["grounded"] is False







def test_factory_admin_can_classify_source_authority_and_audit_change(client, monkeypatch):
    from app.models import AuditLog

    monkeypatch.setattr(
        knowledge_ingestion,
        "create_embeddings",
        lambda texts: [[1.0, 0.0] for _ in texts],
    )
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={
            "file": (
                "authority-manual.txt",
                io.BytesIO(b"Motor bearing inspection and maintenance reference procedure."),
                "text/plain",
            )
        },
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    document_id = client.get(
        f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}"
    ).json()["document_id"]

    classified = client.post(
        f"/api/v1/knowledge/documents/{document_id}/authority",
        data={
            "source_authority": "manufacturer",
            "note": "Verified document provenance with the equipment owner.",
        },
    )
    assert classified.status_code == 200
    assert classified.json()["source_authority"] == "manufacturer"

    library = client.get("/api/v1/knowledge/documents")
    document = next(item for item in library.json() if item["id"] == document_id)
    assert document["source_authority"] == "manufacturer"
    assert document["authority_note"] == "Verified document provenance with the equipment owner."

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        event = db.scalar(
            select(AuditLog).where(
                AuditLog.resource_id == document_id,
                AuditLog.action == "knowledge_document.source_authority_updated",
            )
        )
        assert event is not None
        assert event.details["source_authority"] == "manufacturer"
    finally:
        db.close()

    missing_note = client.post(
        f"/api/v1/knowledge/documents/{document_id}/authority",
        data={"source_authority": "site_approved"},
    )
    assert missing_note.status_code == 422

    invalid = client.post(
        f"/api/v1/knowledge/documents/{document_id}/authority",
        data={"source_authority": "automatic_best"},
    )
    assert invalid.status_code == 422

def test_rag_flags_conflicting_values_across_approved_manuals(client, monkeypatch):
    monkeypatch.setattr(
        knowledge_ingestion,
        "create_embeddings",
        lambda texts: [[1.0, 0.0] for _ in texts],
    )
    asset = client.post("/api/v1/equipment", json={
        "equipment_code": "MTR-CONFLICT-01",
        "name": "Conflict check motor",
        "equipment_type": "electric_motor",
    })
    assert asset.status_code == 201

    manuals = [
        (
            "motor-limit-manual-a.txt",
            b"Motor bearing temperature limit for MTR-CONFLICT-01 is 80 C. "
            b"Inspect motor bearing temperature and record the operating limit.",
        ),
        (
            "motor-limit-manual-b.txt",
            b"Motor bearing temperature limit for MTR-CONFLICT-01 is 90 C. "
            b"Inspect motor bearing temperature and record the operating limit.",
        ),
    ]
    document_ids = []
    for filename, content in manuals:
        uploaded = client.post(
            "/api/v1/knowledge/documents",
            data={
                "title": filename,
                "equipment_type": "electric_motor",
                "equipment_code": "MTR-CONFLICT-01",
            },
            files={"file": (filename, io.BytesIO(content), "text/plain")},
        )
        assert uploaded.status_code == 202
        assert run_one_ingestion_job(monkeypatch) is True
        job = client.get(
            f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}"
        ).json()
        assert job["status"] == "succeeded"
        document_id = job["document_id"]
        approved = client.post(
            f"/api/v1/knowledge/documents/{document_id}/review",
            data={"status": "approved"},
        )
        assert approved.status_code == 200
        document_ids.append(document_id)

    response = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": "What is the motor bearing temperature limit?",
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-CONFLICT-01",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is True
    cited_ids = {item["document_id"] for item in body["citations"]}
    assert set(document_ids).issubset(cited_ids)
    assert "Potential source discrepancy detected" in body["answer"]
    assert "do not choose, combine, or average" in body["answer"].lower()
    assert body["evidence_summary"]["source_count"] == 2
    assert body["evidence_summary"]["citation_count"] >= 2
    assert body["evidence_summary"]["potential_discrepancy_count"] >= 1
    assert body["evidence_summary"]["contains_unapproved_source"] is False
    assert len(body["potential_discrepancies"]) >= 1

def test_review_mode_retrieval_is_restricted_to_maintenance_roles(client, monkeypatch):
    monkeypatch.setattr(
        knowledge_ingestion,
        "create_embeddings",
        lambda texts: [[1.0, 0.0] for _ in texts],
    )
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={
            "file": (
                "pending-access-check.txt",
                io.BytesIO(b"Electric motor bearing inspection and lubrication procedure."),
                "text/plain",
            )
        },
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    created = client.post("/api/v1/auth/users", json={
        "full_name": "Access Test Technician",
        "email": "access-technician@testfactory.example",
        "password": "Access-Technician-Strong-123!",
        "role": "technician",
    })
    assert created.status_code == 201
    login = client.post("/api/v1/auth/token", data={
        "username": "access-technician@testfactory.example",
        "password": "Access-Technician-Strong-123!",
    })
    assert login.status_code == 200

    admin_token = client.headers["Authorization"]
    client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    denied = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": "How do I inspect motor bearing lubrication?",
            "include_unapproved": "true",
        },
    )
    assert denied.status_code == 403

    standard = client.post(
        "/api/v1/knowledge/ask",
        data={"question": "How do I inspect motor bearing lubrication?"},
    )
    assert standard.status_code == 200
    assert standard.json()["grounded"] is False
    client.headers["Authorization"] = admin_token

def test_end_to_end_manual_revision_approval_and_equipment_scoped_rag(client, monkeypatch):
    monkeypatch.setattr(
        knowledge_ingestion,
        "create_embeddings",
        lambda texts: [[1.0, 0.0] for _ in texts],
    )
    monkeypatch.setattr(
        knowledge,
        "answer_with_sources",
        lambda question, blocks: "Review the cited equipment procedure. [S1]",
    )

    asset = client.post("/api/v1/equipment", json={
        "equipment_code": "MTR-E2E-01",
        "name": "End-to-end motor",
        "equipment_type": "electric_motor",
    })
    assert asset.status_code == 201

    first_content = (
        b"Electric motor bearing vibration temperature inspection procedure. "
        b"Check vibration readings and bearing temperature during routine inspection."
    )
    first_upload = client.post(
        "/api/v1/knowledge/documents",
        data={
            "title": "MTR-E2E-01 maintenance manual",
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-E2E-01",
        },
        files={"file": ("motor-e2e-v1.txt", io.BytesIO(first_content), "text/plain")},
    )
    assert first_upload.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    first_job = client.get(
        f"/api/v1/knowledge/ingestion-jobs/{first_upload.json()['job_id']}"
    ).json()
    assert first_job["status"] == "succeeded"
    first_id = first_job["document_id"]

    approved_first = client.post(
        f"/api/v1/knowledge/documents/{first_id}/review",
        data={"status": "approved", "note": "Initial manual checked."},
    )
    assert approved_first.status_code == 200

    question = "How do I check motor bearing vibration and temperature?"
    first_answer = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": question,
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-E2E-01",
        },
    )
    assert first_answer.status_code == 200
    assert first_answer.json()["grounded"] is True
    assert first_answer.json()["citations"][0]["document_id"] == first_id
    assert first_answer.json()["citations"][0]["document_version"] == 1
    assert first_answer.json()["citations"][0]["document_status"] == "approved"

    second_content = (
        b"Electric motor bearing vibration temperature revision two procedure. "
        b"Record vibration readings and bearing temperature at each inspection."
    )
    second_upload = client.post(
        f"/api/v1/knowledge/documents/{first_id}/versions",
        data={"title": "MTR-E2E-01 maintenance manual"},
        files={"file": ("motor-e2e-v2.txt", io.BytesIO(second_content), "text/plain")},
    )
    assert second_upload.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    second_job = client.get(
        f"/api/v1/knowledge/ingestion-jobs/{second_upload.json()['job_id']}"
    ).json()
    assert second_job["status"] == "succeeded"
    second_id = second_job["document_id"]

    pending_answer = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": question,
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-E2E-01",
        },
    )
    assert pending_answer.status_code == 200
    assert pending_answer.json()["grounded"] is False

    review_answer = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": question,
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-E2E-01",
            "include_unapproved": "true",
        },
    )
    assert review_answer.status_code == 200
    assert review_answer.json()["grounded"] is True
    assert review_answer.json()["citations"][0]["document_id"] == second_id
    assert review_answer.json()["citations"][0]["document_status"] == "pending_review"
    assert "REVIEW NOTICE" in review_answer.json()["answer"]

    approved_second = client.post(
        f"/api/v1/knowledge/documents/{second_id}/review",
        data={"status": "approved", "note": "Revision two reviewed."},
    )
    assert approved_second.status_code == 200

    current_answer = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": question,
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-E2E-01",
        },
    )
    assert current_answer.status_code == 200
    body = current_answer.json()
    assert body["grounded"] is True
    assert body["citations"]
    assert all(item["document_id"] == second_id for item in body["citations"])
    assert all(item["document_version"] == 2 for item in body["citations"])
    assert all(item["document_status"] == "approved" for item in body["citations"])

    wrong_equipment = client.post(
        "/api/v1/knowledge/ask",
        data={
            "question": question,
            "equipment_type": "electric_motor",
            "equipment_code": "MTR-OTHER-99",
        },
    )
    assert wrong_equipment.status_code == 200
    assert wrong_equipment.json()["grounded"] is False

    downloaded = client.get(f"/api/v1/knowledge/documents/{second_id}/download")
    assert downloaded.status_code == 200
    assert downloaded.content == second_content

    versions = client.get(f"/api/v1/knowledge/documents/{second_id}/versions")
    assert versions.status_code == 200
    assert [item["version_number"] for item in versions.json()] == [2, 1]
    assert versions.json()[0]["review_note"] == "Revision two reviewed."



def test_readiness_requires_database_and_writable_document_storage(client, tmp_path, monkeypatch):
    from app.config import settings

    storage = tmp_path / "knowledge"
    storage.mkdir()
    monkeypatch.setattr(settings, "rag_storage_dir", str(storage))

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {
        "status": "ready",
        "checks": {"database": "ready", "document_storage": "ready"},
    }

    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "missing"))
    not_ready = client.get("/ready")
    assert not_ready.status_code == 503
    assert not_ready.json()["detail"]["status"] == "not_ready"
    assert not_ready.json()["detail"]["checks"]["database"] == "ready"
    assert not_ready.json()["detail"]["checks"]["document_storage"] == "unavailable"


def test_equipment_maintenance_context_is_factory_scoped_and_read_only(client):
    asset = client.post("/api/v1/equipment", json={
        "equipment_code": "CTX-MTR-01",
        "name": "Context integration motor",
        "equipment_type": "electric_motor",
    })
    assert asset.status_code == 201
    equipment_id = asset.json()["id"]

    response = client.get(f"/api/v1/knowledge/equipment/{equipment_id}/context")
    assert response.status_code == 200
    body = response.json()
    assert body["equipment"]["equipment_code"] == "CTX-MTR-01"
    assert body["latest_readings"] == []
    assert body["open_anomalies"] == []
    assert body["recent_work_orders"] == []
    assert body["approved_manuals"] == []
    assert "read-only" in body["note"].lower()

    other = TestClient(app)
    second_factory = other.post("/api/v1/auth/register", json={
        "factory_name": "Context Other Factory",
        "full_name": "Context Other Admin",
        "email": "context-admin@otherfactory.example",
        "password": "Context-Other-Strong-Password-123!",
    })
    assert second_factory.status_code == 201
    other.headers["Authorization"] = "Bearer " + second_factory.json()["access_token"]
    hidden = other.get(f"/api/v1/knowledge/equipment/{equipment_id}/context")
    assert hidden.status_code == 404
    other.close()


def test_equipment_maintenance_context_combines_live_factory_records(client, monkeypatch):
    equipment = client.post("/api/v1/equipment", json={
        "equipment_code": "CTX-LIVE-MTR-02",
        "name": "Live context motor",
        "equipment_type": "electric_motor",
    })
    assert equipment.status_code == 201
    equipment_id = equipment.json()["id"]

    sensor = client.post(
        f"/api/v1/equipment/{equipment_id}/sensors",
        json={"sensor_code": "CTX-LIVE-TEMP", "measurement_type": "temperature", "unit": "degC"},
    )
    assert sensor.status_code == 201
    empty_sensor = client.post(
        f"/api/v1/equipment/{equipment_id}/sensors",
        json={"sensor_code": "CTX-LIVE-VIB", "measurement_type": "vibration", "unit": "mm/s"},
    )
    assert empty_sensor.status_code == 201

    csv_content = (
        "event_id,sensor_code,timestamp,value,unit\n"
        "ctx-live-event-1,CTX-LIVE-TEMP,2026-12-04T09:00:00Z,68.5,degC\n"
    )
    upload = client.post(
        "/api/v1/telemetry/upload-csv",
        files={"file": ("context.csv", io.BytesIO(csv_content.encode()), "text/csv")},
    )
    assert upload.status_code == 200
    assert upload.json()["accepted"] == 1

    work_order = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id,
        "title": "Review motor temperature trend",
        "description": "Inspect the recent temperature reading.",
        "priority": "high",
    })
    assert work_order.status_code == 201

    # Seed a statistical alert against the ingested reading to verify the
    # context endpoint surfaces it without treating it as a confirmed failure.
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        sensor_row = db.scalar(select(Sensor).where(Sensor.sensor_code == "CTX-LIVE-TEMP"))
        reading_row = db.scalar(select(SensorReading).where(SensorReading.event_id == "ctx-live-event-1"))
        assert sensor_row is not None and reading_row is not None
        db.add(AnomalyEvent(
            reading_id=reading_row.id,
            sensor_id=sensor_row.id,
            observed_value=68.5,
            baseline_median=45.0,
            baseline_scale=2.0,
            robust_z_score=11.75,
            threshold=3.5,
            severity="high",
            status="open",
            triage_status="reviewed",
            triage_recommendation="Inspect the temperature trend and verify sensor condition.",
        ))
        db.commit()
    finally:
        db.close()

    from app import knowledge_ingestion
    monkeypatch.setattr(
        knowledge_ingestion,
        "create_embeddings",
        lambda texts: [[1.0, 0.0] for _ in texts],
    )
    manual = client.post(
        "/api/v1/knowledge/documents",
        data={"title": "CTX-LIVE-MTR-02 approved service manual", "equipment_code": "CTX-LIVE-MTR-02"},
        files={"file": ("ctx-approved.txt", io.BytesIO(b"Motor bearing service inspection procedure for this asset."), "text/plain")},
    )
    assert manual.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True
    job = client.get(f"/api/v1/knowledge/ingestion-jobs/{manual.json()['job_id']}")
    assert job.status_code == 200
    document_id = job.json()["document_id"]

    response = client.get(f"/api/v1/knowledge/equipment/{equipment_id}/context")
    assert response.status_code == 200
    assert response.json()["approved_manuals"] == []
    reviewed = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "approved", "note": "Verified for this asset."},
    )
    assert reviewed.status_code == 200

    response = client.get(f"/api/v1/knowledge/equipment/{equipment_id}/context")
    assert response.status_code == 200
    body = response.json()
    readings_by_sensor = {item["sensor_code"]: item for item in body["latest_readings"]}
    assert readings_by_sensor["CTX-LIVE-TEMP"]["value"] == 68.5
    assert readings_by_sensor["CTX-LIVE-VIB"]["value"] is None
    assert readings_by_sensor["CTX-LIVE-VIB"]["recorded_at"] is None
    assert body["recent_work_orders"][0]["title"] == "Review motor temperature trend"
    assert body["recent_work_orders"][0]["priority"] == "high"
    assert len(body["open_anomalies"]) == 1
    alert = body["open_anomalies"][0]
    assert alert["sensor_code"] == "CTX-LIVE-TEMP"
    assert alert["severity"] == "high"
    assert alert["triage_status"] == "reviewed"
    assert "Inspect the temperature trend" in alert["triage_recommendation"]
    assert len(body["approved_manuals"]) == 1
    assert body["approved_manuals"][0]["document_id"] == document_id
    assert body["approved_manuals"][0]["source_authority"] == "unknown"

def test_knowledge_governance_summary_reports_factory_document_lifecycle(client, monkeypatch):
    from app import knowledge_ingestion
    monkeypatch.setattr(knowledge_ingestion, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    empty = client.get("/api/v1/knowledge/governance/summary")
    assert empty.status_code == 200
    assert empty.json()["scope"] == "signed_in_factory"
    assert empty.json()["pending_review"] == 0

    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("governance.txt", io.BytesIO(b"Pump bearing inspection reference content."), "text/plain")},
    )
    assert uploaded.status_code == 202
    assert run_one_ingestion_job(monkeypatch) is True

    summary = client.get("/api/v1/knowledge/governance/summary")
    assert summary.status_code == 200
    body = summary.json()
    assert body["current_documents"] == 1
    assert body["pending_review"] == 1
    assert body["review_required"] is True
    assert body["total_versions"] == 1

    document_id = client.get(f"/api/v1/knowledge/ingestion-jobs/{uploaded.json()['job_id']}").json()["document_id"]
    approved = client.post(
        f"/api/v1/knowledge/documents/{document_id}/review",
        data={"status": "approved"},
    )
    assert approved.status_code == 200
    approved_summary = client.get("/api/v1/knowledge/governance/summary").json()
    assert approved_summary["pending_review"] == 0
    assert approved_summary["approved"] == 1
    assert approved_summary["review_required"] is False
