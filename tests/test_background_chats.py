"""Switching chats or starting a new chat keeps running processes alive, bound to their own chat."""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-bg-chats-test-")

import app  # noqa: E402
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


def line(content="", done=False):
    o = {"message": {"content": content}, "done": done}
    if done:
        o.update(eval_count=3, eval_duration=1_000_000_000)
    return (json.dumps(o) + "\n").encode()


class BackgroundChatTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-bg-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.stops = []
        orig = self.b.stop
        self.b.stop = lambda: (self.stops.append(1), orig())
        for cid, text in (("chat-a", "question A"), ("chat-b", "question B")):
            (app.CHATS / f"{cid}.json").write_text(json.dumps({
                "id": cid, "title": cid, "created": 1, "updated": 1,
                "messages": [{"role": "user", "content": text}, {"role": "assistant", "content": "old " + cid}]}))
        self.b.openChat("chat-a")

    # ---- helpers ----
    def start_stream(self):
        b = self.b
        b.msgs.append({"msgRole": "user", "msgText": "go", "segments": [], "isNew": True})
        b.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                       "streaming": True, "isNew": True, "modelName": "m", "uid": "s1", "toolLog": []})
        r = FakeReply()
        b._body = {"model": "m", "stream": True}
        b._buf, b._content, b._thinking, b._err = b"", "", "", ""
        b._aborted, b._stream_done, b._tool_calls = False, False, []
        b._reply = r
        b._reply_chat[id(r)] = (r, b._chat["id"])
        b._set_busy(True)
        b._persist()
        return r

    def chunk(self, r, content, done=False):
        r.buf += line(content, done)
        self.b.sender = lambda r=r: r
        try:
            self.b._on_ready()
            if done:
                self.b._on_finished()
        finally:
            del self.b.sender

    def texts(self):
        return [m.get("msgText") for m in self.msgs._view_items]

    def disk(self, cid):
        return json.loads((app.CHATS / f"{cid}.json").read_text())

    def start_media(self, kind):
        b = self.b
        uid = "m-" + kind
        cancel = threading.Event()
        b._bind_uid(uid)
        b.msgs.append({"msgRole": "assistant", "kind": kind, "uid": uid, "msgText": "", "segments": [],
                       "card": {"state": "generating", "progress": 0.0, "stage": "Starting", "path": ""}})
        if kind == "image":
            b._image_cancel = cancel
        elif kind == "video":
            b._video_cancel = cancel
        elif kind == "music":
            b._music_cancel = cancel
        elif kind == "translation":
            b.msgs.items[-1].update(kind="text", streaming=True)
            b._translate_cancel = cancel
        b._set_busy(True)
        b._persist()
        return uid, cancel

    # ---- tests ----
    def test_switch_does_not_stop_stream(self):
        r = self.start_stream()
        self.b.openChat("chat-b")
        self.assertEqual(self.stops, [])
        self.assertFalse(r.aborted)
        self.assertIn("chat-a", self.b._bg)
        self.assertEqual(self.b.currentChatId, "chat-b")

    def test_new_chat_does_not_stop_stream(self):
        r = self.start_stream()
        self.b.newChat()
        self.assertEqual(self.stops, [])
        self.assertFalse(r.aborted)
        self.assertIn("chat-a", self.b._bg)
        self.assertEqual(self.texts(), [])

    def test_switch_does_not_stop_translation_or_media(self):
        for kind in ("translation", "image", "video", "music"):
            with self.subTest(kind=kind):
                self.setUp()
                uid, cancel = self.start_media(kind)
                self.b.openChat("chat-b")
                self.b.newChat()
                self.assertEqual(self.stops, [])
                self.assertFalse(cancel.is_set())
                self.assertIn("chat-a", self.b._bg)

    def test_background_chunks_and_result_go_to_origin_chat(self):
        r = self.start_stream()
        self.b.openChat("chat-b")
        before = self.texts()
        self.chunk(r, "Hello ")
        self.chunk(r, "from A")
        self.b._render_tick()
        self.assertEqual(self.texts(), before)
        self.assertNotIn("Hello from A", " ".join(self.texts()))
        parked = self.b._bg["chat-a"]["items"]
        self.assertEqual(parked[-1]["msgText"], "Hello from A")
        self.chunk(r, "!", done=True)
        self.assertEqual(self.texts(), before)
        saved = self.disk("chat-a")["messages"]
        self.assertEqual(saved[-1]["content"], "Hello from A!")
        self.assertNotIn("chat-a", self.b._bg)
        self.assertNotIn("Hello", json.dumps(self.disk("chat-b")))
        self.assertNotIn("chat-a", list(self.b.busyChatIds))

    def test_busy_is_per_displayed_chat_but_sidebar_marks_background(self):
        self.start_stream()
        self.assertTrue(self.b.busy)
        self.b.openChat("chat-b")
        self.assertFalse(self.b.busy)
        self.assertIn("chat-a", list(self.b.busyChatIds))
        self.assertNotIn("chat-b", list(self.b.busyChatIds))
        self.b.newChat()
        self.assertFalse(self.b.busy)
        self.assertIn("chat-a", list(self.b.busyChatIds))

    def test_switch_back_reattaches_live_stream(self):
        r = self.start_stream()
        self.b.openChat("chat-b")
        self.chunk(r, "partial ")
        self.b._render_tick()
        self.b.openChat("chat-a")
        self.assertTrue(self.b.busy)
        self.assertEqual(self.texts()[-1], "partial ")
        self.assertTrue(self.msgs._view_items[-1]["streaming"])
        self.chunk(r, "more")
        self.b._render_tick()
        self.assertEqual(self.texts()[-1], "partial more")
        self.assertFalse(r.aborted)

    def test_stop_only_affects_displayed_chat(self):
        r = self.start_stream()
        self.b.openChat("chat-b")
        self.b.stop()
        self.assertFalse(r.aborted)
        self.assertIn("chat-a", self.b._bg)
        self.b.openChat("chat-a")
        self.assertTrue(self.b.busy)
        self.b.stop()
        self.assertTrue(r.aborted)

    def test_stop_in_other_chat_leaves_media_cancel_unset(self):
        for kind in ("translation", "image", "video", "music"):
            with self.subTest(kind=kind):
                self.setUp()
                uid, cancel = self.start_media(kind)
                self.b.openChat("chat-b")
                self.b.stop()
                self.assertFalse(cancel.is_set())
                self.b.openChat("chat-a")
                self.b.stop()
                self.assertTrue(cancel.is_set())

    def test_background_media_progress_and_result_stay_in_origin(self):
        uid, cancel = self.start_media("image")
        self.b.openChat("chat-b")
        before = self.texts()
        self.b._on_progress(uid, 0.5, "Step 5")
        self.assertEqual(self.texts(), before)
        self.assertEqual(self.b._bg["chat-a"]["items"][-1]["card"]["progress"], 0.5)
        self.assertIn("chat-a", list(self.b.busyChatIds))
        self.b._on_image_done(uid, {"path": "/tmp/x.png"})
        self.assertEqual(self.texts(), before)
        cards = [m.get("card") for m in self.disk("chat-a")["messages"] if m.get("uid") == uid]
        self.assertEqual(cards[0]["state"], "done")
        self.assertFalse(self.b.busy)
        self.assertNotIn("chat-a", list(self.b.busyChatIds))

    def test_background_translation_result_stays_in_origin(self):
        uid, cancel = self.start_media("translation")
        self.b.openChat("chat-b")
        before = self.texts()
        self.b._on_translation_progress(uid, "Translating part 1/2")
        self.assertEqual(self.texts(), before)
        self.b._on_translation_done(uid, True, "translated text", "\x00English\x00m")
        self.assertEqual(self.texts(), before)
        saved = [m for m in self.disk("chat-a")["messages"] if m.get("uid") == uid]
        self.assertEqual(saved[0]["content"], "translated text")
        self.assertNotIn("chat-a", self.b._bg)

    def test_delete_busy_background_chat_cancels_and_does_not_resurrect(self):
        uid, cancel = self.start_media("image")
        self.b.openChat("chat-b")
        self.b.deleteChat("chat-a")
        self.assertTrue(cancel.is_set())
        self.assertFalse((app.CHATS / "chat-a.json").exists())
        self.b._on_image_done(uid, {"path": "/tmp/x.png"})
        self.assertFalse((app.CHATS / "chat-a.json").exists())
        self.assertEqual(self.b.currentChatId, "chat-b")

    def test_delete_busy_displayed_chat_cancels_stream(self):
        r = self.start_stream()
        self.b.deleteChat("chat-a")
        self.assertTrue(r.aborted)
        self.chunk(r, "late", done=True)
        self.assertFalse((app.CHATS / "chat-a.json").exists())

    def test_two_chats_stream_concurrently(self):
        ra = self.start_stream()
        self.b.openChat("chat-b")
        rb = self.start_stream()
        self.chunk(ra, "A1 ")
        self.chunk(rb, "B1 ")
        self.b._render_tick()
        self.assertEqual(self.texts()[-1], "B1 ")
        self.assertEqual(self.b._bg["chat-a"]["items"][-1]["msgText"], "A1 ")
        ids = list(self.b.busyChatIds)
        self.assertIn("chat-a", ids)
        self.assertIn("chat-b", ids)
        self.b.stop()
        self.assertTrue(rb.aborted)
        self.assertFalse(ra.aborted)

    def test_quit_stops_background_tasks(self):
        r = self.start_stream()
        self.b.openChat("chat-b")
        self.b._stop_all_chats()
        self.assertTrue(r.aborted)

    def test_background_finish_updates_chat_list(self):
        r = self.start_stream()
        self.b.openChat("chat-b")
        self.chunk(r, "done text", done=True)
        ids = [c["id"] for c in self.b._chats]
        self.assertEqual(ids[0], "chat-a")


if __name__ == "__main__":
    unittest.main()
