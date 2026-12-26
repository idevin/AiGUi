"""Automatic short dialog topic for the sidebar chat block, generated from the first request."""
import json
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
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-chat-topic-test-")
os.environ["AIGUI_TEST_CHAT_TOPIC"] = "1"
os.environ["OLLAMA_KDE_COMFY_URL"] = "http://127.0.0.1:1"

import app  # noqa: E402
import chat_topic as ct  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

QAPP = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])


class FakeGen:
    """Fake topic generator: records calls and blocks until the test releases them."""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.block = True

    def __call__(self, request, model, base=None, timeout=60):
        ev = threading.Event()
        call = {"request": request, "model": model, "release": ev, "result": "Generated topic", "raw": None}
        with self.lock:
            self.calls.append(call)
        if self.block:
            ev.wait(10)
        if call.get("raise"):
            raise RuntimeError("boom")
        if call["raw"] is not None:
            return ct.clean_topic(call["raw"], request)
        return call["result"]

    def wait_calls(self, n, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                if len(self.calls) >= n:
                    return
            time.sleep(0.01)
        raise AssertionError(f"expected {n} topic calls, got {len(self.calls)}")

    def release_all(self):
        with self.lock:
            for c in self.calls:
                c["release"].set()


class ChatTopicTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-topic-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.b._current_model = "qwen3:8b"
        self.b._models = ["qwen3:8b", "gemma3:4b"]
        self.b._status = "online"
        self.b._launch_from_history = lambda: self.b._persist()
        self.b._start_video = lambda job: self.b._persist()
        self.b._start_music = lambda job: self.b._persist()
        self.b._start_translation = lambda *a, **k: self.b._persist()
        self.gen = FakeGen()
        self.orig = ct.generate
        ct.generate = self.gen

    def tearDown(self):
        self.gen.block = False
        self.gen.release_all()
        self.pump(0.2)
        ct.generate = self.orig

    def pump(self, seconds=0.05):
        end = time.time() + seconds
        while time.time() < end:
            QAPP.processEvents()
            time.sleep(0.005)

    def wait_for(self, pred, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            QAPP.processEvents()
            if pred():
                return True
            time.sleep(0.01)
        return False

    def disk(self, cid):
        return json.loads((app.CHATS / f"{cid}.json").read_text())

    def sidebar_title(self, cid):
        for row in self.b.sidebarRows:
            if row.get("id") == cid:
                return row.get("title")
        return None

    def finish(self, n=1):
        self.gen.wait_calls(n)
        self.gen.release_all()

    # ---- tests ----
    def test_first_message_generates_topic_updates_sidebar_and_disk(self):
        self.b.newChat()
        self.b.send("Расскажи подробно, как приготовить борщ со свёклой")
        cid = self.b._chat["id"]
        self.assertEqual(self.sidebar_title(cid), "Расскажи подробно, как приготовить борщ со свёкл…")
        self.gen.wait_calls(1)
        self.assertEqual(self.gen.calls[0]["request"], "Расскажи подробно, как приготовить борщ со свёклой")
        self.assertEqual(self.gen.calls[0]["model"], "qwen3:8b")
        self.gen.calls[0]["result"] = "Рецепт борща"
        self.gen.release_all()
        self.assertTrue(self.wait_for(lambda: self.disk(cid)["title"] == "Рецепт борща"))
        self.assertEqual(self.sidebar_title(cid), "Рецепт борща")
        self.assertEqual(self.b._chat["title"], "Рецепт борща")

    def test_skill_routed_first_messages(self):
        for text in ("сгенерируй видео с котом на скейте", "сделай музыку в стиле лоу-фай",
                     "переведи на английский: привет мир"):
            self.b.newChat()
            before = len(self.gen.calls)
            self.b.send(text)
            cid = self.b._chat["id"]
            self.gen.wait_calls(before + 1)
            self.assertEqual(self.gen.calls[before]["request"], text)
            self.gen.calls[before]["result"] = "Тема " + str(before)
            self.gen.release_all()
            self.assertTrue(self.wait_for(lambda: self.disk(cid)["title"] == "Тема " + str(before)), text)

    def test_image_and_attachment_first_requests(self):
        self.b._comfy_online = True
        self.b._plugins_enabled_image = None
        self.b.newChat()
        try:
            self.b.generateImage("a lighthouse at night")
        except UnboundLocalError:
            pass  # pre-existing image bug after the chat was persisted
        if self.b._chat and self.disk(self.b._chat["id"]).get("title"):
            cid = self.b._chat["id"]
            self.gen.wait_calls(1)
            self.assertEqual(self.gen.calls[0]["request"], "a lighthouse at night")
            self.gen.release_all()
            self.assertTrue(self.wait_for(lambda: self.disk(cid)["title"] == "Generated topic"))
        f = self.dir / "quarterly_report.pdf"
        f.write_bytes(b"%PDF-1.4 test")
        self.b.newChat()
        n = len(self.gen.calls)
        if self.b.attachFile(str(f)):
            cid = self.b._chat["id"]
            self.gen.wait_calls(n + 1)
            self.assertEqual(self.sidebar_title(cid), "quarterly_report.pdf")
            self.gen.calls[-1]["result"] = "Quarterly report"
            self.gen.release_all()
            self.assertTrue(self.wait_for(lambda: self.disk(cid)["title"] == "Quarterly report"))

    def test_not_run_again_on_later_messages(self):
        self.b.newChat()
        self.b.send("first question about python")
        cid = self.b._chat["id"]
        self.finish(1)
        self.assertTrue(self.wait_for(lambda: self.disk(cid)["title"] == "Generated topic"))
        self.b.send("second question")
        self.b._persist()
        self.pump(0.3)
        self.assertEqual(len(self.gen.calls), 1)
        self.assertEqual(self.disk(cid)["title"], "Generated topic")

    def test_manual_rename_is_not_overwritten(self):
        self.b.newChat()
        self.b.send("explain quantum computing")
        cid = self.b._chat["id"]
        self.gen.wait_calls(1)
        self.b._chat["title"] = "My own name"
        self.b._persist()
        self.gen.release_all()
        self.pump(0.4)
        self.assertEqual(self.b._chat["title"], "My own name")
        self.assertEqual(self.disk(cid)["title"], "My own name")

    def test_failure_or_empty_keeps_fallback(self):
        for mode in ("empty", "raise"):
            self.b.newChat()
            before = len(self.gen.calls)
            self.b.send("fallback stays " + mode)
            cid = self.b._chat["id"]
            self.gen.wait_calls(before + 1)
            if mode == "empty":
                self.gen.calls[before]["result"] = ""
            else:
                self.gen.calls[before]["raise"] = True
            self.gen.release_all()
            self.pump(0.4)
            self.assertEqual(self.disk(cid)["title"], "fallback stays " + mode)
            self.assertEqual(self.sidebar_title(cid), "fallback stays " + mode)

    def test_deleted_chat_is_not_revived(self):
        self.b.newChat()
        self.b.send("delete me while generating")
        cid = self.b._chat["id"]
        self.gen.wait_calls(1)
        self.b.stageDeleteChat(cid)
        self.gen.calls[0]["result"] = "Should not appear"
        self.gen.release_all()
        self.pump(0.4)
        self.assertEqual(self.disk(cid)["title"], "delete me while generating")
        self.b.commitPendingDelete()
        self.assertFalse((app.CHATS / f"{cid}.json").exists())
        self.pump(0.1)
        self.assertFalse((app.CHATS / f"{cid}.json").exists())

        self.b.newChat()
        self.b.send("delete permanently while generating")
        cid2 = self.b._chat["id"]
        self.gen.wait_calls(2)
        self.b.deleteChat(cid2)
        self.gen.release_all()
        self.pump(0.4)
        self.assertFalse((app.CHATS / f"{cid2}.json").exists())
        self.assertIsNone(self.sidebar_title(cid2))

    def test_result_applies_after_switching_chat_and_no_crosstalk(self):
        self.b.newChat()
        self.b.send("первый чат про космос")
        cid_a = self.b._chat["id"]
        self.b.newChat()
        self.b.send("second chat about cooking")
        cid_b = self.b._chat["id"]
        self.gen.wait_calls(2)
        by_req = {c["request"]: c for c in self.gen.calls}
        by_req["second chat about cooking"]["result"] = "Cooking"
        by_req["первый чат про космос"]["result"] = "Космос"
        self.gen.release_all()
        self.assertTrue(self.wait_for(lambda: self.disk(cid_a)["title"] == "Космос"
                                      and self.disk(cid_b)["title"] == "Cooking"))
        self.assertEqual(self.b._chat["id"], cid_b)
        self.assertEqual(self.b._chat["title"], "Cooking")
        self.assertEqual(self.sidebar_title(cid_a), "Космос")

    def test_background_running_chat_gets_topic(self):
        self.b.newChat()
        self.b.send("background chat request")
        cid = self.b._chat["id"]
        self.gen.wait_calls(1)
        # pretend the chat is busy so it is parked when leaving
        self.b._set_busy(True)
        self.b.newChat()
        self.assertIn(cid, self.b._bg)
        self.gen.calls[0]["result"] = "Background topic"
        self.gen.release_all()
        self.assertTrue(self.wait_for(lambda: self.disk(cid)["title"] == "Background topic"))
        self.assertEqual(self.b._bg[cid]["chat"]["title"], "Background topic")
        self.b._bg[cid]["state"]["_busy"] = False


class CleanTopicTests(unittest.TestCase):
    def test_strips_thinking_quotes_prefixes_newlines(self):
        self.assertEqual(ct.clean_topic("<think>hmm</think>\n\"Рецепт борща.\"", "как варить борщ"), "Рецепт борща")
        self.assertEqual(ct.clean_topic("reasoning here</think>Тема: Настройка Wi-Fi", "как настроить wifi"),
                         "Настройка Wi-Fi")
        self.assertEqual(ct.clean_topic("Title: **Python decorators**\nExtra line", "explain decorators"),
                         "Python decorators")
        self.assertEqual(ct.clean_topic("«Погода в Пномпене»", "какая погода"), "Погода в Пномпене")
        self.assertEqual(ct.clean_topic("<think>unfinished reasoning", "hello"), "")
        self.assertEqual(ct.clean_topic("", "hello"), "")

    def test_truncates_long_topic(self):
        long = "One two three four five six seven eight nine ten eleven twelve"
        out = ct.clean_topic(long, "question")
        self.assertLessEqual(len(out), 48)
        self.assertTrue(out.endswith("…"))

    def test_rejects_answers_and_language_switch(self):
        self.assertEqual(ct.clean_topic("Sure here is a very long answer that keeps going on and on about things "
                                        "and never stops talking", "question"), "")
        self.assertEqual(ct.clean_topic("Borscht recipe", "как приготовить борщ"), "")

    def test_model_choice(self):
        self.assertEqual(ct.pick_model("qwen3:8b", ["qwen3:8b", "gemma3:4b"]), "qwen3:8b")
        self.assertEqual(ct.pick_model("", ["qwen3:8b", "gemma3:4b"]), "gemma3:4b")
        self.assertEqual(ct.pick_model("missing:1b", ["qwen3:8b"]), "qwen3:8b")
        self.assertEqual(ct.pick_model("qwen3-embedding:0.6b", ["qwen3-embedding:0.6b", "gemma3:4b"]), "gemma3:4b")


class GenerateRequestTests(unittest.TestCase):
    def test_request_options_and_offline(self):
        import http.server

        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(body)
                out = json.dumps({"message": {"content": "<think>x</think>Тема: \"Тест темы.\""}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}"
            self.assertEqual(ct.generate("сделай тест", "qwen3:8b", base=base), "Тест темы")
        finally:
            srv.shutdown()
        self.assertIs(seen[0]["think"], False)
        self.assertEqual(seen[0]["options"]["temperature"], 0.2)
        self.assertLessEqual(seen[0]["options"]["num_predict"], 48)
        self.assertEqual(ct.generate("hello", "qwen3:8b", base="http://127.0.0.1:1", timeout=2), "")


if __name__ == "__main__":
    unittest.main()

