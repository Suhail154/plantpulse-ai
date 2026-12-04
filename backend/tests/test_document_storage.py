from pathlib import Path
import uuid

import pytest

from app import document_storage
from app.config import settings


def test_store_document_uses_factory_scoped_hash_filename_and_safe_extension(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path))
    factory_id = uuid.uuid4()
    stored = Path(document_storage.store_document(
        factory_id,
        "a" * 64,
        "../../unsafe-name.TXT",
        b"safe contents",
    ))

    assert stored.read_bytes() == b"safe contents"
    assert stored.name == ("a" * 64 + ".txt")
    assert stored.parent.name == str(factory_id)
    assert tmp_path.resolve() in stored.resolve().parents


def test_resolve_document_path_rejects_paths_outside_storage_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "knowledge"))
    outside = tmp_path / "outside.txt"
    outside.write_text("not a PlantPulse document", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        document_storage.resolve_document_path(str(outside))


def test_resolve_document_path_rejects_symlink_escape(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "knowledge"))
    root = tmp_path / "knowledge"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("external content", encoding="utf-8")
    link = root / "factory-link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not available in this environment.")

    with pytest.raises(FileNotFoundError):
        document_storage.resolve_document_path(str(link))
    assert outside.read_text(encoding="utf-8") == "external content"


def test_delete_document_file_does_not_remove_outside_file(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "rag_storage_dir", str(tmp_path / "knowledge"))
    outside = tmp_path / "outside.txt"
    outside.write_text("keep this file", encoding="utf-8")

    document_storage.delete_document_file(str(outside))

    assert outside.exists()
    assert outside.read_text(encoding="utf-8") == "keep this file"
