"""Step 5 chat and password-free document ingestion."""
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.rag.connection import KeyRejected
from app.rag.workflow import is_greeting
from app.services.audit import record_reply
from app.services.performance import measure
from app.services.sessions import COOKIE, TTL
from app.services.upload import UploadError, upload_document

router = APIRouter()


def local_upload(request):
    if not request.app.state.local_uploads or not request.client:
        return False
    if request.client.host not in {"127.0.0.1", "::1"}:
        return False
    if request.url.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return False
    origin = request.headers.get("origin")
    return (origin is None or origin == f"{request.url.scheme}://{request.headers['host']}") and (
        request.headers.get("sec-fetch-site") in (None, "same-origin", "none"))


def workspace(request):
    base = request.app.state
    if base.sessions:
        return base.sessions.get(request.cookies.get(COOKIE)) or base
    return base


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Citation(BaseModel):
    source: str
    section: str
    chunk_id: str


class Reply(BaseModel):
    answer: str
    source_used: Literal["direct", "private_kb", "web", "insufficient"]
    trace: list[str]
    citations: list[Citation]


@router.get("/health")
def health(request: Request):
    """Check storage and configuration without spending model quota."""
    state = workspace(request)
    enabled = bool(request.app.state.sessions) or local_upload(request)
    base = request.app.state
    try:
        with state.lock:
            count = state.db.count(collection_name=state.name, exact=True).count
    except Exception:
        raise HTTPException(503, "Knowledge base unavailable.") from None
    return {"status": "ok" if base.encoder and count else "degraded",
            "records": count, "gemini_configured": bool(base.encoder),
            "web_enabled": base.web, "documents_enabled": enabled,
            "temporary_uploads": bool(base.sessions), "uploads_enabled": bool(enabled and base.encoder)}


@router.get("/ready")
def ready(request: Request):
    if health(request)["status"] != "ok":
        raise HTTPException(503, "A configured model and indexed documents are required.")
    return {"status": "ready"}


def cached_reply(request, question):
    cache = request.app.state.cache
    stats = request.state.stats
    if not cache or is_greeting(question) or "no-cache" in request.headers.get("cache-control", "").lower():
        stats["cache"] = "bypass"
        return None
    with measure("cache_lookup"):
        request.state.ticket, reply = cache.lookup(question)
    stats["cache"] = "hit" if reply else "miss"
    if reply:
        record_reply(request, reply)
    return reply


def complete(request, output):
    reply = Reply(**output["result"], trace=output["trace"]).model_dump()
    record_reply(request, reply)
    if request.state.stats["cache"] == "miss":
        request.app.state.cache.store(request.state.ticket, reply)
    return reply


@router.post("/chat", response_model=Reply)
def chat(body: Question, request: Request):
    """Ask a fictional IT question and return the evidence trail."""
    state = request.app.state
    if not state.encoder and not is_greeting(body.question):
        raise HTTPException(503, "Configure GEMINI_API_KEY and restart the server.")
    cached = cached_reply(request, body.question)
    if cached:
        return cached
    try:
        output = workspace(request).agent.invoke({"question": body.question}, {"recursion_limit": 16})
    except KeyRejected:
        raise HTTPException(503, "Gemini authentication failed. Check server configuration.") from None
    except RuntimeError:
        raise HTTPException(502, "The agent could not complete this request. Try again later.") from None
    return complete(request, output)


@router.post("/ingest", status_code=201)
def ingest(request: Request, file: UploadFile, response: Response):
    """Upload a fictional IT document. Its text is sent to Gemini."""
    state = request.app.state
    if not request.app.state.sessions and not local_upload(request):
        raise HTTPException(403, "Uploads are limited to the local development app.")
    if not state.encoder:
        raise HTTPException(503, "Gemini is not configured.")
    try:
        if state.sessions:
            with state.sessions.writing(request.cookies.get(COOKIE)) as (key, item):
                result = upload_document(item.db, item.name, state.encoder, file.filename or "",
                                         file.file, item.lock, temporary=True)
            response.set_cookie(COOKIE, key, secure=True, httponly=True, samesite="strict", max_age=TTL)
            response.headers["Cache-Control"] = "private, no-store"
        else:
            result = upload_document(state.db, state.name, state.encoder, file.filename or "", file.file,
                                     state.lock, on_write=state.cache.invalidate)
        request.state.stats["chunks"] = result["chunks_indexed"]
        return result
    except UploadError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except KeyRejected:
        raise HTTPException(503, "Gemini authentication failed. Check server configuration.") from None


@router.get("/documents")
def documents(request: Request, response: Response):
    """Browse the current collection without returning embeddings."""
    if not request.app.state.sessions and not local_upload(request):
        raise HTTPException(403, "Document browsing is local only.")
    response.headers["Cache-Control"] = "private, no-store"
    state = workspace(request)
    grouped = {}
    offset = None
    with state.lock:
        while True:
            rows, offset = state.db.scroll(
                collection_name=state.name, limit=64, offset=offset, with_vectors=False,
                with_payload=["source", "section", "chunk_id", "chunk_index", "text"])
            for row in rows:
                data = row.payload
                grouped.setdefault(data["source"], []).append(data)
            if offset is None:
                break
    return [{"name": name, "sections": sorted(rows, key=lambda r: r["chunk_index"])}
            for name, rows in sorted(grouped.items())]


@router.post("/chat/stream")
async def stream_chat(body: Question, request: Request):
    """One newline-delimited JSON event per progress update, preview or final reply."""
    import json
    from fastapi.responses import StreamingResponse

    state = request.app.state
    if not state.encoder and not is_greeting(body.question):
        raise HTTPException(503, "Configure GEMINI_API_KEY and restart the server.")

    async def events():
        message = "The answer was interrupted. Please try again."
        try:
            cached = cached_reply(request, body.question)
            if cached:
                yield json.dumps({"type": "final", "reply": cached}) + "\n"
                return
            async for mode, data in workspace(request).agent.astream(
                {"question": body.question, "streaming": True}, {"recursion_limit": 16},
                stream_mode=["custom", "values"]
            ):
                if mode == "custom":
                    stats = request.state.stats
                    if data["type"] == "preview" and "preview" not in stats:
                        stats["preview"] = round((monotonic()-stats["start"])*1000)
                    yield json.dumps(data) + "\n"
                elif "result" in data:
                    reply = complete(request, data)
                    yield json.dumps({"type": "final", "reply": reply}) + "\n"
                    return
        except KeyRejected:
            message = "Gemini authentication failed. Check server configuration."
        except Exception:
            # Headers have already been sent. Never forward provider exceptions.
            pass
        request.state.stats["error"] = True
        yield json.dumps({"type": "error", "text": message}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})
