#!/usr/bin/env python3
"""Developer tool: grab the Skills column and the three skill popups (real Ollama translation)."""
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-sk-home-")
import app
import image_gen as ig

def main():
    from PySide6.QtCore import QObject, QTimer, QUrl, Qt, QMetaObject, Q_ARG
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix="aigui-sk-data-"))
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

    def find(name):
        res = []
        def walk(it):
            if it.objectName() == name: res.append(it)
            for c in it.childItems(): walk(c)
        for w in QGuiApplication.allWindows():
            if hasattr(w, "contentItem"): walk(w.contentItem())
        if not res:
            o = win.findChild(QObject, name)
            if o is not None: res.append(o)
        return res[0] if res else None

    def save(name):
        print("grab", name, win.grabWindow().save(str(out / name)), flush=True)

    st = {}
    def openpop(pid, text=""):
        pop = find("pluginPopup"); st["pop"] = pop
        pop.setProperty("previewOpen", True)
        QMetaObject.invokeMethod(pop, "openFor", Qt.ConnectionType.DirectConnection, Q_ARG("QVariant", pid), Q_ARG("QVariant", text))
    def closepop():
        pop = st["pop"]; pop.setProperty("previewOpen", False); pop.close()

    def s1():
        backend.setInfoActive(True)
        print("plugins", [(p["id"], p["enabled"], p["status"]) for p in backend._get_plugins()], flush=True)
        QTimer.singleShot(1200, s2)
    def s2():
        save("skills-column.png")
        backend.setPluginSetting("translator", "target", "Russian")
        openpop("translator", "Hello! I would like to book a table for two at 7 pm, near the window if possible.")
        QTimer.singleShot(900, s3)
    def s3():
        b = find("translateButton"); print("translate button", b is not None, flush=True)
        QMetaObject.invokeMethod(b, "click", Qt.ConnectionType.DirectConnection)
        QTimer.singleShot(1000, lambda: wait(0))
    def wait(n):
        pop = st["pop"]
        txt = pop.property("resultText")
        if txt or n > 60:
            print("translation:", repr(txt), "ok", pop.property("resultOk"), flush=True)
            QTimer.singleShot(700, s4)
        else:
            QTimer.singleShot(500, lambda: wait(n + 1))
    def s4():
        save("skills-translator.png"); closepop(); QTimer.singleShot(500, s5)
    def s5():
        openpop("voice"); QTimer.singleShot(900, s6)
    def s6():
        save("skills-voice.png"); closepop(); QTimer.singleShot(500, s7)
    def s7():
        openpop("image"); QTimer.singleShot(900, s8)
    def s8():
        save("skills-image.png"); closepop(); QTimer.singleShot(400, s9)
    def s9():
        for c in win.findChildren(QObject):
            if c.objectName() == "settingsPopup": c.open()
        QTimer.singleShot(900, s10)
    def s10():
        save("settings.png"); qapp.quit()
    QTimer.singleShot(2500, s1)
    QTimer.singleShot(90000, qapp.quit)
    qapp.exec(); os._exit(0)
main()
