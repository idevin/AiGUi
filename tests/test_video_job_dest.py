"""Regression: the video job thread must use the captured output path (no UnboundLocalError on 'dest')."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-video-dest-test-")

import app  # noqa: E402
import video_gen as vg  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


class VideoJobDestTests(unittest.TestCase):
    def setUp(self):
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.done, self.failed, self.poster_calls = [], [], []
        self.b.worker.videoDone.connect(lambda uid, res: self.done.append((uid, dict(res))))
        self.b.worker.videoFailed.connect(lambda uid, err: self.failed.append((uid, err)))
        self.saved = {n: getattr(vg, n) for n in ("generate", "edit_video", "probe", "poster")}
        vg.probe = lambda p: {"width": 64, "height": 64, "duration": 3.0}

        def poster(video, dest, at=0.2):
            self.poster_calls.append((Path(video), Path(dest)))
            return Path(dest)
        vg.poster = poster

    def tearDown(self):
        for n, f in self.saved.items():
            setattr(vg, n, f)

    def wait(self, timeout=5):
        end = time.time() + timeout
        while time.time() < end and not (self.done or self.failed):
            QAPP.processEvents()
            time.sleep(0.01)
        QAPP.processEvents()

    def job(self, kind="t2v", **kw):
        d = Path(tempfile.mkdtemp(prefix="aigui-video-dest-out-"))
        job = {"uid": "vid" + kind, "dest": str(d / "out.mp4"), "kind": kind, "prompt": "gnomes jumping over houses",
               "model": vg.DEFAULT_MODEL, "style": "default", "seconds": 3, "image": "", "video": "",
               "strength": 0.6, "enhance": False}
        job.update(kw)
        return job

    def test_generate_uses_captured_dest(self):
        seen = []

        def generate(prompt, dest, **kw):
            seen.append(Path(dest))
            Path(dest).write_bytes(b"mp4")
            return {"path": str(dest), "model": kw.get("model_id"), "label": "x", "seed": 1,
                    "elapsed_s": 0.1, "mode": "t2v", "width": 64, "height": 64, "duration": 3.0}
        vg.generate = generate
        job = self.job()
        self.b._video_cancel = None
        self.b._run_video_job(job)
        self.wait()
        self.assertEqual(self.failed, [], "video job failed")
        self.assertEqual(len(self.done), 1)
        self.assertEqual(seen, [Path(job["dest"])])
        self.assertEqual(self.poster_calls, [(Path(job["dest"]), Path(job["dest"]).with_suffix(".jpg"))])

    def test_partial_result_path_gets_the_poster(self):
        def generate(prompt, dest, **kw):
            partial = Path(dest).with_name(Path(dest).stem + ".partial.mp4")
            partial.write_bytes(b"mp4")
            return {"path": str(partial), "partial": True, "stopped": True, "width": 64, "height": 64, "duration": 5.0}
        vg.generate = generate
        job = self.job(seconds=15)
        self.b._video_cancel = None
        self.b._run_video_job(job)
        self.wait()
        self.assertEqual(self.failed, [])
        partial = Path(job["dest"]).with_name("out.partial.mp4")
        self.assertEqual(self.poster_calls, [(partial, partial.with_suffix(".jpg"))])
        self.assertEqual(self.done[0][1]["poster"], str(partial.with_suffix(".jpg")))

    def test_edit_uses_captured_dest(self):
        seen = []

        def edit_video(src, dest, ops, **kw):
            seen.append(Path(dest))
            Path(dest).write_bytes(b"mp4")
            return Path(dest)
        vg.edit_video = edit_video
        job = self.job(kind="edit", video="/nonexistent/in.mp4", edit=[{"op": "mute"}])
        self.b._video_cancel = None
        self.b._run_video_job(job)
        self.wait()
        self.assertEqual(self.failed, [])
        self.assertEqual(seen, [Path(job["dest"])])
        self.assertEqual(len(self.done), 1)


if __name__ == "__main__":
    unittest.main()
