"""Shared ingestion for the local chatbot and the upload API."""
import json
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from qdrant_client import models

from app.rag.connection import KeyRejected
from app.rag.qdrant_store import save_verified
from app.rag.vectorstore import prepare_records
from app.services.ingestion import Chunk, MAX_FILE_BYTES, SUPPORTED_EXTENSIONS, ingest_document


class UploadError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def upload_document(db, collection, encoder, name, stream, lock=None, *, on_write=None, temporary=False):
    lock = lock if lock is not None else nullcontext()
    if (len(name) > 200 or not name.isprintable() or "/" in name or chr(92) in name
            or Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS):
        raise UploadError(415, "Use a plain PDF, TXT, MD or DOCX filename.")
    if temporary and name.casefold() in {"company_it_handbook.md", "service_desk_runbook.md"}:
        raise UploadError(409, "Choose a different filename from the sample guides.")
    limit = 2 * 1024**2 if temporary else MAX_FILE_BYTES
    data = stream.read(limit + 1)
    if len(data) > limit and temporary:
        raise UploadError(413, "Choose a file up to 2 MiB.")
    if len(data) > MAX_FILE_BYTES:
        raise UploadError(413, "File exceeds 10 MiB.")
    with TemporaryDirectory() as folder:
        path = Path(folder) / ("upload" + Path(name).suffix.lower())
        path.write_bytes(data)
        try:
            if temporary:
                output = subprocess.check_output(
                    [sys.executable, "-m", "app.services.parse_upload", str(path), name],
                    cwd=Path(__file__).resolve().parents[2], env={"PYTHONUTF8": "1"},
                    timeout=10, stderr=subprocess.DEVNULL)
                chunks = [Chunk(**row) for row in json.loads(output)]
            else:
                chunks = ingest_document(path, source=name)
        except Exception:
            if temporary:
                raise UploadError(422, "Use a readable document with 1–12 short sections or chunks.") from None
            raise UploadError(422, "Cannot extract text. Check the file and its format.") from None
    if not chunks or len(chunks) > 50:
        raise UploadError(422, "Upload a document containing 1–50 chunks.")

    def check_new():
        matches, _ = db.scroll(collection_name=collection, limit=1,
            scroll_filter=models.Filter(must=[models.FieldCondition(
                key="source", match=models.MatchValue(value=name))]),
            with_payload=False, with_vectors=False)
        if matches:
            raise UploadError(409, "This source already exists. Choose a new document.")

    with lock:
        check_new()
    try:
        records = prepare_records(chunks, encoder)
        with lock:
            check_new()
            try:
                count = save_verified(db, collection, records)
            finally:
                # Verification may fail after some records have been written.
                if on_write:
                    on_write()
    except (KeyRejected, UploadError):
        raise
    except (RuntimeError, ValueError):
        raise UploadError(502, "Could not verify document indexing. Check the collection.") from None
    return {"source": name, "chunks_indexed": count}
