"""Composer draft text and prompt enhancement are scoped to one chat."""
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
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-composer-per-chat-test-")

import app  # noqa: E402
import prompt_enhancer as pe  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


class Gate:
    """Fake enhancer: each call blocks until the test releases it."""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, draft, model, cancel=None):
        ev = threading.Event()
        with self.lock:
            self.calls.append({"draft": draft, "cancel": cancel, "release": ev})
        while not ev.wait(0.01):
            if cancel is not None and cancel.is_set():
                raise pe.EnhanceCancelled()
        if cancel is not None and cancel.is_set():
            raise pe.EnhanceCancelled()
        with self.lock:
            mode = self.calls[[c["release"] for c in self.calls].index(ev)].get("fail")
        if mode:
            raise pe.EnhanceError("Could not enhance the prompt")
        return "ENHANCED: " + draft

    def call_for(self, draft):
        end = time.time() + 5
        while time.time() < end:
            with self.lock:
                for c in self.calls:
                    if c["draft"] == draft:
                        return c
            time.sleep(0.01)
        raise AssertionError("enhance not started for " + draft)


class ComposerPerChatTests(unittest.TestCase):
    def setUp(self):
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.b._current_model = "test-model"
        self.ids = []
        for cid, title in (("chata", "Chat A"), ("chatb", "Chat B")):
            self.b._chat = {"id": cid, "title": title, "created": time.time(), "messages": []}
            self.b._persist()
            self.ids.append(cid)
        self.b._chat = None
        self.b.newChat()
        self.b.openChat("chata")
        self.gate = Gate()
        self.orig = pe.enhance
        pe.enhance = self.gate
        self.finished = []
        self.draft_loads = []
        self.b.enhanceFinished.connect(lambda ok, t, e: self.finished.append((ok, t, e)))
        self.b.composerDraftChanged.connect(lambda: self.draft_loads.append(self.b.composerDraft))

    def tearDown(self):
        for c in self.gate.calls:
            c["release"].set()
        self.pump(0.1)
        pe.enhance = self.orig

    def pump(self, seconds=0.2):
        end = time.time() + seconds
        while time.time() < end:
            QAPP.processEvents()
            time.sleep(0.01)

    def wait(self, pred, timeout=5):
        end = time.time() + timeout
        while time.time() < end and not pred():
            QAPP.processEvents()
            time.sleep(0.01)
        return pred()

    def type(self, text):
        self.b.composerTextChanged(text)

    def start(self, text):
        self.type(text)
        self.b.enhancePrompt(text)
        return self.gate.call_for(text)

    def test_switching_chats_swaps_drafts(self):
        self.type("gabber mix")
        self.b.openChat("chatb")
        self.assertEqual(self.b.composerDraft, "")
        self.assertEqual(self.draft_loads[-1], "")
        self.type("lofi beat")
        self.b.openChat("chata")
        self.assertEqual(self.b.composerDraft, "gabber mix")
        self.b.newChat()
        self.assertEqual(self.b.composerDraft, "")
        self.type("new chat draft")
        self.b.openChat("chatb")
        self.assertEqual(self.b.composerDraft, "lofi beat")
        self.b.newChat()
        self.assertEqual(self.b.composerDraft, "new chat draft")
        self.b.openChat("chata")
        self.assertEqual(self.b.composerDraft, "gabber mix")

    def test_sent_message_clears_only_that_chat_draft(self):
        self.type("keep me")
        self.b.openChat("chatb")
        self.type("send me")
        self.b.composerCleared()
        self.b.openChat("chata")
        self.assertEqual(self.b.composerDraft, "keep me")
        self.b.openChat("chatb")
        self.assertEqual(self.b.composerDraft, "")

    def test_deleted_chat_draft_is_dropped(self):
        self.type("draft a")
        self.b.openChat("chatb")
        self.b.deleteChat("chata")
        self.assertNotIn("chata", self.b._composer_drafts)
        self.assertEqual(self.b.composerDraft, "")

    def test_enhance_state_follows_the_visible_chat(self):
        self.start("gabber mix")
        self.assertTrue(self.b.enhancing)
        self.b.openChat("chatb")
        self.assertFalse(self.b.enhancing)
        self.assertEqual(self.b.composerDraft, "")
        self.type("other draft")
        self.b.openChat("chata")
        self.assertTrue(self.b.enhancing)
        self.assertEqual(self.b.composerDraft, "gabber mix")

    def test_finish_in_background_updates_only_its_own_draft(self):
        call = self.start("gabber mix")
        self.b.openChat("chatb")
        self.type("chat b text")
        call["release"].set()
        self.assertTrue(self.wait(lambda: "chata" not in self.b._enhance_jobs))
        self.pump(0.1)
        self.assertEqual(self.finished, [], "result leaked into the visible chat")
        self.assertEqual(self.b.composerDraft, "chat b text")
        self.assertFalse(self.b.enhancing)
        self.assertFalse(self.b.canRevertEnhance)
        self.b.openChat("chata")
        self.assertEqual(self.b.composerDraft, "ENHANCED: gabber mix")
        self.assertFalse(self.b.enhancing)
        self.assertTrue(self.b.canRevertEnhance)
        self.assertEqual(self.b.revertEnhancedPrompt(), "gabber mix")

    def test_finish_in_visible_chat_emits_result(self):
        call = self.start("gabber mix")
        call["release"].set()
        self.assertTrue(self.wait(lambda: self.finished))
        self.assertEqual(self.finished, [(True, "ENHANCED: gabber mix", "")])
        self.assertEqual(self.b.composerDraft, "ENHANCED: gabber mix")
        self.assertFalse(self.b.enhancing)

    def test_failure_in_background_is_kept_for_its_chat(self):
        call = self.start("gabber mix")
        call["fail"] = True
        self.b.openChat("chatb")
        call["release"].set()
        self.assertTrue(self.wait(lambda: "chata" not in self.b._enhance_jobs))
        self.pump(0.1)
        self.assertEqual(self.finished, [])
        self.assertEqual(self.b.composerEnhanceNote, "")
        self.b.openChat("chata")
        self.assertEqual(self.b.composerEnhanceNote, "Could not enhance the prompt")
        self.assertEqual(self.b.composerDraft, "gabber mix")

    def test_cancel_in_one_chat_does_not_cancel_another(self):
        a = self.start("gabber mix")
        self.b.openChat("chatb")
        b = self.start("chat b prompt")
        self.assertTrue(self.b.enhancing)
        self.b.openChat("chata")
        self.assertTrue(self.b.enhancing)
        self.b.cancelEnhance()
        self.assertFalse(self.b.enhancing)
        self.assertTrue(a["cancel"].is_set())
        self.assertFalse(b["cancel"].is_set())
        self.pump(0.1)
        self.assertIn("chatb", self.b._enhance_jobs)
        self.b.openChat("chatb")
        self.assertTrue(self.b.enhancing)
        self.assertEqual(self.finished, [(False, "", "")])  # only chat A's cancellation
        b["release"].set()
        self.assertTrue(self.wait(lambda: len(self.finished) > 1))
        self.assertEqual(self.finished[-1], (True, "ENHANCED: chat b prompt", ""))
        self.assertEqual(self.b.composerDraft, "ENHANCED: chat b prompt")

    def test_cancel_in_other_chat_leaves_running_one(self):
        a = self.start("gabber mix")
        self.b.openChat("chatb")
        self.assertFalse(self.b.enhancing)
        self.b.cancelEnhance()  # nothing running in chat B
        self.assertFalse(a["cancel"].is_set())
        self.assertIn("chata", self.b._enhance_jobs)

    def test_new_chat_getting_id_keeps_its_enhance(self):
        self.b.newChat()
        self.assertEqual(self.b.currentChatId, "")
        self.start("fresh prompt")
        self.b._ensure_chat()
        self.b._persist()
        cid = self.b.currentChatId
        self.assertNotEqual(cid, "")
        self.assertTrue(self.b.enhancing)
        self.assertIn(cid, self.b._enhance_jobs)
        self.b.openChat("chata")
        self.assertFalse(self.b.enhancing)
        self.b.openChat(cid)
        self.assertTrue(self.b.enhancing)
        self.assertEqual(self.b.composerDraft, "fresh prompt")

    def test_deleting_chat_cancels_its_enhance(self):
        a = self.start("gabber mix")
        self.b.openChat("chatb")
        self.b.deleteChat("chata")
        self.assertTrue(a["cancel"].is_set())
        self.assertNotIn("chata", self.b._enhance_jobs)


if __name__ == "__main__":
    unittest.main()
