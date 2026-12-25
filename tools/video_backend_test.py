#!/usr/bin/env python3
"""Backend-level Video skill checks (offscreen, no real model downloads)."""
import os, sys, tempfile, threading, time, subprocess, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-vb-home-")
MODELS = tempfile.mkdtemp(prefix="aigui-vb-models-")
os.environ["AIGUI_COMFY_MODELS"] = MODELS
import app, video_gen as vg
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication

# fake download server: slow, supports Range
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAYLOAD = b"\0" * (6 * 1024 * 1024)
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        rng = self.headers.get("Range"); start = int(rng[6:].split("-")[0]) if rng else 0
        body = PAYLOAD[start:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        try:
            for i in range(0, len(body), 256 * 1024):
                self.wfile.write(body[i:i+256*1024]); self.wfile.flush(); time.sleep(0.12)
        except OSError:
            pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
for m in vg.MODELS.values():
    for f in m["files"]:
        f["url"] = f"http://127.0.0.1:{srv.server_address[1]}/{f['name']}"; f["size"] = len(PAYLOAD)

data = Path(tempfile.mkdtemp(prefix="aigui-vb-data-"))
app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
app.IMAGES, app.VIDEOS = data / "images", data / "videos"
app.CHATS.mkdir(parents=True, exist_ok=True)
qapp = QGuiApplication(sys.argv)
msgs = app.MessagesModel(qapp); b = app.Backend(msgs, qapp)
b._current_model = "qwen3:8b"
clip = data / "clip.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)], check=True)
logo = data / "logo.png"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1", str(logo)], check=True)

def vp():
    return next(p for p in b.plugins if p["id"] == "video")
def cards():
    return [(m["card"].get("state"), m["card"].get("stage"), m["card"].get("mode"), m["card"].get("duration"))
            for m in b.msgs.items if m.get("kind") == "video"]
def log(*a): print(*a, flush=True)

def s1():
    log("plugins order:", [p["id"] for p in b.plugins], "video enabled:", vp()["enabled"])
    b.setPluginEnabled("video", True)
    QTimer.singleShot(700, s2)
def s2():
    log("after enable:", vp()["status"], b._video_downloader.running)
    b.setPluginEnabled("video", False)
    b._video_downloader.wait(5)
    log("after disable:", vp()["status"], "running:", b._video_downloader.running, "state:", b._video_downloader.state)
    parts = list(Path(MODELS).rglob("*.part"))
    log("part kept:", [(p.name, p.stat().st_size) for p in parts])
    b.setPluginEnabled("video", True)
    QTimer.singleShot(500, s3)
def s3():
    # switch model while ON
    b.setPluginSetting("video", "model", "wan-1.3b")
    log("after model switch:", b._video_downloader.model_id, vp()["status"])
    b.setPluginSetting("video", "model", "ltx-2b")
    # generation while downloading waits
    b.send("generate a video of a cat playing piano")
    QTimer.singleShot(800, s4)
def s4():
    log("waiting cards:", cards(), "busy:", b._busy, [m["card"].get("error") for m in b.msgs.items if m.get("kind") == "video"], [(m.get("msgRole"), m.get("kind"), (m.get("msgText") or "")[:60], m.get("errorText")) for m in b.msgs.items])
    b.stop()
    log("after stop while waiting:", cards(), "busy:", b._busy, "download still running:", b._video_downloader.running)
    b._video_downloader.cancel(); b._video_downloader.wait(5)
    # mark models as downloaded (fake files) so generation path proceeds to enhance/comfy
    for m in vg.MODELS.values():
        for f in m["files"]:
            p = vg.file_path(f); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
    log("ready:", vg.model_ready("ltx-2b"), vp()["status"])
    QTimer.singleShot(300, s5)
def s5():
    ok = b.attachPath(str(clip))
    log("attach video:", ok, [(m.get("kind"), (m.get("card") or {}).get("fileKind")) for m in b.msgs.items if m.get("kind") == "file"])
    b.attachPath(str(logo))
    b.send('trim from 1 to 3 seconds, add text "Привет" and add the logo top left')
    QTimer.singleShot(1000, lambda: poll(s6))
def poll(nxt):
    if b._busy:
        QTimer.singleShot(500, lambda: poll(nxt)); return
    nxt()
def s6():
    log("edit result:", cards())
    last = [m for m in b.msgs.items if m.get("kind") == "video"][-1]["card"]
    log("edit output exists:", os.path.isfile(last["path"]), "poster:", os.path.isfile(last.get("poster") or "/none"), last.get("width"), last.get("height"))
    b.newChat()
    b.attachPath(str(clip))
    b.send("speed up 2x")
    QTimer.singleShot(300, b.stop)
    QTimer.singleShot(1500, s7)
def s7():
    log("edit stopped:", cards(), "busy:", b._busy)
    b.newChat()
    b.send("generate a video of a fox in the snow, pixel art")
    QTimer.singleShot(1500, lambda: (log("gen cards:", [(m["card"].get("stage"), m["card"].get("style")) for m in b.msgs.items if m.get("kind") == "video"]), b.stop()))
    QTimer.singleShot(4000, s8)
def s8():
    log("gen after stop:", cards(), "busy:", b._busy)
    b._save_settings()
    s = json.loads(app.SETTINGS.read_text())
    log("saved video settings:", s.get("plugins", {}).get("video"))
    qapp.quit()
QTimer.singleShot(500, s1)
QTimer.singleShot(90000, qapp.quit)
qapp.exec()
