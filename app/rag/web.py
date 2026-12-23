"""Only fixed vendor searches may leave the application via Tavily."""
import json
import re
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

VENDORS = {
    "microsoft teams": ("Microsoft Teams", "microsoft.com"),
    "outlook": ("Microsoft Outlook", "microsoft.com"),
    "microsoft 365": ("Microsoft 365", "microsoft.com"),
    "zoom": ("Zoom", "zoom.us"),
    "google meet": ("Google Meet", "google.com"),
}
PRIVATE = re.compile(r"@|https?://|\b(company|our|my|internal|novaretail|employee|policy|vpn|password|mfa|otp|token|secret|ticket|account|credentials?)\b", re.I)


def public_topic(question):
    if PRIVATE.search(question):
        return None
    q = question.lower()
    products = [v for k, v in VENDORS.items() if re.search(r"\b"+re.escape(k)+r"\b", q)]
    if len(products) != 1:
        return None
    product, domain = products[0]
    if re.search(r"\b(outages?|down|status|disruption|incident)\b", q):
        return product + " current service status outage guidance", domain
    if re.search(r"\b(connection|connectivity|audio|microphone|camera|video)\b", q):
        return product + " troubleshooting audio video camera connectivity", domain
    return None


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
