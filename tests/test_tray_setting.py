"""Close to system tray: default, persistence, toggling and the hide-on-close decision."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_HOME = tempfile.mkdtemp(prefix="aigui-tray-test-")
os.environ["AIGUI_HOME"] = _HOME

import app  # noqa: E402


def fresh_backend():
    from PySide6.QtGui import QGuiApplication
    qapp = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    msgs = app.MessagesModel(qapp)
    b = app.Backend(msgs, qapp)
    b.status_timer.stop()
    return qapp, b


class LogicTests(unittest.TestCase):
    def test_should_minimize(self):
        f = app.should_minimize_to_tray
        self.assertTrue(f(True, True, False))
        self.assertFalse(f(True, True, True))     # quitting
        self.assertFalse(f(False, True, False))   # disabled
        self.assertFalse(f(True, False, False))   # no tray


class SettingTests(unittest.TestCase):
    def setUp(self):
        app.SETTINGS.unlink(missing_ok=True)

    def test_default_on(self):
        _, b = fresh_backend()
        self.assertTrue(b.closeToTray)
        self.assertFalse(b.trayAvailable)  # offscreen: no tray, closing quits as before

    def test_toggle_persists(self):
        _, b = fresh_backend()
        b._set_ctt(False)
        self.assertFalse(b.closeToTray)
        self.assertFalse(json.loads(app.SETTINGS.read_text())["close_to_tray"])
        _, b2 = fresh_backend()
        self.assertFalse(b2.closeToTray)
        b2._set_ctt(True)
        self.assertTrue(json.loads(app.SETTINGS.read_text())["close_to_tray"])
        _, b3 = fresh_backend()
        self.assertTrue(b3.closeToTray)

    def test_backend_decision(self):
        _, b = fresh_backend()
        self.assertFalse(b.minimizeToTrayOnClose())  # tray unavailable offscreen
        b._tray_available = True
        self.assertTrue(b.minimizeToTrayOnClose())
        b._quitting = True
        self.assertFalse(b.minimizeToTrayOnClose())
        b._quitting = False
        b._set_ctt(False)
        self.assertFalse(b.minimizeToTrayOnClose())

    def test_setup_tray_offscreen_is_noop(self):
        qapp, b = fresh_backend()
        self.assertIsNone(app.setup_tray(qapp, b, None))
        self.assertFalse(b.trayAvailable)


class TrayAppTests(unittest.TestCase):
    def test_qapplication_offscreen_no_crash(self):
        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "from PySide6.QtWidgets import QApplication\n"
            "import app\n"
            "a = QApplication(sys.argv[:1])\n"
            "b = app.Backend(app.MessagesModel(a), a)\n"
            "b.status_timer.stop()\n"
            "print('tray', app.setup_tray(a, b, None), b.trayAvailable)\n"
            "b.quitApp(); print('quitting', b.quitting)\n"
        ) % str(ROOT / "src")
        import subprocess
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", AIGUI_HOME=tempfile.mkdtemp(prefix="aigui-tray-qa-"))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tray None False", r.stdout)
        self.assertIn("quitting True", r.stdout)


if __name__ == "__main__":
    unittest.main()
