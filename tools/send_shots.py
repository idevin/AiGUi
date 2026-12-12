#!/usr/bin/env python3
"""Developer tool: grab the input bar empty, with text, and while generating (Stop/Send)."""
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-send-home-")
import app

def main():
    from PySide6.QtCore import QObject, QTimer, QUrl, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix="aigui-send-data-"))
    app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
    app.CHATS.mkdir(parents=True, exist_ok=True)
    app.apply_dark_theme()
    qapp = QGuiApplication(sys.argv)
    app.apply_dark_theme(qapp)
    QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
    engine = QQmlApplicationEngine()
    msgs = app.MessagesModel(qapp)
    backend = app.Backend(msgs, qapp)
    app.bind_qml_context(engine, backend, msgs)
    engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
    win = engine.rootObjects()[0]
    win.setFlags(win.flags() | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
    win.setOpacity(0.0); win.setX(-3000)
    win.setProperty("width", 1400); win.setProperty("height", 900)

    def find(name):
        res = []
        def walk(it):
            if it.objectName() == name:
                res.append(it)
            for c in it.childItems():
                walk(c)
        walk(win.contentItem())
        return res[0] if res else None

    def save(name):
        img = win.grabWindow()
        b = find("sendButton")
        print("grab", name, img.save(str(out / name)), "send size", b.width() if b else None, b.height() if b else None, flush=True)

    def s1():
        save("send-big-empty.png")
        find("chatInput").setProperty("text", "Explain how Qt Quick layouts work")
        QTimer.singleShot(600, s2)
    def s2():
        save("send-big-text.png")
        find("chatInput").setProperty("text", "")
        backend.thinkEnabled = False
        backend.send("Write a long explanation of Qt Quick layouts, at least 600 words.")
        QTimer.singleShot(2500, s3)
    def s3():
        print("busy", backend.busy, flush=True)
        save("send-big-stop.png")
        find("chatInput").setProperty("text", "and add an example")
        QTimer.singleShot(600, s4)
    def s4():
        save("send-big-busy-text.png")
        backend.stop()
        QTimer.singleShot(800, qapp.quit)
    QTimer.singleShot(2500, s1)
    QTimer.singleShot(40000, qapp.quit)
    qapp.exec()
    os._exit(0)
main()
