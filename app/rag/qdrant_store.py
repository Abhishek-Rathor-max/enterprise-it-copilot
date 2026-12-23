"""Persistent local development and explicit server deployment."""
import math
import os
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from app.rag.vectorstore import DIMENSION


def connect(root, server=False):
    from qdrant_client import QdrantClient
    if not server:
        path = root / "data/runtime/qdrant"
        path.mkdir(parents=True, exist_ok=True)
        return QdrantClient(path=str(path))
    url = os.getenv("QDRANT_URL", "").strip()
    key = os.getenv("QDRANT_API_KEY", "").strip()
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or not key:
        raise ValueError("Server mode requires an HTTPS QDRANT_URL and QDRANT_API_KEY.")
    return QdrantClient(url=url, api_key=key, timeout=30)


def ensure_collection(client, name):
    if not name.strip():
        raise ValueError("A collection name is required.")
    if not client.collection_exists(collection_name=name):
        from qdrant_client import models
        client.create_collection(collection_name=name, vectors_config=models.VectorParams(
            size=DIMENSION, distance=models.Distance.COSINE))
    config = client.get_collection(collection_name=name).config.params.vectors
    if getattr(config, "size", None) != DIMENSION or config.distance != "Cosine":
        raise ValueError("Expected one 768-dimensional cosine vector per point.")


def save_verified(client, name, records):
    from qdrant_client.models import PointStruct
    if not records or len({r["id"] for r in records}) != len(records):
        raise ValueError("Expected records with unique IDs.")
    for offset in range(0, len(records), 50):
        points = [
            PointStruct(id=str(uuid5(NAMESPACE_URL, "novaretail:" + row["id"])),
                        vector=row["values"], payload={**row["metadata"], "chunk_id": row["id"]})
            for row in records[offset:offset + 50]
        ]
        client.upsert(collection_name=name, points=points, wait=True)
        found = {str(item.id): item for item in client.retrieve(
            collection_name=name, ids=[p.id for p in points], with_payload=True, with_vectors=True)}
        for point in points:
            item = found.get(point.id)
            if (item is None or item.payload != point.payload or not isinstance(item.vector, list)
                    or len(item.vector) != DIMENSION or not math.dist(item.vector, point.vector) < 1e-4):
                raise RuntimeError(f"Could not verify Qdrant point {point.id}.")
    return len(records)
