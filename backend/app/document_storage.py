"""Tenant-scoped local storage for original maintenance documents."""
import os
import uuid
from pathlib import Path

from app.config import settings


def _root() -> Path:
    root = Path(settings.rag_storage_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def store_document(factory_id: uuid.UUID, digest: str, filename: str, content: bytes) -> str:
    """Atomically persist a document under a factory-specific directory."""
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".txt", ".md"}:
        suffix = ".bin"
    directory = (_root() / str(factory_id)).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    destination = (directory / f"{digest}{suffix}").resolve()
    if directory not in destination.parents:
        raise ValueError("Invalid document storage path.")
    if destination.exists():
        return str(destination)
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return str(destination)


def resolve_document_path(storage_path: str) -> Path:
    root = _root()
    candidate = Path(storage_path).resolve()
    if root not in candidate.parents or not candidate.is_file():
        raise FileNotFoundError("Stored document is unavailable.")
    return candidate


def delete_document_file(storage_path: str | None) -> None:
    if not storage_path:
        return
    try:
        resolve_document_path(storage_path).unlink(missing_ok=True)
    except FileNotFoundError:
        return
