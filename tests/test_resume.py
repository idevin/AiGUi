"""Auto-wait / resume on transient Ollama failures (mock Ollama server)."""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from plugins import translator  # noqa: E402

import ollama_wait  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class State:
    def __init__(self):
        self.up = True
        self.calls = []
        self.fail_on = {}   # call index -> mode
        self.delay = 0.0


def make_server(port, st):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if not st.up:
                self.send_response(503); self.end_headers(); return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"version": "mock"}).encode())

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if not st.up:
                self.send_response(503); self.end_headers(); return
            st.calls.append(body)
            idx = len(st.calls)
            mode = st.fail_on.get(idx)
            msgs = body.get("messages") or []
            src = msgs[-1].get("content", "") if msgs else ""
            if mode == "503":
                self.send_response(503); self.end_headers(); return
            if mode == "404":
                self.send_response(404); self.end_headers(); self.wfile.write(b'{"error":"model not found"}'); return
            if mode == "drop":
                self.send_response(200); self.end_headers()
                self.wfile.write((json.dumps({"message": {"content": "part"}, "done": False}) + "\n").encode())
                self.wfile.flush()
                self.close_connection = True
                return
            if st.delay:
                time.sleep(st.delay)
            out = "T:" + src[-40:]
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            if body.get("stream"):
                self.wfile.write((json.dumps({"message": {"content": out}, "done": False}) + "\n").encode())
                self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())
            else:
                self.wfile.write(json.dumps({"message": {"content": out}, "done": True}).encode())
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def mock(monkeypatch):
    port = free_port()
    st = State()
    srv = make_server(port, st)
    monkeypatch.setenv("OLLAMA_CHAT_URL", f"http://127.0.0.1:{port}")
    import importlib
    pass
    importlib.reload(translator)
    monkeypatch.setattr(ollama_wait, "BACKOFF", (0.2, 0.2, 0.3))
    yield st, port, translator
    srv.shutdown()


def long_text(n=6):
    return "\n\n".join(f"Paragraph {i}. " + ("word " * 500) for i in range(n))


def test_classify():
    assert ollama_wait.is_transient_exception(ConnectionRefusedError())
    assert ollama_wait.is_transient_exception(ollama_wait.TransientError("x"))
    assert not ollama_wait.is_transient_exception(ollama_wait.PermanentError("model not found"))
    assert isinstance(ollama_wait.classify_http(503), ollama_wait.TransientError)
    assert isinstance(ollama_wait.classify_http(404), ollama_wait.PermanentError)


def test_translator_resumes_same_chunk_after_503(mock):
    st, port, tr = mock
    text = long_text()
    total = len(tr.split_chunks(text))
    assert total >= 3
    st.fail_on = {2: "503"}
    waits = []
    out = tr.translate_long(text, "English", "m", cancel=threading.Event(), on_wait=lambda i, t: waits.append((i, t)))
    assert waits == [(1, total)]
    # chunk 2 was retried: calls = chunk1, chunk2 fail, chunk2 ok, rest
    assert len(st.calls) == total + 1
    assert out.count("T:") == total


def test_translator_resumes_after_dropped_stream(mock):
    st, port, tr = mock
    text = long_text()
    total = len(tr.split_chunks(text))
    st.fail_on = {3: "drop"}
    waits = []
    out = tr.translate_long(text, "English", "m", cancel=threading.Event(), on_wait=lambda i, t: waits.append(i))
    assert waits == [2]
    assert out.count("T:") == total


def test_translator_waits_while_server_down_then_resumes(mock):
    st, port, tr = mock
    text = long_text(4)
    total = len(tr.split_chunks(text))
    st.fail_on = {2: "503"}
    waits = []

    def on_wait(i, t):
        waits.append(i)
        st.up = False
        threading.Timer(1.0, lambda: setattr(st, "up", True)).start()
    out = tr.translate_long(text, "English", "m", cancel=threading.Event(), on_wait=on_wait)
    assert waits == [1]
    assert out.count("T:") == total


def test_translator_stop_during_wait(mock):
    st, port, tr = mock
    text = long_text(4)
    cancel = threading.Event()
    st.fail_on = {2: "503"}

    def on_wait(i, t):
        st.up = False
        threading.Timer(0.5, cancel.set).start()
    t0 = time.monotonic()
    with pytest.raises(tr.TranslationCancelled) as ei:
        tr.translate_long(text, "English", "m", cancel=cancel, on_wait=on_wait)
    assert time.monotonic() - t0 < 3
    assert ei.value.done == 1


def test_translator_permanent_error_not_retried(mock):
    st, port, tr = mock
    st.fail_on = {1: "404"}
    waits = []
    with pytest.raises(ollama_wait.PermanentError):
        tr.translate_long("Hello world.", "English", "m", cancel=threading.Event(), on_wait=lambda i, t: waits.append(i))
    assert waits == []
