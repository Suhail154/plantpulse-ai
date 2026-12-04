import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.routers import knowledge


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


def test_upload_text_document_and_prevent_duplicate(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    content = ("Motor bearing lubrication and inspection procedure. " * 50).encode()
    first = client.post(
        "/api/v1/knowledge/documents",
        data={"title": "Motor maintenance guide", "equipment_type": "electric_motor"},
        files={"file": ("motor-guide.txt", io.BytesIO(content), "text/plain")},
    )
    assert first.status_code == 201
    assert first.json()["chunks_created"] >= 1
    assert first.json()["duplicate"] is False

    second = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("motor-guide.txt", io.BytesIO(content), "text/plain")},
    )
    assert second.status_code == 201
    assert second.json()["duplicate"] is True
    assert second.json()["id"] == first.json()["id"]


def test_ask_returns_citations_from_retrieved_document(client, monkeypatch):
    monkeypatch.setattr(knowledge, "create_embeddings", lambda texts: [[1.0, 0.0]])
    monkeypatch.setattr(knowledge, "answer_with_sources", lambda question, blocks: "Inspect the bearing lubrication. [S1]")
    content = b"Inspect bearing lubrication at the maintenance interval specified by the manufacturer."
    uploaded = client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("bearing.txt", io.BytesIO(content), "text/plain")},
    )
    assert uploaded.status_code == 201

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
