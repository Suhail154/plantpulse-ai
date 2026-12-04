"""Durable database-backed maintenance document ingestion worker."""
import logging
import uuid
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import KnowledgeChunk, KnowledgeDocument, KnowledgeIngestionJob
from app.rag_service import create_embeddings, extract_text_with_diagnostics, split_into_chunks
from app.document_storage import store_document

logger = logging.getLogger("plantpulse.knowledge_ingestion")


def process_next_job(db: Session) -> bool:
    """Claim and process one queued job. Safe for multiple PostgreSQL workers."""
    stale_before = datetime.now(timezone.utc) - timedelta(minutes=15)
    db.execute(
        update(KnowledgeIngestionJob)
        .where(
            KnowledgeIngestionJob.status == "processing",
            KnowledgeIngestionJob.started_at < stale_before,
        )
        .values(status="queued", started_at=None)
    )
    db.commit()
    job = db.scalar(
        select(KnowledgeIngestionJob)
        .where(KnowledgeIngestionJob.status == "queued")
        .order_by(KnowledgeIngestionJob.created_at, KnowledgeIngestionJob.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return False

    job.status = "processing"
    job.attempts += 1
    job.started_at = datetime.now(timezone.utc)
    db.commit()
    job_id = job.id

    try:
        job = db.get(KnowledgeIngestionJob, job_id)
        if job is None or job.raw_content is None:
            raise ValueError("The queued document payload is missing.")
        pages, extraction_diagnostics = extract_text_with_diagnostics(job.filename, job.content_type, job.raw_content)
        chunks = split_into_chunks(pages)
        if not chunks:
            raise ValueError("No extractable text was found in the document.")
        vectors = create_embeddings([chunk["content"] for chunk in chunks])
        if len(vectors) != len(chunks):
            raise RuntimeError("Embedding provider returned an incomplete result.")

        stored_path = store_document(job.factory_id, job.content_sha256, job.filename, job.raw_content)
        document = db.scalar(
            select(KnowledgeDocument).where(KnowledgeDocument.content_sha256 == job.content_sha256, KnowledgeDocument.factory_id == job.factory_id)
        )
        if document is None:
            previous = None
            if job.supersedes_document_id is not None:
                previous = db.scalar(
                    select(KnowledgeDocument)
                    .where(KnowledgeDocument.id == job.supersedes_document_id, KnowledgeDocument.factory_id == job.factory_id)
                    .with_for_update()
                )
                if previous is None:
                    raise ValueError("The document being revised no longer exists.")
                if not previous.is_current:
                    raise ValueError("Only the current document version can be revised.")
                previous.is_current = False
                previous.lifecycle_status = "superseded"
            document = KnowledgeDocument(
                factory_id=job.factory_id,
                title=job.title,
                filename=job.filename,
                content_sha256=job.content_sha256,
                content_type=job.content_type,
                storage_path=stored_path,
                extraction_diagnostics=extraction_diagnostics,
                equipment_type=job.equipment_type,
                equipment_code=job.equipment_code,
                document_series_id=previous.document_series_id if previous else uuid.uuid4(),
                version_number=(previous.version_number + 1) if previous else 1,
                is_current=True,
                lifecycle_status="pending_review",
            )
            db.add(document)
            db.flush()
            for index, (chunk, embedding) in enumerate(zip(chunks, vectors)):
                db.add(KnowledgeChunk(
                    document_id=document.id,
                    chunk_index=index,
                    page_number=chunk["page_number"],
                    content=chunk["content"],
                    embedding=embedding,
                ))
            db.flush()

        if document.storage_path is None:
            document.storage_path = stored_path
        if document.extraction_diagnostics is None:
            document.extraction_diagnostics = extraction_diagnostics
        job.document_id = document.id
        job.status = "succeeded"
        job.raw_content = None
        job.last_error = None
        job.finished_at = datetime.now(timezone.utc)
        db.commit()
        logger.info("Ingestion job %s completed for document %s", job_id, document.id)
        return True
    except Exception as exc:
        db.rollback()
        job = db.get(KnowledgeIngestionJob, job_id)
        if job is not None:
            job.last_error = f"{type(exc).__name__}: {str(exc)}"[:1000]
            if job.attempts < settings.rag_worker_max_attempts:
                job.status = "queued"
                job.started_at = None
            else:
                job.status = "failed"
                job.finished_at = datetime.now(timezone.utc)
            db.commit()
        logger.exception("Ingestion job %s failed", job_id)
        return True


def run_forever():
    logging.basicConfig(level=logging.INFO)
    logger.info("PlantPulse knowledge ingestion worker started")
    while True:
        try:
            with SessionLocal() as db:
                processed = process_next_job(db)
        except Exception:
            logger.exception("Knowledge worker loop error")
            processed = False
        if not processed:
            time.sleep(max(0.2, settings.rag_worker_poll_seconds))


if __name__ == "__main__":
    run_forever()
