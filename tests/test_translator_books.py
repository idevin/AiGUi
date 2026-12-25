"""Tests for whole-book translation: request parsing, instructions, chunking, progress, Stop, PDF export.

Run: python3 -m unittest tests/test_translator_books.py
Translation calls are stubbed, except the abort test which uses real Ollama when it is reachable.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from plugins import translator as tr  # noqa: E402
import pdf_export  # noqa: E402

ILYA = ("переведи эту книгу на английский. Простой английский, соблюдай смысл и не меняй смысл предложений. "
        "Исправляй на ошибки. Проверяй себя. сохрани после перевода в pdf.")
ILYA_INSTR = ("Простой английский, соблюдай смысл и не меняй смысл предложений. "
              "Исправляй на ошибки. Проверяй себя.")


class ParseTests(unittest.TestCase):
    def test_ilya_prompt(self):
        self.assertEqual(tr.parse_request(ILYA), ("English", ""))
        self.assertEqual(tr.detect_output_format(ILYA), "pdf")
        self.assertEqual(tr.extract_instructions(ILYA, True), ILYA_INSTR)

    def test_inline_text_unchanged(self):
        self.assertEqual(tr.parse_request("переведи на английский: Привет мир"), ("English", "Привет мир"))
        self.assertEqual(tr.extract_instructions("переведи на английский: Привет мир", False), "")
        self.assertEqual(tr.parse_request("переведи на английский Привет, как дела?"), ("English", "Привет, как дела?"))
        self.assertEqual(tr.parse_request("translate Hello. How are you? to French"), ("French", "Hello. How are you?"))
        self.assertEqual(tr.parse_request("переведи на русский. Good morning everyone."), ("Russian", "Good morning everyone"))

    def test_inline_with_instructions_before_colon(self):
        s = "Translate to English. Use simple words: Hello there, friend."
        self.assertEqual(tr.parse_request(s)[1], "Hello there, friend.")
        self.assertEqual(tr.extract_instructions(s, False), "Use simple words")

    def test_formats(self):
        self.assertEqual(tr.detect_output_format("translate the book to German and save as pdf"), "pdf")
        self.assertEqual(tr.detect_output_format("переведи файл на русский и сохрани в txt"), "txt")
        self.assertEqual(tr.detect_output_format("translate this file to Spanish, export to markdown"), "md")
        self.assertEqual(tr.detect_output_format("переведи этот pdf на английский"), "")
        self.assertEqual(tr.detect_output_format("переведи этот файл на испанский"), "")

    def test_plain_file_requests(self):
        self.assertEqual(tr.parse_request("переведи этот файл на испанский"), ("Spanish", ""))
        self.assertEqual(tr.extract_instructions("переведи этот файл на испанский", True), "")


class ChunkTests(unittest.TestCase):
    def test_book_over_150k_no_truncation(self):
        paras = [f"Абзац {i}. " + "Текст книги для проверки разбиения на части. " * 8 for i in range(500)]
        book = "Глава первая\n" + "\n".join(paras)
        self.assertGreater(len(book), 150_000)
        chunks = tr.split_chunks(book)
        self.assertEqual("".join(chunks), book)
        self.assertGreater(len(chunks), 40)
        self.assertLessEqual(max(len(c) for c in chunks), 3000)


class TranslationFlowTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.orig = tr.translate

        def fake(text, language, model, timeout=180, instructions="", cancel=None):
            self.calls.append((text, instructions))
            time.sleep(0.01)
            return "T:" + text.strip()
        tr.translate = fake

    def tearDown(self):
        tr.translate = self.orig

    def test_instructions_reach_every_chunk_and_progress(self):
        text = "\n\n".join(f"Paragraph {i}. " + "Some words here. " * 30 for i in range(30))
        seen = []
        out = tr.translate_long(text, "English", "m", instructions="Simple English.",
                                progress=lambda d, n, e: seen.append((d, n)))
        n = len(tr.split_chunks(text))
        self.assertEqual(len(self.calls), n)
        self.assertTrue(all(instr == "Simple English." for _, instr in self.calls))
        self.assertEqual(seen[0], (0, n))
        self.assertEqual(seen[-1], (n, n))
        self.assertEqual(out.count("T:"), n)

    def test_stop_between_chunks_keeps_partial(self):
        text = "\n\n".join(f"Paragraph {i}. " + "Some words here. " * 30 for i in range(30))
        cancel = threading.Event()

        def on_chunk(i, piece):
            if i == 2:
                cancel.set()
        with self.assertRaises(tr.TranslationCancelled) as cm:
            tr.translate_long(text, "English", "m", cancel=cancel, cancelled=cancel.is_set, on_chunk=on_chunk)
        self.assertEqual(cm.exception.done, 3)
        self.assertEqual(cm.exception.partial.count("T:"), 3)


def _ollama_up():
    try:
        urllib.request.urlopen(tr.OLLAMA + "/api/tags", timeout=2).read()
        return True
    except Exception:
        return False


@unittest.skipUnless(_ollama_up(), "Ollama not reachable")
class AbortTests(unittest.TestCase):
    def test_stop_aborts_active_request_immediately(self):
        text = "\n".join("Это длинное предложение для проверки немедленной остановки перевода. " * 6 for _ in range(30))
        cancel = threading.Event()
        res = {}

        def run():
            try:
                tr.translate_long(text, "English", "qwen3.5:9b", cancel=cancel, cancelled=cancel.is_set)
                res["done"] = True
            except tr.TranslationCancelled as c:
                res["cancelled"] = c.done
        th = threading.Thread(target=run)
        th.start()
        time.sleep(4)  # request is running (model load or generation)
        t0 = time.time()
        cancel.set()
        tr.abort_active_requests()
        th.join(5)
        self.assertFalse(th.is_alive())
        self.assertLess(time.time() - t0, 2.0)
        self.assertIn("cancelled", res)


class PdfTests(unittest.TestCase):
    def test_pdf_english_cyrillic_multipage(self):
        d = Path(tempfile.mkdtemp())
        text = "Book Title\n\nChapter One\n\n" + "\n".join(
            f"Paragraph {i}. The quick brown fox jumps over the lazy dog, again and again." for i in range(150))
        text += "\n\nГлава вторая\n\n" + "\n".join(f"Абзац {i}. Съешь ещё этих мягких французских булок." for i in range(40))
        text += "\n\n日本語のテキスト。\n"
        out = pdf_export.write_pdf(text, d / "book.en.pdf", title="Book Title", subtitle="English translation")
        self.assertTrue(out.exists() and out.read_bytes()[:4] == b"%PDF")
        info = subprocess.run(["pdfinfo", str(out)], capture_output=True, text=True).stdout
        pages = int([l for l in info.splitlines() if l.startswith("Pages:")][0].split()[1])
        self.assertGreater(pages, 1)
        self.assertIn("A4", info)
        txt = subprocess.run(["pdftotext", str(out), "-"], capture_output=True, text=True).stdout
        for needle in ("Chapter One", "quick brown fox", "Глава вторая", "Съешь ещё этих", "日本語のテキスト"):
            self.assertIn(needle, txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
