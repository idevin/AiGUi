"""Card text must be light on the dark theme.

Commit 770040b turned card Labels into read-only TextEdits so the text can be selected.
TextEdit defaults to black (#000000) instead of the theme text colour, so subtitles such as
"Enhancing the prompt...", "image · 1.0 MB", expanded prompts and file paths became black on
the dark cards. Labels without an explicit colour are black under the Basic style too.
This test renders every card offscreen on a dark window and checks both the declared colour
(with the inherited opacity) and the pixels actually painted for each visible text item.
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

# The offscreen Qt/QML engine of this probe runs in its own process. Several PySide6 test
# modules each create a QQmlApplicationEngine and a QQuickWindow, and tearing all of them
# down together at interpreter exit has crashed the offscreen Qt runtime (segfault in
# PySide::destroyQCoreApplication). A subprocess keeps this engine isolated.
if os.environ.get("AIGUI_CARD_CONTRAST_CHILD") != "1":

    class CardTextContrastTests(unittest.TestCase):
        def test_card_text_contrast_in_isolated_process(self):
            env = dict(os.environ, AIGUI_CARD_CONTRAST_CHILD="1")
            env.setdefault("QT_QPA_PLATFORM", "offscreen")
            # The org.kde.desktop style (set by other test modules in this process) crashes the
            # offscreen runtime while the plan card animates in; Fusion renders the same palette.
            env["QT_QUICK_CONTROLS_STYLE"] = "Fusion"
            env.pop("AIGUI_TEST_LIVE_COMFY", None)
            proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "-v"],
                                  env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
            self.assertIn("Ran 11 tests", proc.stderr)

    if __name__ == "__main__":
        unittest.main()
else:
    import tempfile
    import time
    import unittest
    from pathlib import Path

    ROOT = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(ROOT / "src"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-card-contrast-test-")

    import app  # noqa: E402
    from PySide6.QtCore import QObject, QPointF, QUrl  # noqa: E402
    from PySide6.QtGui import QColor  # noqa: E402
    from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
    from PySide6.QtQuick import QQuickItem, QQuickWindow  # noqa: E402
    from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
    from PySide6.QtWidgets import QApplication  # noqa: E402

    QAPP = QApplication.instance() or QApplication(sys.argv[:1])
    QML = ROOT / "src" / "qml"

    # Minimum WCAG contrast ratio of the text colour (after the inherited opacity, blended over
    # the dark card) against the dark card. Black text scores about 1.1, the muted "#a1a9b1"
    # step results about 7, the light text "#fcfcfc" about 16, the red error text about 4.
    MIN_CONTRAST = 3.0
    # Minimum contrast of the brightest pixels painted inside a text item (glyph cores).
    MIN_PIXEL_CONTRAST = 2.2
    CARD_BG = (0x1c, 0x1a, 0x1e)


    def contrast(l1, l2):
        hi, lo = max(l1, l2), min(l1, l2)
        return (hi + 0.05) / (lo + 0.05)


    def luma(c):
        def lin(v):
            return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        return 0.2126 * lin(c.redF()) + 0.7152 * lin(c.greenF()) + 0.0722 * lin(c.blueF())


    class CardTextContrastTests(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            app.apply_dark_theme(QAPP)
            cls.engine = QQmlApplicationEngine()
            cls.msgs = app.MessagesModel(QAPP)
            cls.backend = app.Backend(cls.msgs, QAPP)
            cls.backend.status_timer.stop()
            app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
            cls.win = QQuickWindow()
            cls.win.setColor(QColor("#17171a"))
            cls.win.resize(760, 1400)
            cls.win.show()
            cls.keep = []

        def wait(self, ms=700):
            end = time.time() + ms / 1000
            while time.time() < end:
                QAPP.processEvents()
                time.sleep(0.01)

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
            self.wait()
            self.addCleanup(lambda: obj.setParentItem(None))
            return obj

        def expand(self, card, toggle):
            for ch in card.findChildren(QObject):
                if ch.objectName() == toggle:
                    ch.parentItem().setProperty("expanded", True)
            self.wait(200)

        @staticmethod
        def inherited_opacity(item, root):
            op = 1.0
            it = item
            while it is not None:
                op *= it.opacity()
                if it is root:
                    break
                it = it.parentItem()
            return op

        def text_items(self, root):
            out = []
            stack = list(root.childItems())
            while stack:
                it = stack.pop()
                if not isinstance(it, QQuickItem):
                    continue
                if not it.isVisible():
                    continue
                stack.extend(it.childItems())
                cls = it.metaObject().className()
                if not ("TextEdit" in cls or "Label" in cls or cls.startswith("QQuickText")):
                    continue
                if "IconLabel" in cls:
                    continue  # container of a button's icon + mnemonic label; the label itself is checked
                text = it.property("text")
                if not text or not str(text).strip() or it.width() <= 0 or it.height() <= 0:
                    continue
                if self.inherited_opacity(it, root) < 0.05:
                    continue
                out.append(it)
            return out

        def check_card(self, card, label, minimum=1):
            self.wait(300)
            img = self.win.grabWindow()
            dpr = img.devicePixelRatio()
            items = self.text_items(card)
            self.assertGreaterEqual(len(items), minimum, f"{label}: no text items found")
            problems = []
            report = []
            for it in items:
                text = str(it.property("text")).replace("\n", " ")[:40]
                name = it.objectName() or it.metaObject().className()
                col = it.property("color")
                op = self.inherited_opacity(it, card)
                if not isinstance(col, QColor):
                    col = QColor(str(col))
                a = max(0.0, min(1.0, op * col.alphaF()))
                blended = QColor(round(col.red() * a + CARD_BG[0] * (1 - a)),
                                 round(col.green() * a + CARD_BG[1] * (1 - a)),
                                 round(col.blue() * a + CARD_BG[2] * (1 - a)))
                eff = contrast(luma(blended), luma(QColor(*CARD_BG)))
                # brightest pixels inside the item = glyph cores blended over the card
                tl = it.mapToScene(QPointF(0, 0))
                x0, y0 = max(0, int(tl.x() * dpr)), max(0, int(tl.y() * dpr))
                x1 = min(img.width(), int((tl.x() + it.width()) * dpr) + 1)
                y1 = min(img.height(), int((tl.y() + it.height()) * dpr) + 1)
                lums = [luma(img.pixelColor(x, y)) for y in range(y0, y1) for x in range(x0, x1)]
                lums.sort()
                bg = lums[len(lums) // 2] if lums else 0.0  # median = the surface behind the glyphs
                best = contrast(lums[-1], bg) if lums else 0.0
                report.append(f"{label}: {name} '{text}' color={col.name()} opacity={op:.2f} contrast={eff:.2f} pixel_contrast={best:.2f}")
                if eff < MIN_CONTRAST:
                    problems.append(f"{label}: {name} '{text}' is dark (color {col.name()}, opacity {op:.2f}, contrast {eff:.2f})")
                elif best < MIN_PIXEL_CONTRAST:
                    problems.append(f"{label}: {name} '{text}' paints dark pixels (contrast {best:.2f})")
            if os.environ.get("AIGUI_CONTRAST_REPORT"):
                print("\n".join(report))
            self.assertFalse(problems, "\n".join(problems))

        # ----- video -----
        def test_video_card_enhancing_status(self):
            card = self.load("VideoCard.qml", {"info": {"state": "generating", "prompt": "a man in a street",
                                                       "stage": "Enhancing the prompt..."}})
            self.check_card(card, "video enhancing", 2)

        def test_video_card_done_expanded_prompt_and_path(self):
            card = self.load("VideoCard.qml", {"info": {
                "state": "done", "path": "/home/id/AIGUI/data/videos/2aeffe6d6.mp4", "prompt": "a man in a street",
                "sentPrompt": "A cinematic shot of a man standing in a street", "enhancedPrompt": "Enhanced cinematic shot",
                "enhanced": True, "originalPrompt": "a man in a street", "width": 768, "height": 512}})
            self.expand(card, "videoPromptToggle")
            self.check_card(card, "video done", 6)

        def test_video_card_error(self):
            card = self.load("VideoCard.qml", {"info": {"state": "error", "prompt": "x", "error": "ComfyUI job failed"}})
            self.check_card(card, "video error", 2)

        # ----- file -----
        def test_file_card_image_meta(self):
            card = self.load("FileCard.qml", {"info": {"file": "me.png", "fileKind": "image", "size_kb": 1024,
                                                      "path": "/tmp/me.png"}})
            self.check_card(card, "file card", 3)

        # ----- music -----
        def test_music_card_generating(self):
            card = self.load("MusicCard.qml", {"info": {"state": "generating", "prompt": "lofi beat",
                                                       "stage": "Enhancing the prompt..."}})
            self.check_card(card, "music generating", 2)

        def test_music_card_done_expanded_prompt_and_path(self):
            card = self.load("MusicCard.qml", {"info": {
                "state": "done", "path": "/home/id/Music/song.mp3", "prompt": "lofi beat", "sentPrompt": "lofi beat, warm",
                "enhancedPrompt": "warm lofi hip hop beat", "enhanced": True, "originalPrompt": "lofi beat", "duration": 30}})
            self.expand(card, "musicPromptToggle")
            self.check_card(card, "music done", 5)

        # ----- image -----
        def test_image_card_generating_and_done(self):
            card = self.load("ImageCard.qml", {"info": {"state": "generating", "prompt": "fox", "stage": "Enhancing the prompt..."}})
            self.check_card(card, "image generating", 2)
            done = self.load("ImageCard.qml", {"info": {"state": "done", "path": "/tmp/aigui-missing.png", "prompt": "a red fox",
                                                       "width": 512, "height": 512, "steps": 20}})
            self.check_card(done, "image done", 2)

        # ----- audio -----
        def test_audio_card_metrics(self):
            card = self.load("AudioCard.qml", {"info": {
                "state": "done", "file": "recording.wav", "path": "/tmp/recording.wav",
                "report": {"format": {"codec_short": "pcm", "sample_rate": 44100, "channels": 2, "duration_s": 12, "size_mb": 2},
                           "speech": {"note": "no speech"}}}})
            self.check_card(card, "audio card", 10)

        # ----- plan -----
        def test_plan_card(self):
            card = self.load("PlanCard.qml", {"plan": {
                "state": "done", "output": "/tmp/out.wav",
                "steps": [{"label": "Normalize loudness", "state": "ok", "result": "done in 1.2 s"}]}})
            self.wait(1200)  # step rows fade in
            self.check_card(card, "plan card", 4)

        # ----- folder -----
        def test_folder_card(self):
            card = self.load("FolderCard.qml", {"info": {
                "folder": "proj", "path": "/tmp/proj", "files": [{"rel": "a.py", "kind": "code"}],
                "indexState": "ready", "indexedFiles": 1, "note": "note text"}, "expanded": True})
            self.check_card(card, "folder card", 5)

        def test_folder_card_indexing(self):
            card = self.load("FolderCard.qml", {"info": {
                "folder": "proj", "path": "/tmp/proj", "files": [{"rel": "a.py", "kind": "code"}],
                "indexState": "indexing", "indexDone": 1, "indexTotal": 3, "indexStage": "Scanning\ta.py"}})
            self.check_card(card, "folder indexing", 3)


    if __name__ == "__main__":
        unittest.main()
