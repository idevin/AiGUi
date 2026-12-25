#!/usr/bin/env python3
"""Live: Translator + chat through a proxy to real Ollama; proxy cuts the connection mid-way."""
import json, os, sys, tempfile, threading, time, socket, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-rl-home-")
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
os.environ["OLLAMA_CHAT_URL"] = f"http://127.0.0.1:{PORT}"
REAL = ("127.0.0.1", 11434)

class St:
    cut = False       # refuse new connections and kill active ones
    posts = 0
    active = []
st = St()

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def _handle(self):
        if st.cut:
            self.close_connection = True
            try: self.connection.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            return
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        if self.command == "POST":
            st.posts += 1
        up = socket.create_connection(REAL)
        st.active.append(up)
        hdr = f"{self.command} {self.path} HTTP/1.1\r\nHost: 127.0.0.1:11434\r\nConnection: close\r\n"
        if body:
            hdr += f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
        up.sendall(hdr.encode() + b"\r\n" + body)
        self.close_connection = True
        try:
            while True:
                d = up.recv(65536)
                if not d: break
                self.wfile.write(d); self.wfile.flush()
        except OSError:
            pass
        finally:
            up.close()
    do_GET = _handle
    do_POST = _handle

srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

def cut():
    st.cut = True
    for u in list(st.active):
        try: u.shutdown(socket.SHUT_RDWR)
        except OSError: pass
    print(time.strftime("%H:%M:%S"), "PROXY CUT", flush=True)

def restore():
    st.cut = False
    print(time.strftime("%H:%M:%S"), "PROXY RESTORED", flush=True)

import app
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
data = Path(tempfile.mkdtemp(prefix="aigui-rl-data-"))
app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
app.CHATS.mkdir(parents=True, exist_ok=True)
qapp = QGuiApplication(sys.argv)
msgs = app.MessagesModel(qapp); b = app.Backend(msgs, qapp)
b._current_model = os.environ.get("TEST_MODEL", "translategemma:4b")
src = data / "story.txt"
para = ("The old lighthouse keeper climbed the stairs every evening and lit the lamp. "
        "Ships far out at sea trusted that small light more than the stars. ")
src.write_text("\n\n".join(f"Chapter {i}. " + para * 12 for i in range(1, 7)), encoding="utf-8")
b.attachFile(str(src)) if hasattr(b, "attachFile") else None
seen = []
def watch():
    for m in b.msgs.items:
        if m.get("msgRole") == "assistant":
            t = (m.get("msgText") or "").replace("\n", " ")[:110]
            key = (t, bool(m.get("streaming")), m.get("stats"))
            if not seen or seen[-1] != key:
                seen.append(key)
                print(time.strftime("%H:%M:%S"), "busy" if b._busy else "idle", repr(t), "streaming" if m.get("streaming") else "", m.get("stats") or "", m.get("errorText") or "", flush=True)
wt = QTimer(); wt.timeout.connect(watch); wt.start(400)

def start_tr():
    print("attached:", [ (m.get("kind"), (m.get("card") or {}).get("file")) for m in b.msgs.items], flush=True)
    b.send("переведи этот файл на русский")
    # cut after a couple of parts
    def cut_when():
        cut()
        QTimer.singleShot(6000, restore)
    QTimer.singleShot(9000, cut_when)
    QTimer.singleShot(1000, poll_tr)

def poll_tr():
    if not b._busy:
        print("translation finished; files:", sorted(p.name for p in data.glob("story*")), flush=True)
        for p in data.glob("story.ru*"):
            print("saved chars:", len(p.read_text(encoding="utf-8")), flush=True)
        QTimer.singleShot(500, start_chat)
        return
    QTimer.singleShot(1000, poll_tr)

def start_chat():
    print("---- chat ----", flush=True)
    b._current_model = "qwen3:8b"
    b.send("Напиши три коротких предложения о море.")
    QTimer.singleShot(2500, lambda: (cut(), QTimer.singleShot(5000, restore)))
    QTimer.singleShot(1000, poll_chat)

def poll_chat():
    if not b._busy:
        print("chat finished", flush=True); qapp.quit(); return
    QTimer.singleShot(1000, poll_chat)

QTimer.singleShot(800, start_tr)
QTimer.singleShot(400000, qapp.quit)
qapp.exec()
