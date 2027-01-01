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



class DownloadCancelled(Exception):
    """The user cancelled the download; the partial file is kept for resuming."""


class DownloadVerificationError(Exception):
    """The downloaded file does not match the expected size or SHA-256."""


def download_file(url, dest, *, cancel=None, expected_size=None, sha256=None, chunk=1024 * 1024,
                  on_progress=None, on_wait=None, user_agent="AiGUi"):
    """Stream url to dest through a resumable .part file, verify it and rename atomically.

    Transient network errors wait with a backoff and resume until the network returns or cancel is set.
    """
    import hashlib
    import os
    import threading
    import urllib.request
    from pathlib import Path

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    cancel = cancel if cancel is not None else threading.Event()
    expected = int(expected_size) if expected_size else 0
    attempt = 0

    def check_cancel():
        if cancel.is_set():
            raise DownloadCancelled()

    def reject(message):
        part.unlink(missing_ok=True)
        raise DownloadVerificationError(message)

    def finish():
        got = part.stat().st_size if part.exists() else 0
        if expected and got != expected:
            reject(f"Size mismatch for {dest.name}: expected {expected} bytes, got {got}")
        if sha256:
            h = hashlib.sha256()
            with open(part, "rb") as f:
                while True:
                    check_cancel()
                    buf = f.read(4 * 1024 * 1024)
                    if not buf:
                        break
                    h.update(buf)
            if h.hexdigest().lower() != sha256.lower():
                reject(f"SHA-256 mismatch for {dest.name}; the corrupted download was removed")
        check_cancel()
        os.replace(part, dest)
        return got

    while True:
        check_cancel()
        have = part.stat().st_size if part.exists() else 0
        if expected and have == expected:
            return finish()  # completed earlier, before the final rename
        if expected and have > expected:
            part.unlink()
            have = 0
        error = None
        try:
            headers = {"User-Agent": user_agent}
            if have:
                headers["Range"] = f"bytes={have}-"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=READ_TIMEOUT) as resp:
                status = getattr(resp, "status", 200)
                if have and status != 206:
                    have = 0  # server ignored Range: start over
                if status == 206:
                    content_range = resp.headers.get("Content-Range", "")
                    if content_range:
                        start = content_range.removeprefix("bytes ").split("-", 1)[0].strip()
                        if not start.isdigit() or int(start) != have:
                            part.unlink(missing_ok=True)
                            raise TransientDownloadError(f"Unexpected Content-Range for {dest.name}")
                length = resp.headers.get("Content-Length")
                response_length = int(length) if length and length.isdigit() else None
                got = have
                if on_progress:
                    on_progress(got, expected or (have + response_length if response_length is not None else 0))
                with open(part, "ab" if have else "wb") as out:
                    while True:
                        check_cancel()
                        buf = resp.read1(chunk) if hasattr(resp, "read1") else resp.read(chunk)
                        if not buf:
                            break
                        got += len(buf)
                        if expected and got > expected:
                            out.close()
                            reject(f"Size mismatch for {dest.name}: expected {expected} bytes, received more")
                        out.write(buf)
                        if on_progress:
                            on_progress(got, expected or 0)
                        check_cancel()
                    out.flush()
            check_cancel()
            if response_length is not None and got - have < response_length:
                raise TransientDownloadError(
                    f"Download of {dest.name} ended early ({got} of {expected or have + response_length} bytes)")
            if expected and got < expected:
                if response_length is not None:
                    reject(f"Size mismatch for {dest.name}: expected {expected} bytes, got {got}")
                raise TransientDownloadError(f"Download of {dest.name} ended early ({got} of {expected} bytes)")
            return finish()
        except DownloadCancelled:
            raise
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 416 and have:
                # The server rejected the range; verify if complete, otherwise restart from scratch.
                if expected and have == expected:
                    return finish()
                part.unlink(missing_ok=True)
                error = TransientDownloadError(f"HTTP 416 for {dest.name}; restarting")
            elif not is_transient_http(e.code):
                raise RuntimeError(f"Download failed for {dest.name}: HTTP {e.code}") from e
            else:
                error = e
        except Exception as e:
            if is_disk_error(e) or not is_network_error(e):
                raise
            error = e

        now_have = part.stat().st_size if part.exists() else 0
        if now_have > have:
            attempt = 0
        if on_wait:
            on_wait(attempt, error)
        delay = backoff_delay(attempt)
        attempt += 1
        if wait_cancelable(cancel, delay):
            raise DownloadCancelled()
