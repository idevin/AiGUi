
"""Every prompt enhancement path goes through the local Ollama model with domain instructions.

Covers: Video skill, Music skill, Image refine, composer wand (pe.enhance) and inline edit wand.
Uses a mock Ollama HTTP server only; never the live Ollama or ComfyUI.
"""
import json
import os
import socket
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
HOME = Path(tempfile.mkdtemp(prefix="aigui-enhance-all-"))
os.environ["AIGUI_HOME"] = str(HOME)
os.environ["OLLAMA_CHAT_URL"] = "http://127.0.0.1:1"

import prompt_enhancer as pe  # noqa: E402
import video_gen as vg  # noqa: E402
import music_gen as mg  # noqa: E402
import image_gen as ig  # noqa: E402

ANIME_REQUEST = "придумай сценарий в аниме стиле для боевика фантастики. И сгенерь видео"
ANIME_TAGS = "anime style, cel shaded, detailed anime background, vibrant colors"
VIDEO_OUT = ("Anime style sci-fi action scene: a young pilot in a cel-shaded flight suit sprints across a neon "
             "rooftop while drones dive toward her, camera tracking low behind her, rain-slick surfaces, "
             "vibrant colors, detailed anime background, dramatic rim lighting.")
MUSIC_OUT = "synthwave, 110 bpm, energetic, analog synthesizers, punchy drums, pulsing synth bass, instrumental, no vocals"
IMAGE_OUT = "Photorealistic shot of a runner jogging along the stone causeway of Angkor Wat at sunrise, warm golden light."
CHAT_OUT = "Составь подробный план поездки в Камбоджу на неделю: маршрут по дням, транспорт и бюджет."

CALLS = []
STATE = {"reply": "", "thinking_in_content": False, "fail_first": 0, "delay": 0.0, "missing": set(), "models": []}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/api/tags":
            body = json.dumps({"models": [{"name": n} for n in STATE["models"]]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        CALLS.append(body)
        if body.get("model") in STATE["missing"]:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"error":"model not found"}')
            return
        if STATE["fail_first"] > 0:
            STATE["fail_first"] -= 1
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"error":"busy"}')
            return
        if STATE["delay"]:
            time.sleep(STATE["delay"])
        content = STATE["reply"]
        if STATE["thinking_in_content"]:
            content = "Okay, the user wants a video. Let me think about the rules.</think>\n\n" + content
        self.send_response(200)
        self.end_headers()
        if body.get("stream"):
            mid = len(content) // 2
            for piece in (content[:mid], content[mid:]):
                self.wfile.write((json.dumps({"message": {"content": piece}, "done": False}) + "\n").encode())
            self.wfile.write((json.dumps({"message": {"content": "", "thinking": "hidden reasoning"}, "done": True}) + "\n").encode())
        else:
            self.wfile.write(json.dumps({"message": {"content": content}, "done": True}).encode())


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        CALLS.clear()
        STATE.update({"reply": "", "thinking_in_content": False, "fail_first": 0, "delay": 0.0,
                      "missing": set(), "models": ["qwen3.5:9b", "qwen3-embedding:0.6b"]})

    def system(self):
        return CALLS[-1]["messages"][0]["content"]


class VideoEnhanceTests(Base):
    def test_video_calls_model_with_video_instructions(self):
        STATE["reply"] = VIDEO_OUT
        out, ok = vg.enhance_prompt(ANIME_REQUEST, "anime", "qwen3.5:9b", mode="t2v", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, VIDEO_OUT)
        self.assertEqual(len(CALLS), 1)
        self.assertEqual(CALLS[0]["model"], "qwen3.5:9b")
        self.assertIs(CALLS[0]["think"], False)
        sysmsg = self.system()
        for word in ("video", "camera", "lighting", "English"):
            self.assertIn(word, sysmsg)
        self.assertIn(ANIME_REQUEST, CALLS[0]["messages"][1]["content"])
        self.assertIn("Anime", CALLS[0]["messages"][1]["content"])
        # Not the raw Russian text with hardcoded tags appended.
        self.assertNotIn(ANIME_TAGS, out)
        self.assertFalse(any("\u0400" <= ch <= "\u04ff" for ch in out))

    def test_video_strips_thinking(self):
        STATE["reply"] = VIDEO_OUT
        STATE["thinking_in_content"] = True
        out, ok = vg.enhance_prompt(ANIME_REQUEST, "anime", "qwen3.5:9b", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, VIDEO_OUT)

    def test_video_retries_transient_server_error(self):
        STATE["reply"] = VIDEO_OUT
        STATE["fail_first"] = 1
        out, ok = vg.enhance_prompt(ANIME_REQUEST, "anime", "qwen3.5:9b", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, VIDEO_OUT)
        self.assertEqual(len(CALLS), 2)

    def test_video_waits_longer_than_old_90s_timeout(self):
        self.assertGreaterEqual(pe.MEDIA_TIMEOUT, 300)
        import inspect
        self.assertIsNone(inspect.signature(vg.enhance_prompt).parameters["timeout"].default)

    def test_video_missing_model_falls_back_to_installed(self):
        STATE["reply"] = VIDEO_OUT
        STATE["missing"] = {"deleted-model:1b"}
        out, ok = vg.enhance_prompt(ANIME_REQUEST, "anime", "deleted-model:1b", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, VIDEO_OUT)
        self.assertEqual(CALLS[-1]["model"], "qwen3.5:9b")

    def test_video_offline_falls_back_to_original(self):
        out, ok = vg.enhance_prompt(ANIME_REQUEST, "anime", "qwen3.5:9b", ollama="http://127.0.0.1:1", timeout=2)
        self.assertEqual((out, ok), (ANIME_REQUEST, False))

    def test_video_cancel_while_waiting(self):
        STATE["reply"] = VIDEO_OUT
        STATE["delay"] = 1.0
        ev = threading.Event()
        threading.Timer(0.2, ev.set).start()
        with self.assertRaises(vg.VideoCancelled):
            vg.enhance_prompt(ANIME_REQUEST, "anime", "qwen3.5:9b", ollama=self.base, cancel=ev)


class MusicEnhanceTests(Base):
    def test_music_calls_model_with_music_instructions(self):
        STATE["reply"] = "<think>plan</think>" + MUSIC_OUT
        req = "сделай энергичный синтвейв трек"
        out, ok = mg.enhance_prompt(req, "synthwave", "qwen3.5:9b", mode="t2m", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, MUSIC_OUT)
        sysmsg = self.system()
        for word in ("music", "genre", "BPM", "instruments", "mood"):
            self.assertIn(word, sysmsg)
        self.assertIs(CALLS[0]["think"], False)

    def test_music_retries_transient_error(self):
        STATE["reply"] = MUSIC_OUT
        STATE["fail_first"] = 2
        out, ok = mg.enhance_prompt("грустная песня про дождь", "default", "qwen3.5:9b", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, MUSIC_OUT)


class ImageRefineTests(Base):
    def test_image_calls_model_with_image_instructions(self):
        STATE["reply"] = "Final prompt: " + IMAGE_OUT
        out, ok = ig.refine_prompt("сделай реалистичную картинку: я бегаю по Ангкор Ват", "qwen3.5:9b", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, IMAGE_OUT)
        sysmsg = self.system()
        for word in ("image", "lighting", "composition", "ENGLISH"):
            self.assertIn(word, sysmsg)
        self.assertIs(CALLS[0]["think"], False)

    def test_image_retries_transient_error(self):
        STATE["reply"] = IMAGE_OUT
        STATE["fail_first"] = 1
        out, ok = ig.refine_prompt("кот в космосе", "qwen3.5:9b", ollama=self.base)
        self.assertTrue(ok)
        self.assertEqual(out, IMAGE_OUT)


class ComposerAndEditWandTests(Base):
    def test_composer_wand_uses_model_and_keeps_language(self):
        STATE["reply"] = CHAT_OUT
        out = pe.enhance("план поездки в камбоджу", "qwen3.5:9b", base=self.base)
        self.assertEqual(out, CHAT_OUT)
        self.assertIn("SAME language", self.system())
        self.assertIs(CALLS[0]["think"], False)

    def test_composer_wand_strips_thinking(self):
        STATE["reply"] = CHAT_OUT
        STATE["thinking_in_content"] = True
        out = pe.enhance("план поездки в камбоджу", "qwen3.5:9b", base=self.base)
        self.assertEqual(out, CHAT_OUT)

    def test_inline_edit_wand_goes_through_same_enhancer(self):
        src = (ROOT / "src" / "app.py").read_text(encoding="utf-8")
        start = src.index("def enhanceEditPrompt")
        body = src[start:src.index("\n    def ", start + 10)]
        self.assertIn("pe.enhance(", body)
        start = src.index("def enhancePrompt")
        body = src[start:src.index("\n    def ", start + 10)]
        self.assertIn("pe.enhance(", body)

    def test_composer_timeout_allows_waiting_for_busy_ollama(self):
        import inspect
        self.assertGreaterEqual(inspect.signature(pe.enhance).parameters["timeout"].default, 300)


class SkillWiringTests(unittest.TestCase):
    def test_video_and_music_enhance_default_on(self):
        from plugins import video as pv, music as pm
        for plug in (pv.VideoPlugin, pm.MusicPlugin):
            f = next(f for f in plug.settings if f["key"] == "enhance")
            self.assertTrue(f["default"], plug.id)

    def test_jobs_call_model_enhancers(self):
        src = (ROOT / "src" / "app.py").read_text(encoding="utf-8")
        self.assertIn("vg.enhance_prompt(", src)
        self.assertIn("mg.enhance_prompt(", src)
        self.assertIn("ig.refine_prompt(", src)


if __name__ == "__main__":
    unittest.main()
