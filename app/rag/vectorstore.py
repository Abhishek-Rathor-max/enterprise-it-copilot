"""Embed sections with Gemini and verify records written to Qdrant."""
import json
import math
import time
from urllib.error import HTTPError
from app.services.performance import provider_event
from app.rag.connection import api_error, gemini_open
from urllib.request import Request, urlopen

MODEL = "gemini-embedding-2"
DIMENSION = 768
ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:embedContent"


class GeminiEncoder:
    def __init__(self, api_key):
        if not api_key.strip():
            raise ValueError("A Gemini API key is required.")
        self._key = api_key.strip()

    def embed(self, text):
        payload = {"content": {"parts": [{"text": text}]},
                   "outputDimensionality": DIMENSION}
        request = Request(ENDPOINT, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json", "x-goog-api-key": self._key})
        for attempt in range(3):
            try:
                with gemini_open(urlopen, request, timeout=30) as response:
                    data = json.load(response)
                break
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise api_error(exc) from None
                exc.close()
                wait = time.monotonic()
                time.sleep(2 ** attempt)
                provider_event("http_retry_wait", wait)
        return data["embedding"]["values"]


def prepare_records(chunks, encoder):
    """Encode one section per request so headings stay paired with their text."""
    if not chunks or len({c.id for c in chunks}) != len(chunks):
        raise ValueError("Expected nonempty chunks with unique IDs.")
    records = []
    for chunk in chunks:
        vector = encoder.embed(chunk.embedding_text)
        if (not isinstance(vector, list) or len(vector) != DIMENSION
                or any(type(x) not in (float, int) for x in vector)):
            raise ValueError(f"Invalid embedding for {chunk.id}")
        norm = math.hypot(*vector)
        if not math.isfinite(norm) or norm == 0:
            raise ValueError(f"Invalid embedding for {chunk.id}")
        records.append({
            "id": chunk.id,
            "values": [x / norm for x in vector],
            "metadata": {**chunk.metadata, "text": chunk.text, "embedding_model": MODEL},
        })
    return records
