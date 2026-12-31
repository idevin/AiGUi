"""Model downloads wait for the network and resume the .part file automatically (Video + Music)."""
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

TMP = Path(tempfile.mkdtemp(prefix="aigui-resume-test-"))
os.environ["AIGUI_COMFY_MODELS"] = str(TMP / "models")

import model_download as md  # noqa: E402
import music_gen as mg  # noqa: E402
import video_gen as vg  # noqa: E402

PAYLOAD = os.urandom(2 * 1024 * 1024)


class FlakyHandler(BaseHTTPRequestHandler):
    """Serves PAYLOAD with Range support; behaviour is controlled by class attributes."""
    offline = False          # close the connection without answering (like a dropped link)
    drop_after = 0           # send this many body bytes, then kill the connection (once per drop_times)
    drop_times = 0
    stall = False            # send headers + a little data, then hang without sending more
    status = 0               # if set, answer with this HTTP error code
    ranges = []
    lock = threading.Lock()

    def log_message(self, *a):
        pass

    def do_GET(self):
        cls = FlakyHandler
        if cls.offline:
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return
        if cls.status:
            self.send_response(cls.status); self.end_headers(); return
        rng = self.headers.get("Range")
        with cls.lock:
            cls.ranges.append(rng)
        start = int(rng[6:].split("-")[0]) if rng and rng.startswith("bytes=") else 0
        body = PAYLOAD[start:]
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(PAYLOAD) - 1}/{len(PAYLOAD)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            if cls.stall:
                self.wfile.write(body[:1024]); self.wfile.flush()
                time.sleep(8)
                return
            if cls.drop_times > 0 and cls.drop_after:
                with cls.lock:
                    cls.drop_times -= 1
                self.wfile.write(body[:cls.drop_after]); self.wfile.flush()
                self.close_connection = True
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return
            for i in range(0, len(body), 256 * 1024):
                self.wfile.write(body[i:i + 256 * 1024])
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


class ResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FlakyHandler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.saved_backoff = md.BACKOFF
        cls.saved_timeout = md.READ_TIMEOUT
        md.BACKOFF = (0.2, 0.3, 0.4, 0.5)

    @classmethod
    def tearDownClass(cls):
        md.BACKOFF = cls.saved_backoff
        md.READ_TIMEOUT = cls.saved_timeout
        cls.srv.shutdown()

    def setUp(self):
        FlakyHandler.offline = False
        FlakyHandler.drop_after = 0
        FlakyHandler.drop_times = 0
        FlakyHandler.stall = False
        FlakyHandler.status = 0
        FlakyHandler.ranges = []
        self.dir = TMP / f"models-{self._testMethodName}"
        vg.MODELS_DIR = self.dir
        mg.MODELS_DIR = self.dir
        self.saved_v = vg.MODELS["ltx-2b"]["files"]
        self.saved_m = mg.MODELS["ace1"]["files"]
        vg.MODELS["ltx-2b"]["files"] = [{"name": "v.safetensors", "dir": "checkpoints",
                                         "url": self.base + "/v", "size": len(PAYLOAD)}]
        mg.MODELS["ace1"]["files"] = [{"name": "m.safetensors", "dir": "checkpoints",
                                       "url": self.base + "/m", "size": len(PAYLOAD)}]

    def tearDown(self):
        vg.MODELS["ltx-2b"]["files"] = self.saved_v
        mg.MODELS["ace1"]["files"] = self.saved_m
        FlakyHandler.offline = False
        FlakyHandler.stall = False

    def _cases(self):
        return [(vg, vg.Downloader, "ltx-2b", "v.safetensors"), (mg, mg.Downloader, "ace1", "m.safetensors")]

    def _part(self, name):
        return self.dir / "checkpoints" / (name + ".part")

    def _dest(self, name):
        return self.dir / "checkpoints" / name

    def _wait_state(self, d, state, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if d.state == state:
                return True
            time.sleep(0.02)
        return False

    def test_midstream_drop_waits_and_resumes_with_range(self):
        for mod, cls, model, name in self._cases():
            with self.subTest(mod=mod.__name__):
                FlakyHandler.ranges = []
                FlakyHandler.drop_after = 700 * 1024
                FlakyHandler.drop_times = 1
                snaps = []
                d = cls(on_change=snaps.append, chunk=64 * 1024)
                # Go offline right after the drop so the retry fails and the wait state is observable.
                def go_offline():
                    end = time.monotonic() + 5
                    while time.monotonic() < end and not self._part(name).exists():
                        time.sleep(0.01)
                    time.sleep(0.05)
                    FlakyHandler.offline = True
                t = threading.Thread(target=go_offline); t.start()
                d.start(model)
                self.assertTrue(self._wait_state(d, "waiting_network", 10), d.snapshot())
                t.join()
                self.assertTrue(d.running)
                self.assertTrue(self._part(name).exists())
                self.assertGreater(self._part(name).stat().st_size, 0)
                snap = d.snapshot()
                self.assertEqual(snap["state"], "waiting_network")
                self.assertGreater(snap["done"], 0)
                time.sleep(0.6)  # a few retries while offline: .part must survive
                self.assertTrue(self._part(name).exists())
                kept = self._part(name).stat().st_size
                FlakyHandler.offline = False
                d.wait(15)
                self.assertEqual(d.snapshot()["state"], "done", d.snapshot())
                self.assertEqual(self._dest(name).read_bytes(), PAYLOAD)
                self.assertFalse(self._part(name).exists())
                self.assertIn(f"bytes={kept}-", FlakyHandler.ranges)
                self.assertIn("waiting_network", [s["state"] for s in snaps])
                self.assertEqual(snaps[-1]["percent"], 100)

    def test_initial_offline_waits_then_completes(self):
        for mod, cls, model, name in self._cases():
            with self.subTest(mod=mod.__name__):
                FlakyHandler.offline = True
                d = cls(chunk=64 * 1024)
                d.start(model)
                self.assertTrue(self._wait_state(d, "waiting_network", 10), d.snapshot())
                self.assertEqual(d.snapshot()["done"], 0)
                self.assertTrue(d.running)
                FlakyHandler.offline = False
                d.wait(15)
                self.assertEqual(d.snapshot()["state"], "done", d.snapshot())
                self.assertEqual(self._dest(name).read_bytes(), PAYLOAD)

    def test_dns_failure_waits(self):
        vg.MODELS["ltx-2b"]["files"] = [{"name": "v.safetensors", "dir": "checkpoints",
                                         "url": "http://nonexistent.invalid/v", "size": len(PAYLOAD)}]
        # Some networks resolve unknown .invalid names; simulate a DNS failure deterministically.
        original = socket.getaddrinfo

        def resolve(host, *args, **kwargs):
            if host in ("nonexistent.invalid", b"nonexistent.invalid"):
                raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
            return original(host, *args, **kwargs)

        d = vg.Downloader()
        with mock.patch.object(socket, "getaddrinfo", side_effect=resolve):
            try:
                d.start("ltx-2b")
                self.assertTrue(self._wait_state(d, "waiting_network", 15), d.snapshot())
                t0 = time.monotonic()
                d.cancel()
                d.wait(2)
                self.assertFalse(d.running)
                self.assertLess(time.monotonic() - t0, 1.0)
                self.assertEqual(d.state, "cancelled")
            finally:
                if d.running:
                    d.cancel()
                    d.wait(2)

    def test_cancel_while_waiting_is_prompt(self):
        for mod, cls, model, name in self._cases():
            with self.subTest(mod=mod.__name__):
                FlakyHandler.offline = True
                d = cls()
                d.start(model)
                self.assertTrue(self._wait_state(d, "waiting_network", 10))
                md_backoff = md.BACKOFF
                md.BACKOFF = (15.0,)  # long wait: cancel must still be immediate
                try:
                    time.sleep(0.3)
                    t0 = time.monotonic()
                    d.cancel()
                    d.wait(2)
                    self.assertFalse(d.running)
                    self.assertLess(time.monotonic() - t0, 1.0)
                finally:
                    md.BACKOFF = md_backoff
                self.assertEqual(d.state, "cancelled")

    def test_permanent_404_and_403_fail_fast(self):
        for code in (404, 403, 401):
            with self.subTest(code=code):
                FlakyHandler.status = code
                d = vg.Downloader()
                t0 = time.monotonic()
                d.start("ltx-2b")
                d.wait(5)
                self.assertFalse(d.running)
                self.assertLess(time.monotonic() - t0, 2.0)
                snap = d.snapshot()
                self.assertEqual(snap["state"], "error")
                self.assertIn(str(code), snap["error"])

    def test_transient_503_retries(self):
        FlakyHandler.status = 503
        d = mg.Downloader()
        d.start("ace1")
        self.assertTrue(self._wait_state(d, "waiting_network", 5), d.snapshot())
        FlakyHandler.status = 0
        d.wait(15)
        self.assertEqual(d.state, "done")
        self.assertEqual(self._dest("m.safetensors").read_bytes(), PAYLOAD)

    def test_stalled_connection_times_out_and_resumes(self):
        md.READ_TIMEOUT = 1
        try:
            FlakyHandler.stall = True
            d = vg.Downloader(chunk=64 * 1024)
            d.start("ltx-2b")
            self.assertTrue(self._wait_state(d, "waiting_network", 10), d.snapshot())
            self.assertTrue(self._part("v.safetensors").exists())
            FlakyHandler.stall = False
            d.wait(15)
            self.assertEqual(d.state, "done", d.snapshot())
            self.assertEqual(self._dest("v.safetensors").read_bytes(), PAYLOAD)
            self.assertTrue(any(r and r.startswith("bytes=") for r in FlakyHandler.ranges), FlakyHandler.ranges)
        finally:
            md.READ_TIMEOUT = self.saved_timeout

    def test_backoff_schedule(self):
        self.assertEqual([md.backoff_delay(i) for i in range(6)], [0.2, 0.3, 0.4, 0.5, 0.5, 0.5])
        md.BACKOFF = self.saved_backoff
        try:
            self.assertEqual([md.backoff_delay(i) for i in range(6)], [2.0, 5.0, 10.0, 15.0, 15.0, 15.0])
        finally:
            md.BACKOFF = (0.2, 0.3, 0.4, 0.5)

    def test_plugin_reports_waiting_without_error(self):
        from plugins import video as pv
        host = type("H", (), {"video_download_snapshot": lambda self: {
            "running": True, "model": "ltx-2b", "state": "waiting_network", "percent": 34,
            "done": 1, "total": 3, "file": "v"}})()
        plugin = pv.VideoPlugin.__new__(pv.VideoPlugin)
        plugin.host = host
        plugin.get = lambda key: "ltx-2b"
        info = plugin.download_info()
        self.assertEqual(info["state"], "waiting_network")
        self.assertEqual(info["text"], "Waiting for network… (34%)")
        self.assertEqual(info["percent"], 34)


if __name__ == "__main__":
    unittest.main()
