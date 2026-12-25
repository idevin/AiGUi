"""Saved translation files are shown as clickable file:// links, including paths with spaces and Cyrillic."""
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-saved-link-test-")

import app  # noqa: E402
from plugins import translator as tr  # noqa: E402
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtGui import QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])

BOOK = "Приход на край Камбоджи"


def link_of(text):
    m = re.search(r"\[[^\]]+\]\((file://[^)]+)\)", text)
    return m.group(1) if m else ""


class SavedLinkFormatTests(unittest.TestCase):
    def test_link_encodes_spaces_and_cyrillic(self):
        path = f"/home/id/Documents/{BOOK}.en.pdf"
        link = app.saved_file_link(path)
        self.assertTrue(link.startswith(f"[{BOOK}.en.pdf](file:///home/id/Documents/"), link)
        self.assertNotIn(" ", link_of("Saved: " + link))
        self.assertIn("%20", link)
        self.assertEqual(QUrl(link_of("Saved: " + link)).toLocalFile(), path)

    def test_markdown_keeps_file_link(self):
        path = f"/home/id/Documents/{BOOK}.en.pdf"
        doc = QTextDocument()
        doc.setMarkdown("Saved: " + app.saved_file_link(path))
        hrefs = re.findall(r'href="([^"]+)"', doc.toHtml())
        self.assertEqual(len(hrefs), 1)
        self.assertTrue(hrefs[0].startswith("file:///"))
        self.assertEqual(QUrl(hrefs[0]).toLocalFile(), path)
        self.assertIn(f"{BOOK}.en.pdf", doc.toPlainText())

    def test_brackets_in_name_are_escaped(self):
        link = app.saved_file_link("/tmp/book [draft].en.txt")
        doc = QTextDocument()
        doc.setMarkdown(link)
        self.assertIn('href="file:///tmp/book%20%5Bdraft%5D.en.txt"', doc.toHtml())

    def test_open_file_decodes_uri(self):
        d = Path(tempfile.mkdtemp(prefix="aigui-saved-link-open-"))
        target = d / f"{BOOK}.en.pdf"
        target.write_bytes(b"%PDF-1.4\n")
        uri = app.saved_file_link(str(target))
        href = link_of(uri)
        self.assertEqual(unquote(urlparse(href).path), str(target))
        opened = []
        from PySide6.QtGui import QDesktopServices
        original = QDesktopServices.openUrl
        QDesktopServices.openUrl = staticmethod(lambda url: opened.append(url.toLocalFile()) or True)
        try:
            msgs = app.MessagesModel(QAPP)
            backend = app.Backend(msgs, QAPP)
            backend.status_timer.stop()
            self.assertTrue(backend.openFile(href))
        finally:
            QDesktopServices.openUrl = original
        self.assertEqual(opened, [str(target)])


class SavedLinkMessageTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-saved-link-book-"))
        self.src = self.dir / f"{BOOK}.txt"
        self.src.write_text("Первый абзац книги.\n\nВторой абзац книги.\n", encoding="utf-8")
        self.msgs = app.MessagesModel(QAPP)
        self.backend = app.Backend(self.msgs, QAPP)
        self.backend.status_timer.stop()
        self.backend._chat = {"id": "c-link", "title": "t", "messages": []}
        self.backend._plugins.set_enabled("translator", True) if hasattr(self.backend._plugins, "set_enabled") else None
        self.orig = tr.translate_long

    def tearDown(self):
        tr.translate_long = self.orig

    def run_translation(self, stop=False):
        def fake(content, lang, model, **kw):
            if stop:
                raise tr.TranslationCancelled(partial="Translated part one. " * 5, done=1, total=2)
            return ("Translated paragraph. " * 1500)
        tr.translate_long = fake
        card = {"file": self.src.name, "path": str(self.src), "fileKind": "text"}
        self.backend._start_translation([{"kind": "file", "card": card}], "English", out_format="pdf")
        deadline = time.time() + 20
        while time.time() < deadline:
            QAPP.processEvents()
            last = self.msgs.items[-1] if self.msgs.items else {}
            if last.get("uid") and not last.get("streaming") and last.get("msgText"):
                return last.get("msgText")
            time.sleep(0.05)
        self.fail("translation did not finish")

    def test_full_translation_message_links_saved_file(self):
        text = self.run_translation()
        self.assertIn("Saved: [", text)
        href = link_of(text)
        self.assertTrue(href.startswith("file://"), text)
        local = QUrl(href).toLocalFile()
        self.assertIn(BOOK, local)
        self.assertTrue(Path(local).is_file(), local)

    def test_partial_translation_message_links_saved_file(self):
        text = self.run_translation(stop=True)
        self.assertIn("Partial translation saved: [", text)
        href = link_of(text)
        local = QUrl(href).toLocalFile()
        self.assertIn(".partial.", local)
        self.assertTrue(Path(local).is_file(), local)


if __name__ == "__main__":
    unittest.main()
