"""Video skill: no Style setting; the style comes only from the prompt text. Prompt enhancement runs when enabled."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HOME = Path(tempfile.mkdtemp(prefix="aigui-video-style-test-"))
os.environ["AIGUI_HOME"] = str(HOME)

import app  # noqa: E402
import video_gen as vg  # noqa: E402
from plugins import video as pv  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])

ENHANCED = "A young girl jumps rope on a quiet road, rhythmic bouncing motion, static camera, soft daylight."
SEEN = []


class EnhancerHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        SEEN.append(json.loads(self.rfile.read(n) or b"{}"))
        self.send_response(200); self.end_headers()
        self.wfile.write((json.dumps({"message": {"content": ENHANCED}, "done": True}) + "\n").encode())


class VideoStyleSettingTests(unittest.TestCase):
    def test_video_settings_have_no_style(self):
        keys = [s["key"] for s in pv.VideoPlugin.settings]
        self.assertNotIn("style", keys)
        self.assertEqual(keys, ["model", "duration", "strength", "enhance"])
        labels = [s["label"] for s in pv.VideoPlugin.settings]
        self.assertNotIn("Style", labels)

    def test_stale_style_setting_is_ignored(self):
        plugin = pv.VideoPlugin(None, {"style": "anime"})
        self.assertIsNone(plugin.get("style"))
        src = (ROOT / "src" / "app.py").read_text(encoding="utf-8")
        start = src.index("def _maybe_video_turn")
        body = src[start:src.index("\n    def ", start + 10)]
        self.assertNotIn('p.get("style")', body)
        self.assertIn('style = plug_video.detect_style(text) or "default"', body)

    def test_settings_popup_builds_rows_from_schema(self):
        qml = (ROOT / "src" / "qml" / "PluginPopup.qml").read_text(encoding="utf-8")
        self.assertIn("model: pop.p ? pop.p.fields : []", qml)
        self.assertNotIn("Style", qml)


class VideoTurnStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), EnhancerHandler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        SEEN.clear()
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.b._current_model = "test-model"
        self.jobs = []
        self.b._start_video = lambda job: self.jobs.append(dict(job))
        self.b._plugins.state["video"]["enabled"] = True
        # A stale style saved by an older version.
        self.b._plugins.get("video")._store["style"] = "cinematic"

    def turn(self, text):
        self.jobs.clear()
        self.assertTrue(self.b._maybe_video_turn(text))
        return self.jobs[-1]

    def test_saved_style_is_not_applied(self):
        job = self.turn("сгенерируй видео как гномы прыгают по домам")
        self.assertEqual(job["style"], "default")

    def test_style_written_in_prompt_is_detected(self):
        self.assertEqual(self.turn("generate a video of a cat, anime style")["style"], "anime")
        self.assertEqual(self.turn("сделай видео: кот в пиксель арт стиле")["style"], "pixel")

    def test_enhancement_runs_when_setting_on(self):
        p = self.b._plugins.get("video")
        p._store.pop("enhance", None)
        job = self.turn("сгенерируй видео как гномы прыгают по домам")
        self.assertTrue(job["enhance"])
        old = vg.ig.OLLAMA_URL
        vg.ig.OLLAMA_URL = self.base
        try:
            out, ok = vg.enhance_prompt(job["prompt"], job["style"], "test-model", mode="t2v")
        finally:
            vg.ig.OLLAMA_URL = old
        self.assertTrue(ok)
        self.assertEqual(out, ENHANCED)
        user = SEEN[-1]["messages"][-1]["content"]
        self.assertIn("Style preset: Default", user)
        self.assertNotIn("Cinematic", user)

    def test_enhancement_off_when_user_disabled_it(self):
        self.b._plugins.get("video")._store["enhance"] = False
        self.assertFalse(self.turn("сгенерируй видео: кот спит")["enhance"])


if __name__ == "__main__":
    unittest.main()
