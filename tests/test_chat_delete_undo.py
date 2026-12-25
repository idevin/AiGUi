"""Chat deletion asks for confirmation, then stages the chat with a temporary Undo."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-chat-delete-undo-test-")

import app  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def write_chat(cid, title, messages, updated):
    data = {"id": cid, "title": title, "created": updated, "updated": updated, "messages": messages}
    (app.CHATS / f"{cid}.json").write_text(json.dumps(data))


class ChatDeleteUndoTests(unittest.TestCase):
    def setUp(self):
        app.CHATS.mkdir(parents=True, exist_ok=True)
        for f in app.CHATS.glob("*.json"):
            f.unlink()
        base = time.time()
        write_chat("chata", "Chat A", [{"role": "user", "content": "hello A"},
                                       {"role": "assistant", "content": "answer A"}], base - 20)
        write_chat("chatb", "Chat B", [{"role": "user", "content": "hello B"}], base - 10)
        write_chat("chatc", "Chat C", [{"role": "user", "content": "hello C"}], base)
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.b._deleted_ids.clear()
        self.b.openChat("chata")

    def tearDown(self):
        self.b.commitPendingDelete()

    def ids(self):
        return [c["id"] for c in self.b.chats]

    def sidebar_ids(self):
        return [r["id"] for r in self.b.sidebarRows if r.get("rowType") == "chat"]

    def texts(self):
        return [m.get("msgText", "") for m in self.msgs.items]

    def exists(self, cid):
        return (app.CHATS / f"{cid}.json").exists()

    def test_stage_hides_chat_but_keeps_file_until_commit(self):
        self.b.composerTextChanged("draft A")
        self.b.stageDeleteChat("chata")
        self.assertNotIn("chata", self.ids())
        self.assertNotIn("chata", self.sidebar_ids())
        self.assertTrue(self.exists("chata"))
        self.assertEqual(self.b.pendingDeleteId, "chata")
        self.assertEqual(self.b.pendingDeleteTitle, "Chat A")
        # The open chat was deleted: the view moved to a fresh new chat.
        self.assertEqual(self.b.currentChatId, "")
        self.assertEqual(self.texts(), [])
        self.assertEqual(self.b.deleteUndoMs, 10000)
        self.assertTrue(self.b._pending_delete_timer.isActive())

    def test_stage_background_chat_keeps_current_chat(self):
        self.b.stageDeleteChat("chatb")
        self.assertEqual(self.b.currentChatId, "chata")
        self.assertNotIn("chatb", self.ids())
        self.assertTrue(self.exists("chatb"))

    def test_undo_restores_chat_messages_and_draft(self):
        self.b.composerTextChanged("draft A")
        self.b.stageDeleteChat("chata")
        self.assertTrue(self.b.undoDeleteChat())
        self.assertEqual(self.b.pendingDeleteId, "")
        self.assertIn("chata", self.ids())
        self.assertIn("chata", self.sidebar_ids())
        self.assertTrue(self.exists("chata"))
        self.assertEqual(self.b.currentChatId, "chata")
        self.assertEqual(self.texts(), ["hello A", "answer A"])
        self.assertEqual(self.b.composerDraft, "draft A")
        self.assertNotIn("chata", self.b._deleted_ids)
        self.assertFalse(self.b._pending_delete_timer.isActive())
        # Restored in its proper position (sorted by last update: C, B, A).
        self.assertEqual(self.ids(), ["chatc", "chatb", "chata"])
        # Saving still works after the restore.
        self.b._persist()
        self.assertTrue(self.exists("chata"))

    def test_undo_background_chat_opens_it_with_its_draft(self):
        self.b.openChat("chatb")
        self.b.composerTextChanged("draft B")
        self.b.openChat("chata")
        self.b.stageDeleteChat("chatb")
        self.assertTrue(self.b.undoDeleteChat())
        self.assertEqual(self.b.currentChatId, "chatb")
        self.assertEqual(self.texts(), ["hello B"])
        self.assertEqual(self.b.composerDraft, "draft B")

    def test_commit_removes_file_and_undo_is_noop(self):
        self.b.composerTextChanged("draft A")
        self.b.stageDeleteChat("chata")
        self.b.commitPendingDelete()
        self.assertFalse(self.exists("chata"))
        self.assertEqual(self.b.pendingDeleteId, "")
        self.assertNotIn("chata", self.b._composer_drafts)
        self.assertFalse(self.b.undoDeleteChat())
        self.assertFalse(self.exists("chata"))
        self.assertNotIn("chata", self.ids())

    def test_timer_expiration_commits(self):
        self.b.stageDeleteChat("chatb")
        self.b._pending_delete_timer.setInterval(30)
        end = time.time() + 3
        while self.exists("chatb") and time.time() < end:
            QAPP.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.exists("chatb"))
        self.assertEqual(self.b.pendingDeleteId, "")
        self.assertFalse(self.b.undoDeleteChat())

    def test_quit_commits_pending_delete(self):
        self.b.stageDeleteChat("chatb")
        self.b._on_about_to_quit()
        self.assertFalse(self.exists("chatb"))
        self.assertEqual(self.b.pendingDeleteId, "")

    def test_second_delete_commits_first(self):
        self.b.stageDeleteChat("chata")
        self.b.stageDeleteChat("chatb")
        self.assertFalse(self.exists("chata"))
        self.assertTrue(self.exists("chatb"))
        self.assertEqual(self.b.pendingDeleteId, "chatb")
        self.assertTrue(self.b.undoDeleteChat())
        self.assertTrue(self.exists("chatb"))
        self.assertFalse(self.exists("chata"))
        self.assertIn("chatb", self.ids())
        self.assertNotIn("chata", self.ids())

    def test_permanent_deleteChat_still_removes_immediately(self):
        self.b.deleteChat("chatb")
        self.assertFalse(self.exists("chatb"))
        self.assertEqual(self.b.pendingDeleteId, "")

    def test_staged_chat_is_not_resurrected_by_late_writes(self):
        self.b.stageDeleteChat("chatb")
        self.b._patch_saved("chatb", "u1", {"content": "late"})
        self.assertEqual(json.loads((app.CHATS / "chatb.json").read_text())["messages"][0]["content"], "hello B")

    def test_qml_has_confirmation_dialog_and_undo_toast(self):
        qml = ROOT / "src" / "qml"
        sidebar = (qml / "Sidebar.qml").read_text()
        main = (qml / "Main.qml").read_text()
        dialog = (qml / "DeleteChatDialog.qml").read_text()
        toast = (qml / "DeleteUndoToast.qml").read_text()
        self.assertIn("sidebar.deleteRequested(", sidebar)
        self.assertNotIn("backend.deleteChat(", sidebar)
        self.assertIn("onDeleteRequested:", main)
        self.assertIn("backend.stageDeleteChat(cid)", main)
        self.assertIn("DeleteUndoToast", main)
        self.assertIn('qsTr("Delete chat?")', dialog)
        self.assertIn('qsTr("Cancel")', dialog)
        self.assertIn('qsTr("Delete")', dialog)
        self.assertIn("Text.ElideRight", dialog)
        self.assertIn("backend.undoDeleteChat()", toast)
        self.assertIn("backend.commitPendingDelete()", toast)
        self.assertIn("Chat deleted", toast)


if __name__ == "__main__":
    unittest.main()
