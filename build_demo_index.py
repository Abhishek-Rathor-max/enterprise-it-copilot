"""Build a portable snapshot from the two fictional sources only."""
import json
import os

from app.main import ROOT
from app.rag.vectorstore import GeminiEncoder, MODEL, prepare_records
from app.services.ingestion import ingest_document


def sample_chunks(root):
    return [chunk for name in ("company_it_handbook.md", "service_desk_runbook.md")
            for chunk in ingest_document(root / "data/sample_kb" / name, source=name)]


if __name__ == "__main__":
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set GEMINI_API_KEY locally.")
    chunks = sample_chunks(ROOT)
    if len(chunks) != 8:
        raise SystemExit("Expected the original eight sample sections.")
    records = prepare_records(chunks, GeminiEncoder(key))
    snapshot = {"model": MODEL, "entries": [
        {"id": c.id, "section": c.metadata["section"], "hash": c.metadata["content_hash"],
         "vector": r["values"]} for c,r in zip(chunks, records)]}
    (ROOT / "data/demo_index.json").write_text(json.dumps(snapshot, allow_nan=False)+"\n")
    print("Saved the eight fictional embeddings.")
