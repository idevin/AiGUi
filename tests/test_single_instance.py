"""Only one AiGUi instance per user and data directory; a second launch activates the first."""
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-single-test-")

import single_instance as si  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402

QAPP = QCoreApplication.instance() or QCoreApplication([])


def wait_for(predicate, timeout_ms=3000):
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        QAPP.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def leave_stale_socket(name):
    """Bind a Unix socket at /tmp/<name> and die without unlinking it, like a crashed app."""
    code = ("import socket, os, sys\n"
            "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
            "s.bind(sys.argv[1])\n"
            "os._exit(0)\n")
    subprocess.run([sys.executable, "-c", code, f"/tmp/{name}"], check=True)


class SingleInstanceTests(unittest.TestCase):
    def setUp(self):
        self.guards = []

    def tearDown(self):
        for g in self.guards:
            g.close()

    def guard(self, data_dir):
        g = si.SingleInstance(data_dir, connect_timeout_ms=800)
        self.guards.append(g)
        return g

    def new_dir(self):
        return Path(tempfile.mkdtemp(prefix="aigui-single-home-")) / "data"

    def test_name_contains_uid_and_path_hash(self):
        d = self.new_dir()
        name = si.instance_name(d)
        self.assertTrue(name.startswith(f"aigui-{os.getuid()}-"))
        self.assertEqual(len(name.rsplit("-", 1)[1]), 12)
        self.assertEqual(name, si.instance_name(str(d) + "/"))

    def test_primary_acquires_lock(self):
        g = self.guard(self.new_dir())
        self.assertTrue(g.acquire())
        self.assertTrue(g.is_primary)
        self.assertTrue(g.lock_path.exists())

    def test_secondary_notifies_primary_and_is_not_primary(self):
        d = self.new_dir()
        primary = self.guard(d)
        self.assertTrue(primary.acquire())
        seen = []
        primary.activated.connect(lambda: seen.append(1))
        second = self.guard(d)
        self.assertFalse(second.acquire())
        self.assertTrue(second.notified_primary)
        self.assertFalse(second.is_primary)
        self.assertTrue(wait_for(lambda: len(seen) >= 1))
        self.assertEqual(seen, [1])
        # primary keeps the lock afterwards; another launch activates it again
        third = self.guard(d)
        self.assertFalse(third.acquire())
        self.assertTrue(wait_for(lambda: len(seen) >= 2))

    def test_stale_socket_is_cleaned_up(self):
        d = self.new_dir()
        name = si.instance_name(d)
        leave_stale_socket(name)
        self.assertTrue(os.path.exists(f"/tmp/{name}"))
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        with self.assertRaises(OSError):
            probe.connect(f"/tmp/{name}")
        probe.close()
        g = self.guard(d)
        self.assertTrue(g.acquire())
        self.assertTrue(g.is_primary)
        seen = []
        g.activated.connect(lambda: seen.append(1))
        second = self.guard(d)
        self.assertFalse(second.acquire())
        self.assertTrue(wait_for(lambda: seen == [1]))

    def test_stale_lock_of_dead_process_is_taken_over(self):
        d = self.new_dir()
        d.mkdir(parents=True)
        name = si.instance_name(d)
        code = ("import sys\n"
                "from PySide6.QtCore import QLockFile\n"
                "l = QLockFile(sys.argv[1]); l.tryLock(0)\n"
                "import os; os._exit(0)\n")
        subprocess.run([sys.executable, "-c", code, str(d / f"{name}.lock")], check=True)
        self.assertTrue((d / f"{name}.lock").exists())
        leave_stale_socket(name)
        g = self.guard(d)
        self.assertTrue(g.acquire())

    def test_different_data_dirs_are_independent(self):
        a, b = self.new_dir(), self.new_dir()
        ga, gb = self.guard(a), self.guard(b)
        self.assertNotEqual(ga.name, gb.name)
        self.assertTrue(ga.acquire())
        self.assertTrue(gb.acquire())
        seen_a, seen_b = [], []
        ga.activated.connect(lambda: seen_a.append(1))
        gb.activated.connect(lambda: seen_b.append(1))
        second_b = self.guard(b)
        self.assertFalse(second_b.acquire())
        self.assertTrue(wait_for(lambda: seen_b == [1]))
        wait_for(lambda: False, 200)
        self.assertEqual(seen_a, [])

    def test_close_releases_lock_for_next_launch(self):
        d = self.new_dir()
        g = self.guard(d)
        self.assertTrue(g.acquire())
        g.close()
        again = self.guard(d)
        self.assertTrue(again.acquire())

    def test_second_process_exits_zero_and_activates_primary(self):
        home = Path(tempfile.mkdtemp(prefix="aigui-single-proc-"))
        marker = home / "activated.txt"
        primary_code = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(ROOT / "src")!r})
            from PySide6.QtCore import QCoreApplication
            import single_instance as si
            app = QCoreApplication([])
            g = si.SingleInstance({str(home / "data")!r})
            assert g.acquire()
            def on_activate():
                open({str(marker)!r}, "a").write("activate\\n")
            g.activated.connect(on_activate)
            print("ready", flush=True)
            app.exec()
        """)
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", AIGUI_HOME=str(home))
        primary = subprocess.Popen([sys.executable, "-c", primary_code], env=env,
                                   stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(primary.stdout.readline().strip(), "ready")
            second = subprocess.run([sys.executable, str(ROOT / "src" / "app.py")], env=env,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(second.returncode, 0, second.stderr)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not marker.exists():
                time.sleep(0.05)
            self.assertTrue(marker.exists(), "primary did not receive activate")
            self.assertIsNone(primary.poll(), "primary exited")
        finally:
            primary.terminate()
            primary.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
