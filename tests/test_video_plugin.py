"""Video skill: model registry, downloads, routing, workflows, stop, ffmpeg edits."""
import json
import os
import subprocess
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

TMP = Path(tempfile.mkdtemp(prefix="aigui-video-test-"))
os.environ["AIGUI_COMFY_MODELS"] = str(TMP / "models")
os.environ["AIGUI_COMFY_INPUT"] = str(TMP / "input")

import video_gen as vg  # noqa: E402
from plugins import video as pv  # noqa: E402

PAYLOAD = os.urandom(3 * 1024 * 1024)
SEEN_RANGES = []


class RangeHandler(BaseHTTPRequestHandler):
    slow = 0.0

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/missing"):
            self.send_response(404); self.end_headers(); return
        rng = self.headers.get("Range")
        SEEN_RANGES.append(rng)
        start = 0
        if rng and rng.startswith("bytes="):
            start = int(rng[6:].split("-")[0])
        body = PAYLOAD[start:]
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(PAYLOAD) - 1}/{len(PAYLOAD)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            for i in range(0, len(body), 256 * 1024):
                self.wfile.write(body[i:i + 256 * 1024])
                self.wfile.flush()
                if RangeHandler.slow:
                    time.sleep(RangeHandler.slow)
        except (BrokenPipeError, ConnectionResetError):
            pass


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        vg.MODELS_DIR = TMP / f"models-{self._testMethodName}"
        self.files = [{"name": "a.safetensors", "dir": "checkpoints", "url": self.base + "/a", "size": len(PAYLOAD)},
                      {"name": "b.safetensors", "dir": "text_encoders", "url": self.base + "/b", "size": len(PAYLOAD)}]
        self._saved = vg.MODELS["ltx-2b"]["files"]
        vg.MODELS["ltx-2b"]["files"] = self.files
        SEEN_RANGES.clear()
        RangeHandler.slow = 0.0

    def tearDown(self):
        vg.MODELS["ltx-2b"]["files"] = self._saved

    def test_registry(self):
        self.assertEqual(set(vg.MODELS), {"ltx-2b", "wan-1.3b"})
        self.assertIn("i2v", vg.MODELS["ltx-2b"]["modes"])
        self.assertNotIn("i2v", vg.MODELS["wan-1.3b"]["modes"])
        for m in self._saved:
            self.assertTrue(m["url"].startswith("https://huggingface.co/"))

    def test_download_completes_with_progress(self):
        snaps = []
        d = vg.Downloader(on_change=snaps.append, chunk=128 * 1024)
        self.assertFalse(vg.model_ready("ltx-2b"))
        self.assertTrue(d.start("ltx-2b"))
        d.wait(30)
        self.assertEqual(d.snapshot()["state"], "done")
        self.assertTrue(vg.model_ready("ltx-2b"))
        for f in self.files:
            self.assertEqual(vg.file_path(f).read_bytes(), PAYLOAD)
            self.assertFalse(vg.file_path(f).with_name(f["name"] + ".part").exists())
        pcts = [s["percent"] for s in snaps]
        self.assertEqual(pcts, sorted(pcts))
        self.assertGreaterEqual(len(snaps), 2)
        self.assertEqual(snaps[-1]["percent"], 100)

    def test_resume_from_part(self):
        f = self.files[0]
        part = vg.file_path(f).with_name(f["name"] + ".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(PAYLOAD[:1024 * 1024])
        d = vg.Downloader()
        d.start("ltx-2b")
        d.wait(30)
        self.assertEqual(d.snapshot()["state"], "done")
        self.assertIn("bytes=1048576-", SEEN_RANGES)
        self.assertEqual(vg.file_path(f).read_bytes(), PAYLOAD)

    def test_cancel_keeps_part_and_resumes(self):
        RangeHandler.slow = 0.15
        d = vg.Downloader(chunk=256 * 1024)
        d.start("ltx-2b")
        time.sleep(0.6)
        d.cancel()
        d.wait(10)
        self.assertEqual(d.snapshot()["state"], "cancelled")
        self.assertFalse(vg.model_ready("ltx-2b"))
        parts = list(vg.MODELS_DIR.rglob("*.part"))
        self.assertTrue(parts and parts[0].stat().st_size > 0)
        RangeHandler.slow = 0.0
        SEEN_RANGES.clear()
        d.start("ltx-2b")
        d.wait(30)
        self.assertEqual(d.snapshot()["state"], "done")
        self.assertTrue(any(r for r in SEEN_RANGES))
        self.assertEqual(vg.file_path(self.files[0]).read_bytes(), PAYLOAD)

    def test_http_error(self):
        vg.MODELS["ltx-2b"]["files"] = [dict(self.files[0], url=self.base + "/missing")]
        d = vg.Downloader()
        d.start("ltx-2b")
        d.wait(10)
        snap = d.snapshot()
        self.assertEqual(snap["state"], "error")
        self.assertIn("404", snap["error"])

    def test_already_downloaded_is_noop(self):
        for f in self.files:
            p = vg.file_path(f); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
        d = vg.Downloader()
        self.assertFalse(d.start("ltx-2b"))
        self.assertEqual(d.snapshot()["state"], "done")


class RoutingTests(unittest.TestCase):
    def test_generation_requests(self):
        for t in ["generate video of a cat", "make a video of rain", "create video: sunset",
                  "Сгенерь тестовый ролик, макс продолжительность: Марио бежит", "сделай видео с котом",
                  "animate this image", "оживи картинку", "restyle video as anime", "/video a dog"]:
            self.assertTrue(pv.is_video_request(t), t)
        for t in ["what is a video codec?", "нарисуй кота", "переведи текст на английский", "hello"]:
            self.assertFalse(pv.is_video_request(t), t)

    def test_edit_requests_need_video(self):
        self.assertTrue(pv.is_video_request("trim video from 1 to 3 s", has_video=True))
        self.assertTrue(pv.is_video_request("добавь надпись \"Привет\"", has_video=True))
        self.assertFalse(pv.is_edit_request("trim video from 1 to 3 s", False))
        self.assertTrue(pv.is_video_request("make it pixel art", has_video=True))

    def test_prompt_and_style(self):
        self.assertEqual(pv.clean_prompt("generate video of a cat"), "a cat")
        self.assertEqual(pv.clean_prompt("Сгенерь тестовый ролик: Марио бежит"), "Марио бежит")
        self.assertEqual(pv.detect_style("pixel art mario"), "pixel")
        self.assertEqual(pv.detect_style("в стиле аниме"), "anime")
        self.assertEqual(pv.detect_style("2d cartoon"), "2d")
        self.assertEqual(pv.detect_style("a cat"), "")

    def test_parse_edit(self):
        self.assertEqual(vg.parse_edit("trim from 1 to 3 seconds"), [{"op": "trim", "start": 1.0, "end": 3.0}])
        self.assertEqual(vg.parse_edit("ускорь в 2 раза"), [{"op": "speed", "factor": 2.0}])
        self.assertEqual(vg.parse_edit("slow down"), [{"op": "speed", "factor": 0.5}])
        ops = vg.parse_edit('add text "Hello" at the top')
        self.assertEqual(ops, [{"op": "text", "text": "Hello", "position": "top"}])
        self.assertEqual(vg.parse_edit("put the logo top left"), [{"op": "overlay", "position": "top-left"}])
        self.assertEqual(vg.parse_edit("пиксель арт"), [{"op": "pixel"}])


class WorkflowTests(unittest.TestCase):
    def test_frame_counts(self):
        self.assertEqual([vg.frame_count("ltx-2b", s) for s in (2, 3, 5)], [49, 73, 121])
        self.assertEqual([vg.frame_count("wan-1.3b", s) for s in (2, 3, 5)], [33, 49, 81])

    def test_workflows(self):
        for mode in ("t2v", "i2v", "v2v"):
            wf = vg.build_workflow("ltx-2b", "a cat", "anime", 3, 7, mode, "img.png", "vid.mp4", 0.6)
            classes = vg.workflow_classes(wf)
            self.assertIn("SaveVideo", classes)
            self.assertIn("CreateVideo", classes)
            json.dumps(wf)
            if mode == "i2v":
                self.assertIn("LTXVImgToVideo", classes)
            if mode == "v2v":
                self.assertIn("LoadVideo", classes)
                self.assertIn("SplitSigmasDenoise", classes)
                self.assertEqual(wf["10"]["inputs"]["sigmas"], ["13", 1])
        for mode in ("t2v", "v2v"):
            wf = vg.build_workflow("wan-1.3b", "a cat", "pixel", 5, 7, mode, "", "vid.mp4", 0.6)
            self.assertIn("WanImageToVideo", vg.workflow_classes(wf))
            if mode == "v2v":
                self.assertEqual(wf["10"]["inputs"]["denoise"], 0.6)
        wf = vg.build_workflow("ltx-2b", "a cat", "pixel", 3, 7)
        self.assertIn("pixel art", wf["3"]["inputs"]["text"])

    def test_nodes_exist_in_comfyui(self):
        import urllib.request
        try:
            info = json.loads(urllib.request.urlopen("http://127.0.0.1:8188/object_info", timeout=5).read())
        except Exception:
            self.skipTest("ComfyUI not running")
        for mid, modes in (("ltx-2b", ("t2v", "i2v", "v2v")), ("wan-1.3b", ("t2v", "v2v"))):
            for mode in modes:
                wf = vg.build_workflow(mid, "x", "default", 3, 1, mode, "a.png", "b.mp4", 0.6)
                missing = [c for c in vg.workflow_classes(wf) if c not in info]
                self.assertEqual(missing, [], (mid, mode))


def make_clip(path, seconds=4, audio=True):
    args = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=24:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac", "-shortest"]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(args, check=True)


class FfmpegTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = TMP / "src.mp4"
        make_clip(cls.src)
        cls.logo = TMP / "logo.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1",
                        str(cls.logo)], check=True)

    def test_trim_speed_text_overlay_pixel(self):
        out = TMP / "edit.mp4"
        ops = [{"op": "trim", "start": 1, "end": 3}, {"op": "speed", "factor": 2.0},
               {"op": "text", "text": "Привет: мир", "position": "bottom"},
               {"op": "overlay", "position": "top-left"}, {"op": "pixel"}]
        vg.edit_video(self.src, out, ops, overlay_image=str(self.logo))
        info = vg.probe(out)
        self.assertAlmostEqual(info["duration"], 1.0, delta=0.25)
        self.assertEqual((info["width"], info["height"]), (318, 240))

    def test_retro_and_mute(self):
        out = TMP / "retro.mp4"
        vg.edit_video(self.src, out, [{"op": "retro", "mono": True}, {"op": "mute"}])
        self.assertFalse(vg._has_audio(out))
        self.assertAlmostEqual(vg.probe(out)["duration"], 4.0, delta=0.2)

    def test_pixelate_and_poster(self):
        out = TMP / "pix.mp4"
        out.write_bytes(self.src.read_bytes())
        vg.pixelate(out, out)
        self.assertTrue(out.stat().st_size > 0)
        p = vg.poster(self.src, TMP / "poster.jpg")
        self.assertTrue(p and p.exists())

    def test_overlay_without_image_errors(self):
        with self.assertRaises(vg.VideoError):
            vg.edit_video(self.src, TMP / "x.mp4", [{"op": "overlay"}])

    def test_cancel_edit(self):
        ev = threading.Event(); ev.set()
        with self.assertRaises(vg.VideoCancelled):
            vg.edit_video(self.src, TMP / "c.mp4", [{"op": "retro"}], cancel=ev)


class _ChatHandler(BaseHTTPRequestHandler):
    reply = "A red fox runs through a snowy forest, camera tracking shot, soft morning light."
    delay = 0.0

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        self.send_response(200); self.end_headers()
        words = self.reply.split(" ")
        try:
            for i, w in enumerate(words):
                if self.delay:
                    time.sleep(self.delay)
                self.wfile.write((json.dumps({"message": {"content": w + " "}, "done": i == len(words) - 1}) + "\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


class EnhanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _ChatHandler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_enhance(self):
        _ChatHandler.delay = 0.0
        text, ok = vg.enhance_prompt("лиса бежит по снежному лесу", "cinematic", "m", ollama=self.base)
        self.assertTrue(ok)
        self.assertTrue(text.startswith("A red fox"))

    def test_fallback_when_ollama_down(self):
        text, ok = vg.enhance_prompt("лиса бежит", "default", "m", ollama="http://127.0.0.1:9", timeout=2)
        self.assertEqual((text, ok), ("лиса бежит", False))

    def test_no_model_falls_back(self):
        self.assertEqual(vg.enhance_prompt("a cat", "default", ""), ("a cat", False))

    def test_cancel_during_enhance(self):
        _ChatHandler.delay = 0.3
        ev = threading.Event()
        threading.Timer(0.4, ev.set).start()
        t0 = time.monotonic()
        with self.assertRaises(vg.VideoCancelled):
            vg.enhance_prompt("a fox", "default", "m", ollama=self.base, cancel=ev)
        self.assertLess(time.monotonic() - t0, 3)
        _ChatHandler.delay = 0.0

    def test_setting_default_on(self):
        f = next(f for f in pv.VideoPlugin.settings if f["key"] == "enhance")
        self.assertTrue(f["default"])


if __name__ == "__main__":
    unittest.main()
