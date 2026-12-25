"""Unfinished tasks are saved to DATA/pending_tasks.json and resumed on the next start."""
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
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-task-persist-test-")

import app  # noqa: E402
import task_state  # noqa: E402
from plugins import translator as tr  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtNetwork import QNetworkReply  # noqa: E402

QAPP = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])


class FakeReply:
    def __init__(self):
        self.buf = b""
        self.aborted = False

    def readAll(self):
        d, self.buf = self.buf, b""
        return d

    def abort(self):
        self.aborted = True

    def deleteLater(self):
        pass

    def attribute(self, _attr):
        return 200

    def error(self):
        return QNetworkReply.NetworkError.NoError

    def errorString(self):
        return ""


def pump(cond, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        QAPP.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


def write_chat(cid, messages):
    (app.CHATS / f"{cid}.json").write_text(json.dumps(
        {"id": cid, "title": cid, "created": 1, "updated": 1, "messages": messages}), encoding="utf-8")


def read_chat(cid):
    return json.loads((app.CHATS / f"{cid}.json").read_text(encoding="utf-8"))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-task-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.IMAGES = self.dir / "images"
        self.backends = []

    def tearDown(self):
        for b in self.backends:
            b._tasks_closing = True
            try:
                b._stop_all_chats()
            except Exception:
                pass

    def backend(self):
        msgs = app.MessagesModel(QAPP)
        b = app.Backend(msgs, QAPP)
        b.status_timer.stop()
        b._current_model = "m"
        self.backends.append(b)
        return b

    def pending(self):
        return task_state.load_pending(self.dir)


class StoreTests(unittest.TestCase):
    def test_atomic_roundtrip_and_removal(self):
        d = Path(tempfile.mkdtemp(prefix="aigui-task-store-"))
        task_state.save_pending(d, [{"id": "a", "type": "chat"}])
        self.assertEqual(task_state.load_pending(d)[0]["id"], "a")
        self.assertFalse(list(d.glob(".*.tmp")))
        task_state.save_checkpoint(d, "translate-x", {"chunks": ["one"]})
        self.assertEqual(task_state.load_checkpoint(d, "translate-x"), {"chunks": ["one"]})
        task_state.drop_checkpoint(d, "translate-x")
        self.assertIsNone(task_state.load_checkpoint(d, "translate-x"))
        task_state.save_pending(d, [])
        self.assertFalse(task_state.pending_path(d).exists())

    def test_translate_long_resumes_after_saved_chunks(self):
        calls = []
        orig = tr.translate
        tr.translate = lambda text, language, model, **kw: calls.append(text.strip()) or "T:" + text.strip()
        try:
            text = "\n\n".join(f"Paragraph {i}. " + "Some words here. " * 30 for i in range(12))
            chunks = tr.split_chunks(text)
            self.assertGreaterEqual(len(chunks), 3)
            saved = []
            full = tr.translate_long(text, "English", "m", on_chunk=lambda i, p: saved.append(p))
            calls.clear()
            resumed = []
            out = tr.translate_long(text, "English", "m", resume_chunks=saved[:2],
                                    on_chunk=lambda i, p: resumed.append(i))
            self.assertEqual(out, full)
            self.assertEqual(len(calls), len(chunks) - 2)
            self.assertEqual(resumed, list(range(2, len(chunks))))
        finally:
            tr.translate = orig


class PersistenceTests(Base):
    def start_chat_answer(self, b, cid="chat-a"):
        write_chat(cid, [{"role": "user", "content": "hello"}])
        b.openChat(cid)
        b._launch_from_history()
        r = FakeReply()
        b._reply = r
        b._reply_chat[id(r)] = (r, cid)
        return r

    def test_chat_task_saved_on_start_and_on_quit_snapshot(self):
        b = self.backend()
        self.start_chat_answer(b)
        tasks = self.pending()
        self.assertEqual([t["type"] for t in tasks], ["chat"])
        self.assertEqual(tasks[0]["chat_id"], "chat-a")
        self.assertTrue(tasks[0]["body"]["messages"])
        task_state.save_pending(self.dir, [])
        b.save_pending_tasks()
        self.assertEqual(len(self.pending()), 1)
        b._on_about_to_quit()
        self.assertEqual([t["type"] for t in self.pending()], ["chat"])

    def test_chat_task_cleared_on_completion_and_on_stop(self):
        b = self.backend()
        r = self.start_chat_answer(b)
        r.buf = (json.dumps({"message": {"content": "hi"}, "done": True}) + "\n").encode()
        b.sender = lambda: r
        try:
            b._on_finished()
        finally:
            del b.sender
        self.assertEqual(self.pending(), [])
        self.start_chat_answer(b, "chat-b")
        self.assertEqual(len(self.pending()), 1)
        b.stop()
        self.assertEqual(self.pending(), [])

    def test_tasks_cleared_when_chat_deleted(self):
        b = self.backend()
        self.start_chat_answer(b)
        b._task_put({"id": "image-zz", "type": "image", "chat_id": "chat-a", "uid": "zz"})
        self.assertEqual(len(self.pending()), 2)
        b.deleteChat("chat-a")
        self.assertEqual(self.pending(), [])

    def test_media_and_audio_tasks_recorded_and_cleared(self):
        b = self.backend()
        write_chat("chat-m", [{"role": "user", "content": "draw"}])
        b.openChat("chat-m")
        b._bind_uid("img1")
        b.msgs.append({"msgRole": "assistant", "kind": "image", "uid": "img1", "msgText": "", "segments": [],
                       "card": {"state": "generating", "path": str(app.IMAGES / "img1.png")}})
        b._task_put({"id": "image-img1", "type": "image", "chat_id": "chat-m", "uid": "img1", "prompt": "cat"})
        b._on_image_done("img1", {"path": str(app.IMAGES / "img1.png")})
        self.assertEqual(self.pending(), [])
        b._task_put({"id": "video-v1", "type": "video", "chat_id": "chat-m", "uid": "v1", "job": {}})
        b._finish_video("v1", None, "stopped")
        self.assertEqual(self.pending(), [])
        b._task_put({"id": "music-u1", "type": "music", "chat_id": "chat-m", "uid": "u1", "job": {}})
        b._tasks_closing = True
        b._finish_music("u1", None, "stopped")
        b._tasks_closing = False
        self.assertEqual([t["id"] for t in self.pending()], ["music-u1"])

    def test_download_task_tracked(self):
        b = self.backend()
        b._note_download_task("music", {"state": "downloading", "model": "ace-step"})
        self.assertEqual(self.pending()[0]["skill"], "music")
        b._tasks_closing = True
        b._note_download_task("music", {"state": "cancelled", "model": "ace-step"})
        self.assertEqual(len(self.pending()), 1)
        b._tasks_closing = False
        b._note_download_task("music", {"state": "done", "model": "ace-step"})
        self.assertEqual(self.pending(), [])


class ResumeTests(Base):
    def test_resume_chat_answer_into_same_chat_without_duplicates(self):
        write_chat("chat-a", [{"role": "user", "content": "hello"}])
        body = {"model": "m", "messages": [{"role": "user", "content": "hello"}], "stream": True}
        task_state.save_pending(self.dir, [{"id": "chat-chat-a", "type": "chat", "chat_id": "chat-a",
                                            "uid": "ans1", "index": 1, "body": body}])
        b = self.backend()
        started = []
        b._start = lambda body: (started.append(body), b._set_busy(True))
        self.assertEqual(b.resume_pending_tasks(), ["chat-chat-a"])
        self.assertEqual(len(started), 1)
        self.assertIn("chat-a", b._bg)
        items = b._bg["chat-a"]["items"]
        self.assertEqual([m["msgRole"] for m in items], ["user", "assistant"])
        self.assertTrue(items[-1]["streaming"])
        self.assertIn("chat-a", b._get_busy_chat_ids())
        b.openChat("chat-a")
        self.assertEqual([m["msgRole"] for m in b.msgs.items], ["user", "assistant"])

    def test_resume_reuses_stopped_answer_saved_on_quit(self):
        write_chat("chat-a", [{"role": "user", "content": "hello"},
                              {"role": "assistant", "content": "par", "stats": "stopped", "uid": "ans1"}])
        body = {"model": "m", "messages": [{"role": "user", "content": "hello"}], "stream": True}
        task_state.save_pending(self.dir, [{"id": "chat-chat-a", "type": "chat", "chat_id": "chat-a",
                                            "uid": "ans1", "index": 1, "body": body}])
        b = self.backend()
        b._start = lambda body: b._set_busy(True)
        b.resume_pending_tasks()
        items = b._bg["chat-a"]["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(items[-1]["msgText"], "")

    def test_resume_media_cards_in_place(self):
        for kind in ("image", "video", "music"):
            write_chat(f"c-{kind}", [
                {"role": "user", "content": "make"},
                {"role": "assistant", "kind": kind, "uid": f"u-{kind}",
                 "card": {"state": "generating", "path": str(self.dir / f"u-{kind}.out")}}])
        tasks = []
        for kind in ("image", "video", "music"):
            t = {"id": f"{kind}-u-{kind}", "type": kind, "chat_id": f"c-{kind}", "uid": f"u-{kind}"}
            if kind == "image":
                t.update(prompt="cat", model="flux-schnell")
            else:
                t["job"] = {"kind": "edit" if kind == "video" else "fx", "model": "x", "prompt": "p",
                            "video": "", "audio": "", "format": "mp3"}
            tasks.append(t)
        task_state.save_pending(self.dir, tasks)
        b = self.backend()
        ran = []
        b._resume_image = lambda uid, t: (ran.append(("image", uid)), b._set_busy(True))
        b._run_video_job = lambda job: (ran.append(("video", job["uid"])), b._set_busy(True))
        b._run_music_job = lambda job: (ran.append(("music", job["uid"])), b._set_busy(True))
        resumed = b.resume_pending_tasks()
        self.assertEqual(sorted(resumed), sorted(t["id"] for t in tasks))
        self.assertEqual(sorted(ran), [("image", "u-image"), ("music", "u-music"), ("video", "u-video")])
        for kind in ("image", "video", "music"):
            items = b._bg[f"c-{kind}"]["items"]
            self.assertEqual(len(items), 2, kind)
            self.assertEqual(items[1]["card"]["state"], "generating", kind)
        self.assertEqual(sorted(b._get_busy_chat_ids()), ["c-image", "c-music", "c-video"])

    def test_resume_audio_analysis_into_existing_card(self):
        wav = self.dir / "tone.wav"
        wav.write_bytes(b"RIFF")
        write_chat("c-aud", [{"role": "user", "kind": "audio", "uid": "a1",
                              "card": {"state": "analyzing", "path": str(wav)}}])
        task_state.save_pending(self.dir, [{"id": "audio-a1", "type": "audio", "chat_id": "c-aud",
                                            "uid": "a1", "path": str(wav), "asr": False}])
        b = self.backend()
        ran = []
        b._run_analysis = lambda uid, path, asr: ran.append((uid, path))
        self.assertEqual(b.resume_pending_tasks(), ["audio-a1"])
        self.assertEqual(ran, [("a1", str(wav))])
        b._analysis_chats["a1"] = "c-aud"
        items = b._bg["c-aud"]["items"] if "c-aud" in b._bg else read_chat("c-aud")["messages"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["card"]["state"], "analyzing")

    def test_resume_download(self):
        task_state.save_pending(self.dir, [{"id": "download-music", "type": "download", "skill": "music",
                                            "model": "ace-step"}])
        b = self.backend()
        started = []
        orig_ready = app.mg.model_ready
        app.mg.model_ready = lambda m: False
        b._music_downloader.start = lambda m: started.append(m) or True
        try:
            model = next(iter(app.mg.MODELS))
            task_state.save_pending(self.dir, [{"id": "download-music", "type": "download", "skill": "music",
                                                "model": model}])
            self.assertEqual(b.resume_pending_tasks(), ["download-music"])
        finally:
            app.mg.model_ready = orig_ready
        self.assertEqual(started, [model])

    def test_stale_tasks_ignored(self):
        write_chat("c-gone-src", [{"role": "user", "kind": "audio", "uid": "a9",
                                   "card": {"state": "analyzing", "path": "/nonexistent/x.wav"}}])
        write_chat("c-img", [{"role": "assistant", "kind": "image", "uid": "i9",
                              "card": {"state": "generating", "path": ""}}])
        task_state.save_pending(self.dir, [
            {"id": "chat-deleted", "type": "chat", "chat_id": "deleted", "uid": "x",
             "body": {"model": "m", "messages": [{"role": "user", "content": "q"}]}},
            {"id": "audio-a9", "type": "audio", "chat_id": "c-gone-src", "uid": "a9", "path": "/nonexistent/x.wav"},
            {"id": "video-v9", "type": "video", "chat_id": "c-img", "uid": "v9",
             "job": {"kind": "edit", "video": "/nonexistent/v.mp4"}},
        ])
        b = self.backend()
        started = []
        b._start = lambda body: started.append(body)
        b._run_analysis = lambda *a: started.append(a)
        self.assertEqual(b.resume_pending_tasks(), [])
        self.assertEqual(started, [])
        self.assertEqual(self.pending(), [])
        b.openChat("c-gone-src")
        self.assertEqual(b.msgs.items[0]["card"]["state"], "error")


class TranslationResumeTests(Base):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.orig = tr.translate
        self.block = threading.Event()

        def fake(text, language, model, timeout=180, instructions="", cancel=None):
            self.calls.append(text.strip()[:20])
            if len(self.calls) > 2:
                while not self.block.wait(0.05):
                    if cancel is not None and cancel.is_set():
                        raise tr.TranslationCancelled()
            return "T:" + text.strip()
        tr.translate = fake

    def tearDown(self):
        self.block.set()
        tr.translate = self.orig
        super().tearDown()

    def test_translation_checkpoint_and_resume_from_next_part(self):
        src = self.dir / "book.txt"
        paras = [f"Paragraph {i}. " + "Words of the book to translate. " * 25 for i in range(14)]
        src.write_text("\n\n".join(paras), encoding="utf-8")
        chunks = tr.split_chunks(src.read_text(encoding="utf-8"))
        n = len(chunks)
        self.assertGreater(n, 4)
        write_chat("c-tr", [{"role": "user", "content": "translate"}])
        b = self.backend()
        b.openChat("c-tr")
        jobs = [{"kind": "file", "card": {"file": src.name, "path": str(src), "fileKind": "text"}}]
        b._start_translation(jobs, "English", out_format="txt")
        uid = b.msgs.items[-1]["uid"]
        tid = f"translate-{uid}"
        self.assertTrue(pump(lambda: len((task_state.load_checkpoint(self.dir, tid) or {}).get("chunks", [])) >= 2))
        self.assertEqual([t["id"] for t in self.pending()], [tid])
        # simulate quitting: snapshot, then stop workers without clearing the task
        b._on_about_to_quit()
        self.assertTrue(pump(lambda: not b._busy))
        self.assertEqual([t["id"] for t in self.pending()], [tid])
        done_before = len(task_state.load_checkpoint(self.dir, tid)["chunks"])
        self.assertGreaterEqual(done_before, 2)
        self.assertLess(done_before, n)
        first_calls = list(self.calls)

        b2 = self.backend()
        self.calls.clear()
        self.block.set()
        self.assertEqual(b2.resume_pending_tasks(), [tid])
        self.assertTrue(pump(lambda: not any(t["id"] == tid for t in self.pending()), timeout=20))
        self.assertEqual(len(self.calls), n - done_before)
        for c in self.calls:
            self.assertNotIn(c, first_calls[:done_before])
        saved = [p for p in src.parent.iterdir() if p.name.startswith("book.") and p.suffix == ".txt"]
        self.assertTrue(saved, list(src.parent.iterdir()))
        out = saved[0].read_text(encoding="utf-8")
        self.assertEqual(out.count("T:"), n)
        msgs = read_chat("c-tr")["messages"]
        text = "\n".join(m.get("content") or "" for m in msgs)
        self.assertIn("Saved: [", text)
        self.assertEqual(sum(1 for m in msgs if m.get("role") == "user"), 1)


if __name__ == "__main__":
    unittest.main()
