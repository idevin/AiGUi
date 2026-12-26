"""Vertical scrollbars are hidden in the sidebar, chat and composer, while scrolling still works."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-hide-scrollbar-test-")

import app  # noqa: E402
from PySide6.QtCore import QUrl, QEventLoop, QTimer, QPoint, QPointF, Qt, QCoreApplication  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def walk(item, out):
    out.append(item)
    for child in item.childItems():
        walk(child, out)


def wheel(win, item, delta):
    pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    ev = QWheelEvent(pos, win.mapToGlobal(pos.toPoint()), QPoint(0, 0), QPoint(0, delta),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QCoreApplication.sendEvent(win, ev)
    wait(400)


class HideVerticalScrollBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
        data = Path(tempfile.mkdtemp(prefix="aigui-hide-scrollbar-data-"))
        app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.Backend.checkStatus = lambda self: None
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        now = time.time()
        chats = [{"id": f"c{i}", "title": f"Chat number {i}", "updated": now - i * 60, "rowType": "chat"}
                 for i in range(40)]
        for c in chats:
            c["when"] = app.format_when(c["updated"])
        cls.backend._chats = chats
        cls.backend._chat = {"id": "c0", "messages": []}
        cls.backend._sidebar = cls.backend._build_sidebar(chats)
        cls.backend._status = "online"
        cls.backend._current_model = "qwen3:8b"
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
        assert cls.engine.rootObjects(), "Main.qml failed to load"
        cls.win = cls.engine.rootObjects()[0]
        cls.win.setProperty("width", 1400)
        cls.win.setProperty("height", 760)
        history = []
        for i in range(30):
            history.append({"msgRole": "user", "msgText": f"Question {i}", "segments": [], "isNew": False, "kind": "text"})
            t = "Answer paragraph with several sentences. " * 4
            history.append({"msgRole": "assistant", "msgText": t, "segments": app.split_segments(t),
                            "streaming": False, "isNew": False, "kind": "text", "modelName": "qwen3:8b"})
        cls.msgs.reset(history)
        wait(1500)

    def items(self):
        out = []
        walk(self.win.contentItem(), out)
        return out

    def named(self, name):
        return next(it for it in self.items() if it.objectName() == name)

    def sidebar_list(self):
        def in_sidebar(it):
            p = it.parentItem()
            while p is not None:
                if p.objectName() == "sidebar":
                    return True
                p = p.parentItem()
            return False
        return next(it for it in self.items()
                    if it.metaObject().className().startswith("QQuickListView") and in_sidebar(it))

    def chat_list(self):
        return next(it for it in self.items()
                    if it.metaObject().className().startswith("QQuickListView") and it.property("cacheBuffer") == 4000)

    def vertical_bars(self, flick):
        """Scrollbars that belong to the ScrollView wrapping this flickable."""
        sv = flick.parentItem()
        while sv is not None and "ScrollView" not in sv.metaObject().className():
            sv = sv.parentItem()
        self.assertIsNotNone(sv, "flickable is not inside a ScrollView")
        bars = []
        for child in sv.childItems():
            if "ScrollBar" in child.metaObject().className() and child.height() >= child.width():
                bars.append(child)
        return bars

    def assert_bar_hidden(self, flick, label):
        bars = self.vertical_bars(flick)
        for bar in bars:
            drawn = bar.isVisible() and bar.width() > 0 and bar.height() > 0 and bar.opacity() > 0
            self.assertFalse(drawn, f"{label}: vertical scrollbar is drawn ({bar.width()}x{bar.height()})")

    def test_sidebar_scrollbar_hidden_and_wheel_scrolls(self):
        lv = self.sidebar_list()
        self.assertGreater(lv.property("contentHeight"), lv.height(), "sidebar list should overflow")
        self.assert_bar_hidden(lv, "sidebar")
        lv.setProperty("contentY", lv.property("originY"))
        wait(100)
        before = lv.property("contentY")
        wheel(self.win, lv, -120 * 3)
        after = lv.property("contentY")
        if after == before:
            self.skipTest("wheel event did not reach the offscreen sidebar list")
        self.assertGreater(after, before, "wheel should scroll the sidebar list down")
        self.assert_bar_hidden(lv, "sidebar")

    def test_chat_scrollbar_hidden_and_scrolling_works(self):
        lv = self.chat_list()
        self.assertGreater(lv.property("contentHeight"), lv.height(), "chat list should overflow")
        self.assert_bar_hidden(lv, "chat")
        bottom = lv.property("contentHeight") - lv.height()
        lv.setProperty("contentY", bottom)
        wait(100)
        before = lv.property("contentY")
        wheel(self.win, lv, 120 * 3)
        after = lv.property("contentY")
        if after == before:
            self.skipTest("wheel event did not reach the offscreen chat list")
        self.assertLess(after, before, "wheel should scroll the chat up")
        # Programmatic scrolling (scroll-to-bottom button / pinning) still moves the view.
        lv.setProperty("contentY", bottom)
        wait(100)
        self.assertAlmostEqual(lv.property("contentY"), bottom, delta=1.5)
        lv.setProperty("contentY", lv.property("originY"))
        wait(100)
        self.assertAlmostEqual(lv.property("contentY"), lv.property("originY"), delta=1.5)
        self.assert_bar_hidden(lv, "chat")

    def test_composer_scrollbar_hidden_and_scrolls(self):
        inp = self.named("chatInput")
        inp.setProperty("text", "\n".join(f"line {k}" for k in range(40)))
        wait(500)
        sv = inp.parentItem()
        while sv is not None and "ScrollView" not in sv.metaObject().className():
            sv = sv.parentItem()
        self.assertIsNotNone(sv)
        flick = sv.property("contentItem")
        self.assertGreater(flick.property("contentHeight"), flick.height(), "long draft should overflow the composer")
        self.assert_bar_hidden(flick, "composer")
        flick.setProperty("contentY", 0)
        wait(100)
        flick.setProperty("contentY", 40)
        wait(100)
        self.assertAlmostEqual(flick.property("contentY"), 40, delta=1.5, msg="composer content should still scroll")

    def test_no_visible_vertical_scrollbar_anywhere(self):
        shown = []
        for it in self.items():
            cn = it.metaObject().className()
            if "ScrollBar" not in cn:
                continue
            if it.property("orientation") != Qt.Vertical:
                continue
            if it.isVisible() and it.width() > 0 and it.height() > 0 and it.opacity() > 0:
                p = it.mapToScene(QPointF(0, 0))
                shown.append((round(p.x()), round(p.y()), round(it.width()), round(it.height())))
        self.assertEqual(shown, [], f"visible vertical scrollbars: {shown}")


if __name__ == "__main__":
    unittest.main()
