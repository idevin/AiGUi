"""Composer prompt enhancer: prompt building, language, errors, cancellation, revert."""
import json
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import prompt_enhancer as pe  # noqa: E402


class Chat(BaseHTTPRequestHandler):
    reply = "Напиши план поездки в Камбоджу на 5 дней: маршрут по дням, бюджет и транспорт."
    delay = 0.0
    status = 200
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        Chat.seen.append(json.loads(self.rfile.read(n) or b"{}"))
        if Chat.status != 200:
            self.send_response(Chat.status); self.end_headers(); self.wfile.write(b'{"error":"model not found"}'); return
        self.send_response(200); self.end_headers()
        words = Chat.reply.split(" ")
        try:
            for i, w in enumerate(words):
                if Chat.delay:
                    time.sleep(Chat.delay)
                self.wfile.write((json.dumps({"message": {"content": w + (" " if i < len(words) - 1 else "")},
                                              "done": i == len(words) - 1}) + "\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


class EnhancerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Chat)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        Chat.delay = 0.0
        Chat.status = 200
        Chat.seen = []

    def test_language_detection(self):
        self.assertEqual(pe.detect_language("напиши план поездки"), "ru")
        self.assertEqual(pe.detect_language("write a travel plan"), "en")
        self.assertEqual(pe.detect_language("сделай README для /home/id/app"), "ru")

    def test_prompt_building(self):
        msgs = pe.build_messages("напиши план")
        self.assertEqual(msgs[0]["role"], "system")
        self.assertIn("SAME language", msgs[0]["content"])
        self.assertIn("Do not invent facts", msgs[0]["content"])
        self.assertIn("Draft language: Russian", msgs[1]["content"])
        self.assertIn("Draft language: English", pe.build_messages("write a plan")[1]["content"])

    def test_clean_result(self):
        self.assertEqual(pe.clean_result('<think>x</think>"Improved prompt: Do it"'), "Do it")
        self.assertEqual(pe.clean_result("«Сделай план»"), "Сделай план")

    def test_clean_result_strips_reasoning(self):
        answer = "Напиши план поездки в Камбоджу на 5 дней."
        self.assertEqual(pe.clean_result("Хорошо, пользователь хочет план.</think>\n\n" + answer), answer)
        self.assertEqual(pe.clean_result(answer + "<think>dangling reasoning"), answer)
        self.assertEqual(pe.clean_result("<think>only reasoning"), "")
        self.assertEqual(pe.clean_result("Hmm, the user wants a travel plan. Let me think about it."), "")

    def test_enhance_russian_stays_russian(self):
        Chat.reply = "Напиши план поездки в Камбоджу на 5 дней: маршрут по дням, бюджет и транспорт."
        out = pe.enhance("план поездки в камбоджу", "m", base=self.base)
        self.assertEqual(pe.detect_language(out), "ru")
        self.assertEqual(Chat.seen[-1]["model"], "m")

    def test_language_switch_rejected(self):
        Chat.reply = "Write a five day travel plan for Cambodia with budget and transport."
        with self.assertRaises(pe.EnhanceError):
            pe.enhance("план поездки в камбоджу", "m", base=self.base)

    def test_offline_error(self):
        with self.assertRaises(pe.EnhanceError) as cm:
            pe.enhance("write a plan", "m", base="http://127.0.0.1:9", timeout=2)
        self.assertIn("not reachable", str(cm.exception))

    def test_http_error(self):
        Chat.status = 404
        with self.assertRaises(pe.EnhanceError):
            pe.enhance("write a plan", "m", base=self.base)

    def test_no_model(self):
        with self.assertRaises(pe.EnhanceError):
            pe.enhance("write a plan", "", base=self.base)

    def test_cancel(self):
        Chat.delay = 0.3
        ev = threading.Event()
        threading.Timer(0.4, ev.set).start()
        t0 = time.monotonic()
        with self.assertRaises(pe.EnhanceCancelled):
            pe.enhance("write a plan", "m", cancel=ev, base=self.base)
        self.assertLess(time.monotonic() - t0, 3)


class RevertTests(unittest.TestCase):
    def test_revert_flow(self):
        r = pe.RevertState()
        self.assertFalse(r.available)
        r.set("draft", "better draft")
        self.assertTrue(r.available)
        r.text_changed("better draft")
        self.assertTrue(r.available)
        self.assertEqual(r.revert(), "draft")
        self.assertFalse(r.available)
        self.assertIsNone(r.revert())

    def test_edit_clears_revert(self):
        r = pe.RevertState()
        r.set("draft", "better draft")
        r.text_changed("better draft!")
        self.assertFalse(r.available)

    def test_unchanged_result_no_revert(self):
        r = pe.RevertState()
        r.set("same", "same")
        self.assertFalse(r.available)

    def test_clear_on_send(self):
        r = pe.RevertState()
        r.set("a", "b")
        r.clear()
        self.assertFalse(r.available)


if __name__ == "__main__":
    unittest.main()
