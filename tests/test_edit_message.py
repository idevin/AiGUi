"""Edit a user message: update text, keep attachments, truncate later turns, persist, resend."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-edit-test-")

import app  # noqa: E402


def user(text):
    return {"msgRole": "user", "msgText": text, "kind": "text", "uid": ""}


def assistant(text):
    return {"msgRole": "assistant", "msgText": text, "kind": "text", "uid": ""}


def attachment(kind="file", name="doc.pdf"):
    return {"msgRole": "user", "msgText": "", "kind": kind, "card": {"name": name, "path": "/tmp/" + name}, "uid": "att1"}


class EditMessageTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtGui import QGuiApplication
        self.qapp = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-edit-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.b = app.Backend(app.MessagesModel(self.qapp), self.qapp)
        self.b.status_timer.stop()
        self.b._chat = {"id": "c1", "title": "t", "messages": []}
        self.launched = []
        self.b._launch_from_history = lambda: self.launched.append(
            [m.get("msgText") for m in self.b.msgs.items if m.get("msgRole") == "user" and (m.get("kind") or "text") == "text"])
        self.b._maybe_translate_turn = lambda text: False
        self.b._maybe_video_turn = lambda text: False
        self.b._maybe_music_turn = lambda text: False
        self.b._busy = False

    def load(self, items):
        self.b.msgs.reset([dict(m) for m in items])

    def saved(self):
        return json.loads((app.CHATS / "c1.json").read_text())["messages"]

    def test_edit_updates_text_truncates_and_resends(self):
        self.load([user("hello"), assistant("hi"), user("second"), assistant("two")])
        self.assertTrue(self.b.beginEditMessage(0))
        self.assertEqual(self.b.editingMessageIndex, 0)
        self.assertTrue(self.b.editAndResendMessage(0, "  hello edited  "))
        items = self.b.msgs.items
        self.assertEqual(items[0]["msgText"], "hello edited")
        self.assertEqual(self.launched, [["hello edited"]])
        # launch appends the streaming assistant reply placeholder
        self.assertEqual(len(items), 1)
        self.assertEqual(self.b.editingMessageIndex, -1)
        saved = self.saved()
        self.assertEqual(saved[0]["content"], "hello edited")
        self.assertFalse(any(m["content"] in ("hi", "second", "two") for m in saved))

    def test_edit_preserves_attachments(self):
        self.load([user("summarize"), attachment("file"), attachment("image", "pic.png"), assistant("summary")])
        self.assertTrue(self.b.messageHasAttachments(0))
        self.assertTrue(self.b.editAndResendMessage(0, "translate"))
        items = self.b.msgs.items
        self.assertEqual([m.get("kind") for m in items[:3]], ["text", "file", "image"])
        self.assertEqual(items[1]["card"]["name"], "doc.pdf")
        self.assertEqual(items[2]["card"]["name"], "pic.png")
        self.assertEqual(items[0]["msgText"], "translate")
        self.assertEqual(self.launched, [["translate"]])

    def test_edit_earlier_message_in_multiturn(self):
        self.load([user("one"), assistant("a1"), user("two"), assistant("a2"), user("three"), assistant("a3")])
        self.assertTrue(self.b.editAndResendMessage(2, "two edited"))
        items = self.b.msgs.items
        self.assertEqual([m["msgText"] for m in items[:3]], ["one", "a1", "two edited"])
        self.assertEqual(len(items), 3)
        self.assertEqual([m["content"] for m in self.saved()], ["one", "a1", "two edited"])

    def test_edit_routes_through_skills(self):
        self.load([user("video of a cat"), assistant("old")])
        calls = []
        self.b._maybe_video_turn = lambda text: calls.append(text) or True
        self.assertTrue(self.b.editAndResendMessage(0, "video of a dog"))
        self.assertEqual(calls, ["video of a dog"])
        self.assertEqual(self.launched, [])
        self.assertEqual(self.saved()[0]["content"], "video of a dog")

    def test_rejections(self):
        self.load([user("one"), assistant("a1"), user("")])
        # invalid index
        self.assertFalse(self.b.editAndResendMessage(-1, "x"))
        self.assertFalse(self.b.editAndResendMessage(99, "x"))
        self.assertFalse(self.b.beginEditMessage(42))
        # assistant message
        self.assertFalse(self.b.editAndResendMessage(1, "x"))
        self.assertFalse(self.b.beginEditMessage(1))
        # empty text without attachments
        self.assertFalse(self.b.editAndResendMessage(0, "   "))
        # busy
        self.b._busy = True
        self.assertFalse(self.b.beginEditMessage(0))
        self.assertFalse(self.b.editAndResendMessage(0, "changed"))
        self.b._busy = False
        self.assertEqual([m["msgText"] for m in self.b.msgs.items], ["one", "a1", ""])
        self.assertEqual(self.launched, [])

    def test_empty_text_allowed_with_attachment(self):
        self.load([user("describe"), attachment("image", "p.png"), assistant("desc")])
        self.assertTrue(self.b.editAndResendMessage(0, ""))
        self.assertEqual(self.b.msgs.items[0]["msgText"], "")
        self.assertEqual(self.b.msgs.items[1]["kind"], "image")
        self.assertEqual(len(self.launched), 1)

    def test_cancel_and_chat_switch_clear_edit_mode(self):
        self.load([user("one"), assistant("a1")])
        self.b.beginEditMessage(0)
        self.b.cancelEditMessage()
        self.assertEqual(self.b.editingMessageIndex, -1)
        self.b.beginEditMessage(0)
        self.b.newChat()
        self.assertEqual(self.b.editingMessageIndex, -1)
        self.load([user("one")])
        self.b.beginEditMessage(0)
        self.b._set_busy(True)
        self.assertEqual(self.b.editingMessageIndex, -1)


if __name__ == "__main__":
    unittest.main()
