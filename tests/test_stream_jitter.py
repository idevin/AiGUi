"""Streaming must update answer segments in place and keep the chat pinned without jumping."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-stream-jitter-test-")

import app  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import QMetaObject, QUrl, QEventLoop, QTimer, QPoint, QPointF, Qt, QCoreApplication  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def walk(item, out, pred):
    if pred(item):
        out.append(item)
    for child in item.childItems():
        walk(child, out, pred)


class StreamJitterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
        data = Path(tempfile.mkdtemp(prefix="aigui-stream-jitter-data-"))
        app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.Backend.checkStatus = lambda self: None
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        cls.backend._chat = {"id": "c0", "title": "jitter", "messages": []}
        cls.backend._status = "online"
        cls.backend._current_model = "qwen3:8b"
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
        assert cls.engine.rootObjects(), "Main.qml failed to load"
        cls.win = cls.engine.rootObjects()[0]
        cls.win.setProperty("width", 1400)
        cls.win.setProperty("height", 900)
        wait(800)

    def chat_list(self):
        found = []
        walk(self.win.contentItem(), found,
             lambda it: it.metaObject().className().startswith("QQuickListView") and it.property("cacheBuffer") == 4000)
        return found[0]

    def chat_view(self):
        p = self.chat_list().parent()
        while p is not None and p.property("stick") is None:
            p = p.parent()
        return p

    def named(self, name):
        found = []
        walk(self.win.contentItem(), found, lambda it: it.objectName() == name)
        return found[0] if found else None

    def segment_items(self):
        lv = self.chat_list()
        content = lv.property("contentItem")
        last = lv.property("count") - 1
        dels = [c for c in content.childItems() if c.property("index") == last]
        segs = []
        if dels:
            walk(dels[0], segs, lambda it: it.property("segType") is not None)
        return segs

    def fill_history(self):
        history = []
        for i in range(6):
            history.append({"msgRole": "user", "msgText": f"Question {i}", "segments": [], "isNew": False, "kind": "text"})
            t = "Answer paragraph with several sentences that wrap across multiple lines in the chat column. " * 4
            history.append({"msgRole": "assistant", "msgText": t, "segments": app.split_segments(t),
                            "streaming": False, "isNew": False, "kind": "text", "modelName": "qwen3:8b"})
        self.msgs.reset(history)
        self.msgs.append({"msgRole": "user", "msgText": "Explain", "segments": [], "isNew": False})
        self.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [], "streaming": True,
                          "isNew": False, "modelName": "qwen3:8b", "uid": "s", "toolLog": []})
        self.backend._set_busy(True)
        wait(300)
        # Like sending a message: follow the bottom and jump there.
        view = self.chat_view()
        view.setProperty("stick", True)
        QMetaObject.invokeMethod(view, "pinBottom")
        wait(100)

    def test_segments_update_in_place_and_scroll_stays_pinned(self):
        self.fill_history()
        text = ("Here is a detailed explanation. " * 3
                + "\n\nSecond paragraph starts here and continues with more words to wrap lines nicely. " * 4
                + "\n\n```python\ndef hello(name):\n    print('hello', name)\n    return 42\n```\n\n"
                + "Final paragraph after the code block with some **bold** text.\n\n- item one\n- item two\n\n"
                + "More trailing text to make the view scroll further. " * 40)
        words = text.split(" ")
        lv = self.chat_list()
        seen = {}
        recreated = 0
        backward = 0
        unpinned = 0
        tall = 0
        prev_y = None
        widths = set()
        info = self.named("infoColumn")
        info_geom = set()
        for n in range(1, len(words) + 1):
            chunk = " ".join(words[:n])
            self.msgs.update_last(msgText=chunk, segments=app.split_segments(chunk))
            if n % 15 == 0:
                info_map = dict(self.backend.property("info") or {})
                info_map.update({"ctxUsed": 1000 + n * 53, "ctxTotal": 8192, "speed": 15 + n % 70,
                                 "gpuUsed": 3e9 + n * 2e7, "gpuTotal": 8e9})
                self.backend._info = info_map
                self.backend.infoChanged.emit()
            wait(25)
            for i, item in enumerate(self.segment_items()):
                ptr = int(shiboken6.getCppPointer(item)[0])
                if i in seen and seen[i] != ptr:
                    recreated += 1
                seen[i] = ptr
                if item.height() > 1000:
                    tall += 1
            y = lv.property("contentY")
            bottom = max(lv.property("originY"), lv.property("originY") + lv.property("contentHeight") - lv.height())
            if prev_y is not None and y < prev_y - 0.5:
                backward += 1
            prev_y = y
            if n > 3 and abs(y - bottom) > 1.0:
                unpinned += 1
            widths.add(round(lv.width(), 1))
            if info is not None:
                info_geom.add((round(info.width(), 1), round(info.x(), 1)))
        self.assertGreaterEqual(len(seen), 3, "expected text, code and trailing text segments")
        self.assertEqual(recreated, 0, "answer segment items were destroyed and recreated while streaming")
        self.assertEqual(tall, 0, "a segment was laid out at an absurd height")
        self.assertEqual(backward, 0, "chat scrolled backwards while following the stream")
        self.assertEqual(unpinned, 0, "chat was not pinned to the bottom while streaming")
        self.assertEqual(len(widths), 1, f"chat list width changed while streaming: {widths}")
        self.assertLessEqual(len(info_geom), 1, f"info column moved while stats updated: {info_geom}")

    def test_scrolling_up_releases_follow_and_returning_restores_it(self):
        self.fill_history()
        lv = self.chat_list()
        view = self.chat_view()
        words = ("Streaming words keep arriving and wrapping onto new lines in the chat window. " * 30).split(" ")
        for n in range(1, 40):
            chunk = " ".join(words[:n])
            self.msgs.update_last(msgText=chunk, segments=app.split_segments(chunk))
            wait(15)
        self.assertTrue(view.property("stick"))
        pos = lv.mapToScene(QPointF(lv.width() / 2, lv.height() / 2))
        ev = QWheelEvent(pos, self.win.mapToGlobal(pos.toPoint()), QPoint(0, 0), QPoint(0, 120 * 3),
                         Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QCoreApplication.sendEvent(self.win, ev)
        wait(400)
        y_after = lv.property("contentY")
        bottom = lv.property("contentHeight") - lv.height()
        if y_after >= bottom - 2:
            self.skipTest("wheel event did not scroll the offscreen list")
        self.assertFalse(view.property("stick"), "scrolling up should stop following the bottom")
        for n in range(40, 70):
            chunk = " ".join(words[:n])
            self.msgs.update_last(msgText=chunk, segments=app.split_segments(chunk))
            wait(15)
        self.assertAlmostEqual(lv.property("contentY"), y_after, delta=1.0,
                               msg="streaming pulled the view back down after the user scrolled up")
        lv.setProperty("contentY", lv.property("contentHeight") - lv.height())
        wait(100)
        self.assertTrue(view.property("stick"), "returning to the bottom should resume following")


if __name__ == "__main__":
    unittest.main()
