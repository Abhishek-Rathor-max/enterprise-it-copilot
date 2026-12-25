"""Default knowledge base and isolated temporary demo workspaces."""
import os
import re
from contextlib import asynccontextmanager, closing
from functools import partial
from pathlib import Path
from threading import RLock

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from starlette.middleware.trustedhost import TrustedHostMiddleware
from app.api.limits import PreviewLimits
from app.api.routes import router
from app.services.performance import AnswerCache
from app.services.sessions import Sessions
from app.services.audit import Audit, AuditMiddleware
from app.rag.basic import GeminiGenerator, retrieve
from app.rag.qdrant_store import connect, ensure_collection
from app.rag.vectorstore import GeminiEncoder
from app.rag.web import search
from app.rag.workflow import build_agent

ROOT = Path(__file__).resolve().parents[1]


def create_app(settings=None, client_factory=None):
    if settings is None:
        load_dotenv(ROOT / ".env", interpolate=False)
    env = settings if settings is not None else os.environ
    production = env.get("APP_ENV", "development") == "production"

    host = None
    if env.get("CLOUD_DEMO") == "true":
        host = env.get("RENDER_EXTERNAL_HOSTNAME", "")
        if not production or not re.fullmatch(r"[a-z0-9-]+\.onrender\.com", host):
            raise ValueError("Missing or invalid Render production hostname.")

    @asynccontextmanager
    async def lifespan(app):
        remote = env.get("QDRANT_MODE", "local")
        if remote not in ("local", "server"):
            raise ValueError("QDRANT_MODE must be local or server.")
        factory = client_factory or (lambda: connect(ROOT, remote == "server"))
        with closing(factory()) as db:
            state = app.state
            state.db = db
            state.lock = RLock()
            state.name = env.get("QDRANT_COLLECTION", "novaretail_gemini2_768")
            if not db.collection_exists(collection_name=state.name):
                raise RuntimeError("Missing collection. Run Step 3 before starting the API.")
            ensure_collection(db, state.name)
            key = env.get("GEMINI_API_KEY", "").strip()
            state.local_uploads = remote == "local" and env.get("APP_ENV", "development") == "development"
            state.cache = AnswerCache() if state.local_uploads else None
            state.encoder = GeminiEncoder(key) if key else None
            llm = GeminiGenerator(key, env.get("GEMINI_MODEL","gemini-3.1-flash-lite")) if key else None
            token = env.get("TAVILY_API_KEY", "").strip()
            state.web = env.get("ENABLE_WEB", "").lower() == "true"
            if state.web and not token:
                raise ValueError("ENABLE_WEB requires TAVILY_API_KEY.")

            def make_agent(index, lock):
                def lookup(question):
                    return retrieve(index, state.name, question, state.encoder, db_lock=lock)
                return build_agent(llm, lookup, partial(search, token) if state.web else None)

            state.agent = make_agent(db, state.lock)
            if host and (remote != "local" or state.name != "novaretail_docker_sample"):
                raise ValueError("Public uploads require the dedicated sample collection.")
            state.sessions = Sessions(state, make_agent) if host else None
            path = env.get("AUDIT_DB_PATH", ":memory:" if client_factory else "data/runtime/audit.db")
            with closing(Audit(path if path == ":memory:" else ROOT / path)) as state.audit:
                yield

    api = FastAPI(title="NovaRetail IT Copilot", version="0.10.0", lifespan=lifespan,
                  openapi_url=None if production else "/openapi.json")
    if production:
        api.add_middleware(PreviewLimits, public_host=host)
        allowed = ["127.0.0.1", "localhost"] + ([host] if host else [])
        api.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)
    api.add_middleware(AuditMiddleware)
    api.include_router(router, prefix="/api")
    api.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @api.get("/", include_in_schema=False)
    def home():
        return FileResponse(ROOT / "templates/index.html", headers={
            "Cache-Control": "no-store", "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        })

    return api


app = create_app()
