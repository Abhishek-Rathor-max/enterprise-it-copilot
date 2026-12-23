"""One metadata-only SQLite record per API operation, including streamed failures."""
import json
import logging
import sqlite3
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import uuid4

import anyio

from app.rag.prompts import AGENT_VERSION, ANSWER_VERSION
from app.services.performance import timings


class Audit:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=1)
        self.db.execute("""CREATE TABLE IF NOT EXISTS copilot_events (
            id TEXT PRIMARY KEY, finished_utc TEXT DEFAULT CURRENT_TIMESTAMP,
            endpoint TEXT, http_status INTEGER, outcome TEXT, duration_ms INTEGER,
            first_preview_ms INTEGER, source TEXT, retries INTEGER, citations INTEGER,
            chunks INTEGER, agent_version TEXT, answer_version TEXT)""")

        self.db.execute("""CREATE TABLE IF NOT EXISTS request_metrics (
            event_id TEXT PRIMARY KEY REFERENCES copilot_events(id),
            cache_status TEXT, stages_ms TEXT NOT NULL)""")

    def close(self):
        self.db.close()

    def write(self, row, cache_status, samples):
        with self.lock, self.db:
            self.db.execute("""INSERT INTO copilot_events
                (id,endpoint,http_status,outcome,duration_ms,first_preview_ms,source,
                 retries,citations,chunks,agent_version,answer_version)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", row)
            self.db.execute("INSERT INTO request_metrics VALUES (?,?,?)",
                            (row[0], cache_status, json.dumps(samples)))


def record_reply(request, reply):
    request.state.stats.update(source=reply["source_used"], citations=len(reply["citations"]),
                               retries=sum(t.startswith("Rewrite →") for t in reply["trace"]))


class AuditMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope["path"] if scope["type"] == "http" else None
        if path not in ("/api/chat", "/api/chat/stream", "/api/ingest"):
            return await self.app(scope, receive, send)
        samples = []
        token = timings.set(samples)
        stats = {"start": monotonic()}
        scope.setdefault("state", {})["stats"] = stats
        status, outcome = 500, "interrupted"

        async def forward(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, forward)
            if status >= 400 or stats.get("error"):
                outcome = "error"
            elif "source" in stats or "chunks" in stats:
                outcome = "completed"
        except Exception:
            outcome = "error"
            raise
        finally:
            timings.reset(token)
            row = (uuid4().hex, path, status, outcome, round((monotonic()-stats["start"])*1000),
                   stats.get("preview"), stats.get("source"), stats.get("retries"),
                   stats.get("citations"), stats.get("chunks"), AGENT_VERSION, ANSWER_VERSION)
            with anyio.CancelScope(shield=True):
                try:
                    await anyio.to_thread.run_sync(scope["app"].state.audit.write, row, stats.get("cache"), list(samples))
                except sqlite3.Error:
                    logging.getLogger(__name__).error("Unable to persist audit event")
