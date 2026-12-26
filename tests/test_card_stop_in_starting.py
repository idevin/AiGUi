"""Generation cards show a working Stop button from the first "Starting" frame."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-card-stop-test-")

import app  # noqa: E402
import image_gen as ig  # noqa: E402
from PySide6.QtCore import QUrl, QEventLoop, QTimer, QObject, QMetaObject, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402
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


def pump(pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end and not pred():
        QAPP.processEvents()
        time.sleep(0.01)
    QAPP.processEvents()


class CardStopUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
        data = Path(tempfile.mkdtemp(prefix="aigui-card-stop-data-"))
        app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.Backend.checkStatus = lambda self: None
        # Load the card components directly. A second Main.qml window before other
        # component tests has crashed the offscreen Qt runtime in this suite.
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.win = QQuickWindow()
        cls.win.resize(760, 900)
        cls.win.show()
        cls.keep = []
        cls.card = None

    @classmethod
    def tearDownClass(cls):
        if cls.card is not None:
            cls.card.setParentItem(None)
            cls.card = None
        cls.win.close()
        cls.win.deleteLater()
        QAPP.processEvents()

    def buttons(self, name):
        items = []
        if self.card is not None:
            walk(self.card, items)
            if self.card.objectName() == name:
                items.append(self.card)
        return [it for it in items if it.objectName() == name]

    def show_card(self, kind, stage, busy, state="generating"):
        if self.card is not None:
            self.card.setParentItem(None)
            self.card = None
        names = {"image": "ImageCard.qml", "video": "VideoCard.qml", "music": "MusicCard.qml"}
        comp = QQmlComponent(self.engine, QUrl.fromLocalFile(str(ROOT / "src" / "qml" / names[kind])))
        self.keep.append(comp)
        obj = comp.create()
        self.assertIsNotNone(obj, [e.toString() for e in comp.errors()])
        self.keep.append(obj)
        obj.setParentItem(self.win.contentItem())
        obj.setProperty("width", 560)
        obj.setProperty("uid", f"{kind}-start")
        obj.setProperty("info", {"prompt": "сегенерь видео как я бегаю по ангкор ват", "state": state,
                                 "stage": stage, "progress": 0.0, "path": "", "url": ""})
        self.card = obj
        self.backend._set_busy(busy)
        wait(250)

    def assert_stop(self, name):
        found = self.buttons(name)
        self.assertEqual(len(found), 1, f"{name} count {len(found)}")
        btn = found[0]
        self.assertTrue(btn.isVisible(), f"{name} is not visible")
        self.assertTrue(btn.property("enabled"), f"{name} is disabled")
        self.assertGreater(btn.property("width"), 8)
        self.assertGreater(btn.property("height"), 8)
        return btn

    def test_stop_visible_from_starting(self):
        cases = [
            ("image", "imageCardStop", "Starting"),
            ("image", "imageCardStop", "starting"),
            ("image", "imageCardStop", "queued"),
            ("video", "videoCardStop", "Starting…"),
            ("video", "videoCardStop", "Starting"),
            ("video", "videoCardStop", "queued"),
            ("music", "musicCardStop", "Starting…"),
            ("music", "musicCardStop", "Starting"),
            ("music", "musicCardStop", "queued"),
        ]
        for kind, name, stage in cases:
            for busy in (True, False):
                with self.subTest(kind=kind, stage=stage, backend_busy=busy):
                    self.show_card(kind, stage, busy)
                    self.assert_stop(name)

    def test_stop_hidden_when_not_generating(self):
        for kind, name in (("image", "imageCardStop"), ("video", "videoCardStop"), ("music", "musicCardStop")):
            with self.subTest(kind=kind):
                self.show_card(kind, "Stopped", False, state="stopped")
                found = self.buttons(name)
                self.assertTrue(found)
                self.assertFalse(found[0].isVisible())

    def test_clicking_image_stop_during_starting_stops_the_card(self):
        self.show_card("image", "Starting", True)
        btn = self.assert_stop("imageCardStop")
        uid = "imgstart01"
        self.card.setProperty("uid", uid)
        self.msgs.reset([])
        self.msgs.append({"msgRole": "assistant", "kind": "image", "uid": uid, "msgText": "", "segments": [],
                          "card": {"prompt": "fox", "state": "generating", "stage": "Starting", "progress": 0.0}})
        cancel = threading.Event()
        self.backend._image_cancel = cancel
        self.backend._set_busy(True)
        QMetaObject.invokeMethod(btn, "clicked", Qt.DirectConnection)
        wait(300)
        self.assertTrue(cancel.is_set())
        cards = [m.get("card") or {} for m in self.msgs.items if m.get("kind") == "image"]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0].get("state"), "stopped")
        self.assertFalse(self.backend.busy)
        self.card.setProperty("info", dict(cards[0]))
        wait(200)
        self.assertFalse(btn.isVisible())


class ImageStopBackendTests(unittest.TestCase):
    def setUp(self):
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.saved_ping = ig.ping
        self.saved_generate = ig.generate
        self.saved_interrupt = ig.interrupt
        ig.ping = lambda *a, **k: {"ok": True}
        ig.interrupt = lambda *a, **k: None
        self.b._plugins.enabled = lambda name: True
        self.started = threading.Event()
        self.release = threading.Event()

        def generate(prompt, dest, **kw):
            self.started.set()
            cancel = kw.get("cancel")
            end = time.time() + 8
            while time.time() < end and not self.release.is_set():
                if cancel is not None and cancel.is_set():
                    raise ig.ComfyError("cancelled")
                time.sleep(0.02)
            Path(dest).write_bytes(b"png")
            return {"path": str(dest), "prompt": prompt, "width": 64, "height": 64, "steps": 4, "seed": 1}

        ig.generate = generate

    def tearDown(self):
        self.release.set()
        ig.ping = self.saved_ping
        ig.generate = self.saved_generate
        ig.interrupt = self.saved_interrupt

    def image_card(self):
        cards = [m.get("card") or {} for m in self.msgs.items if m.get("kind") == "image"]
        self.assertEqual(len(cards), 1)
        return cards[0]

    def test_generate_image_starts_the_job(self):
        self.b.generateImage("a red fox in snow")
        self.assertTrue(self.started.wait(3), "image job thread did not start")
        card = self.image_card()
        self.assertEqual(card.get("state"), "generating")
        self.assertTrue(self.b.busy)
        self.assertIsNotNone(self.b._image_cancel)
        self.b.stop()
        pump(lambda: self.image_card().get("state") != "generating")
        self.assertEqual(self.image_card().get("state"), "stopped")
        self.assertFalse(self.b.busy)

    def test_stop_during_starting_before_the_worker_runs(self):
        # Card is already on screen as Starting, cancel event exists, worker has not reported anything.
        uid = "imgstart01"
        self.msgs.append({"msgRole": "assistant", "kind": "image", "uid": uid, "msgText": "", "segments": [],
                          "card": {"prompt": "fox", "state": "generating", "stage": "Starting", "progress": 0.0}})
        self.b._image_cancel = threading.Event()
        self.b._set_busy(True)
        self.b.stop()
        self.assertTrue(self.b._image_cancel is None or self.b._image_cancel.is_set())
        self.assertEqual(self.image_card().get("state"), "stopped")
        self.assertEqual(self.image_card().get("stage"), "Stopped")
        self.assertFalse(self.b.busy)

    def test_late_image_result_does_not_revive_a_stopped_card(self):
        uid = "imgstop02"
        self.msgs.append({"msgRole": "assistant", "kind": "image", "uid": uid, "msgText": "", "segments": [],
                          "card": {"prompt": "fox", "state": "stopped", "stage": "Stopped", "progress": 0.0}})
        self.b._on_image_done(uid, {"path": "/tmp/none.png", "prompt": "fox"})
        self.assertEqual(self.image_card().get("state"), "stopped")
        self.b._on_image_failed(uid, "cancelled")
        self.assertEqual(self.image_card().get("state"), "stopped")


if __name__ == "__main__":
    unittest.main()
