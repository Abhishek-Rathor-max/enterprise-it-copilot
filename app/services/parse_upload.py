"""Extract public demo uploads in a short-lived, resource-limited process."""
import json
from pathlib import Path
import resource
import sys

from app.services.ingestion import ingest_document

if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (5, 6))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (160 * 1024**2,) * 2)
    chunks = ingest_document(Path(sys.argv[1]), source=sys.argv[2])
    if not 1 <= len(chunks) <= 12 or any(len(c.metadata["section"]) > 300 for c in chunks):
        sys.exit(1)
    print(json.dumps([vars(c) for c in chunks]))
