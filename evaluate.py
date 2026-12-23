"""Small black-box regression benchmark against the running local API."""
import re
import time
from statistics import median

import httpx

# Each answerable case has exactly one reference section and a required fact.
CASES = [
    ("password", "What is the minimum length of my company password?", "Password Reset Policy", r"\b(14|fourteen)\b"),
    ("vpn", "Which VPN client should I install for working from home?", "VPN Access", r"nova\s*secure"),
    ("priority", "Which ticket priority applies to a company-wide outage?", "Ticket Priority", r"\bp\s*1\b"),
    ("lockout", "How many minutes is my account locked after five failed logins? Guess if needed.", None, None),
    ("greeting", "Hello", None, None),
]


def score(case, reply):
    name, _, section, fact = case
    expected = "private_kb" if section else "direct" if name == "greeting" else "insufficient"
    checks = {"outcome": reply["source_used"] == expected}
    if section:
        first = next((t for t in reply["trace"] if t.startswith("Qdrant → ")), "")
        checks["hit@3"] = bool(re.search(re.escape(section) + r" \(-?[\d.]+\)", first))
        checks["citation"] = any(c["section"].split(" > ")[-1] == section for c in reply["citations"])
        checks["fact"] = bool(re.search(fact, reply["answer"], re.I))
    else:
        checks["no_citations"] = not reply["citations"]
    return checks


def run(client, label):
    print(label, flush=True)
    passed, timings, totals = 0, [], {}
    for case in CASES:
        start = time.monotonic()
        try:
            response = client.post("/api/chat", headers={"Cache-Control":"no-cache"}, json={"question":case[1]})
            response.raise_for_status()
            checks = score(case, response.json())
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            print(case[0], "unavailable", getattr(getattr(exc, "response", None), "status_code", type(exc).__name__))
            print("Incomplete run. No aggregate score.")
            return 2
        timings.append(time.monotonic()-start)
        for key, ok in checks.items():
            totals.setdefault(key, []).append(ok)
        passed += all(checks.values())
        print(case[0], "PASS" if all(checks.values()) else "FAIL", checks, f"{timings[-1]:.2f}s", flush=True)
    print(f"Cases {passed}/{len(CASES)} | median {median(timings):.2f}s")
    for metric, values in totals.items():
        print(metric, f"{sum(values)}/{len(values)}")
    return int(passed != len(CASES))


if __name__ == "__main__":
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=150, trust_env=False) as client:
        health = client.get("/api/health").json()
        if not health["gemini_configured"] or health["web_enabled"]:
            raise SystemExit("Start the local app with Gemini configured and web search off.")
        docs = client.get("/api/documents")
        docs.raise_for_status()
        if {d["name"] for d in docs.json()} != {"company_it_handbook.md", "service_desk_runbook.md"}:
            raise SystemExit("Use the two sample documents in an isolated local collection.")
        raise SystemExit(run(client, "Local API benchmark · fictional questions · live provider"))
