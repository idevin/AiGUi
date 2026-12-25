"""Classify Ollama/network errors and wait until Ollama answers again."""
from __future__ import annotations

import http.client
import socket
import threading
import urllib.error
import urllib.request

BACKOFF = (2, 3, 5, 8)
TRANSIENT_HTTP = {408, 425, 429, 500, 502, 503, 504}


class TransientError(Exception):
    """Connection/Ollama temporarily unavailable: wait and retry."""


class PermanentError(Exception):
    """Request cannot succeed by waiting (bad request, model not found, ...)."""


def classify_http(code: int, message: str = ""):
    if code in TRANSIENT_HTTP:
        return TransientError(message or f"HTTP {code}")
    return PermanentError(message or f"HTTP {code}")


def is_transient_exception(e: BaseException) -> bool:
    if isinstance(e, TransientError):
        return True
    if isinstance(e, PermanentError):
        return False
    if isinstance(e, urllib.error.HTTPError):
        return e.code in TRANSIENT_HTTP
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, socket.timeout,
                      http.client.IncompleteRead, http.client.RemoteDisconnected, OSError)):
        return True
    text = str(e).lower()
    return any(k in text for k in ("not reachable", "connection failed", "connection lost", "connection refused", "timed out", "temporarily",
                                   "remote end closed", "connection reset", "broken pipe"))


def ollama_alive(base: str, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/api/version", timeout=timeout) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        # The server answered: it is up (even if this endpoint is missing).
        return e.code not in TRANSIENT_HTTP
    except Exception:
        return False


def wait_for_ollama(base: str, cancel: threading.Event | None = None, on_poll=None) -> bool:
    """Block until Ollama responds. Returns False if cancelled. Sleeps via cancel.wait so Stop is immediate."""
    i = 0
    ev = cancel or threading.Event()
    while True:
        if cancel is not None and cancel.is_set():
            return False
        if ollama_alive(base):
            return True
        if on_poll:
            on_poll()
        delay = BACKOFF[min(i, len(BACKOFF) - 1)]
        i += 1
        if ev.wait(delay):
            return False
