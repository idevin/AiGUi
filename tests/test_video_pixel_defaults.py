"""Regression: pixel-art chained videos failed with "unsupported operand type(s) for //",
and prompts without a duration must still produce a clip."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-video-pixel-test-")

import pytest  # noqa: E402

import app  # noqa: E402
import video_gen as vg  # noqa: E402
import video_long as vl  # noqa: E402
from plugins import video as pv  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])

PROMPT = ("Transform the provided still image into an 8-bit style animation where the person is dancing and smiling. "
          "Use a 2D retro aesthetic with pixelated graphics, vibrant colors, and simple shapes typical of 8-bit games. "
          "Ensure the character’s expression is clearly happy and their movement conveys a lively dance. "
          "Maintain the original background details from the image (sofa, wall paneling, doorway) but render them in "
          "the same 8-bit style. Output as a short animated sequence or GIF that loops smoothly.")

SETTINGS = ["auto", "2", "3", "5", "10", "15", "30", None, "", "invalid"]


def make_clip(path, seconds=1.0, fps=4):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=64x64:rate={fps}",
                    "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(path)], check=True)


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("pixel-media")
    clip = d / "clip.mp4"
    make_clip(clip, 1.0, 4)
    image = d / "image.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-frames:v", "1", str(image)], check=True)
    return {"clip": clip, "image": image}


@pytest.fixture
def fake(monkeypatch, media):
    calls = []

    def one(prompt, dest, model_id, style, seconds, mode, image_path, video_path, strength, seed, base,
            on_progress, cancel):
        # build the real workflow too, so missing values would show up here
        vg.build_workflow(model_id, prompt, style, seconds, seed, mode=mode, strength=strength)
        calls.append({"seconds": seconds, "mode": mode, "style": style})
        shutil.copy2(media["clip"], dest)

    monkeypatch.setattr(vg, "_generate_one", one)
    monkeypatch.setattr(vg, "missing_files", lambda m: [])
    monkeypatch.setattr(vg.ig, "ping", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(vg.ig, "unload_ollama", lambda *a, **k: None)
    return calls


def test_exact_prompt_has_no_duration_and_is_pixel():
    assert plug_parse(PROMPT) == 0.0
    assert pv.detect_style(PROMPT) == "pixel"
    assert vl.wants_short_clip(PROMPT)


def plug_parse(text):
    return pv.parse_duration(text)


@pytest.mark.parametrize("setting", SETTINGS)
def test_duration_settings_matrix(setting):
    default = float(setting) if setting in ("2", "3", "5", "10", "15", "30") else 3.0
    assert vl.resolve_duration(PROMPT, setting) == (min(default, 3.0), "")
    assert vl.resolve_duration("A person dances in a room", setting) == (default, "")
    assert vl.resolve_duration(PROMPT + " Make it 10 seconds.", setting) == (10.0, "")
    assert vl.resolve_duration(PROMPT + " Make it 2 minutes.", setting) == (120.0, "")
    capped, note = vl.resolve_duration(PROMPT + " Make it 12 minutes.", setting)
    assert capped == 600.0 and "limited" in note


@pytest.mark.parametrize("text,short", [
    ("Make a short video of a cat", True),
    ("Create a GIF of a dancing cat", True),
    ("An animation that loops smoothly", True),
    ("Сделай короткую анимацию кота", True),
    ("Сделай гифку с котом", True),
    ("Видео, чтобы оно зацикливалось", True),
    ("A person with short hair walks", False),
    ("A person dancing, do not loop", False),
    ("A long cinematic video of the sea", False),
])
def test_short_wording(text, short):
    assert vl.wants_short_clip(text) is short
    assert vl.resolve_duration(text, "30")[0] == (3.0 if short else 30.0)


def test_edits_ignore_short_wording():
    assert vl.resolve_duration("loop this video", "15", is_edit=True) == (15.0, "")


@pytest.mark.parametrize("bad", [None, "", "auto", "nan", float("nan"), float("inf"), 0, -2])
@pytest.mark.parametrize("model,mode", [
    ("ltx-2b", "t2v"), ("ltx-2b", "i2v"), ("ltx-2b", "v2v"),
    ("wan-1.3b", "t2v"), ("wan-1.3b", "v2v"),
    ("wan-vace-1.3b", "t2v"), ("wan-vace-1.3b", "v2v"),
])
def test_missing_values_build_workflows(bad, model, mode, monkeypatch):
    expected = vg.frame_count(model, 3)
    monkeypatch.setitem(vg.MODELS[model], "fps", None)
    assert vg.frame_count(model, bad) == expected
    wf = vg.build_workflow(model, "cat", seconds=bad, seed=None, mode=mode, strength=None)
    assert wf["90"]["inputs"]["fps"] in (16.0, 24.0)


def test_missing_values_in_planning(tmp_path, media):
    assert vg.plan_segments(None) == [3.0]
    assert vg.plan_segments(10, None) == [5.0, 5.0]
    assert vl.plan_scenes(None) == [3.0]
    assert vl.plan_scenes(60, None, None) == vl.plan_scenes(60)
    assert vl.scene_passes(None) == [5.0]
    assert vl.scene_passes(8, None) == [5.0, 5.0]
    assert vl.xfade_length([5, None, 5], None) > 0
    assert vl.fmt_seconds(None) == "3 s"
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    vg.concat_drop_first([media["clip"], media["clip"]], a, None)
    assert vg.probe(a)["duration"] > 0
    vg.xfade_segments([media["clip"], media["clip"]], b, None, None)
    assert vg.probe(b)["duration"] > 0
    vl.fit_length(media["clip"], tmp_path / "c.mp4", None, None)
    assert abs(vg.probe(tmp_path / "c.mp4")["duration"] - 3.0) < 0.1
    vg.pixelate(media["clip"], tmp_path / "d.mp4", None, None)
    assert vg.probe(tmp_path / "d.mp4")["duration"] > 0


@pytest.fixture(scope="module")
def backend():
    msgs = app.MessagesModel(QAPP)
    b = app.Backend(msgs, QAPP)
    b.status_timer.stop()
    b._current_model = "test-model"
    b._plugins.state["video"]["enabled"] = True
    return b


@pytest.mark.parametrize("mode", ["t2v", "i2v", "v2v"])
@pytest.mark.parametrize("setting", ["auto", "2", "3", "5", "10", "15", "30", None])
def test_chat_turn_for_every_duration_setting(backend, media, mode, setting):
    b = backend
    jobs = []
    plugin = b._plugins.get("video")
    real_get = plugin.get
    images = [str(media["image"])] if mode == "i2v" else []
    videos = [str(media["clip"])] if mode == "v2v" else []
    text = PROMPT if mode != "v2v" else 'Make a video from this video: restyle it as anime. Make it short.'
    with mock.patch.object(b, "_turn_attachments", return_value=(images, videos, [])), \
         mock.patch.object(b, "_start_video", side_effect=lambda job: jobs.append(dict(job))), \
         mock.patch.object(plugin, "get", side_effect=lambda k, *a: setting if k == "duration" else real_get(k, *a)):
        assert b._maybe_video_turn(text)

        assert jobs[-1]["kind"] == mode
        assert jobs[-1]["style"] == ("anime" if mode == "v2v" else "pixel")
        assert jobs[-1]["seconds"] == (2.0 if setting == "2" else 3.0)
        assert b._maybe_video_turn(text + " Make it 1 minute.")
        assert jobs[-1]["seconds"] == 60.0


def run_job(b, job):
    done, failed = [], []
    on_done = lambda uid, res: done.append(dict(res)) if uid == job["uid"] else None
    on_fail = lambda uid, err: failed.append(err) if uid == job["uid"] else None
    b.worker.videoDone.connect(on_done)
    b.worker.videoFailed.connect(on_fail)
    try:
        b._video_cancel = threading.Event()
        b._run_video_job(job)
        end = time.time() + 60
        while time.time() < end and not (done or failed):
            QAPP.processEvents()
            time.sleep(0.01)
    finally:
        b.worker.videoDone.disconnect(on_done)
        b.worker.videoFailed.disconnect(on_fail)
    assert not failed, failed
    assert len(done) == 1
    return done[0]


@pytest.fixture
def small_fps(monkeypatch):
    for m in vg.MODELS:
        monkeypatch.setitem(vg.MODELS[m], "fps", 4)


COUNTER = [0]


@pytest.mark.parametrize("mode,seconds", [
    ("t2v", None), ("i2v", None), ("v2v", None),
    ("t2v", 3), ("i2v", 3), ("v2v", 30),
    ("t2v", 10), ("i2v", 30),
    ("t2v", 31), ("i2v", 31),
])
def test_pixel_job_every_path(backend, fake, media, small_fps, tmp_path, mode, seconds):
    COUNTER[0] += 1
    job = {"uid": f"pix{COUNTER[0]}", "dest": str(tmp_path / "out.mp4"), "kind": mode, "prompt": PROMPT,
           "model": "ltx-2b", "style": "pixel", "seconds": seconds, "image": str(media["image"]),
           "video": str(media["clip"]), "strength": None, "enhance": False, "chat_model": ""}
    with mock.patch.object(app.Backend, "_chat_preparation_enabled", staticmethod(lambda: False)):
        res = run_job(backend, job)
    assert Path(res["path"]).is_file()
    assert vg.probe(res["path"])["duration"] > 0
    assert fake and all(c["seconds"] for c in fake)
    if seconds is None:
        assert fake[0]["seconds"] == 3.0
    if seconds == 31 and mode != "v2v":
        assert abs(vg.probe(res["path"])["duration"] - 31.0) < 0.3


def test_long_render_missing_target_and_seed(fake, media, small_fps, tmp_path):
    res = vl.render_long(PROMPT, tmp_path / "long.mp4", None, "ltx-2b", style="pixel", mode="i2v",
                         image_path=str(media["image"]), seed=None, work_dir=tmp_path / "work")
    assert abs(res["duration"] - 3.0) < 0.3


def test_pixelate_calls_pass_cancel_by_keyword():
    import ast
    for name in ("video_gen.py", "video_long.py"):
        tree = ast.parse((ROOT / "src" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
                if called == "pixelate" and len(node.args) >= 3:
                    assert not (isinstance(node.args[2], ast.Constant) and node.args[2].value is None), (name, node.lineno)

