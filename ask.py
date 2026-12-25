"""Ask questions against the existing sample collection without re-indexing."""
import argparse
import os
from contextlib import closing
from getpass import getpass
from pathlib import Path

from dotenv import load_dotenv

from app.rag.connection import KeyRejected
from app.rag.basic import GeminiGenerator, answer, retrieve
from app.rag.qdrant_store import connect
from app.rag.vectorstore import DIMENSION, GeminiEncoder

ROOT = Path(__file__).resolve().parent


def secret(name):
    return os.getenv(name, "").strip() or getpass(f"{name} (hidden): ").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--retrieve-only", action="store_true")
    modes.add_argument("--agent", action="store_true")
    parser.add_argument("--web", action="store_true", help="Enable restricted vendor searches with Tavily")
    parser.add_argument("--server", action="store_true")
    parser.add_argument("--top-k", type=int, choices=range(1, 11), default=3)
    args = parser.parse_args()
    if args.web and not args.agent:
        parser.error("--web requires --agent")
    load_dotenv(ROOT / ".env", interpolate=False)
    name = os.getenv("QDRANT_COLLECTION", "novaretail_gemini2_768")
    with closing(connect(ROOT, args.server)) as client:
        if not client.collection_exists(collection_name=name):
            parser.error("Missing collection. Run Step 3 first.")
        vectors = client.get_collection(collection_name=name).config.params.vectors
        if getattr(vectors, "size", None) != DIMENSION or vectors.distance != "Cosine":
            parser.error("Expected the Step 3 Gemini collection with 768 dimensions and cosine distance.")
        print("Use fictional questions only. IT questions are sent to Gemini.")
        if not args.retrieve_only:
            print("Gemini also receives the retrieved passages to generate an answer.")
        if args.agent:
            from functools import partial
            from app.rag.workflow import build_agent, is_greeting
            from app.rag.web import search
            web = None
            if args.web:
                token = secret("TAVILY_API_KEY")
                if not token:
                    parser.error("Provide a Tavily key or omit --web.")
                web = partial(search, token)
            print("Vendor web fallback " + ("enabled" if web else "disabled"))
        uploads = args.agent and not args.server and os.getenv("APP_ENV", "development") == "development"
        if uploads:
            print("Type /upload to add a fictional document. Gemini receives its text.")
        encoder = generator = agent = None
        prompt_again = False
        while True:
            question = args.question if args.question is not None else input("\nIT question (Return to exit): ")
            if not question.strip():
                return
            try:
                if encoder is None and not (args.agent and is_greeting(question)):
                    key = (getpass("GEMINI_API_KEY (hidden): ").strip() if prompt_again
                           else secret("GEMINI_API_KEY"))
                    if not key or not key.isascii() or any(ch.isspace() for ch in key) or key.startswith(("GEMINI_API_KEY=", "GOOGLE_API_KEY=", "'", '"')):
                        prompt_again = True
                        raise ValueError("Paste only the API key, without quotes, spaces or variable names.")
                    encoder = GeminiEncoder(key)
                    generator = None if args.retrieve_only else GeminiGenerator(
                        key, os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"))
                if args.agent and question.strip().lower() == "/upload":
                    if not uploads:
                        raise ValueError("Uploads are available in local development only.")
                    from app.services.upload import upload_document
                    import shlex
                    raw = input("Paste or drag a file path here (Return to cancel): ").strip()
                    if not raw:
                        if args.question is not None:
                            return
                        continue
                    path = Path(raw).expanduser()
                    if not path.is_file():
                        paths = shlex.split(raw)
                        if len(paths) != 1:
                            raise ValueError("Choose one existing file.")
                        path = Path(paths[0]).expanduser()
                    if not path.is_file():
                        raise ValueError("File not found.")
                    try:
                        with path.open("rb") as stream:
                            added = upload_document(client, name, encoder, path.name, stream)
                    except OSError:
                        raise ValueError("Cannot read this document.") from None
                    print(f"Added {path.name} ({added['chunks_indexed']} chunks). You can ask about it now.")
                    if args.question is not None:
                        return
                    continue
                if args.agent:
                    agent = build_agent(generator, lambda q: retrieve(client, name, q, encoder, args.top_k), web)
                    state = agent.invoke({"question": question}, {"recursion_limit": 16})
                    for event in state["trace"]:
                        print(event)
                    result = state["result"]
                else:
                    hits = retrieve(client, name, question, encoder, args.top_k)
                    print("\nRetrieved sections, ranked by cosine similarity")
                    for i, hit in enumerate(hits, 1):
                        print(f"{i}. {hit['score']:.4f}  {hit['section']}")
                        if args.retrieve_only:
                            print(hit["text"])
                    if not hits:
                        print("No matching records.")
                    if generator:
                        result = answer(question, hits, generator)
                if args.agent or generator:
                    print("\n" + result["answer"])
                    for citation in result["citations"]:
                        print(f"Source: {citation['source']} — {citation['section']}")
            except (RuntimeError, ValueError) as exc:
                if args.question is not None:
                    raise
                if isinstance(exc, KeyRejected):
                    encoder = generator = agent = key = None
                    prompt_again = True
                    print("The next IT question will prompt for a replacement key.")
                print(str(exc))
                continue
            if args.question is not None:
                return


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print()
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
