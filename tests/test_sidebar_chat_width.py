"""Sidebar chat cards span almost the full sidebar width, with small balanced side gaps."""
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
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-sidebar-width-test-")

import app  # noqa: E402
from PySide6.QtCore import QUrl, QEventLoop, QTimer, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def walk(item, out):
    for child in item.childItems():
        out.append(child)
        walk(child, out)


class SidebarChatWidthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
        data = Path(tempfile.mkdtemp(prefix="aigui-sidebar-width-data-"))
        app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.Backend.checkStatus = lambda self: None
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        now = time.time()
        chats = [
            {"id": "c0", "title": "сгенерируй видео как кот играет на пианино", "updated": now, "rowType": "chat"},
            {"id": "c1", "title": "переведи эту книгу на русский и сохрани в pdf", "updated": now - 3600, "rowType": "chat"},
        ]
        for c in chats:
            c["when"] = app.format_when(c["updated"])
        cls.backend._chats = chats
        cls.backend._chat = {"id": "c1", "messages": []}
        cls.backend._sidebar = cls.backend._build_sidebar(chats)
        cls.backend._status = "online"
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
        assert cls.engine.rootObjects(), "Main.qml failed to load"
        cls.win = cls.engine.rootObjects()[0]
        cls.win.setProperty("width", 1400)
        cls.win.setProperty("height", 900)
        wait(1200)

    def sidebar(self):
        sb = self.win.findChild(QObject, "sidebar")
        self.assertIsNotNone(sb)
        return sb

    def chat_delegates(self):
        items = []
        walk(self.sidebar(), items)
        return [it for it in items if it.metaObject().className().startswith("ItemDelegate")
                and it.property("rowType") == "chat"]

    def test_sidebar_is_wider(self):
        sb = self.sidebar()
        self.assertTrue(self.win.property("sidebarOpen"))
        # Was 15 grid units (270 px at the default 18 px grid unit); now 17.
        self.assertGreaterEqual(sb.property("width"), 17 * 18)

    def test_chat_cards_span_the_sidebar(self):
        sb = self.sidebar()
        sbw = sb.property("width")
        dels = self.chat_delegates()
        self.assertGreaterEqual(len(dels), 2)
        for d in dels:
            bg = d.property("background")
            self.assertEqual(d.property("leftInset"), 0)
            self.assertEqual(d.property("rightInset"), 0)
            left = bg.mapToItem(sb, 0, 0).x()
            right = sbw - (left + bg.property("width"))
            # Small, balanced Bento gap on both sides (was about 42 px left and 32 px right).
            self.assertLessEqual(left, 18, f"left gap {left}")
            self.assertLessEqual(right, 18, f"right gap {right}")
            self.assertAlmostEqual(left, right, delta=2)
            self.assertGreaterEqual(bg.property("width") / sbw, 0.88)
            self.assertAlmostEqual(bg.property("width"), d.property("width"), delta=0.5)

    def test_titles_get_more_room(self):
        sb = self.sidebar()
        items = []
        for d in self.chat_delegates():
            walk(d, items)
        titles = [it for it in items if it.parent() is not None
                  and it.parent().metaObject().className() == "QQuickColumnLayout" and it.property("text") in
                  ("сгенерируй видео как кот играет на пианино", "переведи эту книгу на русский и сохрани в pdf")]
        self.assertEqual(len(titles), 2)
        for t in titles:
            # The title label was 140 px wide before.
            self.assertGreaterEqual(t.property("width"), 200, t.property("text"))

    def test_selected_card_keeps_accent_bar_and_menu(self):
        sb = self.sidebar()
        selected = [d for d in self.chat_delegates() if d.property("highlighted")]
        self.assertEqual(len(selected), 1)
        bg = selected[0].property("background")
        bars = [c for c in bg.childItems() if c.property("visible") and c.property("width") == 3]
        self.assertEqual(len(bars), 1)
        bar_left = bars[0].mapToItem(sb, 0, 0).x()
        card_left = bg.mapToItem(sb, 0, 0).x()
        self.assertGreater(bar_left, card_left)
        self.assertLess(bar_left + 3, card_left + 16)
        items = []
        walk(selected[0], items)
        self.assertTrue(any(it.objectName() == "chatMoreButton" for it in items))


if __name__ == "__main__":
    unittest.main()
