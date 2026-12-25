"""Open link on attached file cards: backend.openFile and stored attachment paths."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-open-test-")

import app  # noqa: E402


class OpenFileTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtGui import QGuiApplication
        self.qapp = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-open-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.b = app.Backend(app.MessagesModel(self.qapp), self.qapp)
        self.b.status_timer.stop()
        self.errors = []
        self.b.errorOccurred.connect(self.errors.append)

    def test_opens_existing_file(self):
        f = self.dir / "Приход на край Камбоджи.fb2"
        f.write_text("book", encoding="utf-8")
        with mock.patch.object(app.QDesktopServices, "openUrl", return_value=True) as opener:
            self.assertTrue(self.b.openFile(str(f)))
        self.assertEqual(opener.call_count, 1)
        url = opener.call_args[0][0]
        self.assertTrue(url.isLocalFile())
        self.assertEqual(url.toLocalFile(), str(f))
        self.assertEqual(self.errors, [])

    def test_opens_file_url(self):
        f = self.dir / "doc.txt"
        f.write_text("x")
        with mock.patch.object(app.QDesktopServices, "openUrl", return_value=True) as opener:
            self.assertTrue(self.b.openFile(f.as_uri()))
        self.assertEqual(opener.call_args[0][0].toLocalFile(), str(f))

    def test_opens_folder(self):
        with mock.patch.object(app.QDesktopServices, "openUrl", return_value=True) as opener:
            self.assertTrue(self.b.openFile(str(self.dir)))
        self.assertEqual(opener.call_count, 1)

    def test_missing_or_empty_path_returns_false(self):
        with mock.patch.object(app.QDesktopServices, "openUrl", return_value=True) as opener:
            self.assertFalse(self.b.openFile(str(self.dir / "missing.fb2")))
            self.assertFalse(self.b.openFile(""))
            self.assertFalse(self.b.openFile(None))
        opener.assert_not_called()
        self.assertEqual(self.errors, ["File not found"] * 3)

    def test_desktop_refusal_returns_false(self):
        f = self.dir / "a.txt"
        f.write_text("x")
        with mock.patch.object(app.QDesktopServices, "openUrl", return_value=False):
            self.assertFalse(self.b.openFile(str(f)))
        self.assertTrue(self.errors and self.errors[-1].startswith("Could not open"))

    def test_attached_file_message_keeps_path(self):
        f = self.dir / "Приход на край Камбоджи.fb2"
        f.write_text("<?xml version=\"1.0\" encoding=\"utf-8\"?><FictionBook><body><section><p>Приход</p></section></body></FictionBook>", encoding="utf-8")
        self.assertTrue(self.b.attachFile(str(f)))
        cards = [m for m in self.b.msgs.items if m.get("kind") == "file"]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["card"]["path"], str(f))
        self.assertEqual(cards[0]["card"]["file"], f.name)
        import json
        saved = json.loads(next(app.CHATS.glob("*.json")).read_text())
        stored = [m for m in saved["messages"] if m.get("kind") == "file"]
        self.assertEqual(stored[0]["card"]["path"], str(f))

    def test_qml_cards_have_open_link(self):
        for name, obj in (("FileCard.qml", "fileCardOpen"), ("AudioCard.qml", "audioCardOpen"),
                          ("FolderCard.qml", "folderCardOpen")):
            text = (ROOT / "src" / "qml" / name).read_text()
            self.assertIn(f'objectName: "{obj}"', text, name)
            self.assertIn('qsTr("Open")', text, name)


if __name__ == "__main__":
    unittest.main()
