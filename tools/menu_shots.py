#!/usr/bin/env python3
"""Developer tool: grab the attach popup and the chat-row menu with a hovered row."""
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-pop-home-")
import app

def main():
    from PySide6.QtCore import QObject, QTimer, QUrl, Qt, QPoint, QPointF
    from PySide6.QtGui import QGuiApplication, QHoverEvent
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix="aigui-pop-data-"))
    app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
    app.CHATS.mkdir(parents=True, exist_ok=True)
    app.Backend.checkStatus = lambda self: None
    app.apply_dark_theme()
    qapp = QGuiApplication(sys.argv)
    app.apply_dark_theme(qapp)
    QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
    engine = QQmlApplicationEngine()
    msgs = app.MessagesModel(qapp)
    backend = app.Backend(msgs, qapp)
    backend.status_timer.stop()
    now = time.time()
    titles = [("Refactor the sidebar QML", 0.3), ("Explain Qt Quick shaders", 3), ("Python asyncio retry helper", 26),
              ("Plan a weekend in Kyoto", 50), ("SQL window functions", 74)]
    chats = [{"id": f"c{i}", "title": t, "updated": now - h * 3600, "when": app.format_when(now - h * 3600),
              "projectPath": "", "projectName": "", "archived": False} for i, (t, h) in enumerate(titles)]
    chats.append({"id": "a0", "title": "Old draft: README", "updated": now - 4e5, "when": app.format_when(now - 4e5),
                  "projectPath": "", "projectName": "", "archived": True})
    backend._chats = chats
    backend._chat = {"id": "c0", "messages": []}
    backend._sidebar = backend._build_sidebar(chats)
    backend._status = "online"; backend._current_model = "qwen3:8b"
    ans = "Sure. The highlight follows currentIndex."
    msgs.reset([
        {"msgRole": "user", "msgText": "Can you refactor the sidebar so the chat list keeps the selected row highlighted?", "segments": [], "isNew": False, "kind": "text", "uid": "u1"},
        {"msgRole": "assistant", "msgText": ans, "segments": app.split_segments(ans), "streaming": False, "isNew": False,
         "modelName": "qwen3:8b", "kind": "text", "uid": "a1", "stats": "qwen3:8b · 120 tokens · 45 tok/s", "thinking": "Look at the sidebar code."},
    ])
    app.bind_qml_context(engine, backend, msgs)
    engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
    win = engine.rootObjects()[0]
    win.setFlags(win.flags() | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
    win.setOpacity(0.0); win.setX(-3000)
    win.setProperty("width", 1400); win.setProperty("height", 900)
    backend.chatsChanged.emit(); backend.currentChatIdChanged.emit()

    def save(name):
        img = win.grabWindow()
        print("grab", name, img.save(str(out / name)), flush=True)

    def findvis(name):
        res = []
        def walk(it):
            if it.objectName() == name:
                res.append(it)
            for c in it.childItems():
                walk(c)
        for w in QGuiApplication.allWindows():
            if hasattr(w, "contentItem"):
                walk(w.contentItem())
        return res

    def hover(item):
        c = item.mapToScene(QPointF(item.width() * 0.5, item.height() * 0.5))
        ev = QHoverEvent(QHoverEvent.Type.HoverMove, c, c, QPointF(-1, -1))
        QGuiApplication.sendEvent(win, ev)
        item.setProperty("hovered", True) if False else None

    def s1():
        win.findChild(QObject, "sidebar").setProperty("previewMenuChatId", "c1")
        QTimer.singleShot(900, s2)
    def s2():
        lst = findvis("chatArchiveItem"); it = lst[0] if lst else None
        print("archive item", it is not None, flush=True)
        if it is not None:
            hover(it)
            print("hovered", it.property("hovered"), flush=True)
        QTimer.singleShot(600, s3)
    def s3():
        save("menu-icons.png")
        win.findChild(QObject, "sidebar").setProperty("previewMenuChatId", "")
        QTimer.singleShot(500, s4)
    def s4():
        backend.previewUserMenu = True
        QTimer.singleShot(1200, s5)
    def s5():
        lst = findvis("userCopyItem"); it = lst[0] if lst else None
        if it is not None:
            hover(it)
        QTimer.singleShot(600, s6)
    def s6():
        save("menu-icons-bubble.png")
        qapp.quit()
    QTimer.singleShot(1800, s1)
    QTimer.singleShot(30000, qapp.quit)
    qapp.exec()
    os._exit(0)
main()
