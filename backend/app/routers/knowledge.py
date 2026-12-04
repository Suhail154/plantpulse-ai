import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import KnowledgeChunk, KnowledgeDocument
from app.rag_service import (
    answer_with_sources,
    content_hash,
    cosine_similarity,
    create_embeddings,
    extract_text,
    split_into_chunks,
    validate_answer_citations,
)

router = APIRouter(prefix="/knowledge", tags=["maintenance knowledge"])


@router.post("/documents", status_code=201)
async def upload_knowledge_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    equipment_type: str | None = Form(default=None),
    equipment_code: str | None = Form(default=None),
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

    digest = content_hash(raw)
    existing = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.content_sha256 == digest))
    if existing:
        return {
            "id": str(existing.id),
            "title": existing.title,
            "chunks_created": db.scalar(
                select(func.count(KnowledgeChunk.id)).where(
                    KnowledgeChunk.document_id == existing.id
                )
            ),
            "duplicate": True,
        }

    try:
        pages = extract_text(filename, file.content_type or "", raw)
        chunks = split_into_chunks(pages)
        if not chunks:
            raise ValueError("No extractable text was found in the document.")
        vectors = create_embeddings([chunk["content"] for chunk in chunks])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Document processing failed: {type(exc).__name__}") from exc

    document = KnowledgeDocument(
        title=(title or filename)[:240],
        filename=filename[:255],
        content_sha256=digest,
        content_type=file.content_type or "application/octet-stream",
        equipment_type=equipment_type,
        equipment_code=equipment_code,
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
    db.commit()
    return {
        "id": str(document.id),
        "title": document.title,
        "chunks_created": len(chunks),
        "duplicate": False,
    }


@router.get("/documents")
def list_knowledge_documents(db: Session = Depends(get_db)):
    documents = db.scalars(select(KnowledgeDocument).order_by(KnowledgeDocument.uploaded_at.desc())).all()
    return [
        {
            "id": str(item.id),
            "title": item.title,
            "filename": item.filename,
            "equipment_type": item.equipment_type,
            "equipment_code": item.equipment_code,
            "uploaded_at": item.uploaded_at,
        }
        for item in documents
    ]


@router.delete("/documents/{document_id}", status_code=204)
def delete_knowledge_document(document_id: uuid.UUID, db: Session = Depends(get_db)):
    document = db.get(KnowledgeDocument, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    db.delete(document)
    db.commit()
    return None


@router.post("/ask")
def ask_maintenance_question(
    question: str = Form(..., min_length=5, max_length=2000),
    equipment_type: str | None = Form(default=None),
    equipment_code: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    query = question.strip()
    if len(query) < 5:
        raise HTTPException(status_code=422, detail="Question must contain at least five non-space characters.")
    try:
        query_vector = create_embeddings([query])[0]
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Embedding request failed: {type(exc).__name__}") from exc

    statement = select(KnowledgeChunk, KnowledgeDocument).join(
        KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id
    )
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
    if db.get_bind().dialect.name == "postgresql":
        # pgvector performs top-K similarity search inside PostgreSQL and can use HNSW.
        distance = KnowledgeChunk.embedding.cosine_distance(query_vector)
        vector_rows = db.execute(
            statement.add_columns(distance.label("cosine_distance"))
            .order_by(distance)
            .limit(settings.rag_top_k)
        ).all()
        selected = [
            (1.0 - row.cosine_distance, row.KnowledgeChunk, row.KnowledgeDocument)
            for row in vector_rows
            if row.cosine_distance is not None
            and (1.0 - row.cosine_distance) >= settings.rag_min_similarity
        ]
    else:
        # SQLite is retained for fast isolated unit tests; production uses pgvector.
        candidates = db.execute(statement).all()
        ranked = []
        for chunk, document in candidates:
            similarity = cosine_similarity(query_vector, chunk.embedding)
            ranked.append((similarity, chunk, document))
        ranked.sort(key=lambda item: item[0], reverse=True)
        selected = [item for item in ranked[:settings.rag_top_k] if item[0] >= settings.rag_min_similarity]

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
        blocks.append({"citation": citation, "content": chunk.content})
        citations.append({
            "citation": citation,
            "document_id": str(document.id),
            "document_title": document.title,
            "filename": document.filename,
            "page_number": chunk.page_number,
            "chunk_index": chunk.chunk_index,
            "similarity": round(score, 4),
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
    return {"answer": answer, "citations": citations, "grounded": True}
