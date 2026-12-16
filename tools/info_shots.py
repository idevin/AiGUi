#!/usr/bin/env python3
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-ic-home-")
import app
import image_gen as ig
from PySide6.QtCore import QObject, QTimer, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
data = Path(tempfile.mkdtemp(prefix="aigui-ic-data-"))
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
app.bind_qml_context(engine, backend, msgs)
engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
if not engine.rootObjects():
    print("load failed", flush=True); os._exit(1)
win = engine.rootObjects()[0]
win.setFlags(win.flags() | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
win.setOpacity(0.0); win.setX(-3000)
win.setProperty("width", 1400); win.setProperty("height", 900)
backend.chatsChanged.emit(); backend.currentChatIdChanged.emit()
def geom():
    def walk(it):
        if it.objectName() in ("infoContext", "infoSpeed", "infoGpu", "infoModel"):
            par = it.parentItem()
            print("geom", it.objectName(), "x", it.x(), "y", it.y(), "w", it.width(), "h", it.height(), "implicit", it.implicitHeight, "parent", par.objectName() or par.metaObject().className(), "py", par.y(), flush=True)
        for c in it.childItems(): walk(c)
    walk(win.contentItem())
def s1():
    backend.setInfoActive(True)
    QTimer.singleShot(1500, s2)
def s2():
    print("grab", win.grabWindow().save(str(out / "info-compact.png")), flush=True)
    # simulate a reply's stats so the bars and context show values
    try:
        backend._usage = {"prompt": 1800, "eval": 420, "speed": 43.0}
        backend._speed_hist = [30, 38, 41, 36, 44, 40, 43]
        backend.infoChanged.emit()
    except Exception as e:
        print("usage", e, flush=True)
    QTimer.singleShot(800, s3)
def s3():
    geom()
    print("grab2", win.grabWindow().save(str(out / "info-compact-data.png")), flush=True)
    qapp.quit()
QTimer.singleShot(2500, s1)
QTimer.singleShot(30000, qapp.quit)
qapp.exec(); os._exit(0)
