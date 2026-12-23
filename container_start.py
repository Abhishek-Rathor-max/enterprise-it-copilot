"""Start a single API process with a separate, persistent demo collection."""
from contextlib import closing
import os
import json

import uvicorn

from app.main import ROOT
from app.rag.qdrant_store import connect, ensure_collection, save_verified
from app.rag.vectorstore import GeminiEncoder, MODEL, prepare_records
from build_demo_index import sample_chunks
from app.services.ingestion import ingest_directory

SAMPLE = "novaretail_docker_sample"


def snapshot_records(root, chunks):
    data = json.loads((root / "data/demo_index.json").read_text())
    entries = data["entries"]
    if data["model"] != MODEL or len(entries) != 8 or len(chunks) != 8:
        raise ValueError("Unexpected demo snapshot format.")
    vectors = {}
    for c, entry in zip(chunks, entries):
        if (entry["id"], entry["section"], entry["hash"]) != (c.id, c.metadata["section"], c.metadata["content_hash"]):
            raise ValueError("Demo snapshot is stale. Rebuild it before deploying.")
        vectors[c.embedding_text] = entry["vector"]

    class Snapshot:
        def embed(self, text):
            return vectors[text]

    return prepare_records(chunks, Snapshot())


def initialize(env, root=ROOT):
    key = env.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("Provide GEMINI_API_KEY at runtime.")
    if env.get("APP_ENV") != "production":
        raise ValueError("Container startup requires APP_ENV=production.")
    cloud = env.get("CLOUD_DEMO") == "true"
    if cloud and env.get("SEED_SAMPLE") != "true":
        raise ValueError("Cloud demo requires the fictional sample index.")
    if env.get("SEED_SAMPLE") != "true":
        return
    if env.get("QDRANT_MODE") != "local" or env.get("QDRANT_COLLECTION") != SAMPLE:
        raise ValueError("Sample initialization requires the dedicated local demo collection.")
    marker = root / "data/runtime/sample.ready"
    with closing(connect(root)) as db:
        ensure_collection(db, SAMPLE)
        chunks = sample_chunks(root) if cloud else ingest_directory(root / "data/sample_kb")
        signature = json.dumps([(c.id, c.metadata) for c in chunks], sort_keys=True)
        if marker.exists() and marker.read_text() == signature and db.count(SAMPLE, exact=True).count == len(chunks):
            return
        if cloud:
            records = snapshot_records(root, chunks)
        else:
            print("Indexing fictional sample documents with Gemini.")
            records = prepare_records(chunks, GeminiEncoder(key))
        save_verified(db, SAMPLE, records)
        if db.count(SAMPLE, exact=True).count != len(chunks):
            raise RuntimeError("Unexpected extra records. Use a fresh sample volume.")
        marker.write_text(signature)


if __name__ == "__main__":
    try:
        initialize(os.environ)
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), workers=1,
                proxy_headers=False, access_log=False, limit_concurrency=32)
