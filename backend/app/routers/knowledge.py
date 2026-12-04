import hashlib
import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.audit import record_audit
from app.models import AnomalyEvent, Equipment, KnowledgeChunk, KnowledgeDocument, KnowledgeIngestionJob, Sensor, SensorReading, User, WorkOrder
from app.routers.auth import get_current_user, require_knowledge_editor, require_factory_admin
from app.document_storage import delete_document_file, resolve_document_path
from fastapi.responses import FileResponse
from app.rag_service import (
    answer_with_sources,
    find_potential_source_conflicts,
    content_hash,
    cosine_similarity,
    rank_local_chunks,
    create_embeddings,
    validate_answer_citations,
)
from app.rag_evaluation import evaluate_local_retrieval

router = APIRouter(prefix="/knowledge", tags=["maintenance knowledge"])


@router.post("/documents", status_code=202)
async def upload_knowledge_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    equipment_type: str | None = Form(default=None),
    equipment_code: str | None = Form(default=None),
    user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    max_bytes = settings.rag_max_upload_mb * 1024 * 1024
    raw = await file.read(max_bytes + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds {settings.rag_max_upload_mb} MB.")
    filename = file.filename or "uploaded-document"
    if not (filename.lower().endswith(".pdf") or filename.lower().endswith(".txt") or filename.lower().endswith(".md")):
        raise HTTPException(status_code=415, detail="Only PDF, TXT, and Markdown documents are supported.")

    if equipment_code:
        asset = db.scalar(
            select(Equipment).where(
                Equipment.equipment_code == equipment_code,
                Equipment.factory_id == user.factory_id,
            )
        )
        if asset is None:
            raise HTTPException(status_code=404, detail="Selected equipment was not found in this factory.")
        if equipment_type and equipment_type != asset.equipment_type.value:
            raise HTTPException(status_code=422, detail="Equipment type does not match the selected equipment code.")
        equipment_type = asset.equipment_type.value
    elif equipment_type and equipment_type not in {"electric_motor", "pump"}:
        raise HTTPException(status_code=422, detail="Unsupported equipment type.")

    digest = content_hash(raw)
    existing = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.content_sha256 == digest, KnowledgeDocument.factory_id == user.factory_id))
    if existing:
        if (equipment_code and existing.equipment_code != equipment_code) or (equipment_type and existing.equipment_type != equipment_type):
            raise HTTPException(
                status_code=409,
                detail="This file already exists with a different equipment scope. Upload a distinct revision or use the existing document.",
            )
        return {
            "job_id": None,
            "document_id": str(existing.id),
            "status": "succeeded",
            "duplicate": True,
        }

    existing_job = db.scalar(
        select(KnowledgeIngestionJob)
        .where(KnowledgeIngestionJob.content_sha256 == digest, KnowledgeIngestionJob.factory_id == user.factory_id)
        .order_by(KnowledgeIngestionJob.created_at.desc())
    )
    if existing_job and (
        (equipment_code and existing_job.equipment_code != equipment_code)
        or (equipment_type and existing_job.equipment_type != equipment_type)
    ):
        raise HTTPException(
            status_code=409,
            detail="This file already has an ingestion record with a different equipment scope.",
        )

    if existing_job and existing_job.status in {"queued", "processing", "succeeded"}:
        return {
            "job_id": str(existing_job.id),
            "document_id": str(existing_job.document_id) if existing_job.document_id else None,
            "status": existing_job.status,
            "duplicate": True,
        }

    if existing_job and existing_job.status == "failed":
        existing_job.status = "queued"
        existing_job.attempts = 0
        existing_job.last_error = None
        existing_job.raw_content = raw
        existing_job.finished_at = None
        job = existing_job
    else:
        job = KnowledgeIngestionJob(
            factory_id=user.factory_id,
            filename=filename[:255],
            title=(title or filename)[:240],
            content_type=file.content_type or "application/octet-stream",
            content_sha256=digest,
            equipment_type=equipment_type,
            equipment_code=equipment_code,
            raw_content=raw,
            status="queued",
        )
        db.add(job)
    db.flush()
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id, action="knowledge_document.ingestion_queued", resource_type="ingestion_job", resource_id=str(job.id), details={"filename": job.filename, "title": job.title, "sha256": digest})
    db.commit()
    db.refresh(job)
    return {"job_id": str(job.id), "document_id": None, "status": job.status, "duplicate": False}


@router.get("/ingestion-jobs/{job_id}")
def get_ingestion_job(job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.scalar(select(KnowledgeIngestionJob).where(KnowledgeIngestionJob.id == job_id, KnowledgeIngestionJob.factory_id == user.factory_id))
    if job is None:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")
    return {
        "job_id": str(job.id),
        "status": job.status,
        "attempts": job.attempts,
        "document_id": str(job.document_id) if job.document_id else None,
        "error": job.last_error,
        "created_at": job.created_at,
        "finished_at": job.finished_at,
    }


@router.get("/documents")
def list_knowledge_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    documents = db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.is_current.is_(True), KnowledgeDocument.factory_id == user.factory_id).order_by(KnowledgeDocument.uploaded_at.desc())).all()
    return [
        {
            "id": str(item.id),
            "title": item.title,
            "filename": item.filename,
            "equipment_type": item.equipment_type,
            "equipment_code": item.equipment_code,
            "uploaded_at": item.uploaded_at,
            "document_series_id": str(item.document_series_id),
            "version_number": item.version_number,
            "is_current": item.is_current,
            "lifecycle_status": item.lifecycle_status,
            "reviewed_at": item.reviewed_at,
            "review_note": item.review_note,
            "source_authority": item.source_authority,
            "authority_note": item.authority_note,
            "extraction_diagnostics": item.extraction_diagnostics,
            "chunks_created": db.scalar(
                select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.document_id == item.id)
            ),
        }
        for item in documents
    ]



@router.get("/governance/summary")
def knowledge_governance_summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return lifecycle counts for the signed-in factory only."""
    rows = db.execute(
        select(KnowledgeDocument.lifecycle_status, func.count(KnowledgeDocument.id))
        .where(KnowledgeDocument.factory_id == user.factory_id)
        .group_by(KnowledgeDocument.lifecycle_status)
    ).all()
    counts = {status: count for status, count in rows}
    current_count = db.scalar(
        select(func.count(KnowledgeDocument.id)).where(
            KnowledgeDocument.factory_id == user.factory_id,
            KnowledgeDocument.is_current.is_(True),
        )
    ) or 0
    pending_count = counts.get("pending_review", 0)
    return {
        "current_documents": current_count,
        "pending_review": pending_count,
        "approved": counts.get("approved", 0),
        "archived": counts.get("archived", 0),
        "superseded": counts.get("superseded", 0),
        "total_versions": sum(counts.values()),
        "review_required": pending_count > 0,
        "scope": "signed_in_factory",
    }


@router.get("/documents/{document_id}/versions")
def list_document_versions(document_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    document = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == document_id, KnowledgeDocument.factory_id == user.factory_id))
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    versions = db.execute(
        select(KnowledgeDocument, User.full_name, User.email)
        .outerjoin(User, KnowledgeDocument.reviewed_by_user_id == User.id)
        .where(KnowledgeDocument.document_series_id == document.document_series_id, KnowledgeDocument.factory_id == user.factory_id)
        .order_by(KnowledgeDocument.version_number.desc())
    ).all()
    return [
        {
            "id": str(item.id),
            "title": item.title,
            "filename": item.filename,
            "version_number": item.version_number,
            "is_current": item.is_current,
            "lifecycle_status": item.lifecycle_status,
            "reviewed_at": item.reviewed_at,
            "review_note": item.review_note,
            "source_authority": item.source_authority,
            "authority_note": item.authority_note,
            "reviewed_by_name": reviewer_name,
            "reviewed_by_email": reviewer_email,
            "content_sha256": item.content_sha256,
            "extraction_diagnostics": item.extraction_diagnostics,
            "uploaded_at": item.uploaded_at,
        }
        for item, reviewer_name, reviewer_email in versions
    ]


@router.post("/documents/{document_id}/review")
def review_knowledge_document(document_id: uuid.UUID, status: str = Form(...), note: str | None = Form(default=None, max_length=1000), admin: User = Depends(require_factory_admin), db: Session = Depends(get_db)):
    if status not in {"approved", "archived"}:
        raise HTTPException(status_code=422, detail="Review status must be approved or archived.")
    document = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == document_id, KnowledgeDocument.factory_id == admin.factory_id).with_for_update())
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    if not document.is_current or document.lifecycle_status == "superseded":
        raise HTTPException(status_code=409, detail="Only the current document version can be reviewed.")
    if document.lifecycle_status == "archived":
        raise HTTPException(status_code=409, detail="An archived document cannot be reactivated; upload a new revision.")
    from datetime import datetime, timezone
    document.lifecycle_status = status
    document.reviewed_by_user_id = admin.id
    document.reviewed_at = datetime.now(timezone.utc)
    document.review_note = note.strip() if note and note.strip() else None
    record_audit(db, factory_id=admin.factory_id, actor_user_id=admin.id, action="knowledge_document." + status, resource_type="knowledge_document", resource_id=str(document.id), details={"version": document.version_number, "note": document.review_note})
    db.commit()
    return {"document_id": str(document.id), "lifecycle_status": document.lifecycle_status, "reviewed_at": document.reviewed_at, "review_note": document.review_note}


@router.post("/documents/{document_id}/authority")
def set_document_source_authority(
    document_id: uuid.UUID,
    source_authority: str = Form(...),
    note: str | None = Form(default=None, max_length=1000),
    admin: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    """Record a human-assigned source classification; never infer authority automatically."""
    allowed = {"manufacturer", "site_approved", "internal_reference", "unknown"}
    if source_authority not in allowed:
        raise HTTPException(
            status_code=422,
            detail="Source authority must be manufacturer, site_approved, internal_reference, or unknown.",
        )
    document = db.scalar(
        select(KnowledgeDocument)
        .where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.factory_id == admin.factory_id,
        )
        .with_for_update()
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    if document.lifecycle_status in {"archived", "superseded"} or not document.is_current:
        raise HTTPException(status_code=409, detail="Only a current, non-archived manual can be classified.")
    cleaned_note = note.strip() if note and note.strip() else None
    if source_authority != "unknown" and not cleaned_note:
        raise HTTPException(status_code=422, detail="A note is required when assigning a source authority.")
    previous_authority = document.source_authority
    document.source_authority = source_authority
    document.authority_note = cleaned_note
    record_audit(
        db,
        factory_id=admin.factory_id,
        actor_user_id=admin.id,
        action="knowledge_document.source_authority_updated",
        resource_type="knowledge_document",
        resource_id=str(document.id),
        details={
            "version": document.version_number,
            "previous_authority": previous_authority,
            "source_authority": source_authority,
            "note": cleaned_note,
        },
    )
    db.commit()
    return {
        "document_id": str(document.id),
        "source_authority": document.source_authority,
        "authority_note": document.authority_note,
    }


@router.post("/documents/{document_id}/versions", status_code=202)
async def upload_document_version(
    document_id: uuid.UUID,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    current = db.scalar(
        select(KnowledgeDocument)
        .where(KnowledgeDocument.id == document_id, KnowledgeDocument.factory_id == user.factory_id)
        .with_for_update()
    )
    if current is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    if not current.is_current:
        raise HTTPException(status_code=409, detail="Upload a revision against the current document version.")
    max_bytes = settings.rag_max_upload_mb * 1024 * 1024
    raw = await file.read(max_bytes + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds {settings.rag_max_upload_mb} MB.")
    filename = file.filename or current.filename
    if not filename.lower().endswith((".pdf", ".txt", ".md")):
        raise HTTPException(status_code=415, detail="Only PDF, TXT, and Markdown documents are supported.")
    digest = content_hash(raw)
    duplicate = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.content_sha256 == digest, KnowledgeDocument.factory_id == user.factory_id))
    if duplicate is not None:
        return {"job_id": None, "document_id": str(duplicate.id), "status": "succeeded", "duplicate": True}
    pending = db.scalar(
        select(KnowledgeIngestionJob).where(
            KnowledgeIngestionJob.content_sha256 == digest,
            KnowledgeIngestionJob.factory_id == user.factory_id,
            KnowledgeIngestionJob.status.in_(["queued", "processing"]),
        )
    )
    if pending is not None:
        return {
            "job_id": str(pending.id),
            "document_id": str(pending.document_id) if pending.document_id else None,
            "status": pending.status,
            "duplicate": True,
        }
    job = KnowledgeIngestionJob(
        factory_id=user.factory_id,
        filename=filename[:255],
        title=(title or current.title)[:240],
        content_type=file.content_type or current.content_type,
        content_sha256=digest,
        equipment_type=current.equipment_type,
        equipment_code=current.equipment_code,
        raw_content=raw,
        status="queued",
        supersedes_document_id=current.id,
    )
    db.add(job)
    db.flush()
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id, action="knowledge_document.version_queued", resource_type="ingestion_job", resource_id=str(job.id), details={"supersedes_document_id": str(current.id), "filename": job.filename, "title": job.title, "sha256": digest})
    db.commit()
    db.refresh(job)
    return {"job_id": str(job.id), "document_id": None, "status": job.status, "duplicate": False}


@router.delete("/documents/{document_id}", status_code=204)
def delete_knowledge_document(document_id: uuid.UUID, admin: User = Depends(require_factory_admin), db: Session = Depends(get_db)):
    """Permanently purge only a non-current archived/superseded version."""
    document = db.scalar(
        select(KnowledgeDocument)
        .where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.factory_id == admin.factory_id,
        )
        .with_for_update()
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    if document.is_current or document.lifecycle_status not in {"archived", "superseded"}:
        raise HTTPException(
            status_code=409,
            detail="Only non-current archived or superseded versions can be permanently deleted. Archive the current manual and upload a replacement revision first.",
        )
    storage_path = document.storage_path
    record_audit(
        db,
        factory_id=admin.factory_id,
        actor_user_id=admin.id,
        action="knowledge_document.purged",
        resource_type="knowledge_document",
        resource_id=str(document.id),
        details={
            "filename": document.filename,
            "title": document.title,
            "version_number": document.version_number,
            "document_series_id": str(document.document_series_id),
            "content_sha256": document.content_sha256,
        },
    )
    db.delete(document)
    db.commit()
    delete_document_file(storage_path)
    return None


@router.get("/documents/{document_id}/download")
def download_knowledge_document(document_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    document = db.scalar(select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id,
        KnowledgeDocument.factory_id == user.factory_id,
    ))
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    if not document.storage_path:
        raise HTTPException(status_code=404, detail="Original document is not available in local storage.")
    try:
        path = resolve_document_path(document.storage_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Stored document is unavailable.") from exc
    digest = hashlib.sha256()
    with path.open("rb") as stored_file:
        for block in iter(lambda: stored_file.read(1024 * 1024), b""):
            digest.update(block)
    actual_hash = digest.hexdigest()
    if actual_hash != document.content_sha256:
        record_audit(
            db,
            factory_id=user.factory_id,
            actor_user_id=user.id,
            action="knowledge_document.integrity_check_failed",
            resource_type="knowledge_document",
            resource_id=str(document.id),
            details={
                "filename": document.filename,
                "version_number": document.version_number,
                "expected_sha256": document.content_sha256,
                "actual_sha256": actual_hash,
            },
        )
        db.commit()
        raise HTTPException(
            status_code=409,
            detail="Stored document failed its SHA-256 integrity check. Do not use this copy; restore it from a trusted original or backup.",
        )
    return FileResponse(path, media_type=document.content_type, filename=document.filename)


@router.get("/evaluation/local")
def get_local_rag_evaluation(user: User = Depends(get_current_user)):
    """Return metrics for the checked-in synthetic retrieval fixture, not factory data."""
    fixture_path = Path(__file__).resolve().parents[2] / "evaluation" / "rag_benchmark.json"
    try:
        benchmark = json.loads(fixture_path.read_text(encoding="utf-8"))
        metrics = evaluate_local_retrieval(
            benchmark["cases"], benchmark["corpus"], top_k=3
        )
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=503,
            detail="The local RAG evaluation fixture is unavailable or invalid.",
        ) from exc
    return {
        "benchmark": benchmark.get("description", "Synthetic local retrieval fixture"),
        "metrics": metrics,
        "scope": "synthetic_fixture",
    }



@router.get("/equipment/{equipment_id}/context")
def get_equipment_maintenance_context(
    equipment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read-only summary joining equipment telemetry, alerts, work orders, and approved manuals."""
    equipment = db.scalar(
        select(Equipment).where(
            Equipment.id == equipment_id,
            Equipment.factory_id == user.factory_id,
        )
    )
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")

    sensors = db.scalars(
        select(Sensor).where(Sensor.equipment_id == equipment.id).order_by(Sensor.sensor_code)
    ).all()
    latest_reading_times = (
        select(
            SensorReading.sensor_id.label("sensor_id"),
            func.max(SensorReading.recorded_at).label("latest_at"),
        )
        .where(SensorReading.factory_id == user.factory_id)
        .group_by(SensorReading.sensor_id)
        .subquery()
    )
    latest_rows = db.scalars(
        select(SensorReading).join(
            latest_reading_times,
            (SensorReading.sensor_id == latest_reading_times.c.sensor_id)
            & (SensorReading.recorded_at == latest_reading_times.c.latest_at),
        ).where(SensorReading.factory_id == user.factory_id)
    ).all()
    latest_by_sensor = {reading.sensor_id: reading for reading in latest_rows}
    latest_readings = []
    for sensor in sensors:
        reading = latest_by_sensor.get(sensor.id)
        latest_readings.append({
            "sensor_code": sensor.sensor_code,
            "measurement_type": sensor.measurement_type,
            "unit": sensor.unit,
            "value": reading.value if reading else None,
            "recorded_at": reading.recorded_at if reading else None,
            "source": reading.source if reading else None,
        })

    anomalies = db.execute(
        select(AnomalyEvent, Sensor.sensor_code, Sensor.measurement_type, Sensor.unit)
        .join(Sensor, AnomalyEvent.sensor_id == Sensor.id)
        .where(
            Sensor.equipment_id == equipment.id,
            AnomalyEvent.status != "resolved",
        )
        .order_by(AnomalyEvent.detected_at.desc())
        .limit(10)
    ).all()
    work_orders = db.scalars(
        select(WorkOrder)
        .where(
            WorkOrder.equipment_id == equipment.id,
            WorkOrder.factory_id == user.factory_id,
        )
        .order_by(WorkOrder.created_at.desc())
        .limit(10)
    ).all()
    manuals = db.scalars(
        select(KnowledgeDocument)
        .where(
            KnowledgeDocument.factory_id == user.factory_id,
            KnowledgeDocument.is_current.is_(True),
            KnowledgeDocument.lifecycle_status == "approved",
            (KnowledgeDocument.equipment_code == equipment.equipment_code)
            | (KnowledgeDocument.equipment_code.is_(None)),
        )
        .order_by(KnowledgeDocument.equipment_code.is_(None), KnowledgeDocument.uploaded_at.desc())
        .limit(10)
    ).all()

    return {
        "equipment": {
            "id": str(equipment.id),
            "equipment_code": equipment.equipment_code,
            "name": equipment.name,
            "equipment_type": equipment.equipment_type.value,
            "manufacturer": equipment.manufacturer,
            "model_number": equipment.model_number,
            "location": equipment.location,
            "status": equipment.status.value,
        },
        "latest_readings": latest_readings,
        "open_anomalies": [
            {
                "id": str(item.id),
                "sensor_code": sensor_code,
                "measurement_type": measurement_type,
                "unit": unit,
                "observed_value": item.observed_value,
                "severity": item.severity,
                "status": item.status,
                "detected_at": item.detected_at,
                "triage_status": item.triage_status,
                "triage_recommendation": item.triage_recommendation,
            }
            for item, sensor_code, measurement_type, unit in anomalies
        ],
        "recent_work_orders": [
            {
                "id": str(item.id),
                "title": item.title,
                "priority": item.priority,
                "status": item.status,
                "created_at": item.created_at,
                "due_at": item.due_at,
            }
            for item in work_orders
        ],
        "approved_manuals": [
            {
                "document_id": str(item.id),
                "title": item.title,
                "filename": item.filename,
                "version": item.version_number,
                "source_authority": item.source_authority,
                "equipment_code": item.equipment_code,
            }
            for item in manuals
        ],
        "note": "Read-only operational context. Telemetry and alerts are not diagnoses; follow approved maintenance procedures and human review.",
    }


@router.post("/ask")
def ask_maintenance_question(
    question: str = Form(..., min_length=5, max_length=2000),
    equipment_type: str | None = Form(default=None),
    equipment_code: str | None = Form(default=None),
    include_unapproved: bool = Form(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = question.strip()
    if len(query) < 5:
        raise HTTPException(status_code=422, detail="Question must contain at least five non-space characters.")
    if include_unapproved and user.role not in {"factory_admin", "maintenance_engineer"}:
        raise HTTPException(status_code=403, detail="Review-mode retrieval requires a maintenance engineer or factory administrator role.")
    statement = select(KnowledgeChunk, KnowledgeDocument).join(
        KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id
    ).where(
        KnowledgeDocument.is_current.is_(True),
        KnowledgeDocument.factory_id == user.factory_id,
        KnowledgeDocument.lifecycle_status != "archived",
    )
    if include_unapproved:
        statement = statement.where(KnowledgeDocument.lifecycle_status.in_(["approved", "pending_review"]))
    else:
        statement = statement.where(KnowledgeDocument.lifecycle_status == "approved")
    if equipment_code:
        statement = statement.where(
            (KnowledgeDocument.equipment_code == equipment_code)
            | (KnowledgeDocument.equipment_code.is_(None))
        )
    if equipment_type:
        statement = statement.where(
            (KnowledgeDocument.equipment_type == equipment_type)
            | (KnowledgeDocument.equipment_type.is_(None))
        )

    if settings.rag_provider == "local":
        candidates = db.execute(statement).all()
        selected = rank_local_chunks(
            query, candidates, settings.rag_top_k,
            equipment_type=equipment_type, equipment_code=equipment_code,
        )
    else:
        try:
            query_vector = create_embeddings([query])[0]
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Embedding request failed: {type(exc).__name__}") from exc

        if db.get_bind().dialect.name == "postgresql":
            distance = KnowledgeChunk.embedding.cosine_distance(query_vector)
            vector_rows = db.execute(
                statement.add_columns(distance.label("cosine_distance"))
                .order_by(distance)
                .limit(settings.rag_top_k)
            ).all()
            selected = [
                (1.0 - distance_value, chunk, document)
                for chunk, document, distance_value in vector_rows
                if distance_value is not None
                and (1.0 - distance_value) >= settings.rag_min_similarity
            ]
        else:
            candidates = db.execute(statement).all()
            ranked = []
            for chunk, document in candidates:
                similarity = cosine_similarity(query_vector, chunk.embedding)
                ranked.append((similarity, chunk, document))
            ranked.sort(key=lambda item: item[0], reverse=True)
            selected = [item for item in ranked[:settings.rag_top_k] if item[0] >= settings.rag_min_similarity]

    selected.sort(key=lambda item: (0 if item[2].lifecycle_status == "approved" else 1, -item[0]))
    if not selected:
        return {
            "answer": "I could not find sufficiently relevant information in the uploaded maintenance documents. Please add the correct equipment manual or maintenance record. Do not treat this as a diagnosis.",
            "citations": [],
            "grounded": False,
        }

    blocks = []
    citations = []
    for index, (score, chunk, document) in enumerate(selected, start=1):
        citation = f"S{index}"
        blocks.append({
            "citation": citation,
            "content": chunk.content,
            "document_id": str(document.id),
            "document_title": document.title,
            "source_authority": document.source_authority,
            "page_number": chunk.page_number,
        })
        citations.append({
            "citation": citation,
            "document_id": str(document.id),
            "document_title": document.title,
            "filename": document.filename,
            "equipment_type": document.equipment_type,
            "equipment_code": document.equipment_code,
            "document_version": document.version_number,
            "document_status": document.lifecycle_status,
            "source_authority": document.source_authority,
            "authority_note": document.authority_note,
            "reviewed_at": document.reviewed_at,
            "page_number": chunk.page_number,
            "chunk_index": chunk.chunk_index,
            "retrieval_score": round(score, 4),
            "score_type": "bm25" if settings.rag_provider == "local" else "cosine_similarity",
            "excerpt": chunk.content[:700],
        })
    try:
        answer = answer_with_sources(query, blocks)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Answer generation failed: {type(exc).__name__}") from exc
    allowed_citations = {item["citation"] for item in citations}
    if not validate_answer_citations(answer, allowed_citations):
        return {
            "answer": "I retrieved relevant maintenance material, but the generated response did not provide verifiable citations. I cannot present it as a grounded answer. Please retry or have a qualified maintenance engineer review the source documents.",
            "citations": [],
            "grounded": False,
        }
    if any(item["document_status"] != "approved" for item in citations):
        answer = "REVIEW NOTICE: At least one cited document is not approved. Treat its content as unverified and have an authorized reviewer check the source before acting." + chr(10) * 2 + answer
    potential_discrepancies = find_potential_source_conflicts(blocks)
    evidence_summary = {
        "source_count": len({item["document_id"] for item in citations}),
        "citation_count": len(citations),
        "document_versions": sorted({
            f"{item['document_title']} v{item['document_version']}"
            for item in citations
        }),
        "source_authorities": sorted({item["source_authority"] for item in citations}),
        "contains_unapproved_source": any(item["document_status"] != "approved" for item in citations),
        "potential_discrepancy_count": len(potential_discrepancies),
        "note": "Evidence summary describes retrieved sources only; it is not a technical validation or diagnosis.",
    }
    return {
        "answer": answer,
        "citations": citations,
        "grounded": True,
        "evidence_summary": evidence_summary,
        "potential_discrepancies": potential_discrepancies,
    }
