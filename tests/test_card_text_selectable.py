
"""Media/result cards: prompts, metadata, enhanced/original prompts, errors and paths are selectable text."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-card-select-test-")

import app  # noqa: E402
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem, QQuickWindow  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])
QML = ROOT / "src" / "qml"

LONG = ("с лицом на картинке в стиле боевика в 2d стиле. Придумай сценарий. С кровью с эффектами\n"
        "вторая строка длинного промпта, которая должна переноситься внутри карточки\nтретья строка")
ENHANCED = "A 2D animated action movie scene features a man standing in a gritty urban alleyway."


class CardTextSelectableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.win = QQuickWindow()
        cls.win.resize(760, 1200)
        cls.win.show()
        cls.keep = []

    def pump(self, n=8):
        for _ in range(n):
            QAPP.processEvents()

    def load(self, name, props):
        comp = QQmlComponent(self.engine, QUrl.fromLocalFile(str(QML / name)))
        self.keep.append(comp)
        obj = comp.create()
        self.assertIsNotNone(obj, [e.toString() for e in comp.errors()])
        self.keep.append(obj)
        obj.setParent(self.win.contentItem())
        obj.setParentItem(self.win.contentItem())
        obj.setProperty("width", 560)
        for k, v in props.items():
            obj.setProperty(k, v)
        self.pump()
        self.addCleanup(lambda: obj.setParentItem(None))
        return obj

    def item(self, root, name):
        for ch in root.findChildren(QObject):
            if ch.objectName() == name:
                return ch
        # Repeater delegates are visual children but not QObject children.
        stack = list(root.childItems()) if isinstance(root, QQuickItem) else []
        while stack:
            ch = stack.pop()
            if ch.objectName() == name:
                return ch
            stack.extend(ch.childItems())
        self.fail(f"missing {name}")

    def assert_selectable(self, root, name, needle=None):
        it = self.item(root, name)
        cls = it.metaObject().className()
        self.assertIn("TextEdit", cls, f"{name} is {cls}")
        self.assertTrue(it.property("readOnly"), name)
        self.assertTrue(it.property("selectByMouse"), name)
        text = it.property("text")
        self.assertTrue(text, f"{name} has no text")
        if needle is None:
            start, end = 0, min(4, len(text))
        else:
            start = text.index(needle)
            end = start + len(needle)
        it.select(start, end)
        self.assertEqual(it.property("selectedText"), text[start:end], name)
        QGuiApplication.clipboard().setText("")
        it.copy()
        self.assertEqual(QGuiApplication.clipboard().text(), text[start:end], name)
        it.deselect()
        return it

    def expand(self, card, toggle):
        self.item(card, toggle).parentItem().setProperty("expanded", True)
        self.pump()

    def mouse(self, kind, item, x, y, button=Qt.LeftButton, buttons=Qt.LeftButton):
        pos = item.mapToScene(QPointF(x, y))
        QApplication.sendEvent(self.win, QMouseEvent(kind, pos, pos, button, buttons, Qt.NoModifier))
        self.pump(3)

    # ----- video -----
    def video(self, **extra):
        info = {"state": "done", "path": "/home/id/Videos/out.mp4", "prompt": "a man standing in a street",
                "sentPrompt": "sent prompt", "enhancedPrompt": ENHANCED, "enhanced": True,
                "originalPrompt": "original prompt words", "width": 768, "height": 512, "duration": 3,
                "elapsed_s": 123, "modeLabel": "Image to video"}
        info.update(extra)
        return self.load("VideoCard.qml", {"info": info})

    def test_video_card_texts_are_selectable(self):
        card = self.video()
        self.expand(card, "videoPromptToggle")
        self.assert_selectable(card, "videoCardTitle", "standing")
        self.assert_selectable(card, "videoCardStatus", "768×512")
        self.assert_selectable(card, "videoEnhancedPrompt", "animated")
        self.assert_selectable(card, "videoOriginalPrompt", "original")
        self.assert_selectable(card, "videoCardPath", "out.mp4")

    def test_video_error_is_selectable(self):
        card = self.video(state="error", path="", error="ComfyUI job failed: execution interrupted")
        self.assert_selectable(card, "videoCardError", "interrupted")

    def test_video_double_click_selects_word_and_ctrl_c_copies(self):
        card = self.video()
        self.expand(card, "videoPromptToggle")
        enh = self.item(card, "videoEnhancedPrompt")
        enh.forceActiveFocus()
        y = enh.height() / 2
        self.mouse(QEvent.MouseButtonPress, enh, 8, y)
        self.mouse(QEvent.MouseButtonRelease, enh, 8, y, Qt.LeftButton, Qt.NoButton)
        self.mouse(QEvent.MouseButtonPress, enh, 8, y)
        self.mouse(QEvent.MouseButtonDblClick, enh, 8, y)
        self.mouse(QEvent.MouseButtonRelease, enh, 8, y, Qt.LeftButton, Qt.NoButton)
        self.assertIn(enh.property("selectedText"), ("A", "2D"))
        # double-click inside the word "animated"
        text = enh.property("text")
        from PySide6.QtGui import QFontMetricsF
        fm = QFontMetricsF(enh.property("font"))
        x = fm.horizontalAdvance(text[:text.index("animated") + 3])
        self.mouse(QEvent.MouseButtonPress, enh, x, y)
        self.mouse(QEvent.MouseButtonRelease, enh, x, y, Qt.LeftButton, Qt.NoButton)
        self.mouse(QEvent.MouseButtonPress, enh, x, y)
        self.mouse(QEvent.MouseButtonDblClick, enh, x, y)
        self.mouse(QEvent.MouseButtonRelease, enh, x, y, Qt.LeftButton, Qt.NoButton)
        self.assertEqual(enh.property("selectedText"), "animated")
        QGuiApplication.clipboard().setText("")
        QApplication.sendEvent(self.win, QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier, "c"))
        self.pump()
        self.assertEqual(QGuiApplication.clipboard().text(), "animated")

    def test_video_drag_selects_phrase(self):
        card = self.video()
        self.expand(card, "videoPromptToggle")
        enh = self.item(card, "videoEnhancedPrompt")
        from PySide6.QtGui import QFontMetricsF
        fm = QFontMetricsF(enh.property("font"))
        text = enh.property("text")
        y = enh.height() / 2
        x0 = fm.horizontalAdvance(text[:text.index("animated")]) + 1
        phrase = "animated action movie"
        x1 = fm.horizontalAdvance(text[:text.index(phrase) + len(phrase)]) - 1
        self.mouse(QEvent.MouseButtonPress, enh, x0, y)
        steps = 6
        for i in range(1, steps + 1):
            x = x0 + (x1 - x0) * i / steps
            pos = enh.mapToScene(QPointF(x, y))
            QApplication.sendEvent(self.win, QMouseEvent(QEvent.MouseMove, pos, pos, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            self.pump(1)
        self.mouse(QEvent.MouseButtonRelease, enh, x1, y, Qt.LeftButton, Qt.NoButton)
        self.assertEqual(enh.property("selectedText"), phrase)

    def test_right_click_menu_copies_selection_and_select_all(self):
        card = self.video()
        self.expand(card, "videoPromptToggle")
        orig = self.item(card, "videoOriginalPrompt")
        orig.select(0, len("Original:"))
        y = orig.height() / 2
        self.mouse(QEvent.MouseButtonPress, orig, 6, y, Qt.RightButton, Qt.RightButton)
        self.mouse(QEvent.MouseButtonRelease, orig, 6, y, Qt.RightButton, Qt.NoButton)
        menu = self.item(card, "videoTextMenu")
        self.assertTrue(menu.property("visible"))
        self.assertEqual(orig.property("selectedText"), "Original:")
        QGuiApplication.clipboard().setText("")
        self.item(card, "videoCopyItem").metaObject().invokeMethod(self.item(card, "videoCopyItem"), "triggered")
        self.pump()
        self.assertEqual(QGuiApplication.clipboard().text(), "Original:")
        menu.metaObject().invokeMethod(menu, "close")
        self.pump()
        orig.deselect()
        self.mouse(QEvent.MouseButtonPress, orig, 6, y, Qt.RightButton, Qt.RightButton)
        self.mouse(QEvent.MouseButtonRelease, orig, 6, y, Qt.RightButton, Qt.NoButton)
        self.item(card, "videoSelectAllItem").metaObject().invokeMethod(self.item(card, "videoSelectAllItem"), "triggered")
        self.pump()
        self.assertEqual(orig.property("selectedText"), orig.property("text"))
        menu.metaObject().invokeMethod(menu, "close")
        self.pump()
        # With nothing selected, Copy copies the whole block.
        orig.deselect()
        menu.setProperty("target", orig)
        QGuiApplication.clipboard().setText("")
        copy_item = self.item(card, "videoCopyItem")
        copy_item.metaObject().invokeMethod(copy_item, "triggered")
        self.pump()
        self.assertEqual(QGuiApplication.clipboard().text(), orig.property("text"))

    def test_video_title_stays_two_lines_and_toggle_still_works(self):
        card = self.video(prompt=LONG, originalPrompt=LONG)
        title = self.item(card, "videoCardTitle")
        self.assertGreater(title.property("lineCount"), 2)
        self.assertLess(title.height(), title.property("contentHeight"))
        self.assertAlmostEqual(title.height(), title.property("contentHeight") / title.property("lineCount") * 2, delta=1.0)
        toggle = self.item(card, "videoPromptToggle")
        enh = self.item(card, "videoEnhancedPrompt")
        self.assertFalse(enh.isVisible())
        toggle.parentItem().setProperty("expanded", True)
        self.pump()
        self.assertTrue(enh.isVisible())
        self.assertTrue(toggle.property("text").startswith("▾"))

    def test_play_overlay_still_clickable(self):
        src = (QML / "VideoCard.qml").read_text(encoding="utf-8")
        self.assertIn("id: playMouse", src)
        self.assertIn("onClicked: backend.openFile(card.info.path)", src)

    # ----- music -----
    def test_music_card_texts_are_selectable(self):
        card = self.load("MusicCard.qml", {"info": {
            "state": "done", "path": "/home/id/Music/song.mp3", "prompt": LONG, "sentPrompt": LONG,
            "enhancedPrompt": ENHANCED, "enhanced": True, "originalPrompt": "original music prompt",
            "duration": 30, "format": "mp3"}})
        self.expand(card, "musicPromptToggle")
        self.assert_selectable(card, "musicCardTitle", "song")
        self.assert_selectable(card, "musicCardStatus")
        self.assert_selectable(card, "musicEnhancedPrompt", "animated")
        self.assert_selectable(card, "musicOriginalPrompt", "original")
        self.assert_selectable(card, "musicCardPath", "song.mp3")

    def test_music_generating_long_prompt_wraps_and_is_selectable(self):
        card = self.load("MusicCard.qml", {"info": {"state": "generating", "prompt": LONG, "progress": 0.2}})
        title = self.assert_selectable(card, "musicCardTitle", "боевика")
        self.assertGreater(title.property("lineCount"), 1)
        self.assertLessEqual(title.width(), card.width())

    def test_music_error_is_selectable(self):
        card = self.load("MusicCard.qml", {"info": {"state": "error", "prompt": "x", "error": "Music runtime error"}})
        self.assert_selectable(card, "musicCardError", "runtime")

    # ----- image -----
    def test_image_card_texts_are_selectable(self):
        card = self.load("ImageCard.qml", {"info": {
            "state": "done", "path": "/tmp/aigui-missing.png", "prompt": "a red fox in snow",
            "width": 512, "height": 512, "steps": 20}})
        self.assert_selectable(card, "imageCardTitle", "fox")
        self.assert_selectable(card, "imageCardStatus", "512×512")

    def test_image_error_is_selectable(self):
        card = self.load("ImageCard.qml", {"info": {"state": "error", "prompt": "x", "error": "image model missing"}})
        self.assert_selectable(card, "imageCardError", "missing")

    # ----- audio analysis, plan, file -----
    def test_audio_card_texts_are_selectable(self):
        card = self.load("AudioCard.qml", {"info": {
            "state": "done", "file": "recording.wav", "path": "/tmp/recording.wav",
            "report": {"format": {"codec_short": "pcm", "sample_rate": 44100, "channels": 2, "duration_s": 12, "size_mb": 2},
                       "speech": {"text": "hello this is a transcript", "language": "en"}}}})
        self.assert_selectable(card, "audioCardTitle", "recording")
        self.assert_selectable(card, "audioCardStatus", "44100")
        self.assert_selectable(card, "audioCardTranscript", "transcript")

    def test_plan_card_texts_are_selectable(self):
        card = self.load("PlanCard.qml", {"plan": {
            "state": "done", "output": "/tmp/out.wav",
            "steps": [{"label": "Normalize loudness", "state": "ok", "result": "done in 1.2 s"}]}})
        self.assert_selectable(card, "planStepLabel", "loudness")
        self.assert_selectable(card, "planStepResult", "1.2")
        self.assert_selectable(card, "planOutput", "out.wav")

    def test_file_card_texts_are_selectable_and_open_link_kept(self):
        card = self.load("FileCard.qml", {"info": {"file": "notes.txt", "fileKind": "text", "size_kb": 12, "path": "/tmp/notes.txt"}})
        self.assert_selectable(card, "fileCardTitle", "notes")
        self.assert_selectable(card, "fileCardMeta", "text")
        self.assertIsNotNone(self.item(card, "fileCardOpen"))


if __name__ == "__main__":
    unittest.main()

