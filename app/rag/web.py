"""Build Tavily queries exclusively from approved product names and search terms."""
import json
import re
import unicodedata
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

VENDORS = {
    "microsoft teams": ("Microsoft Teams", "microsoft.com"),
    "teams": ("Microsoft Teams", "microsoft.com"),
    "outlook": ("Microsoft Outlook", "microsoft.com"),
    "microsoft 365": ("Microsoft 365", "microsoft.com"),
    "zoom": ("Zoom", "zoom.us"),
    "google meet": ("Google Meet", "google.com"),
}
PRIVATE = re.compile(
    r"@|https?://|www\.|\b(?:company|our|my|internal|novaretail|employee|policy|vpn|"
    r"password|mfa|otp|token|secret|ticket|account|credentials?|tenant|intranet|"
    r"confidential|private|api[ _-]?key|passcode|client[ _-]?id|organization)\b|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\d{5,}", re.I)

# The router can combine these phrases, but cannot supply arbitrary query text.
SEARCH_TERMS = (
    "enable", "disable", "configure", "create", "manage", "schedule", "send",
    "share", "join", "change", "recover", "cancel", "install", "update",
    "troubleshooting", "current service status", "outage guidance", "connectivity",
    "microphone", "audio", "camera", "video", "live captions", "transcription",
    "breakout rooms", "meetings", "recording", "screen sharing", "backgrounds",
    "chat", "channels", "notifications", "calendar", "invitations", "polls",
    "email", "delayed delivery", "automatic replies", "signatures", "rules",
    "folders", "attachments", "files", "subtitles", "language", "accessibility",
    "keyboard shortcuts", "settings", "permissions", "desktop", "mobile", "browser",
)


def public_topic(question, terms):
    q = unicodedata.normalize("NFKC", question).casefold()
    if PRIVATE.search(q) or not 1 <= len(terms) <= 5:
        return None
    if any(term not in SEARCH_TERMS for term in terms):
        return None
    products = {v for k, v in VENDORS.items() if re.search(r"\b"+re.escape(k)+r"\b", q)}
    if len(products) != 1:
        return None
    product, domain = products.pop()
    return " ".join([product, *dict.fromkeys(terms)]), domain


def trusted_url(url, domain):
    if not isinstance(url, str) or "\\" in url or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (parsed.scheme == "https" and parsed.username is None and parsed.port in (None, 443)
                and (host == domain or host.endswith("." + domain)))
    except ValueError:
        return False


def search(key, topic):
    query, domain = topic
    body = {"query": query, "include_domains": [domain], "max_results": 3,
            "include_answer": False, "include_raw_content": False}
    request = Request("https://api.tavily.com/search", data=json.dumps(body).encode(),
                      headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=15) as response:
            results = json.load(response)["results"]
        hits = []
        for row in results[:3]:
            url = row["url"]
            if not trusted_url(url, domain):
                continue
            text = (row.get("content") or "").strip()[:1800]
            if text:
                hits.append({"source": url, "section": str(row.get("title") or urlsplit(url).hostname)[:160],
                             "text": text, "chunk_id": url})
        return hits
    except (URLError, TimeoutError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RuntimeError("Tavily search unavailable") from exc
