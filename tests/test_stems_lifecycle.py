"""Stems cancellation, download transitions, worker failures and stale-card recovery."""
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ.setdefault("AIGUI_HOME", tempfile.mkdtemp(prefix="aigui-stems-stop-"))

import app  # noqa: E402
import stems_gen as sg  # noqa: E402
import stems_mix as sm  # noqa: E402
from PySide6.QtCore import QUrl, QMetaObject, Qt, QObject  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def pump(pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end and not pred():
        QAPP.processEvents()
        time.sleep(0.01)
    QAPP.processEvents()


class FakeDownloader:
    def __init__(self):
        self.model_id = ""
        self.dereverb = False
        self.running = False
        self.state = "idle"
        self.error = ""
        self.percent = 0
        self._cancel = threading.Event()
        self.cancelled = 0
        self.starts = 0

    def snapshot(self):
        return {"model": self.model_id, "state": self.state, "done": self.percent, "total": 100,
                "percent": self.percent, "error": self.error, "running": self.running}

    def start(self, model, dereverb=False):
        self.starts += 1
        self.model_id = model
        self.dereverb = dereverb
        self.running = True
        self.state = "downloading"
        self._cancel = threading.Event()
        return True

    def cancel(self):
        self.cancelled += 1
        self._cancel.set()
        self.running = False
        self.state = "cancelled"


class ThreadingProxy:
    """Replace app threads without affecting other modules' background threads."""
    def __init__(self, thread):
        self.Thread = thread

    def __getattr__(self, name):
        return getattr(threading, name)


class StemsLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path(tempfile.mkdtemp(prefix="aigui-stems-lifecycle-"))
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.multiple(app, DATA=cls.data, CHATS=cls.data / "chats",
                                                    SETTINGS=cls.data / "settings.json"))
            stack.enter_context(mock.patch.object(app.Backend, "checkStatus", lambda self: None))
            for name in ("_video_ensure_download", "_music_ensure_download", "_stems_ensure_download"):
                stack.enter_context(mock.patch.object(app.Backend, name, lambda self: False))
            cls.msgs = app.MessagesModel(QAPP)
            cls.b = app.Backend(cls.msgs, QAPP)
            cls.b.status_timer.stop()
            cls.b.info_timer.stop()

    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        b = self.b
        b._apply_run_state(b._idle_run_state())
        b._bg.clear()
        b._stems_jobs = {}
        b._chat = {"id": "stemstest", "title": "Stems test", "messages": []}
        self.stack.enter_context(mock.patch.multiple(
            app, DATA=self.data, CHATS=self.data / "chats", SETTINGS=self.data / "settings.json",
            STEMS=self.data / "stems"))
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.audio = self.data / "song.wav"
        self.audio.write_bytes(b"RIFF test audio")
        self.ready = True
        self.stack.enter_context(mock.patch.object(sg, "model_ready", side_effect=lambda *a, **k: self.ready))
        self.enabled = {"stems", "music"}
        self.stack.enter_context(mock.patch.object(b._plugins, "enabled", side_effect=lambda n: n in self.enabled))
        self.dl = FakeDownloader()
        self.stack.enter_context(mock.patch.object(b, "_stems_downloader", self.dl))
        self.release = threading.Event()
        self.entered = threading.Event()
        self.calls = 0
        self.mode = "block"

        def separate(source, out_dir, **kw):
            self.calls += 1
            self.entered.set()
            cancel = kw["cancel"]
            if self.mode == "empty":
                return {"stems": []}
            if self.mode == "spawn":
                raise sg.StemsError("Could not start Stem Fission worker: executable missing")
            if self.mode == "block":
                end = time.time() + 5
                while time.time() < end and not self.release.is_set():
                    if cancel.is_set():
                        raise sg.StemsCancelled("cancelled")
                    time.sleep(0.01)
            return {"out_dir": str(out_dir), "stems": [
                {"name": "vocals", "path": str(self.audio), "gain_db": 0, "pan": 0}]}

        self.stack.enter_context(mock.patch.object(sg, "separate_audio", side_effect=separate))
        self.addCleanup(self.cleanup_job)

    def cleanup_job(self):
        self.release.set()
        self.b._stop_stems()
        timer = getattr(self.b, "_stems_download_timer", None)
        if timer is not None:
            timer.stop()
        QAPP.processEvents()

    def send(self, text="раздели на стемы"):
        self.msgs.reset([
            {"msgRole": "user", "kind": "audio", "uid": "audio1", "msgText": "", "segments": [],
             "card": {"path": str(self.audio), "file": self.audio.name, "state": "done"}},
            {"msgRole": "user", "kind": "text", "uid": "user1", "msgText": text, "segments": []},
        ])
        self.assertTrue(self.b._maybe_stems_turn(text))
        return next(m["uid"] for m in self.msgs.items if m.get("kind") == "stems")

    def card(self, uid):
        i = self.msgs.row_of(uid)
        self.assertGreaterEqual(i, 0)
        return self.msgs.items[i]["card"]

    def assert_stopped(self, uid):
        self.assertEqual(self.card(uid)["state"], "stopped")
        self.assertFalse(self.b.busy)
        self.assertIsNone(self.b._stems_cancel)
        self.assertIsNone(self.b._stems_waiting)

    def test_stop_before_worker_thread_starts(self):
        for card_stop in (False, True):
            with self.subTest(card_stop=card_stop):
                pending = []
                real_thread = threading.Thread

                class Deferred:
                    def __init__(self, target=None, **kw):
                        pending.append(target)

                    def start(self):
                        pass

                with mock.patch.object(app, "threading", ThreadingProxy(Deferred)):
                    uid = self.send()
                self.assertEqual(self.card(uid)["stage"], "Starting Stem Fission...")
                self.assertTrue(self.b.busy)
                if card_stop:
                    self.b.stopStems(uid)
                else:
                    self.b.stop()
                self.assert_stopped(uid)
                self.assertIs(threading.Thread, real_thread)
                for target in pending:
                    target()
                self.assertEqual(self.calls, 0)
                self.b._on_stems_progress(uid, 0.5, "Late progress")
                self.b._on_stems_done(uid, {"stems": [{"name": "vocals", "path": str(self.audio)}]})
                self.b._on_stems_failed(uid, "stopped")
                self.assert_stopped(uid)

    def test_stop_stale_card_without_any_process(self):
        self.msgs.reset([{"msgRole": "assistant", "kind": "stems", "uid": "stale", "msgText": "",
                          "card": {"state": "separating", "stage": "Starting Stem Fission...", "stems": []}}])
        self.b._set_busy(True)
        self.b.stop()
        self.assert_stopped("stale")

    def test_download_progress_then_automatic_separation(self):
        self.ready = False
        self.mode = "done"
        uid = self.send()
        self.assertEqual(self.card(uid)["state"], "downloading")
        self.assertIn("Downloading model…", self.card(uid)["stage"])
        self.dl.percent = 40
        self.b._on_stems_download(self.dl.snapshot())
        self.assertIn("40%", self.card(uid)["stage"])
        self.assertAlmostEqual(self.card(uid)["progress"], 0.4)
        self.assertEqual(self.calls, 0)
        self.ready = True
        self.dl.state = "done"
        self.dl.running = False
        self.b._on_stems_download(self.dl.snapshot())
        pump(lambda: self.card(uid)["state"] == "done")
        self.assertEqual(self.card(uid)["state"], "done")
        self.assertEqual(self.calls, 1)
        self.assertFalse(self.b.busy)

    def test_stop_while_waiting_for_download(self):
        self.ready = False
        uid = self.send()
        self.b.stopStems(uid)
        self.assert_stopped(uid)
        self.assertEqual(self.dl.cancelled, 1)
        self.ready = True
        self.dl.state = "done"
        self.b._on_stems_download(self.dl.snapshot())
        QAPP.processEvents()
        self.assertEqual(self.calls, 0)
        self.assert_stopped(uid)

    def test_download_failure_even_while_download_thread_is_exiting(self):
        self.ready = False
        uid = self.send()
        self.dl.state = "error"
        self.dl.error = "checksum mismatch"
        self.dl.running = True
        self.b._on_stems_download(self.dl.snapshot())
        self.assertEqual(self.card(uid)["state"], "error")
        self.assertIn("checksum mismatch", self.card(uid)["error"])
        self.assertFalse(self.b.busy)

    def test_download_start_exception_shows_error(self):
        self.ready = False
        with mock.patch.object(self.dl, "start", side_effect=RuntimeError("cannot download")):
            uid = self.send()
        self.assertEqual(self.card(uid)["state"], "error")
        self.assertIn("cannot download", self.card(uid)["error"])
        self.assertFalse(self.b.busy)

    def test_missed_download_event_is_detected_by_poll(self):
        self.ready = False
        self.mode = "done"
        uid = self.send()
        self.ready = True
        self.dl.state = "done"
        self.dl.running = False
        pump(lambda: self.card(uid)["state"] == "done")
        self.assertEqual(self.card(uid)["state"], "done")

    def test_worker_failures_show_errors(self):
        for mode, expected in (("empty", "without producing any stems"), ("spawn", "executable missing")):
            with self.subTest(mode=mode):
                self.mode = mode
                uid = self.send()
                pump(lambda: self.card(uid)["state"] == "error")
                self.assertEqual(self.card(uid)["state"], "error")
                self.assertIn(expected, self.card(uid)["error"])
                self.assertFalse(self.b.busy)

    def test_thread_start_failure_shows_error(self):
        class Broken:
            def __init__(self, **kw):
                pass

            def start(self):
                raise RuntimeError("can't start new thread")

        with mock.patch.object(app, "threading", ThreadingProxy(Broken)):
            uid = self.send()
        self.assertEqual(self.card(uid)["state"], "error")
        self.assertIn("can't start new thread", self.card(uid)["error"])
        self.assertFalse(self.b.busy)

    def test_late_result_does_not_affect_new_job(self):
        first = self.send()
        self.assertTrue(self.entered.wait(2))
        token = self.b._stems_jobs[first]["token"]
        self.b.stop()
        self.assert_stopped(first)
        self.mode = "block"
        self.release.clear()
        self.entered.clear()
        second = self.send()
        # Keep the first message available to deliver its delayed callback.
        self.msgs.append({"msgRole": "assistant", "kind": "stems", "uid": first, "msgText": "",
                          "card": {"state": "stopped", "stage": "Stopped", "stems": []}})
        self.assertTrue(self.entered.wait(2))
        self.b._on_stems_done(first, {"_stems_token": token, "stems": [{"name": "vocals"}]})
        self.b._on_stems_failed(first, token + "\x1f" + "stopped")
        self.assertTrue(self.b.busy)
        self.assertEqual(self.card(second)["state"], "separating")
        self.b.stop()
        self.assert_stopped(second)

    def completed(self):
        self.mode = "done"
        uid = self.send()
        pump(lambda: self.card(uid)["state"] == "done")
        self.assertEqual(self.card(uid)["state"], "done")
        self.release.clear()
        return uid

    def test_stop_ai_mix_and_export_discards_late_output(self):
        for kind in ("ai", "export"):
            with self.subTest(kind=kind):
                uid = self.completed()
                entered = threading.Event()
                gate = threading.Event()
                outputs = []

                def render(stems, plan, mix_dir, **kw):
                    entered.set()
                    gate.wait(3)
                    out = Path(mix_dir) / "mix.wav"
                    out.write_bytes(b"mix")
                    outputs.append(Path(mix_dir))
                    return {"path": str(out), "out_dir": str(mix_dir), "stems": [{"name": "vocals", "path": str(out)}]}

                with mock.patch.object(sg, "generate_ai_mix_plan", return_value={"stems": {}, "summary": "mix"}), \
                     mock.patch.object(sm, "render_mix_bundle", side_effect=render), \
                     mock.patch.object(sm, "source_frames", return_value=(44100, 44100)):
                    if kind == "ai":
                        self.b.aiMixStems(uid, "")
                        self.assertEqual(self.card(uid)["state"], "mixing")
                    else:
                        self.b.exportStemsMix(uid, "wav")
                        self.assertEqual(self.card(uid)["state"], "exporting")
                    self.assertTrue(entered.wait(2))
                    self.b.stop()
                    self.assert_stopped(uid)
                    gate.set()
                    pump(lambda: bool(outputs) and not outputs[0].exists())
                    self.assertTrue(outputs)
                    self.assertFalse(outputs[0].exists())
                    self.assert_stopped(uid)
                    self.assertTrue(self.card(uid)["stems"])
                    self.assertFalse(any(m.get("kind") == "music" for m in self.msgs.items))

    def test_persisted_stale_cards_are_restored_as_interrupted(self):
        states = ["separating", "starting", "downloading", "mixing", "exporting", "done"]
        messages = []
        for state in states:
            card = {"state": state, "stage": "Starting Stem Fission...", "stems": []}
            if state in ("mixing", "exporting", "done"):
                card["stems"] = [{"name": "vocals", "path": str(self.audio)}]
            messages.append({"role": "assistant", "kind": "stems", "uid": "saved-" + state,
                             "content": "", "card": card})
        chat = {"id": "savedchat", "title": "Saved", "messages": messages}
        (app.CHATS / "savedchat.json").write_text(json.dumps(chat))
        self.b.openChat("savedchat")
        for state in states[:-1]:
            c = self.card("saved-" + state)
            self.assertEqual(c["state"], "stopped" if state in ("mixing", "exporting") else "error")
            self.assertIn("Interrupted", c["stage"])
            self.assertIn("Please retry", c["error"])
        self.assertEqual(self.card("saved-done")["state"], "done")
        self.assertTrue(self.card("saved-mixing")["stems"])
        self.assertFalse(self.b.busy)
        # A pending download checkpoint must not restore a separation job that no longer exists.
        items = self.b._load_chat_items(chat, keep_uids={"saved-separating"})
        self.assertEqual(items[0]["card"]["state"], "error")

    def test_loading_preserves_a_live_job(self):
        uid = self.send()
        self.assertTrue(self.entered.wait(2))
        chat = {"messages": [{"role": "assistant", "kind": "stems", "uid": uid,
                              "content": "", "card": dict(self.card(uid))}]}
        self.assertEqual(self.b._load_chat_items(chat)[0]["card"]["state"], "separating")

    def test_background_chat_receives_completion(self):
        uid = self.send()
        self.assertTrue(self.entered.wait(2))
        first = self.b._chat["id"]
        self.b._leave_visible_chat()
        self.assertIn(first, self.b._bg)
        self.b._chat = {"id": "otherchat", "title": "Other", "messages": []}
        self.msgs.reset([])
        self.release.set()
        pump(lambda: first not in self.b._bg or any(
            (m.get("card") or {}).get("state") == "done" and m.get("kind") == "stems"
            for m in self.b._bg[first]["items"]))
        saved = json.loads((app.CHATS / (first + ".json")).read_text())
        card = next(m["card"] for m in saved["messages"] if m.get("uid") == uid)
        self.assertEqual(card["state"], "done")
        self.assertEqual(self.msgs.items, [])
        self.assertFalse(self.b.busy)

    def test_combined_remix_and_stems_runs_both_in_order(self):
        self.enabled = {"stems", "music"}
        with mock.patch.object(self.b, "_start_music") as start, \
             mock.patch.object(self.b, "_start_stems_mix") as remix, \
             mock.patch.object(self.b, "_skill_context", return_value=""):
            uid = self.send("сделай ремикс и раздели на стемы")
            self.assertIn("remix", self.card(uid)["notice"].lower())
            start.assert_not_called()
            remix.assert_not_called()
            self.release.set()
            pump(lambda: remix.called)
            remix.assert_called_once()
            self.assertTrue(remix.call_args.kwargs.get("remix"))
            # The remix is built from the stems, not generated by the Music skill.
            start.assert_not_called()
            self.assertIn("Stems are ready", self.card(uid)["notice"])

    def test_stopping_combined_request_does_not_start_remix(self):
        with mock.patch.object(self.b, "_start_music") as start, \
             mock.patch.object(self.b, "_skill_context", return_value=""):
            uid = self.send("remix and separate into stems")
            self.b.stop()
            QAPP.processEvents()
            self.assert_stopped(uid)
            start.assert_not_called()

    def test_combined_request_without_music_still_remixes_from_stems(self):
        self.enabled = {"stems"}
        self.mode = "done"
        with mock.patch.object(self.b, "_start_stems_mix") as mix:
            uid = self.send("сделай ремикс и раздели на стемы")
            pump(lambda: mix.called)
            mix.assert_called_once()
            self.assertTrue(mix.call_args.kwargs.get("remix"))
            self.assertIn("remix", self.card(uid)["notice"].lower())

    def test_card_stop_button_stops_starting_card(self):
        engine = QQmlApplicationEngine()
        app.bind_qml_context(engine, self.b, self.msgs)
        comp = QQmlComponent(engine, QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "StemsCard.qml")))
        uid = "ui-stale"
        self.msgs.reset([{"msgRole": "assistant", "kind": "stems", "uid": uid, "msgText": "",
                          "card": {"state": "starting", "stage": "Starting Stem Fission...", "stems": []}}])
        obj = comp.create()
        self.assertIsNotNone(obj, [e.toString() for e in comp.errors()])
        try:
            obj.setProperty("uid", uid)
            obj.setProperty("info", dict(self.card(uid)))
            obj.setProperty("width", 760)
            QAPP.processEvents()

            def find(_item):
                obj_button = obj.findChild(QObject, "stemsStopButton")
                return obj_button

            button = find(obj)
            self.assertIsNotNone(button)
            self.assertTrue(button.property("visible"))
            self.b._set_busy(True)
            QMetaObject.invokeMethod(button, "clicked", Qt.DirectConnection)
            self.assert_stopped(uid)
        finally:
            obj.deleteLater()
            QAPP.processEvents()
            engine.deleteLater()
            QAPP.processEvents()


class StemsWorkerProcessTests(unittest.TestCase):
    def run_worker(self, code=None, missing=False, cancel_after_start=False):
        with tempfile.TemporaryDirectory(prefix="aigui-stems-process-") as td:
            td = Path(td)
            worker = td / "worker.py"
            inp = td / "input.wav"
            inp.write_bytes(b"audio")
            worker.write_text(code or "")
            cancel = sg.StemsCancel()
            result = {}
            with mock.patch.object(sg, "runtime_status", return_value=(True, "Ready")), \
                 mock.patch.object(sg, "model_ready", return_value=True), \
                 mock.patch.object(sg, "find_worker_python",
                                   return_value=str(td / "missing-python") if missing else sys.executable), \
                 mock.patch.object(sg, "WORKER_SCRIPT", worker), \
                 mock.patch.object(sg, "free_vram"), \
                 mock.patch.object(sg, "_prepare_wav", side_effect=lambda src, dst, cancel=None: Path(dst).write_bytes(b"x")):
                def run():
                    try:
                        result["value"] = sg.separate_audio(inp, td / "out", model="v1-Small", cancel=cancel)
                    except Exception as exc:
                        result["error"] = exc

                t = threading.Thread(target=run)
                t.start()
                pid_file = Path(os.environ.get("AIGUI_TEST_STEMS_PID", str(td / "none")))
                if cancel_after_start:
                    pump(lambda: pid_file.exists() and pid_file.stat().st_size > 0)
                    cancel.cancel()
                t.join(6)
                if t.is_alive():
                    cancel.cancel()
                    t.join(3)
                self.assertFalse(t.is_alive())
            return result

    def test_missing_executable_is_an_error(self):
        result = self.run_worker(missing=True)
        self.assertIsInstance(result.get("error"), sg.StemsError)
        self.assertIn("Could not start Stem Fission worker", str(result["error"]))

    def test_exit_without_output_is_an_error(self):
        for code in ("pass", "import sys; sys.stderr.write('boom\\n'); sys.exit(2)",
                     "print('{\"type\": \"done\", \"stems\": {}}')"):
            with self.subTest(code=code):
                result = self.run_worker(code)
                self.assertIsInstance(result.get("error"), sg.StemsError)

    def test_cancel_kills_worker_and_child_process(self):
        with tempfile.TemporaryDirectory() as td:
            pid_file = Path(td) / "pids"
            code = (
                "import os, subprocess, sys, time\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                f"open({str(pid_file)!r}, 'w').write(str(os.getpid()) + ' ' + str(child.pid))\n"
                "time.sleep(60)\n"
            )
            with mock.patch.dict(os.environ, {"AIGUI_TEST_STEMS_PID": str(pid_file)}):
                result = self.run_worker(code, cancel_after_start=True)
            self.assertIsInstance(result.get("error"), sg.StemsCancelled)
            pids = [int(x) for x in pid_file.read_text().split()]

            def alive(pid):
                try:
                    status = Path(f"/proc/{pid}/stat").read_text().split()[2]
                    return status != "Z"
                except FileNotFoundError:
                    return False

            pump(lambda: not any(alive(pid) for pid in pids), timeout=3)
            self.assertFalse(any(alive(pid) for pid in pids))


if __name__ == "__main__":
    unittest.main()
