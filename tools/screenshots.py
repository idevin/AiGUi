#!/usr/bin/env python3
"""Render the real AiGUi QML with a sample chat and save screenshots (developer tool, not installed).

    DISPLAY=:0 QT_QPA_PLATFORM=xcb QSG_RHI_BACKEND=opengl python3 tools/screenshots.py OUTDIR

Uses a throw-away data directory. The info column shows live data: it sends a few short
prompts to the local Ollama first so context and speed come from real replies. The window
is invisible, click-through and off-screen; run_shot.sh style wrappers move it to desktop 2.
"""
import os, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-shots-home-")
import app

CODE = """import QtQuick

ListView {
    id: chatList
    model: ListModel { id: chats }
    delegate: ItemDelegate {
        width: ListView.view.width
        text: model.title
        highlighted: ListView.isCurrentItem
        onClicked: chatList.currentIndex = index
    }
}"""
ANSWER = ("Sure. A ListModel keeps the rows in one place, and the view tracks the selection for you:\n\n"
          "```qml\n" + CODE + "\n```\n\n"
          "The highlight follows currentIndex, so the selected row stays red while you scroll or filter.")


def main():
    from PySide6.QtCore import QObject, QTimer, QUrl, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp")
    out.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix="aigui-shots-data-"))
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
    if not engine.rootObjects():
        print("QML failed to load"); sys.exit(2)
    win = engine.rootObjects()[0]
    win.setFlags(win.flags() | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
    win.setOpacity(0.0)
    win.setX(-3000)
    win.setProperty("width", 1400)
    win.setProperty("height", 900)

    prompts = ["Reply with exactly: ready.", "Name three QML layout types in one line.",
               "In about 120 words, explain how a ListModel and a ListView work together in QML."]
    state = {"i": 0, "started": False}

    def sample():
        now = time.time()
        titles = [("Refactor the sidebar QML", 0.3), ("Explain Qt Quick shaders", 3), ("Python asyncio retry helper", 26),
                  ("Plan a weekend in Kyoto", 50), ("SQL window functions", 74), ("Summarize the release notes", 120),
                  ("Ollama GPU memory tips", 170)]
        chats = [{"id": f"c{i}", "title": t, "updated": now - h * 3600, "when": app.format_when(now - h * 3600),
                  "projectPath": "", "projectName": "", "archived": False} for i, (t, h) in enumerate(titles)]
        for j, t in enumerate(["Old draft: README", "Translate the changelog"]):
            chats.append({"id": f"a{j}", "title": t, "updated": now - (400 + 100 * j) * 3600,
                          "when": app.format_when(now - (400 + 100 * j) * 3600), "projectPath": "", "projectName": "", "archived": True})
        backend._chats = chats
        backend._chat = {"id": "c0", "messages": []}
        backend._sidebar = backend._build_sidebar(chats)
        msgs.reset([
            {"msgRole": "user", "msgText": "Can you refactor the sidebar so the chat list uses a ListModel and keeps the selected row highlighted?",
             "segments": [], "isNew": False, "kind": "text", "uid": "u1"},
            {"msgRole": "assistant", "msgText": ANSWER, "segments": app.split_segments(ANSWER), "streaming": False,
             "isNew": False, "modelName": backend._current_model, "kind": "text", "uid": "a1",
             "stats": "%d tokens · %.1f tok/s" % (backend._usage.get("eval", 0), backend._usage.get("speed", 0)),
             "thinking": "The user wants a ListModel-backed list. I should keep selection in currentIndex and show a short example."},
        ])
        backend.chatsChanged.emit()
        backend.currentChatIdChanged.emit()
        QTimer.singleShot(2500, grab_main)

    def tick():
        # wait for Ollama, then run the real prompts one after another
        if not (backend.status == "online" and backend.currentModel):
            return QTimer.singleShot(300, tick)
        if backend.busy:
            return QTimer.singleShot(300, tick)
        if state["i"] < len(prompts):
            backend.thinkEnabled = False
            backend.send(prompts[state["i"]])
            state["i"] += 1
            return QTimer.singleShot(1200, tick)
        sample()

    def save(name):
        img = win.grabWindow()
        print("grab", name, img.width(), img.height(), img.save(str(out / name)), flush=True)

    def grab_main():
        save("bento-main.png")
        sb = win.findChild(QObject, "sidebar")
        sb.setProperty("previewMenuChatId", "c1")
        QTimer.singleShot(1200, grab_menu)

    def grab_menu():
        save("bento-menu.png")
        win.findChild(QObject, "sidebar").setProperty("previewMenuChatId", "")
        sp = win.findChild(QObject, "settingsPopup")
        sp.setProperty("previewState", 1)
        sp.setProperty("previewOpen", True)
        QTimer.singleShot(1200, grab_settings)

    def grab_settings():
        save("bento-settings.png")
        qapp.quit()

    QTimer.singleShot(1500, tick)
    QTimer.singleShot(240000, qapp.quit)
    qapp.exec()
    os._exit(0)


main()
