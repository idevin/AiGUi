"""Sidebar marks chats that currently have a process running."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-sidebar-busy-test-")

import app  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


class SidebarBusyTests(unittest.TestCase):
    def setUp(self):
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.b._chat = {"id": "chat-a", "messages": []}

    def test_busy_marks_current_chat_and_clears(self):
        self.assertEqual(list(self.b.busyChatIds), [])
        self.b._set_busy(True)
        self.assertEqual(list(self.b.busyChatIds), ["chat-a"])
        self.b._set_busy(False)
        self.assertEqual(list(self.b.busyChatIds), [])

    def test_analysis_marks_its_own_chat(self):
        self.b._analysis_chats["u1"] = "chat-b"
        self.b._emit_busy_chats()
        self.assertEqual(list(self.b.busyChatIds), ["chat-b"])
        self.b._set_busy(True)
        self.assertEqual(list(self.b.busyChatIds), ["chat-a", "chat-b"])
        self.b._analysis_chats.pop("u1")
        self.b._emit_busy_chats()
        self.assertEqual(list(self.b.busyChatIds), ["chat-a"])
        self.b._set_busy(False)
        self.assertEqual(list(self.b.busyChatIds), [])

    def test_plan_marks_chat_where_it_started(self):
        self.b._plan_chat_id = "chat-c"
        self.b._set_plan_running(True)
        self.assertIn("chat-c", list(self.b.busyChatIds))
        self.b._set_plan_running(False)
        self.assertNotIn("chat-c", list(self.b.busyChatIds))

    def test_signal_fires_when_busy_changes(self):
        seen = []
        self.b.busyChatIdsChanged.connect(lambda: seen.append(list(self.b.busyChatIds)))
        self.b._set_busy(True)
        self.b._set_busy(False)
        self.assertEqual(seen, [["chat-a"], []])


if __name__ == "__main__":
    unittest.main()
