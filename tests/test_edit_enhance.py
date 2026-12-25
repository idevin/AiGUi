"""Inline message editor: dedicated prompt enhancement that never touches the composer."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-edit-enhance-test-")

import app  # noqa: E402
import prompt_enhancer as pe  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def user(text):
    return {"msgRole": "user", "msgText": text, "kind": "text", "uid": ""}


class EditEnhanceTests(unittest.TestCase):
    def setUp(self):
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.b._current_model = "test-model"
        self.msgs.reset([user("make it shorter")])
        self.orig = pe.enhance
        self.results = []
        self.composer = []
        self.b.editEnhanceFinished.connect(lambda ok, t, e: self.results.append((ok, t, e)))
        self.b.enhanceFinished.connect(lambda ok, t, e: self.composer.append((ok, t, e)))

    def tearDown(self):
        pe.enhance = self.orig

    def wait(self, pred, timeout=5):
        end = time.time() + timeout
        while time.time() < end and not pred():
            QAPP.processEvents()
            time.sleep(0.01)
        return pred()

    def test_result_goes_to_editor_signal_only(self):
        pe.enhance = lambda draft, model, cancel=None: "Make it shorter, please."
        self.assertTrue(self.b.beginEditMessage(0))
        self.b.enhanceEditPrompt("make it shorter")
        self.assertTrue(self.b.editEnhancing)
        self.assertTrue(self.wait(lambda: self.results))
        self.assertEqual(self.results, [(True, "Make it shorter, please.", "")])
        self.assertEqual(self.composer, [])
        self.assertFalse(self.b.editEnhancing)
        self.assertFalse(self.b.enhancing)

    def test_ignored_when_not_editing_or_empty(self):
        pe.enhance = lambda draft, model, cancel=None: "x"
        self.b.enhanceEditPrompt("make it shorter")
        self.assertFalse(self.b.editEnhancing)
        self.b.beginEditMessage(0)
        self.b.enhanceEditPrompt("   ")
        self.assertFalse(self.b.editEnhancing)

    def test_cancel_edit_cancels_enhancement(self):
        started = []

        def slow(draft, model, cancel=None):
            started.append(1)
            while not cancel.is_set():
                time.sleep(0.01)
            raise pe.EnhanceCancelled()

        pe.enhance = slow
        self.b.beginEditMessage(0)
        self.b.enhanceEditPrompt("make it shorter")
        self.assertTrue(self.wait(lambda: started))
        self.b.cancelEditMessage()
        self.assertFalse(self.b.editEnhancing)
        self.assertTrue(self.wait(lambda: self.results))
        self.assertEqual(self.results[-1][0], False)
        self.assertEqual(self.results[-1][1], "")

    def test_qml_editor_has_wand_and_no_hint(self):
        qml = (ROOT / "src" / "qml" / "MessageDelegate.qml").read_text(encoding="utf-8")
        self.assertNotIn("Enter to save and resend", qml)
        self.assertIn('objectName: "userEditEnhanceButton"', qml)
        self.assertIn("backend.enhanceEditPrompt(editArea.text)", qml)
        self.assertIn('selectionColor: "#f4f4f8"', qml)
        self.assertIn('selectedTextColor: "#141418"', qml)


if __name__ == "__main__":
    unittest.main()
