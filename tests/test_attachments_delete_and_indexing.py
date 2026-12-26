"""Attached files/folders: bound to the request, shown in the chat with delete (x) buttons,
and live interactive folder indexing in the main chat view."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-attach-del-test-")

import app  # noqa: E402
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem, QQuickWindow  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])
QML = ROOT / "src" / "qml"


def _png(path):
    # 1x1 PNG
    import base64
    path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))


class AttachmentBackendTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-attach-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.b = app.Backend(app.MessagesModel(QAPP), QAPP)
        self.b.status_timer.stop()
        self.src = Path(tempfile.mkdtemp(prefix="aigui-attach-src-"))

    def pump_until(self, pred, timeout=90.0):
        end = time.time() + timeout
        while time.time() < end:
            QAPP.processEvents()
            if pred():
                return True
            time.sleep(0.02)
        return pred()

    def saved(self):
        files = list(app.CHATS.glob("*.json"))
        self.assertEqual(len(files), 1, files)
        return json.loads(files[0].read_text())

    def kinds(self):
        return [m.get("kind") or "text" for m in self.b.msgs.items]

    def history_text(self):
        hist, _ = self.b._history()
        return "\n".join(h["content"] for h in hist)

    # ----- files -----
    def test_attached_files_are_in_chat_and_request_context(self):
        doc = self.src / "notes.txt"
        doc.write_text("unique-document-marker-42", encoding="utf-8")
        img = self.src / "photo.png"
        _png(img)
        self.assertTrue(self.b.attachFile(str(doc)))
        self.assertTrue(self.b.attachFile(img.as_uri()))
        files = [m for m in self.b.msgs.items if m.get("kind") == "file"]
        self.assertEqual(len(files), 2)
        self.assertTrue(all(m.get("uid") for m in files))
        self.assertTrue(all(m.get("msgRole") == "user" for m in files))
        self.b.msgs.append({"msgRole": "user", "msgText": "describe these", "segments": [], "isNew": True})
        text = self.history_text()
        self.assertIn("unique-document-marker-42", text)
        self.assertIn("photo.png", text)
        images, _videos, _audios = self.b._turn_attachments()
        self.assertEqual(images, [str(img)])
        saved_kinds = [m.get("kind") for m in self.saved()["messages"]]
        self.assertEqual(saved_kinds.count("file"), 2)

    def test_remove_file_drops_it_from_chat_saved_json_and_request(self):
        keep = self.src / "keep.txt"
        keep.write_text("keep-marker", encoding="utf-8")
        drop = self.src / "drop.txt"
        drop.write_text("drop-marker-xyz", encoding="utf-8")
        img = self.src / "gone.png"
        _png(img)
        self.b.attachFile(str(keep))
        self.b.attachFile(str(drop))
        self.b.attachFile(str(img))
        by_name = {m["card"]["file"]: m["uid"] for m in self.b.msgs.items if m.get("kind") == "file"}
        self.assertTrue(self.b.removeAttachment(by_name["drop.txt"]))
        self.assertTrue(self.b.removeAttachment(by_name["gone.png"]))
        names = [m["card"]["file"] for m in self.b.msgs.items if m.get("kind") == "file"]
        self.assertEqual(names, ["keep.txt"])
        saved_names = [m["card"]["file"] for m in self.saved()["messages"] if m.get("kind") == "file"]
        self.assertEqual(saved_names, ["keep.txt"])
        self.b.msgs.append({"msgRole": "user", "msgText": "summarize", "segments": [], "isNew": True})
        text = self.history_text()
        self.assertIn("keep-marker", text)
        self.assertNotIn("drop-marker-xyz", text)
        self.assertNotIn("gone.png", text)
        images, _v, _a = self.b._turn_attachments()
        self.assertEqual(images, [])
        # removing again or removing an unknown uid is a no-op
        self.assertFalse(self.b.removeAttachment(by_name["drop.txt"]))
        self.assertFalse(self.b.removeAttachment(""))

    def test_remove_does_not_touch_user_text_or_generated_cards(self):
        self.b._ensure_chat()
        self.b.msgs.append({"msgRole": "user", "msgText": "hello", "segments": [], "uid": "usertext1"})
        self.b.msgs.append({"msgRole": "assistant", "kind": "image", "uid": "gen1", "card": {"state": "done"}})
        self.assertFalse(self.b.removeAttachment("usertext1"))
        self.assertFalse(self.b.removeAttachment("gen1"))
        self.assertEqual(len(self.b.msgs.items), 2)

    # ----- folders -----
    def make_folder(self, n=6):
        root = self.src / "project"
        root.mkdir(exist_ok=True)
        for i in range(n):
            (root / f"file{i}.md").write_text(f"# File {i}\nfolder-marker-{i}\n", encoding="utf-8")
        return root

    def folder_card(self):
        cards = [m for m in self.b.msgs.items if m.get("kind") == "folder"]
        return cards[0] if cards else None

    def test_folder_attach_indexes_live_and_finishes_with_file_list(self):
        root = self.make_folder()
        progress = []
        self.b.worker.indexProgress.connect(lambda uid, d, t, s: progress.append((d, t, s)))
        self.assertTrue(self.b.attachFolder(str(root)))
        card = self.folder_card()
        self.assertIsNotNone(card)
        self.assertEqual(card["card"]["indexState"], "indexing")
        self.assertEqual((self.b._chat.get("project") or {}).get("path"), str(root.resolve()))
        self.assertTrue(self.pump_until(lambda: (self.folder_card() or {"card": {}})["card"].get("indexState") == "ready"))
        card = self.folder_card()["card"]
        self.assertGreaterEqual(card["indexedFiles"], 6)
        self.assertEqual(sorted(f["rel"] for f in card["files"]), [f"file{i}.md" for i in range(6)])
        self.assertTrue(progress, "no live progress events")
        self.assertTrue(any("\t" in s for _d, _t, s in progress), progress)
        self.b.msgs.append({"msgRole": "user", "msgText": "what is in the project?", "segments": [], "isNew": True})
        self.assertIn("Attached project folder", self.history_text())

    def test_remove_folder_detaches_project_and_request_context(self):
        root = self.make_folder()
        self.b.attachFolder(str(root))
        self.pump_until(lambda: (self.folder_card() or {"card": {}})["card"].get("indexState") == "ready")
        uid = self.folder_card()["uid"]
        self.assertTrue(self.b.removeAttachment(uid))
        self.assertIsNone(self.folder_card())
        self.assertFalse((self.b._chat.get("project") or {}).get("path"))
        self.assertFalse(self.b._project_for_chat().get("path"))
        saved = self.saved()
        self.assertFalse([m for m in saved["messages"] if m.get("kind") == "folder"])
        self.assertFalse((saved.get("project") or {}).get("path"))
        self.b.msgs.append({"msgRole": "user", "msgText": "hello", "segments": [], "isNew": True})
        self.assertNotIn("Attached project folder", self.history_text())

    def test_remove_folder_while_indexing_cancels_and_late_results_do_not_return(self):
        root = self.make_folder(40)
        self.b.attachFolder(str(root))
        uid = self.folder_card()["uid"]
        self.assertTrue(self.b.removeAttachment(uid))
        self.assertIn(str(root.resolve()), self.b._index_halted)
        end = time.time() + 3
        while time.time() < end:
            QAPP.processEvents()
            time.sleep(0.02)
        self.assertIsNone(self.folder_card())
        self.assertFalse([m for m in self.saved()["messages"] if m.get("kind") == "folder"])

    def test_stop_indexing_keeps_folder_attached(self):
        root = self.make_folder(30)
        self.b.attachFolder(str(root))
        uid = self.folder_card()["uid"]
        self.assertTrue(self.b.cancelFolderIndex(uid))
        self.assertEqual(self.folder_card()["card"]["indexState"], "stopped")
        end = time.time() + 3
        while time.time() < end:
            QAPP.processEvents()
            time.sleep(0.02)
        self.assertEqual(self.folder_card()["card"]["indexState"], "stopped")
        self.assertEqual((self.b._chat.get("project") or {}).get("path"), str(root.resolve()))
        self.assertFalse(self.b.cancelFolderIndex(uid))

    def test_indexing_updates_parked_background_chat(self):
        root = self.make_folder()
        self.b.attachFolder(str(root))
        cid_a = self.b._chat["id"]
        uid = self.folder_card()["uid"]
        # Park chat A as a running background chat, then look at another chat.
        self.b._bg[cid_a] = {"chat": self.b._chat, "items": list(self.b.msgs._view_items),
                             "state": self.b._snapshot_run_state()}
        self.b._chat = None
        self.b.msgs.reset([])
        self.b.newChat()
        def ready_in_a():
            sess = self.b._bg.get(cid_a)
            items = sess["items"] if sess else json.loads((app.CHATS / f"{cid_a}.json").read_text())["messages"]
            return any(m.get("uid") == uid and (m.get("card") or {}).get("indexState") == "ready" for m in items)
        self.assertTrue(self.pump_until(ready_in_a))
        # the visible (new) chat did not receive the folder card
        self.assertFalse([m for m in self.b.msgs.items if m.get("kind") == "folder"])


class AttachmentCardQmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.win = QQuickWindow()
        cls.win.resize(760, 900)
        cls.win.show()
        cls.keep = []

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-attach-qml-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)

    def pump(self, n=8):
        for _ in range(n):
            QAPP.processEvents()

    def pump_for(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            QAPP.processEvents()
            time.sleep(0.02)

    def load(self, name, props):
        comp = QQmlComponent(self.engine, QUrl.fromLocalFile(str(QML / name)))
        self.keep.append(comp)
        obj = comp.create()
        self.assertIsNotNone(obj, [e.toString() for e in comp.errors()])
        self.keep.append(obj)
        obj.setParentItem(self.win.contentItem())
        obj.setProperty("width", 520)
        for k, v in props.items():
            obj.setProperty(k, v)
        self.pump()
        self.addCleanup(lambda: obj.setParentItem(None))
        return obj

    def item(self, root, name):
        found = root.findChild(QObject, name)
        self.assertIsNotNone(found, name)
        return found

    def click(self, it):
        pos = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
        for kind, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
            QApplication.sendEvent(self.win, QMouseEvent(kind, pos, pos, Qt.LeftButton, buttons, Qt.NoModifier))
            self.pump(3)

    def attach_file(self, name, text="hello"):
        f = self.dir / name
        if name.endswith(".png"):
            _png(f)
        else:
            f.write_text(text, encoding="utf-8")
        self.assertTrue(self.backend.attachFile(str(f)))
        return [m for m in self.backend.msgs.items if m.get("kind") == "file"][-1]

    def test_file_and_image_cards_show_delete_button_beside_open(self):
        for name in ("doc.txt", "shot.png"):
            m = self.attach_file(name)
            card = self.load("FileCard.qml", {"info": m["card"], "uid": m["uid"]})
            rm = self.item(card, "fileCardRemove")
            op = self.item(card, "fileCardOpen")
            self.assertTrue(rm.property("visible"))
            self.assertGreaterEqual(rm.property("width"), 18)
            self.assertGreaterEqual(rm.property("height"), 18)
            self.assertEqual(rm.property("tip"), "Remove attachment")
            self.assertGreater(rm.mapToScene(QPointF(0, 0)).x(), op.mapToScene(QPointF(0, 0)).x())

    def test_clicking_delete_on_file_card_removes_attachment(self):
        m = self.attach_file("remove-me.txt", "marker")
        uid = m["uid"]
        card = self.load("FileCard.qml", {"info": m["card"], "uid": uid})
        self.click(self.item(card, "fileCardRemove"))
        self.assertFalse([x for x in self.backend.msgs.items if x.get("uid") == uid])
        saved = json.loads(next(app.CHATS.glob("*.json")).read_text())
        self.assertFalse([x for x in saved["messages"] if x.get("uid") == uid])

    def test_audio_card_has_delete_button(self):
        card = self.load("AudioCard.qml", {"uid": "aud1", "info": {
            "file": "track.mp3", "path": "/tmp/track.mp3", "state": "done", "report": {}}})
        rm = self.item(card, "audioCardRemove")
        self.assertTrue(rm.property("visible"))
        self.assertEqual(rm.property("tip"), "Remove attachment")

    def test_folder_card_live_progress_stop_and_remove(self):
        info = {"folder": "project", "path": "/tmp/project", "files": [], "count": 0,
                "indexState": "indexing", "indexDone": 3, "indexTotal": 12,
                "indexStage": "Indexing\tsrc/main.py", "indexedFiles": 0, "note": ""}
        card = self.load("FolderCard.qml", {"info": info, "uid": "fold1"})
        box = self.item(card, "folderIndexProgress")
        self.assertTrue(box.property("visible"))
        bar = self.item(card, "folderIndexBar")
        fill = self.item(card, "folderIndexBarFill")
        self.assertTrue(bar.property("visible"))
        self.pump_for(0.6)
        self.assertAlmostEqual(fill.property("width") / bar.property("width"), 0.25, places=2)
        stage = self.item(card, "folderIndexStage").property("text")
        self.assertIn("3/12", stage)
        self.assertIn("src/main.py", stage)
        self.assertTrue(self.item(card, "folderCardStop").property("visible"))
        rm = self.item(card, "folderCardRemove")
        self.assertTrue(rm.property("visible"))
        self.assertEqual(rm.property("tip"), "Remove folder")
        self.assertFalse(self.item(card, "folderIndexSummary").property("visible"))

        # live update
        info2 = dict(info, indexDone=9, indexStage="Embedding")
        card.setProperty("info", info2)
        self.pump()
        self.pump_for(0.6)
        self.assertAlmostEqual(fill.property("width") / bar.property("width"), 0.75, places=2)
        self.assertIn("9/12", self.item(card, "folderIndexStage").property("text"))

        # done
        done = dict(info, indexState="ready", indexDone=12, indexedFiles=12, searchMode="hybrid",
                    files=[{"rel": "src/main.py", "kind": "text"}])
        card.setProperty("info", done)
        self.pump()
        self.assertFalse(box.property("visible"))
        self.assertFalse(self.item(card, "folderCardStop").property("visible"))
        summary = self.item(card, "folderIndexSummary")
        self.assertTrue(summary.property("visible"))
        self.assertEqual(summary.property("text"), "Indexed 12 files")
        self.assertTrue(rm.property("visible"))

    def test_folder_stop_and_remove_clicks_reach_backend(self):
        root = self.dir / "proj"
        root.mkdir()
        for i in range(5):
            (root / f"f{i}.txt").write_text("x", encoding="utf-8")
        self.assertTrue(self.backend.attachFolder(str(root)))
        m = [x for x in self.backend.msgs.items if x.get("kind") == "folder"][0]
        card = self.load("FolderCard.qml", {"info": m["card"], "uid": m["uid"]})
        # drive the card into indexing state deterministically
        card.setProperty("info", dict(m["card"], indexState="indexing", indexDone=1, indexTotal=5))
        self.pump()
        self.click(self.item(card, "folderCardStop"))
        cur = [x for x in self.backend.msgs.items if x.get("uid") == m["uid"]][0]
        self.assertEqual(cur["card"]["indexState"], "stopped")
        card.setProperty("info", cur["card"])
        self.pump()
        self.assertFalse(card.property("expanded"))
        self.click(self.item(card, "folderCardRemove"))
        self.assertFalse([x for x in self.backend.msgs.items if x.get("uid") == m["uid"]])
        self.assertFalse((self.backend._chat.get("project") or {}).get("path"))

    def test_chat_view_delegate_shows_attached_cards(self):
        src = (QML / "MessageDelegate.qml").read_text(encoding="utf-8")
        self.assertIn("FileCard { info: msg.card; uid: msg.uid }", src)
        self.assertIn("FolderCard { info: msg.card; uid: msg.uid }", src)
        self.assertIn("AudioCard { info: msg.card; uid: msg.uid }", src)


if __name__ == "__main__":
    unittest.main()
