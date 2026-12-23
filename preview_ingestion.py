"""Preview the local ingestion pipeline without making any API calls."""

import argparse
import json
from pathlib import Path

from app.services.ingestion import ingest_directory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/sample_kb"))
    parser.add_argument("--show-text", action="store_true")
    args = parser.parse_args()

    chunks = ingest_directory(args.directory)
    for chunk in chunks:
        metadata = chunk.metadata
        print(
            f"{metadata['source']} | chunk {metadata['chunk_index']} | "
            f"{metadata['section']} | {len(chunk.text)} characters"
        )
        if args.show_text:
            print(json.dumps({"id": chunk.id, "text": chunk.text, "metadata": metadata}, indent=2, ensure_ascii=False))
    print(f"Total: {len(chunks)} chunks from {len({c.metadata['source'] for c in chunks})} documents.")


if __name__ == "__main__":
    main()
