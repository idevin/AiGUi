#!/usr/bin/env python3
"""Developer tool: grab the header model icon dropdown and its dialogs."""
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-mm-home-")
import app

def main():
    from PySide6.QtCore import QObject, QTimer, QUrl, Qt, QMetaObject, Q_ARG
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix="aigui-mm-data-"))
    app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
    app.CHATS.mkdir(parents=True, exist_ok=True)
    app.Backend.checkStatus = lambda self: None
    app.apply_dark_theme()
    qapp = QGuiApplication(sys.argv); app.apply_dark_theme(qapp)
    QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
    engine = QQmlApplicationEngine()
    msgs = app.MessagesModel(qapp); backend = app.Backend(msgs, qapp); backend.status_timer.stop()
    now = time.time()
    titles = [("Refactor the sidebar QML", 0.3), ("Explain Qt Quick shaders", 3), ("Python asyncio retry helper", 26), ("Plan a weekend in Kyoto", 50)]
    chats = [{"id": f"c{i}", "title": t, "updated": now - h*3600, "when": app.format_when(now - h*3600), "projectPath": "", "projectName": "", "archived": False} for i,(t,h) in enumerate(titles)]
    backend._chats = chats; backend._chat = {"id": "c0", "messages": []}; backend._sidebar = backend._build_sidebar(chats)
    backend._status = "online"; backend.refreshModels()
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
    def s1():
        backend.setInfoActive(True)
        st["btn"] = find("modelMenuButton"); st["menu"] = find("modelMenu")
        print("btn", st["btn"] is not None, "menu", st["menu"] is not None, "models", backend._models, backend._current_model, flush=True)
        save("model-icon-closed.png")
        m = st["menu"]; b = st["btn"]
        m.setProperty("previewOpen", True)
        QMetaObject.invokeMethod(m, "popup", Qt.ConnectionType.DirectConnection, Q_ARG("QQuickItem*", b),
                                 Q_ARG(float, b.property("width") - m.property("width")), Q_ARG(float, b.property("height") + 6))
        QTimer.singleShot(1500, s2)
    def s2():
        print("menu opened", st["menu"].property("opened"), "loaded", backend._loaded_models, "info", backend._get_info(), flush=True)
        save("model-switcher.png")
        st["menu"].setProperty("previewOpen", False); st["menu"].close()
        QTimer.singleShot(500, s2b)
    def s2b():
        st["menu"].setProperty("previewLoaded", [backend._current_model])
        st["menu"].setProperty("previewOpen", True)
        b = st["btn"]; m = st["menu"]
        QMetaObject.invokeMethod(m, "popup", Qt.ConnectionType.DirectConnection, Q_ARG("QQuickItem*", b),
                                 Q_ARG(float, b.property("width") - m.property("width")), Q_ARG(float, b.property("height") + 6))
        QTimer.singleShot(900, s2c)
    def s2c():
        save("model-switcher-loaded.png")
        st["menu"].setProperty("previewOpen", False); st["menu"].close()
        QTimer.singleShot(500, s3)
    def s3():
        d = find("modelInfoDialog") or find("modelPullDialog")
        # dialog objectName depends on mode; find by class via children
        if d is None:
            for c in win.findChildren(QObject):
                if c.metaObject().className().startswith("ModelDialog"): d = c
        st["dlg"] = d
        print("dialog", d is not None, flush=True)
        d.setProperty("previewOpen", True)
        QMetaObject.invokeMethod(d, "openInfo")
        QTimer.singleShot(1500, s4)
    def s4():
        save("model-info.png")
        st["dlg"].setProperty("previewOpen", False); st["dlg"].close()
        QTimer.singleShot(500, s5)
    def s5():
        d = st["dlg"]; d.setProperty("previewOpen", True)
        QMetaObject.invokeMethod(d, "openPull")
        f = find("modelPullField")
        if f is not None: f.setProperty("text", "qwen3:4b")
        QTimer.singleShot(900, s6)
    def s6():
        save("model-pull.png")
        st["dlg"].setProperty("previewOpen", False); st["dlg"].close()
        QTimer.singleShot(400, s7)
    def s7():
        for c in win.findChildren(QObject):
            if c.objectName() == "settingsPopup": c.open()
        QTimer.singleShot(900, s8)
    def s8():
        save("settings.png"); qapp.quit()
    QTimer.singleShot(2500, s1)
    QTimer.singleShot(30000, qapp.quit)
    qapp.exec(); os._exit(0)
main()
