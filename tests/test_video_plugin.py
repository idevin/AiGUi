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
        self.assertEqual(set(vg.MODELS), {"ltx-2b", "wan-1.3b", "wan-vace-1.3b"})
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
            self.assertNotIn("WanImageToVideo", vg.workflow_classes(wf))
            self.assertEqual(wf["10"]["inputs"]["positive"], ["3", 0])
            self.assertEqual(wf["10"]["inputs"]["negative"], ["4", 0])
            if mode == "t2v":
                self.assertIn("EmptyHunyuanLatentVideo", vg.workflow_classes(wf))
                self.assertEqual(wf["10"]["inputs"]["latent_image"], ["5", 0])
            else:
                self.assertEqual(wf["10"]["inputs"]["latent_image"], ["6", 0])
            if mode == "v2v":
                self.assertEqual(wf["10"]["inputs"]["denoise"], 0.6)
        wf = vg.build_workflow("ltx-2b", "a cat", "pixel", 3, 7)
        self.assertIn("pixel art", wf["3"]["inputs"]["text"])

    def test_nodes_exist_in_comfyui(self):
        import urllib.request
        if os.environ.get("AIGUI_TEST_LIVE_COMFY") != "1":
            self.skipTest("live ComfyUI check is opt-in (AIGUI_TEST_LIVE_COMFY=1); tests stay off 127.0.0.1:8188")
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


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-chain-test-"))

    def clip(self, name, seconds, color=None, fps=24):
        p = self.dir / name
        src = f"color=c={color}:size=320x240:rate={fps}" if color else f"testsrc=size=320x240:rate={fps}"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src, "-t", str(seconds),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
        return p

    def test_duration_choices(self):
        self.assertEqual(vg.DURATIONS, ("2", "3", "5", "10", "15", "30"))
        choices = next(s for s in pv.VideoPlugin.settings if s["key"] == "duration")["choices"]
        self.assertEqual([c["label"] for c in choices], ["Match request (Auto)", "2 s", "3 s", "5 s", "10 s", "15 s", "30 s"])

    def test_plan_segments(self):
        self.assertEqual(vg.plan_segments(3), [3.0])
        self.assertEqual(vg.plan_segments(5), [5.0])
        self.assertEqual(vg.plan_segments(10), [5.0, 5.0])
        self.assertEqual(vg.plan_segments(15), [5.0, 5.0, 5.0])
        self.assertEqual(vg.plan_segments(30), [5.0] * 6)
        self.assertEqual(vg.plan_segments(12), [5.0, 5.0, 2.0])

    def test_parse_duration(self):
        self.assertEqual(pv.parse_duration("сделай видео 10 секунд про кота"), 10.0)
        self.assertEqual(pv.parse_duration("generate a 15s video of rain"), 15.0)
        self.assertEqual(pv.parse_duration("30 sec video"), 30.0)
        self.assertEqual(pv.parse_duration("video of a cat"), 0.0)
        self.assertEqual(pv.parse_duration("video 5 s and 10 s"), 0.0)

    def test_last_frame_extraction(self):
        clip = self.clip("c.mp4", 2)
        n = vg.frame_total(clip)
        self.assertEqual(n, 48)
        png = vg.extract_last_frame(clip, self.dir / "last.png")
        self.assertTrue(png.is_file() and png.stat().st_size > 0)
        ref = self.dir / "ref.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-vf", f"select=eq(n\\,{n - 1})",
                        "-frames:v", "1", str(ref)], check=True)
        self.assertEqual(png.read_bytes(), ref.read_bytes())

    def test_ltx_concat_drops_duplicate_first_frames(self):
        a = self.clip("a.mp4", 2, "red")
        b = self.clip("b.mp4", 2, "red")
        c = self.clip("c.mp4", 2, "red")
        out = vg.concat_drop_first([a, b, c], self.dir / "cat.mp4", 24)
        self.assertEqual(vg.frame_total(out), 48 * 3 - 2)

    def test_wan_xfade_stitch(self):
        a = self.clip("a.mp4", 5, "red", fps=16)
        b = self.clip("b.mp4", 5, "blue", fps=16)
        out = vg.xfade_segments([a, b], self.dir / "xf.mp4", 16, 0.3)
        self.assertAlmostEqual(vg.probe(out)["duration"], 9.7, delta=0.15)
        self.assertEqual(vg.stitch_segments("wan-1.3b", [a], self.dir / "one.mp4"), self.dir / "one.mp4")

    def _fake_one(self, calls, fail_on=None, cancel=None, cancel_on=None):
        def fake(prompt, dest, model_id, style, seconds, mode, image_path, video_path, strength, seed, base,
                 on_progress, cancel_):
            calls.append({"mode": mode, "image": image_path, "seed": seed, "seconds": seconds, "style": style})
            k = len(calls)
            if on_progress:
                on_progress(0.5, "Step 4 of 8")
            if cancel_on == k and cancel is not None:
                cancel.set()
                raise vg.VideoCancelled("cancelled")
            if fail_on == k:
                raise vg.VideoError("boom")
            fps = 24 if model_id == "ltx-2b" else 16
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                            f"testsrc=size=320x240:rate={fps}", "-t", str(seconds), "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", str(dest)], check=True)
            return Path(dest)
        return fake

    def _run(self, model, seconds, style="default", mode="t2v", image="", cancel=None, cancel_on=None, fail_on=None):
        calls, prog = [], []
        orig = vg._generate_one
        vg._generate_one = self._fake_one(calls, fail_on, cancel, cancel_on)
        try:
            res = vg.generate_chained("cat", self.dir / "out.mp4", model, style, seconds, mode, image, 0.6, 100,
                                      "http://x", lambda f, s: prog.append((f, s)), cancel)
        finally:
            vg._generate_one = orig
        return res, calls, prog

    def test_ltx_chain_uses_last_frame_i2v(self):
        res, calls, prog = self._run("ltx-2b", 15)
        self.assertEqual([c["mode"] for c in calls], ["t2v", "i2v", "i2v"])
        self.assertTrue(calls[1]["image"].endswith(".png"))
        self.assertEqual([c["seed"] for c in calls], [100, 101, 102])
        self.assertFalse(res["partial"])
        self.assertEqual(res["segments"], 3)
        self.assertAlmostEqual(res["duration"], 15.0, delta=0.2)
        self.assertTrue(any(s.startswith("Segment 2/3 · ") for _, s in prog))
        self.assertTrue(any(s == "Stitching 3 segments…" for _, s in prog))
        self.assertFalse(list(self.dir.glob("out_segments_*")))

    def test_ltx_chain_starts_from_attached_image(self):
        img = self.dir / "in.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:size=64x64", "-frames:v", "1",
                        str(img)], check=True)
        res, calls, _ = self._run("ltx-2b", 10, mode="i2v", image=str(img))
        self.assertEqual(calls[0]["mode"], "i2v")
        self.assertEqual(calls[0]["image"], str(img))
        self.assertEqual(calls[1]["mode"], "i2v")

    def test_wan_chain_xfade(self):
        res, calls, prog = self._run("wan-1.3b", 10)
        self.assertEqual([c["mode"] for c in calls], ["t2v", "t2v"])
        self.assertEqual([c["seed"] for c in calls], [100, 101])
        self.assertAlmostEqual(res["duration"], 9.7, delta=0.2)

    def test_pixel_style_applied_once_at_end(self):
        seen = []
        orig = vg.pixelate
        vg.pixelate = lambda src, dest, *a, **k: seen.append(str(src)) or dest
        try:
            self._run("ltx-2b", 10, style="pixel")
        finally:
            vg.pixelate = orig
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0].endswith("out.mp4"))

    def test_stop_during_first_segment(self):
        cancel = threading.Event()
        with self.assertRaises(vg.VideoCancelled):
            self._run("ltx-2b", 15, cancel=cancel, cancel_on=1)
        self.assertFalse((self.dir / "out.mp4").exists())
        self.assertFalse((self.dir / "out.partial.mp4").exists())
        self.assertFalse(list(self.dir.glob("out_segments_*")))

    def test_stop_after_first_segment_saves_partial(self):
        cancel = threading.Event()
        res, calls, _ = self._run("ltx-2b", 15, cancel=cancel, cancel_on=2)
        self.assertTrue(res["partial"])
        self.assertEqual(res["segments"], 1)
        self.assertTrue(res["path"].endswith("out.partial.mp4"))
        self.assertTrue(Path(res["path"]).is_file())
        self.assertAlmostEqual(res["duration"], 5.0, delta=0.2)
        self.assertFalse(list(self.dir.glob("out_segments_*")))

    def test_single_pass_unchanged_for_short(self):
        calls = []
        orig_one, orig_chain = vg._generate_one, vg.generate_chained
        orig_missing, orig_ping, orig_unload = vg.missing_files, vg.ig.ping, vg.ig.unload_ollama
        vg._generate_one = self._fake_one(calls)
        vg.generate_chained = lambda *a, **k: calls.append("chained")
        vg.missing_files = lambda m: []
        vg.ig.ping = lambda base: {"ok": True}
        vg.ig.unload_ollama = lambda: None
        try:
            res = vg.generate("cat", self.dir / "short.mp4", "ltx-2b", seconds=5, seed=1)
        finally:
            vg._generate_one, vg.generate_chained = orig_one, orig_chain
            vg.missing_files, vg.ig.ping, vg.ig.unload_ollama = orig_missing, orig_ping, orig_unload
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["seconds"], 5)
        self.assertTrue(Path(res["path"]).is_file())
