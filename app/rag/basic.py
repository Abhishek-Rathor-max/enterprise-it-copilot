"""Step 4: query embedding, cosine retrieval, and cited answers."""
from contextlib import nullcontext
import json
import math
import re
from urllib.error import HTTPError
from app.rag.connection import api_error, gemini_open
from urllib.request import Request, urlopen

from pydantic_core import from_json
from qdrant_client import models

from app.rag.prompts import ANSWER_SYSTEM
from time import monotonic
from app.services.performance import measure, provider_event
from app.rag.vectorstore import DIMENSION, MODEL

INSUFFICIENT = "I couldn't find enough information in the company documents. Please contact the IT Service Desk."
SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "sources": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["answer", "sources"],
    "additionalProperties": False,
}


def retrieve(client, collection, question, encoder, top_k=3, *, db_lock=None):
    question = question.strip()
    if not 1 <= len(question) <= 2000 or not 1 <= top_k <= 10:
        raise ValueError("Use 1–2000 characters and a top-k between 1 and 10.")
    with measure("embedding"):
        vector = encoder.embed(f"task: question answering | query: {question}")
    if len(vector) != DIMENSION or any(type(v) not in (int, float) for v in vector):
        raise ValueError("Invalid Gemini query vector.")
    norm = math.hypot(*vector)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError("Invalid Gemini query vector.")
    with measure("qdrant"), (db_lock if db_lock is not None else nullcontext()):
        result = client.query_points(
            collection_name=collection, query=[x / norm for x in vector],
            query_filter=models.Filter(must=[models.FieldCondition(
                key="embedding_model", match=models.MatchValue(value=MODEL))]),
            limit=top_k, with_payload=True, with_vectors=False,
        )
    return [{"source": p.payload["source"], "section": p.payload["section"],
             "text": p.payload["text"], "score": p.score, "chunk_id": p.payload["chunk_id"]}
            for p in result.points if p.payload and p.payload.get("text", "").strip()]


class GeminiGenerator:
    def __init__(self, key, model="gemini-3.1-flash-lite"):
        if not key.strip():
            raise ValueError("A Gemini API key is required.")
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", model):
            raise ValueError("Invalid Gemini model name.")
        self._key = key.strip()
        self.model = model

    def generate(self, question, passages):
        return self.structured(ANSWER_SYSTEM, {"question": question, "passages": passages}, SCHEMA)

    def structured(self, system, payload, schema, *, preview=None):
        user = json.dumps(payload)
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseJsonSchema": schema, "maxOutputTokens": 2048},
        }
        method = "streamGenerateContent?alt=sse" if preview else "generateContent"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:{method}"
        req = Request(url, data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json", "x-goog-api-key": self._key})
        try:
            with gemini_open(urlopen, req, timeout=40) as response:
                started = monotonic()
                try:
                    if preview:
                        return read_stream(response, preview)
                    data = json.load(response)
                except TimeoutError:
                    provider_event("read_timeout", started)
                    raise
                except OSError:
                    provider_event("read_error", started)
                    raise
                finally:
                    provider_event("body", started)
            if not data.get("candidates"):
                raise RuntimeError("Gemini returned no answer. Try rephrasing your question.")
            choice = data["candidates"][0]
            if choice.get("finishReason") != "STOP":
                raise RuntimeError("Gemini did not finish the answer. Try rephrasing your question.")
            parts = choice["content"]["parts"]
            return json.loads("".join(p["text"] for p in parts if not p.get("thought")))
        except HTTPError as exc:
            raise api_error(exc) from None
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            provider_event("invalid_response", monotonic())
            raise RuntimeError("Gemini returned an unreadable response.") from None


def read_stream(response, preview):
    """Decode Gemini SSE frames. Only STOP commits a complete JSON answer."""
    started = monotonic()
    first_frame = True
    buffer = ""
    for line in response:
        if not line.startswith(b"data:"):
            continue
        if first_frame:
            provider_event("first_frame", started)
            first_frame = False
        frame = json.loads(line[5:])
        if not frame.get("candidates"):
            if frame.get("promptFeedback", {}).get("blockReason"):
                provider_event("blocked", started)
                raise RuntimeError("Gemini blocked the response.")
            continue
        choice = frame["candidates"][0]
        parts = choice.get("content", {}).get("parts", [])
        text = "".join(p["text"] for p in parts if not p.get("thought"))
        if text and not buffer:
            provider_event("first_json_fragment", started)
        buffer += text
        if choice.get("finishReason"):
            if choice["finishReason"] != "STOP":
                reason = choice["finishReason"]
                if reason not in ("MAX_TOKENS", "SAFETY", "RECITATION"):
                    reason = "OTHER"
                provider_event("finish_" + reason, started)
                raise RuntimeError("Incomplete Gemini response.")
            return json.loads(buffer)
        try:
            partial = from_json(buffer, allow_partial="trailing-strings")
        except ValueError:
            continue  # A chunk may end inside a JSON escape.
        if isinstance(partial, dict) and "answer" in partial:
            preview(partial)
    provider_event("early_eof", started)
    raise RuntimeError("Gemini stream ended early.")


def answer(question, hits, generator):
    fallback = {"answer": INSUFFICIENT, "citations": [], "source_used": "insufficient"}
    if not hits:
        return fallback
    passages = [{"id": i, "section": h["section"], "text": h["text"]}
                for i, h in enumerate(hits, 1)]
    return validate_answer(generator.generate(question, passages), hits)


def validate_answer(reply, hits):
    fallback = {"answer": INSUFFICIENT, "citations": [], "source_used": "insufficient"}
    if not isinstance(reply, dict):
        return fallback
    ids, text = reply.get("sources"), reply.get("answer")
    if (not isinstance(text, str) or not text.strip() or not isinstance(ids, list)
            or not ids or any(type(i) is not int or not 1 <= i <= len(hits) for i in ids)):
        return fallback
    citations = [{k: hits[i-1][k] for k in ("source", "section", "chunk_id")}
                 for i in dict.fromkeys(ids)]
    return {"answer": text.strip(), "citations": citations, "source_used": "private_kb"}
