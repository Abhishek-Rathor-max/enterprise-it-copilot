"""Temporary, isolated copies of the fictional handbook for anonymous visitors."""
from contextlib import contextmanager
from secrets import token_urlsafe
from threading import BoundedSemaphore, Lock, RLock
from time import monotonic
from types import SimpleNamespace

from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct

from app.rag.qdrant_store import ensure_collection
from app.services.upload import UploadError

COOKIE = "__Host-copilot"
TTL = 1800


class Sessions:
    def __init__(self, base, make_agent):
        self.base = base
        self.make_agent = make_agent
        self.items = {}
        self.lock = RLock()
        self.slots = BoundedSemaphore(2)

    def get(self, token):
        with self.lock:
            now = monotonic()
            for key in list(self.items):
                if self.items[key].expires <= now:
                    # In-flight requests retain their own reference until completion.
                    del self.items[key]
            return self.items.get(token)

    @contextmanager
    def writing(self, key):
        if not self.slots.acquire(blocking=False):
            raise UploadError(429, "Uploads are busy. Try again shortly.")
        try:
            item = self.get(key)
            fresh = item is None
            if fresh:
                key, item = self.create()
            try:
                with item.write:
                    yield key, item
                    item.expires = monotonic() + TTL
            except Exception:
                if fresh:
                    with self.lock:
                        self.items.pop(key, None)
                raise
        finally:
            self.slots.release()

    def create(self):
        with self.lock:
            self.get(None)
            if len(self.items) >= 32:
                raise UploadError(429, "Upload capacity reached. Try again later.")
            base = self.base
            with base.lock:
                rows, more = base.db.scroll(base.name, limit=8, with_vectors=True, with_payload=True)
            if more is not None or len(rows) != 8:
                raise UploadError(503, "The sample index is unavailable.")
            db = QdrantClient(":memory:")
            ensure_collection(db, base.name)
            db.upsert(base.name, [PointStruct(id=r.id, vector=r.vector, payload=r.payload) for r in rows])
            lock = RLock()
            item = SimpleNamespace(db=db, name=base.name, lock=lock, write=Lock(),
                                   agent=self.make_agent(db, lock), expires=monotonic()+TTL)
            key = token_urlsafe(32)
            self.items[key] = item
            return key, item
