"""ComfyUI interrupt isolation, execution_interrupted reporting, and Wan t2v denoise."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import image_gen as ig  # noqa: E402
import music_gen as mg  # noqa: E402
import video_gen as vg  # noqa: E402

DEAD = "http://127.0.0.1:1"
LIVE = "http://127.0.0.1:8188"
INTERRUPTED = [["execution_start", {"prompt_id": "p"}],
               ["execution_interrupted", {"prompt_id": "p", "node_id": "10", "node_type": "KSampler",
                                          "executed": []}]]


def _history(messages):
    return {"p": {"status": {"status_str": "error", "completed": False, "messages": messages}, "outputs": {}}}


class LateCancel:
    """Cancel flag that is not set at the top of the wait loop but is set once history is read."""

    def __init__(self):
        self.history_read = False

    def is_set(self):
        return self.history_read


def _clean_env():
    return {k: v for k, v in os.environ.items() if k not in ("OLLAMA_KDE_COMFY_URL", "AIGUI_TEST_LIVE_COMFY")}


def _probe(args, env):
    code = "import sys; sys.path.insert(0, %r); import image_gen as ig, video_gen as vg, music_gen as mg; " \
           "print(ig.DEFAULT_URL, vg.COMFY_URL, mg.COMFY_URL)" % str(ROOT / "src")
    r = subprocess.run([sys.executable] + args + [code], capture_output=True, text=True, env=env, timeout=60)
    return r.returncode, r.stdout.strip(), r.stderr


class IsolationTests(unittest.TestCase):
    def test_default_url_is_not_live_comfy(self):
        self.assertNotEqual(os.environ.get("AIGUI_TEST_LIVE_COMFY"), "1")
        for url in (ig.DEFAULT_URL, vg.COMFY_URL, mg.COMFY_URL):
            self.assertNotIn(":8188", url, url)
            self.assertEqual(url, DEAD)

    def test_interrupt_does_not_target_live_comfy(self):
        seen = []
        with mock.patch.object(ig, "_http_json", side_effect=lambda m, u, *a, **k: seen.append((m, u))):
            ig.interrupt()
        self.assertEqual(seen, [("POST", DEAD + "/interrupt")])

    def test_discover_and_module_runs_are_isolated(self):
        runs = (("tests.test_comfy_interrupt_and_wan_denoise", ["-m", "unittest", "tests.test_comfy_interrupt_and_wan_denoise.WanDenoiseTests"]),
                ("discover -s tests", ["-m", "unittest", "discover", "-s", "tests",
                                       "-p", "test_comfy_interrupt_and_wan_denoise.py"]),
                ("discover from root", ["-m", "unittest", "discover", "-s", ".",
                                        "-p", "test_comfy_interrupt_and_wan_denoise.py"]))
        if os.environ.get("AIGUI_COMFY_URL_CHILD") == "1":
            self.skipTest("child run")
        for label, args in runs:
            with self.subTest(run=label):
                env = dict(_clean_env(), AIGUI_PRINT_COMFY_URL="1", AIGUI_COMFY_URL_CHILD="1")
                r = subprocess.run([sys.executable] + args, capture_output=True, text=True, env=env,
                                   cwd=str(ROOT), timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("URL " + DEAD, r.stderr)
                self.assertNotIn(LIVE, r.stderr)

    def test_test_script_run_by_path_is_isolated(self):
        if os.environ.get("AIGUI_COMFY_URL_CHILD") == "1":
            self.skipTest("child run")
        env = _clean_env()
        script = ROOT / "tests" / "test_video_triggers.py"
        code = ("import sys, runpy\n"
                "sys.argv = [%r]\n"
                "import unittest\n"
                "sys.path.insert(0, %r)\n"
                "import image_gen\n"
                "print('URL', image_gen.DEFAULT_URL)\n") % (str(script), str(ROOT / "src"))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("URL " + DEAD, r.stdout)

    def test_normal_app_keeps_live_default(self):
        rc, out, err = _probe(["-c"], _clean_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, " ".join([LIVE] * 3))


class StatusErrorTests(unittest.TestCase):
    def test_interrupted_list_form(self):
        msg = ig._format_status_error(INTERRUPTED)
        self.assertIn("ComfyUI job was interrupted", msg)
        self.assertIn("KSampler", msg)

    def test_interrupted_dict_form_without_node(self):
        self.assertEqual(ig._format_status_error([{"type": "execution_interrupted", "data": {}}]),
                         "ComfyUI job was interrupted")

    def test_execution_error_still_reported(self):
        msgs = [["execution_error", {"exception_message": "CUDA out of memory"}]]
        self.assertEqual(ig._format_status_error(msgs), "CUDA out of memory")
        self.assertFalse(ig.status_interrupted(msgs))
        self.assertTrue(ig.status_interrupted(INTERRUPTED))


class WaitLoopTests(unittest.TestCase):
    LOOPS = None

    def setUp(self):
        self.loops = [
            ("video", lambda cancel: vg._wait_video(DEAD, "p", "c", 25, None, cancel, timeout=5),
             vg.VideoError, vg.VideoCancelled),
            ("music", lambda cancel: mg._wait_audio(DEAD, "p", "c", 25, None, cancel, timeout=5),
             mg.MusicError, mg.MusicCancelled),
            ("image", lambda cancel: ig._wait_history(DEAD, "p", "c", 4, None, cancel),
             ig.ComfyError, None),
        ]

    def run_loop(self, fn, messages, cancel):
        flag = cancel

        def fake_http(method, url, *a, **k):
            self.assertNotIn(":8188", url)
            if isinstance(flag, LateCancel):
                flag.history_read = True
            return _history(messages)

        with mock.patch.object(ig, "_ws_connect", side_effect=OSError("no ws")), \
                mock.patch.object(ig, "_http_json", side_effect=fake_http), \
                mock.patch.object(ig, "interrupt") as itr:
            try:
                return fn(cancel)
            finally:
                self.interrupt_calls = itr.call_count

    def test_external_interrupt_reports_interrupted(self):
        for name, fn, err, canc in self.loops:
            with self.subTest(kind=name):
                with self.assertRaises(err) as cm:
                    self.run_loop(fn, INTERRUPTED, None)
                if canc is not None:
                    self.assertNotIsInstance(cm.exception, canc)
                self.assertIn("ComfyUI job was interrupted", str(cm.exception))
                self.assertNotEqual(str(cm.exception), "ComfyUI job failed")

    def test_user_cancel_is_clean_stop(self):
        for name, fn, err, canc in self.loops:
            with self.subTest(kind=name):
                expected = canc if canc is not None else ig.ComfyError
                with self.assertRaises(expected) as cm:
                    self.run_loop(fn, INTERRUPTED, LateCancel())
                if canc is None:
                    self.assertEqual(str(cm.exception), "cancelled")

    def test_unknown_error_keeps_generic_message(self):
        for name, fn, err, canc in self.loops:
            with self.subTest(kind=name):
                with self.assertRaises(err) as cm:
                    self.run_loop(fn, [["execution_cached", {}]], None)
                self.assertEqual(str(cm.exception), "ComfyUI job failed")


class WanDenoiseTests(unittest.TestCase):
    def test_t2v_full_denoise(self):
        wf = vg.build_workflow("wan-1.3b", "a cat", "default", 5, 7, "t2v", "", "", 0.6)
        self.assertEqual(wf["10"]["inputs"]["denoise"], 1.0)
        wf = vg.wan_workflow("a cat", "default", 5, 7)
        self.assertEqual(wf["10"]["inputs"]["denoise"], 1.0)

    def test_v2v_uses_strength(self):
        wf = vg.build_workflow("wan-1.3b", "a cat", "default", 5, 7, "v2v", "", "vid.mp4", 0.6)
        self.assertEqual(wf["10"]["inputs"]["denoise"], 0.6)
        wf = vg.build_workflow("wan-1.3b", "a cat", "default", 5, 7, "v2v", "", "vid.mp4", 0.35)
        self.assertEqual(wf["10"]["inputs"]["denoise"], 0.35)


if os.environ.get("AIGUI_PRINT_COMFY_URL") == "1":
    print("URL", ig.DEFAULT_URL, file=sys.stderr)

if __name__ == "__main__":
    unittest.main()
