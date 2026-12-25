#!/usr/bin/env python3
import os, sys, tempfile, subprocess, threading
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-vs-home-")
os.environ["AIGUI_COMFY_MODELS"] = tempfile.mkdtemp(prefix="aigui-vs-models-")
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class _H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(503); self.end_headers()
_srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
import app
import video_gen as vg
for _m in vg.MODELS.values():
    for _f in _m["files"]:
        _f["url"] = f"http://127.0.0.1:{_srv.server_address[1]}/{_f['name']}"
from PySide6.QtCore import QObject, QTimer, QUrl, Qt, QMetaObject, Q_ARG
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
data = Path(tempfile.mkdtemp(prefix="aigui-vs-data-"))
app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
app.IMAGES, app.VIDEOS = data / "images", data / "videos"
app.CHATS.mkdir(parents=True, exist_ok=True); app.VIDEOS.mkdir(parents=True, exist_ok=True)
app.Backend.checkStatus = lambda self: None
app.apply_dark_theme()
qapp = QGuiApplication(sys.argv); app.apply_dark_theme(qapp)
QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
engine = QQmlApplicationEngine()
msgs = app.MessagesModel(qapp); backend = app.Backend(msgs, qapp); backend.status_timer.stop()
backend._chats = []; backend._sidebar = backend._build_sidebar([])
backend._status = "online"; backend.refreshModels()
backend._comfy_online = True
app.bind_qml_context(engine, backend, msgs)
engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
roots = engine.rootObjects(); print("roots", len(roots), flush=True); win = roots[0]
win.setFlags(win.flags() | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
win.setOpacity(0.0); win.setX(-3000)
win.setProperty("width", 1400); win.setProperty("height", 900)
backend.currentChatIdChanged.emit()

def walk(it, acc):
    acc.append(it)
    for c in it.childItems():
        walk(c, acc)
def named(name):
    acc = []
    for w in QGuiApplication.allWindows():
        if hasattr(w, "contentItem"):
            walk(w.contentItem(), acc)
    return [i for i in acc if i.objectName() == name]
def save(n, target=None):
    img = (target or win).grabWindow()
    print("grab", n, img.save(str(out / n)), img.width(), img.height(), flush=True)
def skills():
    res = []
    for pid in ("translator", "voice", "image", "video"):
        for i in named("skillIcon_" + pid):
            p = i.mapToItem(win.contentItem(), 0, 0)
            res.append((pid, round(p.x()), round(p.y()), round(i.width()), round(i.height())))
    return res

clip = app.VIDEOS / "demo.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=768x512:rate=24:duration=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)], check=True)
poster = vg.poster(clip, app.VIDEOS / "demo.jpg")

def s1():
    print("skills:", skills(), flush=True)
    print("plugins:", [(p["id"], p["enabled"], p["status"]) for p in backend.plugins], flush=True)
    save("skills-video-off.png")
    backend.setPluginEnabled("video", True)
    QTimer.singleShot(800, s2)
def s2():
    print("video on:", [(p["id"], p["enabled"], p["status"], p.get("download")) for p in backend.plugins if p["id"] == "video"], flush=True)
    save("skills-video-on.png")
    backend.openPlugin("video", "")
    QTimer.singleShot(1200, s3)
def s3():
    pop = win.findChild(QObject, "pluginPopup")
    print("popup visible:", pop.property("visible") if pop else None, flush=True)
    for n in ("videoDownloadStatus", "videoDownloadRetry", "videoDownloadCancel"):
        for i in named(n):
            print(n, repr(i.property("text")), i.isVisible(), flush=True)
    save("video-popup.png")
    # simulate download progress display
    backend._video_downloader.model_id = "ltx-2b"
    backend._video_downloader.state = "downloading"
    backend._video_downloader.file = "ltxv-2b-0.9.8-distilled-fp8.safetensors"
    backend._video_downloader.done_bytes = int(1.9 * 1024**3)
    backend._video_downloader.total_bytes = int(8.96 * 1024**3)
    QTimer.singleShot(300, s4)
def s4():
    backend._video_downloader.cancel()
    backend._video_downloader.wait(5)
    backend._video_downloader._thread = threading.current_thread()  # pretend a download thread is alive
    backend.pluginsChanged.emit()
    QTimer.singleShot(600, s5)
def s5():
    for n in ("videoDownloadStatus", "videoDownloadRetry", "videoDownloadCancel"):
        for i in named(n):
            print("progress", n, repr(i.property("text")), i.isVisible(), flush=True)
    print("tooltip status:", [(p["status"]) for p in backend.plugins if p["id"] == "video"], flush=True)
    save("video-popup-downloading.png")
    backend._video_downloader.state = "idle"
    pop = win.findChild(QObject, "pluginPopup")
    if pop:
        QMetaObject.invokeMethod(pop, "close")
    QTimer.singleShot(600, s6)
def s6():
    backend.msgs.append({"msgRole": "user", "msgText": "Сгенерь ролик: Марио бежит по тёмному лесу, за ним гонится ниндзя", "segments": [], "isNew": False})
    backend.msgs.append({"msgRole": "assistant", "kind": "video", "uid": "v1", "msgText": "", "segments": [], "isNew": False,
                         "modelName": "LTX-Video 2B (fast)", "card": {
        "prompt": "Марио бежит по тёмному лесу, за ним гонится ниндзя", "path": str(clip), "url": QUrl.fromLocalFile(str(clip)).toString(),
        "poster": str(poster), "posterUrl": QUrl.fromLocalFile(str(poster)).toString(), "model": "ltx-2b",
        "label": "LTX-Video 2B (fast)", "mode": "t2v", "modeLabel": "Text to video", "style": "Pixel Art",
        "width": 768, "height": 512, "duration": 3.0, "state": "done", "progress": 1.0, "stage": "Done", "error": "",
        "elapsed_s": 64, "enhanced": True, "originalPrompt": "Марио бежит по тёмному лесу, за ним гонится ниндзя",
        "enhancedPrompt": "Mario runs through a dark forest, terrified, while a ninja with a bloodstained sword chases him. The camera tracks Mario's frantic sprint. Pixel art style, crisp pixels.",
        "sentPrompt": "Mario runs through a dark forest..."}})
    backend.msgs.append({"msgRole": "user", "msgText": "generate a video of a cat playing piano", "segments": [], "isNew": False})
    backend.msgs.append({"msgRole": "assistant", "kind": "video", "uid": "v2", "msgText": "", "segments": [], "isNew": False,
                         "modelName": "Wan 2.1 1.3B (quality, stylized)", "card": {
        "prompt": "a cat playing piano", "path": "", "state": "generating", "progress": 0.45,
        "stage": "Generating video… step 11 of 25", "mode": "t2v", "modeLabel": "Text to video", "label": "Wan 2.1 1.3B"}})
    backend._set_busy(True)
    QTimer.singleShot(1500, s7)
def s7():
    print("video cards:", len(named("videoCard")), "card stop visible:", [i.isVisible() for i in named("videoCardStop")], flush=True)
    save("video-cards.png")
    backend._set_busy(False)
    qapp.quit()
QTimer.singleShot(2500, s1)
qapp.exec()
