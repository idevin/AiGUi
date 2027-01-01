"""Unit tests for the Stems skill (Stem Fission separation + AI DSP mixing)."""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import dsp_executor as dsp  # noqa: E402
import stems_gen as sg  # noqa: E402
from plugins import stems as plug_stems  # noqa: E402


def _write_sine_wav(path: Path, freq: float, dur: float = 0.6, sr: int = 44100, amp: float = 0.25):
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
    sig = (amp * np.sin(2.0 * math.pi * freq * t)).astype(np.float32)
    stereo = np.stack([sig, sig], axis=1)
    dsp._encode(path, stereo, sr)
    return str(path)


class StemsTriggerTests(unittest.TestCase):
    def test_english_and_russian_triggers(self):
        self.assertTrue(plug_stems.is_stems_request("/stems", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("split this song into stems", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("extract vocals from this track", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("make karaoke version", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("раздели трек на стемы", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("убери вокал", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("сделай минус", has_audio=True))

    def test_typo_tolerant_triggers(self):
        self.assertTrue(plug_stems.is_stems_request("seperate voclas please", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("split into stmes", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("раздили на стеми", has_audio=True))
        self.assertTrue(plug_stems.is_stems_request("make karoke", has_audio=True))

    def test_non_triggers(self):
        self.assertFalse(plug_stems.is_stems_request("analyze bpm and key", has_audio=True))
        self.assertFalse(plug_stems.is_stems_request("describe what is in this audio", has_audio=True))
        self.assertFalse(plug_stems.is_stems_request("hello how are you", has_audio=False))

    def test_preset_override(self):
        self.assertEqual(plug_stems.detect_preset_override("make karaoke"), "vocals_inst")
        self.assertEqual(plug_stems.detect_preset_override("убери вокал"), "vocals_inst")
        self.assertEqual(plug_stems.detect_preset_override("only vocals acapella"), "vocals")
        self.assertEqual(plug_stems.detect_preset_override("только барабаны"), "drums")
        self.assertEqual(plug_stems.detect_preset_override("split into stems", "all"), "all")


class MixPlanValidationTests(unittest.TestCase):
    def test_clamps_out_of_range_values(self):
        raw = {
            "summary": "Aggressive test",
            "stems": {
                "vocals": {
                    "gain_db": 99.0,
                    "pan": -5.0,
                    "mute": False,
                    "eq": {"low_db": -50, "mid_db": 40, "high_db": 3.5, "hp_hz": 900},
                    "comp": {"threshold_db": -99, "ratio": 50, "attack_ms": 0.1, "release_ms": 9999},
                    "reverb": 2.5,
                },
                "bass": {"gain_db": -100.0, "pan": 3.0, "mute": True},
            },
            "master": {"target_lufs": 5.0, "limiter_db": 2.0},
        }
        plan = sg.validate_mix_plan(raw, ["vocals", "drums", "bass", "other"])
        v = plan["stems"]["vocals"]
        self.assertEqual(v["gain_db"], 12.0)
        self.assertEqual(v["pan"], -1.0)
        self.assertEqual(v["eq"]["low_db"], -12.0)
        self.assertEqual(v["eq"]["mid_db"], 12.0)
        self.assertEqual(v["eq"]["hp_hz"], 300.0)
        self.assertEqual(v["comp"]["ratio"], 8.0)
        self.assertEqual(v["reverb"], 0.65)
        self.assertEqual(plan["stems"]["bass"]["gain_db"], -24.0)
        self.assertTrue(plan["stems"]["bass"]["mute"])
        self.assertEqual(plan["stems"]["drums"]["gain_db"], 0.0)
        self.assertEqual(plan["master"]["target_lufs"], -6.0)
        self.assertEqual(plan["master"]["limiter_db"], -0.1)

    def test_strip_thinking_and_extract_json(self):
        fence = chr(96) * 3
        txt = f'<think>Let me analyze the stems...</think>\n{fence}json\n{{"summary": "Warm mix", "stems": {{}}}}\n{fence}'
        obj = sg.extract_json_object(txt)
        self.assertEqual(obj["summary"], "Warm mix")


class DspMixRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aigui-stems-test-"))
        self.stems = {
            "vocals": _write_sine_wav(self.tmp / "vocals.wav", 440.0),
            "drums":  _write_sine_wav(self.tmp / "drums.wav", 110.0),
            "bass":   _write_sine_wav(self.tmp / "bass.wav", 65.0),
            "other":  _write_sine_wav(self.tmp / "other.wav", 660.0),
        }

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_render_wav_and_flac_with_dsp(self):
        plan = {
            "summary": "Upfront vocals, panned other",
            "stems": {
                "vocals": {"gain_db": 3.0, "pan": 0.0, "eq": {"hp_hz": 90, "high_db": 2.0}, "comp": {"threshold_db": -18, "ratio": 3.0}, "reverb": 0.2},
                "drums":  {"gain_db": 0.0, "pan": 0.0},
                "bass":   {"gain_db": -2.0, "pan": 0.0},
                "other":  {"gain_db": -3.0, "pan": 0.4},
            },
            "master": {"target_lufs": -14.0, "limiter_db": -1.0},
        }
        res_wav = sg.render_mix(self.stems, plan, self.tmp / "mix.wav", fmt="wav")
        self.assertTrue(Path(res_wav["path"]).is_file())
        self.assertGreater(Path(res_wav["path"]).stat().st_size, 1000)
        self.assertLessEqual(res_wav["peak_db"], -0.8)

        res_flac = sg.render_mix(self.stems, plan, self.tmp / "mix.flac", fmt="flac")
        self.assertTrue(Path(res_flac["path"]).is_file())
        self.assertTrue(res_flac["path"].endswith(".flac"))

    def test_solo_and_mute_respected(self):
        plan = {
            "stems": {
                "vocals": {"solo": True, "gain_db": 0.0},
                "drums":  {"solo": False, "gain_db": 0.0},
                "bass":   {"mute": True},
                "other":  {"solo": False},
            },
        }
        res = sg.render_mix(self.stems, plan, self.tmp / "solo.wav", fmt="wav")
        self.assertTrue(Path(res["path"]).is_file())

        all_muted = {"stems": {k: {"mute": True} for k in self.stems}}
        with self.assertRaises(sg.StemsError):
            sg.render_mix(self.stems, all_muted, self.tmp / "empty.wav", fmt="wav")


class StemLoudnessTests(unittest.TestCase):
    def setUp(self):
        from scipy.io import wavfile
        self.wavfile = wavfile
        self.tmp = Path(tempfile.mkdtemp(prefix="aigui-stems-lufs-"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _float_wav(self, name, data, sr=44100):
        path = self.tmp / name
        self.wavfile.write(str(path), sr, np.asarray(data, dtype=np.float32))
        # Confirm the fixture is a real IEEE float WAV.
        self.assertEqual(self.wavfile.read(str(path))[1].dtype, np.dtype("float32"))
        return path

    def test_float32_stereo_and_mono_loudness(self):
        sr = 44100
        tone = 0.1 * np.sin(2 * math.pi * 1000 * np.arange(sr * 2) / sr)
        stereo = self._float_wav("stereo.wav", np.stack([tone, tone], axis=1), sr)
        # ITU-R BS.1770: a 1 kHz sine at -20 dBFS peak is about -20 LUFS in stereo
        # and 3 dB lower in mono.
        peaks, lufs, peak, dur = sg.compute_peaks(stereo)
        self.assertAlmostEqual(lufs, -20.0, delta=0.5)
        self.assertAlmostEqual(peak, -20.0, delta=0.1)
        self.assertAlmostEqual(dur, 2.0, delta=0.01)
        self.assertAlmostEqual(max(peaks), 1.0, delta=0.001)

        mono = self._float_wav("mono.wav", tone, sr)
        self.assertAlmostEqual(sg.compute_peaks(mono)[1], -23.0, delta=0.5)

        quieter = self._float_wav("quieter.wav", np.stack([tone, -tone], axis=1) * 0.1, sr)
        qpeaks, qlufs, _, _ = sg.compute_peaks(quieter)
        self.assertAlmostEqual(qlufs, -40.0, delta=0.5)
        self.assertAlmostEqual(max(qpeaks), 1.0, delta=0.001)

        metrics = sg._compact_stem_metrics(stereo)
        self.assertAlmostEqual(metrics["lufs"], -20.0, delta=0.5)
        self.assertFalse(metrics["silent"])
        self.assertIn("mid_pct", metrics["spectrum"])
        self.assertIsNotNone(metrics["rms_db"])
        self.assertIsNotNone(metrics["crest_db"])

    def test_short_and_silent_float32_stems(self):
        sr = 48000
        tone = 0.1 * np.sin(2 * math.pi * 1000 * np.arange(int(sr * 0.25)) / sr)
        short = self._float_wav("short.wav", np.stack([tone, tone], axis=1), sr)
        self.assertAlmostEqual(sg.compute_peaks(short)[1], -20.0, delta=1.0)

        silent = self._float_wav("silent.wav", np.zeros((sr, 2)), sr)
        peaks, lufs, _, _ = sg.compute_peaks(silent)
        self.assertIsNone(lufs)
        self.assertEqual(peaks, [0.0] * 64)

        noise = np.full((sr, 2), 0.0002, dtype=np.float32)
        residual = self._float_wav("residual.wav", noise, sr)
        peaks, lufs, _, _ = sg.compute_peaks(residual)
        self.assertIsNone(lufs)
        self.assertEqual(peaks, [0.0] * 64)
        self.assertTrue(sg._compact_stem_metrics(residual)["silent"])


class StemsPackagingTests(unittest.TestCase):
    def test_install_includes_stems_modules_and_icon(self):
        makefile = (ROOT / "Makefile").read_text().split()
        for f in ("src/stems_gen.py", "src/stems_worker.py", "data/icons/skill-stems.svg"):
            self.assertIn(f, makefile)


class MockedWorkerSeparationTests(unittest.TestCase):
    def test_separate_audio_mocked_worker_and_large_frees_vram(self):
        with tempfile.TemporaryDirectory(prefix="aigui-stems-mock-") as td:
            td = Path(td)
            inp = _write_sine_wav(td / "song.wav", 330.0)
            out_dir = td / "out"

            def fake_popen(cmd, **kwargs):
                # Write fake stem wavs into out_dir
                out_dir.mkdir(parents=True, exist_ok=True)
                stems_written = {}
                raw_wav = Path(inp).read_bytes()
                for s in ("vocals", "drums", "bass", "other"):
                    dst = out_dir / f"{s}.wav"
                    dst.write_bytes(raw_wav)
                    stems_written[s] = str(dst)
                lines = [
                    json.dumps({"type": "progress", "frac": 0.3, "stage": "Separating..."}) + "\n",
                    json.dumps({"type": "done", "stems": stems_written, "elapsed_s": 1.25, "vram_peak_mb": 3900.0, "device": "cuda"}) + "\n",
                ]
                proc = mock.MagicMock()
                proc.stdout = iter(lines)
                proc.stderr = mock.MagicMock(read=lambda: "")
                proc.returncode = 0
                proc.poll.return_value = 0
                proc.wait.return_value = 0
                return proc

            progress_events = []
            with mock.patch.object(sg, "runtime_status", return_value=(True, "Ready")), \
                 mock.patch.object(sg, "model_ready", return_value=True), \
                 mock.patch.object(sg, "find_worker_python", return_value=sys.executable), \
                 mock.patch.object(sg, "_prepare_wav", side_effect=lambda src, dst, cancel=None: Path(dst).write_bytes(Path(src).read_bytes())), \
                 mock.patch.object(sg, "free_vram") as mock_free, \
                 mock.patch("subprocess.Popen", side_effect=fake_popen):
                res = sg.separate_audio(
                    inp, out_dir, model="v1-Large", quality="medium",
                    on_progress=lambda f, s: progress_events.append((f, s)),
                )
            mock_free.assert_called_once()
            self.assertEqual(len(res["stems"]), 4)
            self.assertEqual([s["name"] for s in res["stems"]], ["vocals", "drums", "bass", "other"])
            self.assertTrue(all(len(s["peaks"]) == 64 for s in res["stems"]))
            self.assertTrue(any(s == "Separating..." for _, s in progress_events))

    def test_cancel_cleans_up_output_dir(self):
        with tempfile.TemporaryDirectory(prefix="aigui-stems-cancel-") as td:
            td = Path(td)
            inp = _write_sine_wav(td / "song.wav", 330.0)
            out_dir = td / "out"
            cancel = threading.Event()
            cancel.set()
            with mock.patch.object(sg, "runtime_status", return_value=(True, "Ready")), \
                 mock.patch.object(sg, "model_ready", return_value=True):
                with self.assertRaises(sg.StemsCancelled):
                    sg.separate_audio(inp, out_dir, cancel=cancel)
            self.assertFalse(out_dir.exists())


if __name__ == "__main__":
    unittest.main()
