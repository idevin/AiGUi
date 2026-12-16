#!/usr/bin/env python3
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-si-home-")
import app
import image_gen as ig
from PySide6.QtCore import QObject, QTimer, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
data = Path(tempfile.mkdtemp(prefix="aigui-si-data-"))
app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
app.CHATS.mkdir(parents=True, exist_ok=True)
app.Backend.checkStatus = lambda self: None
app.apply_dark_theme()
qapp = QGuiApplication(sys.argv); app.apply_dark_theme(qapp)
QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
engine = QQmlApplicationEngine()
msgs = app.MessagesModel(qapp); backend = app.Backend(msgs, qapp); backend.status_timer.stop()
now = time.time()
titles = [("Refactor the sidebar QML", 0.3), ("Explain Qt Quick shaders", 3), ("Plan a weekend in Kyoto", 50)]
chats = [{"id": f"c{i}", "title": t, "updated": now - h*3600, "when": app.format_when(now - h*3600), "projectPath": "", "projectName": "", "archived": False} for i,(t,h) in enumerate(titles)]
backend._chats = chats; backend._chat = {"id": "c0", "messages": []}; backend._sidebar = backend._build_sidebar(chats)
backend._status = "online"; backend.refreshModels()
backend._comfy_online = bool(ig.ping().get("ok"))
backend.setPluginEnabled("voice", True)
app.bind_qml_context(engine, backend, msgs)
engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
win = engine.rootObjects()[0]
win.setFlags(win.flags() | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
win.setOpacity(0.0); win.setX(-3000)
win.setProperty("width", 1400); win.setProperty("height", 900)
backend.chatsChanged.emit(); backend.currentChatIdChanged.emit()
def save(name):
    print("grab", name, win.grabWindow().save(str(out / name)), flush=True)
def s1():
    backend.setInfoActive(True)
    print("plugins", [(p["id"], p["enabled"], p["status"]) for p in backend._get_plugins()], flush=True)
    QTimer.singleShot(1200, s2)
def s2():
    save("skills-icons-all-on.png")
    backend.setPluginEnabled("voice", False)
    QTimer.singleShot(900, s3)
def s3():
    save("skills-icons.png")
    print("after toggle", [(p["id"], p["enabled"]) for p in backend._get_plugins()], flush=True)
    qapp.quit()
QTimer.singleShot(2500, s1)
QTimer.singleShot(30000, qapp.quit)
qapp.exec(); os._exit(0)
