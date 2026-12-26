"""The composer Send/Stop round button is compact (29 px), matching the left toolbar buttons."""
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
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-send-size-test-")

import app  # noqa: E402
from PySide6.QtCore import QUrl, QEventLoop, QTimer, QPoint, QPointF, Qt, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def walk(item, out):
    out.append(item)
    for child in item.childItems():
        walk(child, out)


class SendButtonSizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
        data = Path(tempfile.mkdtemp(prefix="aigui-send-size-data-"))
        app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.Backend.checkStatus = lambda self: None
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        cls.backend._chats = []
        cls.backend._sidebar = cls.backend._build_sidebar([])
        cls.backend._status = "online"
        cls.backend._current_model = "qwen3:8b"
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
        assert cls.engine.rootObjects(), "Main.qml failed to load"
        cls.win = cls.engine.rootObjects()[0]
        cls.win.setProperty("width", 1400)
        cls.win.setProperty("height", 860)
        cls.win.show()
        wait(400)

    def items(self):
        out = []
        walk(self.win.contentItem(), out)
        return out

    def find(self, name):
        found = [i for i in self.items() if i.objectName() == name]
        self.assertTrue(found, f"{name} not found")
        return found[0]

    def click(self, item):
        c = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        for kind, buttons in ((QMouseEvent.Type.MouseButtonPress, Qt.LeftButton),
                              (QMouseEvent.Type.MouseButtonRelease, Qt.NoButton)):
            ev = QMouseEvent(kind, QPointF(c), QPointF(self.win.mapToGlobal(c)), Qt.LeftButton, buttons, Qt.NoModifier)
            QCoreApplication.sendEvent(self.win, ev)
            wait(60)
        wait(250)

    def glyph(self, btn):
        imgs = [i for i in self.items()
                if i.metaObject().className().startswith("QQuickImage") and btn.isAncestorOf(i)]
        self.assertTrue(imgs, "glyph image not found")
        return imgs[0]

    def test_send_button_is_compact_and_clickable(self):
        send = self.find("sendButton")
        attach = self.find("attachButton")
        enhance = self.find("enhancePromptButton")
        frame = self.find("inputFrame")
        inp = self.find("chatInput")

        # Same compact diameter as the 29 px buttons on the left of the toolbar row.
        self.assertEqual(round(send.width()), 29)
        self.assertEqual(round(send.height()), 29)
        self.assertAlmostEqual(send.width(), attach.width(), delta=1)
        self.assertAlmostEqual(send.height(), enhance.height(), delta=1)
        self.assertTrue(send.isVisible())

        # Icon scales proportionally (0.70 of the diameter, as before: 29 px -> ~20 px).
        g = self.glyph(send)
        self.assertAlmostEqual(g.width(), round(29 * 0.70), delta=1.5)

        # Vertically centred on the same toolbar row as the left buttons.
        sc = send.mapToScene(QPointF(0, send.height() / 2)).y()
        ac = attach.mapToScene(QPointF(0, attach.height() / 2)).y()
        self.assertAlmostEqual(sc, ac, delta=1.5)

        # Stays inside the composer border with a margin on the right and bottom.
        br = send.mapToScene(QPointF(send.width(), send.height()))
        fr = frame.mapToScene(QPointF(frame.width(), frame.height()))
        self.assertGreaterEqual(fr.x() - br.x(), 4)
        self.assertGreaterEqual(fr.y() - br.y(), 4)
        self.assertLessEqual(fr.x() - br.x(), 14)
        self.assertLessEqual(fr.y() - br.y(), 14)

        # Idle (empty draft): disabled, dimmed, not accent.
        inp.setProperty("text", "")
        wait(200)
        self.assertFalse(send.property("enabled"))
        self.assertFalse(send.property("accent"))
        self.assertEqual(send.property("text"), "Send")

        # With text: enabled, crimson accent, click sends and clears the draft.
        sent = []
        orig_send = self.backend.send
        self.backend.send = lambda t: sent.append(t)
        try:
            inp.setProperty("text", "hello there")
            wait(200)
            self.assertTrue(send.property("enabled"))
            self.assertTrue(send.property("accent"))
            self.assertAlmostEqual(send.opacity(), 1.0, delta=0.01)
            self.click(send)
            self.assertEqual(sent, ["hello there"])
            self.assertEqual(inp.property("text"), "")
        finally:
            self.backend.send = orig_send

        # Busy: the same compact button becomes Stop and a click stops generation.
        stopped = []
        orig_stop = self.backend.stop
        self.backend.stop = lambda: stopped.append(True)
        try:
            self.backend._set_busy(True)
            wait(250)
            self.assertEqual(send.property("text"), "Stop")
            self.assertTrue(send.property("enabled"))
            self.assertTrue(send.isVisible())
            self.assertEqual(round(send.width()), 29)
            self.assertEqual(round(send.height()), 29)
            self.click(send)
            self.assertEqual(stopped, [True])
        finally:
            self.backend.stop = orig_stop
            self.backend._set_busy(False)
            wait(200)


if __name__ == "__main__":
    unittest.main()
