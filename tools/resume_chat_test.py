#!/usr/bin/env python3
"""Chat auto-wait/resume against a mock Ollama (offscreen)."""
import json, os, sys, tempfile, threading, time, socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-rw-home-")
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
os.environ["OLLAMA_CHAT_URL"] = f"http://127.0.0.1:{PORT}"

class St:
    up = False
    mode = None
    posts = 0
st = St()

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if not st.up:
            self.send_response(503); self.end_headers(); return
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"version":"mock"}')
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if not st.up:
            self.send_response(503); self.end_headers(); return
        st.posts += 1
        if st.mode == "404":
            self.send_response(404); self.end_headers(); self.wfile.write(b'{"error":"model \\"x\\" not found"}'); return
        self.send_response(200); self.end_headers()
        if st.mode == "drop" and st.posts == 1:
            self.wfile.write((json.dumps({"message": {"content": "Broken partial"}, "done": False}) + "\n").encode())
            self.wfile.flush(); time.sleep(0.3); st.up = False
            self.close_connection = True
            try: self.connection.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            return
        if st.mode == "slow":
            for i in range(40):
                try:
                    self.wfile.write((json.dumps({"message": {"content": f"tok{i} "}, "done": False}) + "\n").encode()); self.wfile.flush()
                except OSError:
                    return
                time.sleep(0.25)
        self.wfile.write((json.dumps({"message": {"content": "Hello from mock."}, "done": False}) + "\n").encode())
        self.wfile.write((json.dumps({"message": {"content": ""}, "done": True, "eval_count": 3, "eval_duration": 1000000}) + "\n").encode())

srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

import app
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
data = Path(tempfile.mkdtemp(prefix="aigui-rw-data-"))
app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
app.CHATS.mkdir(parents=True, exist_ok=True)
qapp = QGuiApplication(sys.argv)
msgs = app.MessagesModel(qapp); b = app.Backend(msgs, qapp)
b._current_model = "mock"
log = []
def snap(tag):
    last = b.msgs.items[-1] if b.msgs.items else {}
    log.append((tag, b._busy, (last.get("msgText") or "")[:80], last.get("stats"), last.get("errorText")))
    print(log[-1], flush=True)

results = {}
def scenario_offline_send():
    st.up = False; st.mode = None
    b.send("hi offline")
    QTimer.singleShot(1500, lambda: snap("offline waiting"))
    QTimer.singleShot(2500, lambda: setattr(st, "up", True))
    QTimer.singleShot(6000, lambda: (snap("after ollama back"), scenario_drop()))

def scenario_drop():
    st.mode = "drop"; st.posts = 0
    b.send("drop me")
    QTimer.singleShot(1500, lambda: snap("drop waiting"))
    QTimer.singleShot(3000, lambda: setattr(st, "up", True))
    QTimer.singleShot(7000, lambda: (snap("drop resumed"), scenario_stop()))

def scenario_stop():
    st.mode = None; st.up = False
    b.send("stop while waiting")
    QTimer.singleShot(1500, lambda: snap("stop-wait waiting"))
    def do_stop():
        b.stop(); snap("after stop")
    QTimer.singleShot(1800, do_stop)
    QTimer.singleShot(2500, lambda: setattr(st, "up", True))
    QTimer.singleShot(6000, lambda: (snap("after stop, server back"), scenario_404()))

def scenario_404():
    st.mode = "404"; st.up = True
    b.send("bad model")
    QTimer.singleShot(2500, lambda: (snap("404 permanent"), scenario_stream_stop()))

def scenario_stream_stop():
    st.mode = "slow"
    b.send("slow stream")
    def do_stop():
        b.stop()
    QTimer.singleShot(1500, do_stop)
    QTimer.singleShot(3000, lambda: (snap("stream stopped"), qapp.quit()))

QTimer.singleShot(500, scenario_offline_send)
QTimer.singleShot(60000, qapp.quit)
qapp.exec()
