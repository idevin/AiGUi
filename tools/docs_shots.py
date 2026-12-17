#!/usr/bin/env python3
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-ts-home-")
import app
from PySide6.QtCore import QObject, QTimer, QUrl, Qt, QMetaObject, Q_ARG
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
data = Path(tempfile.mkdtemp(prefix="aigui-ts-data-"))
app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
app.CHATS.mkdir(parents=True, exist_ok=True)
app.Backend.checkStatus = lambda self: None
app.apply_dark_theme()
qapp = QGuiApplication(sys.argv); app.apply_dark_theme(qapp)
QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
engine = QQmlApplicationEngine()
msgs = app.MessagesModel(qapp); backend = app.Backend(msgs, qapp); backend.status_timer.stop()
backend._chats = []; backend._sidebar = backend._build_sidebar([])
backend._status = "online"; backend.refreshModels()
app.bind_qml_context(engine, backend, msgs)
engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
win = engine.rootObjects()[0]
win.setFlags(win.flags() | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
win.setOpacity(0.0); win.setX(-3000)
win.setProperty("width", 1400); win.setProperty("height", 900)
backend.currentChatIdChanged.emit()
def find(name):
    res = []
    def walk(it):
        if it.objectName() == name: res.append(it)
        for c in it.childItems(): walk(c)
    for w in QGuiApplication.allWindows():
        if hasattr(w, "contentItem"): walk(w.contentItem())
    return res[0] if res else None
def save(n): print("grab", n, win.grabWindow().save(str(out / n)), flush=True)
st = {}
def s1():
    backend.attachPath(str(data / "en.pdf"))
    backend.send("переведи этот файл на русский")
    wait(0, s2)
def wait(n, nxt):
    if backend._busy and n < 200:
        QTimer.singleShot(500, lambda: wait(n+1, nxt)); return
    QTimer.singleShot(600, nxt)
def s2():
    backend.attachPath(str(data / "plan.docx"))
    backend.send("translate this file to Spanish")
    wait(0, s3)
def s3():
    for m in backend.msgs.items:
        print(m.get("msgRole"), m.get("kind"), repr((m.get("msgText") or "")[:300]), m.get("stats"), (m.get("card") or {}).get("file"), flush=True)
    print("files:", sorted(p.name for p in data.iterdir()), flush=True)
    save("translator-docs.png")
    qapp.quit()
import shutil
for n in ("en.pdf", "plan.docx"):
    shutil.copy(ROOT / "tests" / "samples" / n, data / n)
QTimer.singleShot(2500, s1)
QTimer.singleShot(200000, qapp.quit)
qapp.exec(); os._exit(0)
