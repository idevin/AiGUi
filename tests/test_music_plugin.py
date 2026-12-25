"""Music skill: model catalog, workflows, music prompt enhancement, intent / DSP parsing, downloader."""
import json
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import music_gen as mg  # noqa: E402
from plugins import music as pm  # noqa: E402


class CatalogTests(unittest.TestCase):
    def test_models(self):
        self.assertEqual(mg.DEFAULT_MODEL, "ace15")
        self.assertEqual(set(mg.MODELS), {"ace15", "ace1", "sao"})
        for m in mg.MODELS.values():
            self.assertIn("remix", m["modes"])
            self.assertIn("t2m", m["modes"])
            for f in m["files"]:
                self.assertTrue(f["url"].startswith("https://huggingface.co/"))
                self.assertGreater(f["size"], 0)
        self.assertEqual(mg.model_info("nope")["id"], "ace15")

    def test_sizes_fit_disk(self):
        self.assertLess(mg.model_size("ace15"), 7 * 1024 ** 3)
        self.assertEqual(mg.fmt_mb(4787825604), "4.46 GB")

    def test_plugin_settings(self):
        keys = [s["key"] for s in pm.MusicPlugin.settings]
        self.assertEqual(keys, ["model", "strength", "duration", "format", "enhance"])
        self.assertNotIn("style", keys)
        enh = next(s for s in pm.MusicPlugin.settings if s["key"] == "enhance")
        self.assertTrue(enh["default"])
        self.assertFalse(pm.MusicPlugin.default_enabled)


    def test_stale_style_setting_is_ignored(self):
        plugin = pm.MusicPlugin(None, {"style": "synthwave"})
        self.assertIsNone(plugin.get("style"))
        src = (Path(__file__).resolve().parent.parent / "src" / "app.py").read_text(encoding="utf-8")
        start = src.index("def _maybe_music_turn")
        body = src[start:src.index("\n    def ", start + 10)]
        self.assertNotIn('p.get("style")', body)
        self.assertIn('style = plug_music.detect_style(text) or "default"', body)


class WorkflowTests(unittest.TestCase):
    def classes(self, wf):
        return mg.workflow_classes(wf)

    def test_ace15_remix(self):
        wf = mg.build_workflow("ace15", "synthwave", "", 30, 1, "mp3", "in.wav", 0.75)
        c = self.classes(wf)
        for n in ("LoadAudio", "VAEEncodeAudio", "KSampler", "VAEDecodeAudio", "SaveAudioMP3",
                  "TextEncodeAceStepAudio1.5", "CLIPLoader"):
            self.assertIn(n, c)
        self.assertEqual(wf["9"]["inputs"]["denoise"], 0.75)
        self.assertEqual(wf["2"]["inputs"]["type"], "ace")

    def test_ace15_t2m_wav(self):
        wf = mg.build_workflow("ace15", "lo-fi", "", 45, 1, "wav")
        c = self.classes(wf)
        self.assertIn("EmptyAceStep1.5LatentAudio", c)
        self.assertNotIn("LoadAudio", c)
        self.assertEqual(wf["8"]["inputs"]["seconds"], 45.0)
        self.assertEqual(wf["9"]["inputs"]["denoise"], 1.0)
        self.assertEqual(wf["11"]["class_type"], "SaveAudio")

    def test_ace1_and_sao(self):
        wf = mg.build_workflow("ace1", "rock", "la la", 30, 1, "mp3", "in.wav", 0.35)
        self.assertIn("TextEncodeAceStepAudio", self.classes(wf))
        self.assertEqual(wf["9"]["inputs"]["denoise"], 0.35)
        wf = mg.build_workflow("sao", "ambient", "", 60, 1, "mp3")
        self.assertIn("ConditioningStableAudio", self.classes(wf))
        self.assertEqual(wf["8"]["inputs"]["seconds"], 47.0)

    def test_style_prompt(self):
        self.assertIn("synthwave", mg.style_prompt("remix", "synthwave"))
        self.assertEqual(mg.style_prompt("piano", "default"), "piano")


class Chat(BaseHTTPRequestHandler):
    reply = "synthwave, retrowave, 100 bpm, nostalgic, analog synthesizers, gated reverb drums, pulsing synth bass, instrumental, no vocals, warm 80s mix"
    delay = 0.0
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        Chat.seen.append(json.loads(self.rfile.read(n) or b"{}"))
        self.send_response(200)
        self.end_headers()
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


class EnhanceTests(unittest.TestCase):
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
        Chat.seen = []

    def test_system_is_music_specific(self):
        s = mg.ENHANCE_SYSTEM
        for w in ("ACE-Step", "genre", "BPM", "mood", "instruments", "vocal", "ENGLISH"):
            self.assertIn(w, s)

    def test_russian_remix(self):
        out, ok = mg.enhance_prompt("этого трека в стиле синтвейв", "synthwave", "m", mode="remix", ollama=self.base)
        self.assertTrue(ok)
        self.assertIn("synthwave", out)
        user = Chat.seen[-1]["messages"][1]["content"]
        self.assertIn("remix", user)
        self.assertIn("Synthwave", user)

    def test_english_t2m(self):
        out, ok = mg.enhance_prompt("a song about rain", "lofi", "m", mode="t2m", ollama=self.base)
        self.assertTrue(ok)
        self.assertIn("text-to-music", Chat.seen[-1]["messages"][1]["content"])

    def test_fallback_offline(self):
        out, ok = mg.enhance_prompt("ремикс в стиле рок", "rock", "m", ollama="http://127.0.0.1:9", timeout=2)
        self.assertEqual((out, ok), ("ремикс в стиле рок", False))

    def test_no_model(self):
        self.assertEqual(mg.enhance_prompt("x y z", model=""), ("x y z", False))

    def test_cancel(self):
        Chat.delay = 0.3
        ev = threading.Event()
        threading.Timer(0.4, ev.set).start()
        with self.assertRaises(mg.MusicCancelled):
            mg.enhance_prompt("remix", "default", "m", ollama=self.base, cancel=ev)


class IntentTests(unittest.TestCase):
    def test_remix_requests(self):
        for t in ("сделай ремикс этого трека в стиле синтвейв", "remix this track as drum and bass",
                  "переделай этот трек в рок", "make a cover of this song"):
            self.assertTrue(pm.is_music_request(t, True), t)

    def test_generation_requests(self):
        for t in ("сгенерируй музыку в стиле lo-fi", "generate a song about rain", "/music epic orchestral"):
            self.assertTrue(pm.is_music_request(t, False), t)

    def test_analysis_not_captured(self):
        for t in ("проанализируй этот трек", "what is the bpm of this track", "опиши эту песню",
                  "analyze this audio", "расшифруй эту запись"):
            self.assertFalse(pm.is_music_request(t, True), t)
        self.assertFalse(pm.is_music_request("переведи песню", False))
        self.assertFalse(pm.is_music_request("привет", False))

    def test_styles(self):
        self.assertEqual(pm.detect_style("в стиле синтвейв"), "synthwave")
        self.assertEqual(pm.detect_style("drum & bass remix"), "dnb")
        self.assertEqual(pm.detect_style("8-битный чиптюн"), "chiptune")
        self.assertEqual(pm.detect_style("hello"), "")

    def test_effects_parsing(self):
        self.assertEqual(mg.parse_effects("slowed + reverb"), [{"op": "slowed_reverb"}])
        self.assertEqual(mg.parse_effects("сделай slowed reverb"), [{"op": "slowed_reverb"}])
        self.assertEqual(mg.parse_effects("nightcore"), [{"op": "nightcore"}])
        self.assertEqual(mg.parse_effects("speed up 1.5x"), [{"op": "tempo", "factor": 1.5}])
        self.assertEqual(mg.parse_effects("ускорь в 2 раза"), [{"op": "tempo", "factor": 2.0}])
        self.assertEqual(mg.parse_effects("замедли в 2 раза"), [{"op": "tempo", "factor": 0.5}])
        self.assertEqual(mg.parse_effects("pitch +2 semitones"), [{"op": "pitch", "semitones": 2}])
        self.assertEqual(mg.parse_effects("понизь тон на 3 полутона"), [{"op": "pitch", "semitones": -3}])
        self.assertEqual(mg.parse_effects("vinyl effect"), [{"op": "vinyl"}])
        self.assertEqual(mg.parse_effects("radio filter"), [{"op": "radio"}])
        self.assertEqual(mg.parse_effects("обрежь с 0:10 до 0:30"), [{"op": "trim", "start": 10.0, "end": 30.0}])
        self.assertEqual(mg.parse_effects("trim from 5 to 12 s"), [{"op": "trim", "start": 5.0, "end": 12.0}])
        self.assertEqual(mg.parse_effects("fade out 3 s"), [{"op": "fade_out", "seconds": 3.0}])
        self.assertEqual(mg.parse_effects("fade in 2 seconds"), [{"op": "fade_in", "seconds": 2.0}])
        self.assertEqual(mg.parse_effects("normalize loudness"), [{"op": "normalize"}])
        self.assertEqual(mg.parse_effects("нормализуй громкость"), [{"op": "normalize"}])
        self.assertEqual(mg.parse_effects("what is this"), [])
        self.assertTrue(pm.is_effect_request("slowed + reverb", True))
        self.assertFalse(pm.is_effect_request("slowed + reverb", False))


class DspRunTests(unittest.TestCase):
    def test_apply_effects(self):
        import subprocess, tempfile
        d = Path(tempfile.mkdtemp(prefix="aigui-music-test-"))
        src = d / "tone.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                        "-ac", "2", str(src)], check=True)
        for text, fmt in (("slowed + reverb", "mp3"), ("nightcore", "wav"), ("vinyl", "mp3"),
                          ("trim from 1 to 3 s, fade out 1 s, normalize loudness", "wav")):
            ops = mg.parse_effects(text)
            res = mg.apply_effects(src, d / f"out_{fmt}.{fmt}", ops, fmt=fmt)
            self.assertTrue(Path(res["path"]).is_file(), text)
            self.assertGreater(res["duration"], 0.5, text)
        res = mg.apply_effects(src, d / "trim.wav", mg.parse_effects("trim from 1 to 3 s"), fmt="wav")
        self.assertAlmostEqual(res["duration"], 2.0, delta=0.2)


class FileServer(BaseHTTPRequestHandler):
    data = bytes(range(256)) * 4096  # 1 MiB
    ranges = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        rng = self.headers.get("Range")
        start = 0
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
            FileServer.ranges.append(start)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(self.data) - 1}/{len(self.data)}")
        else:
            self.send_response(200)
        body = self.data[start:]
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        for i in range(0, len(body), 65536):
            self.wfile.write(body[i:i + 65536])
            time.sleep(0.01)


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FileServer)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/m.safetensors"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-music-dl-"))
        self.old = mg.MODELS_DIR
        mg.MODELS_DIR = self.dir
        self.old_files = mg.MODELS["ace1"]["files"]
        mg.MODELS["ace1"]["files"] = [{"name": "m.safetensors", "dir": "checkpoints", "url": self.url,
                                       "size": len(FileServer.data)}]

    def tearDown(self):
        mg.MODELS_DIR = self.old
        mg.MODELS["ace1"]["files"] = self.old_files

    def test_download_and_resume(self):
        part = self.dir / "checkpoints" / "m.safetensors.part"
        part.parent.mkdir(parents=True)
        part.write_bytes(FileServer.data[:100000])
        FileServer.ranges = []
        snaps = []
        dl = mg.Downloader(on_change=snaps.append, chunk=65536)
        self.assertTrue(dl.start("ace1"))
        dl.wait(30)
        self.assertEqual(dl.state, "done")
        self.assertEqual(FileServer.ranges, [100000])
        self.assertEqual((self.dir / "checkpoints" / "m.safetensors").read_bytes(), FileServer.data)
        self.assertTrue(mg.model_ready("ace1"))

    def test_cancel(self):
        dl = mg.Downloader(chunk=65536)
        dl.start("ace1")
        time.sleep(0.05)
        dl.cancel()
        dl.wait(10)
        self.assertIn(dl.state, ("cancelled", "done"))
        if dl.state == "cancelled":
            self.assertFalse((self.dir / "checkpoints" / "m.safetensors").exists())
            self.assertTrue((self.dir / "checkpoints" / "m.safetensors.part").exists())


if __name__ == "__main__":
    unittest.main()
