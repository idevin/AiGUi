"""Regression tests for the Stems model downloader, using a local HTTP server."""
from __future__ import annotations

import ast
import hashlib
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import model_download as md  # noqa: E402
import stems_gen as sg  # noqa: E402

PAYLOAD = bytes(range(256)) * 1024  # 256 KiB


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server
        rng = self.headers.get("Range")
        s.ranges.append(rng)
        if s.failures > 0:
            s.failures -= 1
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        body = s.body
        start = 0
        if rng and not s.ignore_range:
            start = int(rng.removeprefix("bytes=").split("-")[0])
        if start >= len(body) and start:
            self.send_response(416)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        self.send_header("Content-Length", str(len(body) - start))
        self.send_header("Connection", "close")
        self.end_headers()
        data = body[start:]
        if s.drop:
            s.drop = False
            data = data[:len(data) // 2]
        self.close_connection = True
        try:
            self.wfile.write(data)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


class StemsDownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="aigui-stems-download-")
        self.dir = Path(self.tmp.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.ranges = []
        self.server.body = PAYLOAD
        self.server.failures = 0
        self.server.drop = False
        self.server.ignore_range = False
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        spec = {
            "name": "weights.pt",
            "url": f"http://127.0.0.1:{self.server.server_address[1]}/weights.pt",
            "size": len(PAYLOAD),
            "sha256": hashlib.sha256(PAYLOAD).hexdigest(),
        }
        self.dest = self.dir / spec["name"]
        self.part = self.dir / "weights.pt.part"
        self.patches = [
            mock.patch.object(sg, "MODELS_DIR", self.dir),
            mock.patch.dict(sg.MODELS, {"test": {"id": "test", "files": [spec]}}),
            mock.patch.object(md, "backoff_delay", return_value=0.02),
            mock.patch.dict("os.environ", {"no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost"}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def run_download(self):
        snaps = []
        d = sg.Downloader(on_change=snaps.append, chunk=16 * 1024)
        self.assertTrue(d.start("test"))
        d.wait(10)
        if d.running:
            d.cancel()
            d.wait(2)
            self.fail(f"download did not finish: {d.snapshot()}")
        return d, snaps

    def test_download_verifies_and_installs(self):
        d, _ = self.run_download()
        self.assertEqual(d.state, "done", d.snapshot())
        self.assertEqual(self.dest.read_bytes(), PAYLOAD)
        self.assertFalse(self.part.exists())
        self.assertTrue(sg.model_ready("test"))
        self.assertEqual(self.server.ranges, [None])
        self.assertFalse(sg.Downloader().start("test"))
        self.assertEqual(len(self.server.ranges), 1)

    def test_resume_existing_part(self):
        self.part.write_bytes(PAYLOAD[:70000])
        d, _ = self.run_download()
        self.assertEqual(d.state, "done", d.snapshot())
        self.assertEqual(self.server.ranges, ["bytes=70000-"])
        self.assertEqual(self.dest.read_bytes(), PAYLOAD)
        self.assertFalse(self.part.exists())

    def test_complete_part_is_verified_without_request(self):
        self.part.write_bytes(PAYLOAD)
        d, _ = self.run_download()
        self.assertEqual(d.state, "done", d.snapshot())
        self.assertEqual(self.dest.read_bytes(), PAYLOAD)
        self.assertEqual(self.server.ranges, [])

    def test_server_ignoring_range_restarts_cleanly(self):
        self.part.write_bytes(PAYLOAD[:1000])
        self.server.ignore_range = True
        d, _ = self.run_download()
        self.assertEqual(d.state, "done", d.snapshot())
        self.assertEqual(self.dest.read_bytes(), PAYLOAD)

    def test_interrupted_download_waits_and_resumes(self):
        self.server.failures = 1
        self.server.drop = True
        d, snaps = self.run_download()
        self.assertEqual(d.state, "done", d.snapshot())
        self.assertIn("waiting_network", [s["state"] for s in snaps])
        self.assertTrue(any(r and r != "bytes=0-" for r in self.server.ranges), self.server.ranges)
        self.assertEqual(self.dest.read_bytes(), PAYLOAD)

    def test_cancel_keeps_part_and_restart_resumes(self):
        d = sg.Downloader(chunk=16 * 1024)
        original = md.download_file

        def cancellable(*args, **kwargs):
            progress = kwargs["on_progress"]

            def stop(got, total):
                progress(got, total)
                if 0 < got < len(PAYLOAD):
                    d.cancel()

            kwargs["on_progress"] = stop
            return original(*args, **kwargs)

        with mock.patch.object(md, "download_file", side_effect=cancellable):
            d.start("test")
            d.wait(10)
        d.wait(10)
        self.assertFalse(d.running)
        self.assertEqual(d.state, "cancelled", d.snapshot())
        self.assertFalse(self.dest.exists())
        self.assertTrue(self.part.exists())
        kept = self.part.stat().st_size
        self.assertGreater(kept, 0)
        self.assertLess(kept, len(PAYLOAD))

        d2, _ = self.run_download()
        self.assertEqual(d2.state, "done", d2.snapshot())
        self.assertEqual(self.server.ranges[-1], f"bytes={kept}-")
        self.assertEqual(self.dest.read_bytes(), PAYLOAD)

    def test_cancel_while_waiting_for_network(self):
        self.server.failures = 1000
        waiting = threading.Event()
        with mock.patch.object(md, "backoff_delay", return_value=10.0):
            d = sg.Downloader(on_change=lambda s: waiting.set() if s["state"] == "waiting_network" else None)
            d.start("test")
            self.assertTrue(waiting.wait(5), d.snapshot())
            d.cancel()
            d.wait(3)
            self.assertFalse(d.running)
            self.assertEqual(d.state, "cancelled", d.snapshot())
        self.assertFalse(self.dest.exists())

    def assert_rejected(self, message):
        d, _ = self.run_download()
        self.assertEqual(d.state, "error", d.snapshot())
        self.assertIn(message, d.error)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.part.exists())

    def test_short_and_oversized_files_are_rejected(self):
        for body in (PAYLOAD[:-10], PAYLOAD + b"extra"):
            with self.subTest(size=len(body)):
                self.server.body = body
                self.assert_rejected("Size mismatch")

    def test_hash_mismatch_is_rejected(self):
        self.server.body = b"X" + PAYLOAD[1:]
        self.assert_rejected("SHA-256 mismatch")
        self.server.body = PAYLOAD
        d, _ = self.run_download()
        self.assertEqual(d.state, "done", d.snapshot())
        self.assertEqual(self.dest.read_bytes(), PAYLOAD)


class ModuleReferenceTests(unittest.TestCase):
    def test_stems_references_only_existing_model_download_attributes(self):
        tree = ast.parse((ROOT / "src" / "stems_gen.py").read_text())
        aliases = set()
        missing = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "model_download":
                        aliases.add(a.asname or a.name)
            elif isinstance(node, ast.ImportFrom) and node.module == "model_download":
                for a in node.names:
                    if not hasattr(md, a.name):
                        missing.append(a.name)
        self.assertTrue(aliases, "stems_gen.py no longer imports model_download")
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
                if not hasattr(md, node.attr):
                    missing.append(f"{node.attr} (line {node.lineno})")
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                  and len(node.args) >= 2 and isinstance(node.args[0], ast.Name) and node.args[0].id in aliases
                  and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                if not hasattr(md, node.args[1].value):
                    missing.append(node.args[1].value)
        self.assertEqual(missing, [], "stems_gen.py references missing model_download attributes")


if __name__ == "__main__":
    unittest.main()
