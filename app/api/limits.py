"""Bound requests to the Docker preview and public demo."""
from collections import deque
from time import monotonic

from starlette.datastructures import Headers
from starlette.responses import JSONResponse


class PreviewLimits:
    def __init__(self, app, public_host=None):
        self.public_host = public_host
        self.uploads = deque()
        self.daily = deque()
        self.app = app
        self.recent = deque()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def reject(status, detail):
            response = JSONResponse({"detail": detail}, status_code=status)
            await response(scope, receive, send)

        path = scope["path"].rstrip("/")
        upload = path == "/api/ingest"
        if not self.public_host and (upload or path == "/api/documents"):
            return await reject(403, "Document management is disabled in this deployment.")
        if scope["method"] == "POST" and (upload or path in ("/api/chat", "/api/chat/stream")):
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            expected = f"https://{self.public_host}" if self.public_host else f"{scope['scheme']}://{headers.get('host')}"
            if (origin and origin != expected) or (
                    headers.get("sec-fetch-site") not in (None, "same-origin", "none")):
                return await reject(403, "Use the chatbot page.")
            length = headers.get("content-length", "")
            if not length.isdecimal() or "transfer-encoding" in headers:
                return await reject(411, "A fixed request length is required.")
            if upload:
                if len(length) > 7 or int(length) > 2 * 1024**2 + 16384:
                    return await reject(413, "Choose a file up to 2 MiB.")
                now = monotonic()
                while self.uploads and now - self.uploads[0] >= 86400:
                    self.uploads.popleft()
                if len(self.uploads) >= 40 or sum(now - t < 60 for t in self.uploads) >= 5:
                    return await reject(429, "Demo upload limit reached. Try again later.")
                self.uploads.append(now)
                return await self.app(scope, receive, send)
            if len(length) > 6 or int(length) > 32768:
                return await reject(413, "Question payload too large.")
            now = monotonic()
            while self.recent and now - self.recent[0] >= 60:
                self.recent.popleft()
            if self.public_host:
                while self.daily and now - self.daily[0] >= 86400:
                    self.daily.popleft()
                if len(self.daily) >= 60:
                    return await reject(429, "Demo question limit reached. Try again tomorrow.")
            if len(self.recent) >= (6 if self.public_host else 20):
                return await reject(429, "Chat limit reached. Try again in a minute.")
            self.recent.append(now)
            if self.public_host:
                self.daily.append(now)
        return await self.app(scope, receive, send)
