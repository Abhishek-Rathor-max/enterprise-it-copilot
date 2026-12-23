"""Send sample sections to Gemini. Persist to local Qdrant unless configured otherwise."""
import argparse
import os
from getpass import getpass
from pathlib import Path

from app.rag.vectorstore import DIMENSION, MODEL, GeminiEncoder, prepare_records
from app.services.ingestion import ingest_directory

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Use the legacy SQLite snapshot")
    parser.add_argument("--server", action="store_true", help="Use the configured HTTPS Qdrant server")
    args = parser.parse_args()
    if args.local and args.server:
        parser.error("Choose only one database.")
    if (ROOT / ".env").exists():
        try:
            from dotenv import load_dotenv
        except ImportError:
            if not args.local:
                raise
            print("python-dotenv unavailable. Using environment or hidden key prompt.")
        else:
            load_dotenv(ROOT / ".env", interpolate=False)
    if (os.getenv("EMBEDDING_MODEL", MODEL) != MODEL or
            os.getenv("EMBEDDING_DIMENSION", str(DIMENSION)) != str(DIMENSION)):
        parser.error("The sample pipeline requires gemini-embedding-2 and 768 dimensions.")
    chunks = ingest_directory(ROOT / "data" / "sample_kb")
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip() or getpass("Gemini API key (hidden): ").strip()
    if not gemini_key:
        parser.error("A Gemini API key is required.")
    if args.local:
        from app.rag.local_store import save_sample
        records = prepare_records(chunks, GeminiEncoder(gemini_key))
        count = save_sample(ROOT / "data/runtime/sample_vectors.db", records)
        print(f"Verified {count} records in local SQLite.")
        return

    from contextlib import closing
    from app.rag.qdrant_store import connect, ensure_collection, save_verified
    name = os.getenv("QDRANT_COLLECTION", "novaretail_gemini2_768")
    with closing(connect(ROOT, args.server)) as client:
        ensure_collection(client, name)
        records = prepare_records(chunks, GeminiEncoder(gemini_key))
        count = save_verified(client, name, records)
    location = "server" if args.server else "local"
    print(f"Verified {count} records in {location} Qdrant ({name}).")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, ImportError) as exc:
        raise SystemExit(str(exc)) from None
