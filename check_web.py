"""Exercise the deployed stream with one fixed public question."""
import json
from urllib.parse import urlsplit

import httpx

from app.rag.web import public_topic, trusted_url

QUESTION = "How can someone troubleshoot microphone and audio problems in Microsoft Teams?"


def verify(client):
    health = client.get("/api/health").raise_for_status().json()
    if not health.get("web_enabled") or not health.get("gemini_configured"):
        raise RuntimeError("Web search or Gemini is disabled. Recreate the Docker container.")
    if health.get("documents_enabled") or health.get("records") != 8:
        raise RuntimeError("Expected the Docker sample collection. Skipping the live question.")
    print("Testing the public Microsoft Teams question using Gemini and Tavily.", flush=True)
    with client.stream("POST", "/api/chat/stream", json={"question":QUESTION}) as res:
        res.raise_for_status()
        for line in res.iter_lines():
            if not line.strip():
                continue
            event = json.loads(line)
            if event["type"] == "status":
                print(event["text"], flush=True)
            if event["type"] == "error":
                raise RuntimeError("Chat failed. Check the Gemini key, quota and connectivity.")
            if event["type"] != "final":
                continue
            reply = event["reply"]
            if "Tavily unavailable" in reply["trace"]:
                raise RuntimeError("Tavily unavailable. Check its key, quota and connectivity.")
            if not any(t.startswith("Tavily →") for t in reply["trace"]):
                raise RuntimeError("The agent skipped web search. No web citation verified.")
            if reply["source_used"] != "web" or not reply["citations"]:
                raise RuntimeError("Search ran but no supported web answer was produced.")
            domain = public_topic(QUESTION)[1]
            if not all(trusted_url(c["source"], domain) for c in reply["citations"]):
                raise RuntimeError("Unexpected citation domain.")
            print("Web answer received. Verified HTTPS citation hosts:",
                  ", ".join(sorted({urlsplit(c["source"]).hostname for c in reply["citations"]})))
            return
    raise RuntimeError("Stream ended before the final answer.")


if __name__ == "__main__":
    try:
        with httpx.Client(base_url="http://127.0.0.1:8010", trust_env=False, timeout=150) as client:
            verify(client)
    except httpx.HTTPError:
        raise SystemExit("Local API unavailable or timed out. Check Docker and retry.") from None
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
