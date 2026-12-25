"""Shared helpers for resumable model downloads that survive internet drops.

Used by the Video and Music skill downloaders (video_gen.Downloader, music_gen.Downloader).
A transient network problem (offline, DNS failure, reset, timeout, incomplete read, HTTP 408/429/5xx)
does not fail the download: the .part file is kept, the downloader reports state "waiting_network"
and retries with "Range: bytes=<have>-" using a capped backoff (2, 5, 10, 15 s) until the network is
back or the user cancels. Permanent HTTP errors (401, 403, 404, ...) still fail immediately.
"""
from __future__ import annotations

import errno
import http.client
import socket
import urllib.error

WAITING_STATE = "waiting_network"
BACKOFF = (2.0, 5.0, 10.0, 15.0)
TRANSIENT_HTTP = {408, 425, 429, 500, 502, 503, 504, 507, 509, 522, 523, 524}
READ_TIMEOUT = 30  # seconds; a silently dead TCP connection raises TimeoutError instead of hanging

# Local disk problems: retrying will not help.
_DISK_ERRNOS = {errno.ENOSPC, errno.EDQUOT, errno.EACCES, errno.EPERM, errno.EROFS, errno.EISDIR, errno.ENOTDIR}


class TransientDownloadError(Exception):
    """The transfer stopped early but can be resumed."""


def is_transient_http(code):
    try:
        code = int(code)
    except (TypeError, ValueError):
        return False
    return code in TRANSIENT_HTTP or code >= 500


def is_disk_error(exc):
    return isinstance(exc, OSError) and not isinstance(exc, (socket.timeout, ConnectionError)) \
        and getattr(exc, "errno", None) in _DISK_ERRNOS


def is_network_error(exc):
    """True for errors that mean 'no connection right now' rather than a permanent failure."""
    if isinstance(exc, urllib.error.HTTPError):
        return is_transient_http(exc.code)
    if isinstance(exc, TransientDownloadError):
        return True
    if is_disk_error(exc):
        return False
    return isinstance(exc, (urllib.error.URLError, OSError, TimeoutError, ConnectionError,
                            http.client.IncompleteRead, http.client.RemoteDisconnected,
                            http.client.HTTPException))


def describe(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    reason = getattr(exc, "reason", None)
    text = str(reason if reason is not None else exc) or exc.__class__.__name__
    return text[:120]


def backoff_delay(attempt):
    """attempt is 0-based; 2, 5, 10, 15, 15, ... seconds."""
    return BACKOFF[min(max(attempt, 0), len(BACKOFF) - 1)]


def wait_cancelable(cancel, seconds, step=0.25):
    """Sleep up to `seconds`, waking every `step` to check cancel. Returns True if cancelled."""
    left = float(seconds)
    while left > 0:
        if cancel.wait(min(step, left)):
            return True
        left -= step
    return cancel.is_set()


def waiting_text(percent):
    return f"Waiting for network… ({int(percent or 0)}%)"
