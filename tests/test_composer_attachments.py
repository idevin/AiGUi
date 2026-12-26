"""Composer attachments: files, images, videos, audio and folders are staged inside the
composer input box (above the "..." and Enhance buttons) and committed to the chat
dialog together with the next message."""
import base64
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-composer-attach-test-")

import app  # noqa: E402
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QUrl, QMimeData  # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])
QML = ROOT / "src" / "qml"

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def _png(path):
    path.write_bytes(PNG)


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-composer-attach-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.src = Path(tempfile.mkdtemp(prefix="aigui-composer-attach-src-"))

    def make_files(self):
        doc = self.src / "notes.txt"
        doc.write_text("composer-document-marker", encoding="utf-8")
        img = self.src / "photo.png"
        _png(img)
        vid = self.src / "clip.mp4"
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        aud = self.src / "song.wav"
        aud.write_bytes(b"RIFF" + b"\x00" * 64)
        folder = self.src / "project"
        folder.mkdir()
        (folder / "readme.md").write_text("# project\n", encoding="utf-8")
        return doc, img, vid, aud, folder

    def pump_until(self, pred, timeout=60.0):
        end = time.time() + timeout
        while time.time() < end:
            QAPP.processEvents()
            if pred():
                return True
            time.sleep(0.02)
        return pred()


class ComposerStagingBackendTests(_Base):
    def setUp(self):
        super().setUp()
        self.b = app.Backend(app.MessagesModel(QAPP), QAPP)
        self.b.status_timer.stop()
        # Never hit the network: record launches instead of calling Ollama.
        self.launched = []
        self.b._launch_from_history = lambda *a, **k: self.launched.append(True)
        self.b._current_model = self.b._current_model or "qwen3:8b"

    def kinds(self):
        return [m.get("kind") or "text" for m in self.b.msgs.items]

    def staged_names(self):
        return [e["name"] for e in self.b.stagedAttachments]

    def test_stage_all_types_does_not_touch_chat_log(self):
        doc, img, vid, aud, folder = self.make_files()
        for p in (doc, img, vid, aud):
            self.assertTrue(self.b.stagePath(str(p)), p)
        self.assertTrue(self.b.stagePath(folder.as_uri()))
        self.assertEqual(self.staged_names(), ["notes.txt", "photo.png", "clip.mp4", "song.wav", "project"])
        kinds = [e["kind"] for e in self.b.stagedAttachments]
        self.assertEqual(kinds, ["text", "image", "video", "audio", "folder"])
        img_entry = self.b.stagedAttachments[1]
        self.assertTrue(img_entry["preview"].startswith("file://"))
        self.assertTrue(all(e.get("id") for e in self.b.stagedAttachments))
        self.assertTrue(self.b.hasStagedAttachments)
        # Nothing is in the chat dialog yet, and no chat was created.
        self.assertEqual(len(self.b.msgs.items), 0)
        self.assertIsNone(self.b._chat)
        # staging the same path twice does not duplicate it
        self.assertTrue(self.b.stagePath(str(doc)))
        self.assertEqual(len(self.b.stagedAttachments), 5)

    def test_remove_staged_before_sending(self):
        doc, img, vid, aud, folder = self.make_files()
        self.b.stagePath(str(doc))
        self.b.stagePath(str(img))
        rid = self.b.stagedAttachments[0]["id"]
        self.assertTrue(self.b.removeStagedAttachment(rid))
        self.assertFalse(self.b.removeStagedAttachment(rid))
        self.assertFalse(self.b.removeStagedAttachment(""))
        self.assertEqual(self.staged_names(), ["photo.png"])
        self.b.send("describe")
        files = [m["card"]["file"] for m in self.b.msgs.items if m.get("kind") == "file"]
        self.assertEqual(files, ["photo.png"])

    def test_send_commits_staged_before_user_message_and_clears_strip(self):
        doc, img, vid, aud, folder = self.make_files()
        self.b.stagePath(str(doc))
        self.b.stagePath(img.as_uri())
        self.b.stagePath(str(vid))
        self.b.send("describe these")
        self.assertEqual(self.b.stagedAttachments, [])
        self.assertFalse(self.b.hasStagedAttachments)
        items = self.b.msgs.items
        kinds = self.kinds()
        self.assertEqual(kinds[:3], ["file", "file", "file"])
        user_rows = [i for i, m in enumerate(items) if (m.get("kind") or "text") == "text" and m.get("msgRole") == "user"]
        self.assertEqual(items[user_rows[0]]["msgText"], "describe these")
        self.assertEqual(user_rows[0], 3)
        self.assertTrue(self.launched)
        hist, _ = self.b._history()
        text = "\n".join(h["content"] for h in hist)
        self.assertIn("composer-document-marker", text)
        images, videos, _a = self.b._turn_attachments()
        self.assertEqual(images, [str(img)])
        self.assertEqual(videos, [str(vid)])
        # committed cards keep their uid so the chat dialog shows Open and x
        self.assertTrue(all(m.get("uid") for m in items if m.get("kind") == "file"))

    def test_send_attachments_only_without_text(self):
        doc, img, vid, aud, folder = self.make_files()
        self.b.stagePath(str(img))
        self.b.send("")
        self.assertEqual(self.kinds(), ["file"])
        self.assertEqual(self.b.stagedAttachments, [])
        self.assertFalse(self.launched)

    def test_folder_indexing_starts_only_when_sent(self):
        _doc, _img, _vid, _aud, folder = self.make_files()
        self.assertTrue(self.b.stageFolder(str(folder)))
        self.assertEqual(len(self.b.msgs.items), 0)
        self.b.send("what is in this folder?")
        folders = [m for m in self.b.msgs.items if m.get("kind") == "folder"]
        self.assertEqual(len(folders), 1)
        self.assertIn(folders[0]["card"].get("indexState"), ("indexing", "ready"))
        self.assertTrue(self.pump_until(lambda: [m for m in self.b.msgs.items if m.get("kind") == "folder"][0]["card"].get("indexState") == "ready"))
        card = [m for m in self.b.msgs.items if m.get("kind") == "folder"][0]["card"]
        self.assertGreaterEqual(card.get("indexedFiles") or card.get("count") or 0, 1)
        self.assertEqual(self.b.stagedAttachments, [])

    def test_audio_is_staged_then_analysed_on_send(self):
        _doc, _img, _vid, aud, _folder = self.make_files()
        self.assertTrue(self.b.stagePath(str(aud)))
        self.assertEqual(len(self.b.msgs.items), 0)
        self.b.send("")
        self.assertEqual(self.kinds(), ["audio"])

    def test_staged_attachments_are_kept_per_chat(self):
        doc, img, vid, aud, folder = self.make_files()
        self.b.send("first chat")
        first = self.b._chat["id"]
        self.b._persist()
        self.b.stagePath(str(doc))
        self.b.newChat()
        self.assertEqual(self.b.stagedAttachments, [])
        self.b.stagePath(str(img))
        self.b.stageFolder(str(folder))
        self.assertEqual(self.staged_names(), ["photo.png", "project"])
        self.b.openChat(first)
        self.assertEqual(self.staged_names(), ["notes.txt"])
        self.b.newChat()
        self.assertEqual(self.staged_names(), ["photo.png", "project"])
        # sending in the new chat commits only its own staged attachments
        self.b.send("look")
        names = [(m.get("card") or {}).get("file") or (m.get("card") or {}).get("folder")
                 for m in self.b.msgs.items if m.get("kind") in ("file", "folder")]
        self.assertEqual(names, ["photo.png", "project"])
        self.b.openChat(first)
        self.assertEqual(self.staged_names(), ["notes.txt"])
        self.assertFalse([m for m in self.b.msgs.items if m.get("kind") == "file"])

    def test_paste_image_and_files_stage_in_composer(self):
        doc, img, vid, aud, folder = self.make_files()
        cb = QGuiApplication.clipboard()
        image = QImage(4, 4, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        cb.setImage(image)
        self.assertTrue(self.b.clipboardHasAttachment())
        self.assertEqual(self.b.stageClipboard(), 1)
        self.assertEqual(self.b.stagedAttachments[0]["kind"], "image")
        self.assertTrue(Path(self.b.stagedAttachments[0]["path"]).is_file())
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(vid)), QUrl.fromLocalFile(str(folder))])
        cb.setMimeData(md)
        self.assertTrue(self.b.clipboardHasAttachment())
        self.assertEqual(self.b.stageClipboard(), 2)
        self.assertEqual([e["kind"] for e in self.b.stagedAttachments][1:], ["video", "folder"])
        cb.setText("plain text")
        self.assertFalse(self.b.clipboardHasAttachment())
        self.assertEqual(len(self.b.msgs.items), 0)

    def test_unsupported_file_is_rejected(self):
        bad = self.src / "blob.bin"
        bad.write_bytes(b"\x00\x01\x02\x00binary")
        self.assertFalse(self.b.stagePath(str(bad)))
        self.assertEqual(self.b.stagedAttachments, [])


class ComposerStagingQmlTests(_Base):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle("org.kde.desktop")
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        cls.backend._launch_from_history = lambda *a, **k: None
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
        roots = cls.engine.rootObjects()
        assert roots, [e.toString() for e in cls.engine.errors()] if hasattr(cls.engine, "errors") else "no root"
        cls.win = roots[0]
        cls.win.setProperty("width", 1400)
        cls.win.setProperty("height", 900)
        cls.win.show()

    def setUp(self):
        super().setUp()
        self.backend.newChat()
        self.backend._staged_attachments.clear()
        self.backend.stagedAttachmentsChanged.emit()
        self.pump()

    def pump(self, n=10):
        for _ in range(n):
            QAPP.processEvents()
            time.sleep(0.01)

    def items(self):
        acc = []

        def walk(o):
            acc.append(o)
            for c in o.childItems():
                walk(c)
        walk(self.win.contentItem())
        return acc

    def find(self, name):
        return [i for i in self.items() if i.objectName() == name]

    def one(self, name):
        found = self.find(name)
        self.assertTrue(found, name)
        return found[0]

    def click(self, it):
        pos = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
        for kind, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
            QAPP.sendEvent(self.win, QMouseEvent(kind, pos, pos, Qt.LeftButton, buttons, Qt.NoModifier))
            self.pump(3)

    def scene_y(self, it):
        return it.mapToScene(QPointF(0, 0)).y()

    def test_strip_hidden_when_empty_and_inside_composer_above_toolbar(self):
        strip = self.one("stagedAttachmentsStrip")
        self.assertFalse(strip.property("visible"))
        # An invisible item takes no space in the composer layout (zero height).
        inp0 = self.one("chatInput")
        box0 = inp0.parent()
        gap0 = self.scene_y(self.one("attachButton")) - (self.scene_y(box0) + box0.property("height"))
        self.assertLessEqual(gap0, 1)
        doc, img, vid, aud, folder = self.make_files()
        view = None
        # Use the same path the drop area and file dialog use.
        self.assertTrue(self.backend.stagePath(str(img)))
        self.assertTrue(self.backend.stagePath(str(vid)))
        self.assertTrue(self.backend.stageFolder(str(folder)))
        self.pump()
        self.assertTrue(strip.property("visible"))
        self.assertGreater(strip.property("height"), 40)
        chips = [c for c in self.find("stagedChip") if c.property("visible")]
        self.assertEqual(len(chips), 3)
        inp = self.one("chatInput")
        attach = self.one("attachButton")
        enhance = self.one("enhancePromptButton")
        # strip is below the text area and above the "..." and Enhance buttons
        self.assertGreaterEqual(self.scene_y(strip), self.scene_y(inp) + inp.property("height") - 1)
        self.assertLessEqual(self.scene_y(strip) + strip.property("height"), self.scene_y(attach) + 1)
        self.assertLess(self.scene_y(strip), self.scene_y(enhance))
        # strip is inside the composer box horizontally
        sx = strip.mapToScene(QPointF(0, 0)).x()
        self.assertGreaterEqual(sx, inp.mapToScene(QPointF(0, 0)).x() - 12)
        # nothing landed in the chat log
        self.assertEqual(len(self.backend.msgs.items), 0)
        # chips: image thumbnail, video and folder chips with light readable text
        kinds = sorted(c.property("entryKind") for c in chips)
        self.assertEqual(kinds, ["folder", "image", "video"])
        for lbl in self.find("stagedChipName"):
            if lbl.property("visible"):
                col = lbl.property("color")
                self.assertGreater(col.lightnessF(), 0.6)
        removes = [r for r in self.find("stagedRemove") if r.property("visible")]
        self.assertEqual(len(removes), 3)
        # send is enabled with staged attachments even with empty text
        send = self.one("sendButton")
        self.assertTrue(send.property("enabled"))

    def test_remove_button_on_staged_chip(self):
        doc, img, vid, aud, folder = self.make_files()
        self.backend.stagePath(str(doc))
        self.backend.stagePath(str(img))
        self.pump()
        chips = self.find("stagedChip")
        self.assertEqual(len(chips), 2)
        target = [c for c in chips if c.property("entryKind") == "text"][0]
        rm = target.findChild(QObject, "stagedRemove")
        self.assertIsNotNone(rm)
        self.click(rm)
        self.pump()
        self.assertEqual([e["name"] for e in self.backend.stagedAttachments], ["photo.png"])
        self.assertEqual(len(self.backend.msgs.items), 0)

    def test_qml_wiring_stages_instead_of_appending(self):
        src = (QML / "ChatView.qml").read_text(encoding="utf-8")
        self.assertIn("backend.stagePath(", src)
        self.assertIn("backend.stageFolder(", src)
        self.assertNotIn("backend.attachPath(", src)
        self.assertNotIn("backend.attachFolder(", src)
        self.assertIn("backend.stageClipboard()", src)
        strip_pos = src.index("StagedAttachments {")
        tools_pos = src.index("id: inputTools")
        input_pos = src.index('objectName: "chatInput"')
        self.assertLess(input_pos, strip_pos)
        self.assertLess(strip_pos, tools_pos)


if __name__ == "__main__":
    unittest.main()
