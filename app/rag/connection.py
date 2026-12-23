"""Handle transport failures separately from provider HTTP responses."""
import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from time import monotonic

from app.services.performance import provider_event


def gemini_open(opener, request, timeout):
    for attempt in range(2):
        start = monotonic()
        label = f"open_{attempt + 1}"
        try:
            response = opener(request, timeout=timeout)
            provider_event(label + ".headers", start)
            return response
        except HTTPError as exc:
            provider_event(f"{label}.http_{exc.code}", start)
            raise
        except OSError as exc:
            cause = exc.reason if isinstance(exc, URLError) else exc
            category = ("timeout" if isinstance(cause, TimeoutError) else
                        "dns" if isinstance(cause, socket.gaierror) else
                        "tls" if isinstance(cause, ssl.SSLError) else "connection")
            provider_event(f"{label}.{category}", start)
            if isinstance(cause, ssl.SSLError):
                raise RuntimeError("Gemini TLS verification or handshake failed. Check system time, certificate trust and proxy settings.") from None
            if attempt == 0:
                wait = monotonic()
                time.sleep(1)
                provider_event("retry_wait", wait)
                continue
            if isinstance(cause, socket.gaierror):
                detail = "DNS lookup failed. Check DNS or try a different network."
            elif isinstance(cause, TimeoutError):
                detail = "Connection timed out. Retry on a stable connection."
            else:
                detail = "Connection failed. Check internet, VPN and proxy settings."
            raise RuntimeError("Gemini (generativelanguage.googleapis.com) — " + detail) from None


class KeyRejected(RuntimeError):
    """The CLI should discard this credential before the next question."""


def api_error(exc):
    """Return only known reason codes. Provider messages may contain secrets."""
    import json
    hints = {
        "API_KEY_INVALID": "Copy the full key from AI Studio.",
        "API_KEY_EXPIRED": "Create a new key in AI Studio.",
        "API_KEY_SERVICE_BLOCKED": "Check permission for the Generative Language API.",
        "API_KEY_IP_ADDRESS_BLOCKED": "Check the key's allowed IP addresses.",
        "API_KEY_HTTP_REFERRER_BLOCKED": "Check application restrictions for Python use.",
        "SERVICE_DISABLED": "Check whether the Generative Language API is enabled.",
    }
    reason = None
    try:
        error = json.loads(exc.read(32768)).get("error", {})
        reason = next((d.get("reason") for d in error.get("details", [])
                       if isinstance(d, dict) and d.get("reason") in hints), None)
    except (ValueError, TypeError, AttributeError, OSError):
        pass
    finally:
        exc.close()
    prefix = f"Gemini HTTP {exc.code}."
    if reason:
        prefix += f" {reason}. {hints[reason]}"
    if exc.code == 401 or reason in {"API_KEY_INVALID", "API_KEY_EXPIRED"}:
        return KeyRejected(prefix + " Authentication failed. Check the key in Google AI Studio.")
    defaults = {400: "Check key and request settings.", 403: "Check API access.",
                404: "Check model availability.", 429: "Check your quota or retry later."}
    return RuntimeError(prefix if reason else prefix + " " + defaults.get(exc.code, "Check service status."))
