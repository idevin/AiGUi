"""Progress reporting, GPU recovery, error reporting and automatic mixing for Stems."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import test_stems_lifecycle as lifecycle
from plugins import stems as plug_stems

sg = lifecycle.sg
import stems_worker


class FakeTensor:
    def __init__(self, n):
        self.shape = (2, n)


globals()["CHUNK_LENGTH"] = 800


class FakeSeparator:
    extend_edges = True
    overlap = 4

    def separate(self, waveform, sr):
        return self._separate_song(waveform)

    def _separate_song(self, mixture):
        samples = mixture.shape[-1]
        for start in range(0, 600 + samples, 200):
            self._separate_chunk(start)
        return {"vocals": mixture}

    def _separate_chunk(self, start):
        return start


class WorkerProgressTests(unittest.TestCase):
    def test_reports_each_chunk_and_restores_separator(self):
        sep = FakeSeparator()
        events = []
        with mock.patch.object(stems_worker, "_emit", side_effect=events.append):
            audio = FakeTensor(1000)
            result = stems_worker._separate_with_progress(sep, audio, 100, "Separating", 0.30, 0.72)
        self.assertIs(result["vocals"], audio)
        final = events[-1]
        self.assertEqual(final["frac"], 0.72)
        self.assertIn("chunk 8/8 (100%)", final["stage"])
        self.assertTrue(any("left" in e["stage"] for e in events))
        values = [e["frac"] for e in events]
        self.assertEqual(values, sorted(values))
        self.assertNotIn("_separate_chunk", vars(sep))
        self.assertNotIn("_separate_song", vars(sep))


class RecoveryTests(unittest.TestCase):
    run_worker = lifecycle.StemsWorkerProcessTests.run_worker

    def test_unexpected_worker_termination_is_an_error(self):
        codes = [
            "import os, signal; os.kill(os.getpid(), signal.SIGKILL)",
            "import os, signal; os.kill(os.getpid(), signal.SIGSEGV)",
            "print(" + repr(json.dumps({"type": "error", "cancelled": True, "error": "Cancelled by user"})) + ")",
        ]
        for code in codes:
            with self.subTest(code=code):
                result = self.run_worker(code)
                self.assertIsInstance(result.get("error"), sg.StemsError)
                self.assertNotIsInstance(result.get("error"), sg.StemsCancelled)
                self.assertTrue(str(result["error"]))

    def test_oom_retries_selected_model_then_explains_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            for failures, expected_models in (
                (1, ["v1-Large", "v1-Large"]),
                (2, ["v1-Large", "v1-Large", "v1-Small"]),
                (3, ["v1-Large", "v1-Large", "v1-Small", "v1-Small"]),
            ):
                calls = []

                def once(src, out, **kw):
                    calls.append((kw["model"], kw.get("device", "")))
                    if len(calls) <= failures:
                        raise sg.StemsOOM("GPU ran out of memory")
                    return {"model": kw["model"], "stems": [{"name": "vocals"}]}

                with self.subTest(failures=failures), \
                     mock.patch.object(sg, "_separate_audio_once", side_effect=once), \
                     mock.patch.object(sg, "model_ready", return_value=True):
                    res = sg.separate_audio("in.wav", Path(td) / "out", model="v1-Large", quality="highest")
                    self.assertEqual([c[0] for c in calls], expected_models)
                    self.assertTrue(res["notice"])
                    if failures == 3:
                        self.assertEqual(calls[-1][1], "cpu")

    def test_cancel_and_regular_errors_are_not_retried(self):
        for error in (sg.StemsCancelled("cancelled"), sg.StemsError("bad audio")):
            with self.subTest(error=error), mock.patch.object(sg, "_separate_audio_once", side_effect=error) as run:
                with self.assertRaises(type(error)):
                    sg.separate_audio("in.wav", "out", model="v1-Large")
                self.assertEqual(run.call_count, 1)

    def test_oom_event_from_worker_triggers_retry(self):
        code = "print(" + repr(json.dumps({"type": "error", "oom": True, "error": "CUDA out of memory"})) + "); raise SystemExit(2)"
        with mock.patch.object(sg, "_wait_for_vram"):
            result = self.run_worker(code)
        self.assertIsInstance(result.get("error"), sg.StemsError)
        self.assertIn("CPU fallback", str(result["error"]))


class AutoMixTests(unittest.TestCase):
    setUpClass = classmethod(lambda cls: lifecycle.StemsLifecycleTests.setUpClass.__func__(cls))
    setUp = lifecycle.StemsLifecycleTests.setUp
    cleanup_job = lifecycle.StemsLifecycleTests.cleanup_job
    send = lifecycle.StemsLifecycleTests.send
    card = lifecycle.StemsLifecycleTests.card

    def test_uploaded_track_stems_then_ai_mix(self):
        for text in (
            "file allready uploaded, make stems from it and mixes for each stem",
            "разбей на стемы и из стемов сделай микс",
        ):
            with self.subTest(text=text), mock.patch.object(self.b, "_start_stems_mix") as mix:
                self.mode = "done"
                self.b._stems_jobs = {}
                uid = self.send(text)
                lifecycle.pump(lambda: mix.called)
                mix.assert_called_once()
                self.assertFalse(mix.call_args.kwargs["remix"])
                self.assertTrue(mix.call_args.kwargs["auto_mix"])
                self.assertIn(text, mix.call_args.kwargs["instruction"])
                self.assertTrue(self.card(uid)["stems"])

    def test_plain_or_negated_mix_only_separates(self):
        for text in ("split into stems", "split into stems without mixing", "раздели на стемы без микса"):
            with self.subTest(text=text), mock.patch.object(self.b, "_start_stems_mix") as mix:
                self.mode = "done"
                uid = self.send(text)
                lifecycle.pump(lambda: self.card(uid)["state"] == "done")
                self.assertEqual(self.card(uid)["state"], "done")
                mix.assert_not_called()

    def test_unexpected_cancellation_shows_error_and_user_stop_remains_stopped(self):
        with mock.patch.object(sg, "separate_audio", side_effect=sg.StemsCancelled("cancelled")):
            uid = self.send()
            lifecycle.pump(lambda: self.card(uid)["state"] in ("error", "stopped"))
            self.assertEqual(self.card(uid)["state"], "error")
            self.assertIn("unexpectedly", self.card(uid)["error"])
        self.mode = "block"
        uid = self.send()
        self.assertTrue(self.entered.wait(2))
        self.b.stopStems(uid)
        self.assertEqual(self.card(uid)["state"], "stopped")
        self.assertEqual(self.card(uid)["error"], "")


class MixIntentTests(unittest.TestCase):
    def test_fallback_plan_processes_each_stem(self):
        plan = plug_stems.default_ai_mix_plan(["vocals", "drums", "bass", "other"])
        self.assertEqual(set(plan["stems"]), {"vocals", "drums", "bass", "other"})
        self.assertFalse(any(s["mute"] for s in plan["stems"].values()))
