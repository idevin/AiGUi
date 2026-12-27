"""The current request is the primary source of truth for media prompt enhancement.

Regression for the chat where a new video cand_4.mp4 + "переделай: на видео мотоциклы должны
взрываться" produced an enhanced prompt about an earlier 30-second Angkor Wat generation.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-ctxleak-test-")

import app  # noqa: E402
import skill_context as sctx  # noqa: E402
import video_gen as vg  # noqa: E402
import music_gen as mg  # noqa: E402
import image_gen as ig  # noqa: E402
import prompt_enhancer as pe  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

REQUEST = "переделай: на видео мотоциклы должны взрываться"
BAD = ("A realistic 30-second video-to-video restyling of cand_4.mp4 featuring a person running through the "
       "ancient Angkor Wat temple complex. The subject, whose face and body are derived from previously "
       "uploaded photos, maintains consistent identity while moving dynamically along stone pathways.")
GOOD = ("A realistic street scene in Cambodia with motorcycles passing market stalls; the motorcycles suddenly "
        "explode in bright fireballs, debris and smoke flying, camera shaking, cinematic lighting.")


def user(text):
    return {"msgRole": "user", "msgText": text, "kind": "text", "card": {}, "stats": ""}


def video_file(path, name):
    return {"msgRole": "user", "msgText": "", "kind": "file", "stats": "",
            "card": {"file": name, "path": str(path), "fileKind": "video"}}


def photo(path, name):
    return {"msgRole": "user", "msgText": "", "kind": "file", "stats": "",
            "card": {"file": name, "path": str(path), "fileKind": "image"}}


def gen_video(prompt, path, enhanced=""):
    return {"msgRole": "assistant", "msgText": "", "kind": "video", "stats": "",
            "card": {"prompt": prompt, "originalPrompt": prompt, "enhancedPrompt": enhanced,
                     "path": str(path), "state": "done"}}


def history(d):
    """Earlier turns of the reported chat, then the new attachment cand_4.mp4."""
    return [
        photo(d / "me.png", "me.png"),
        user("сегенерь видео как я бегаю по Angkor Wat. 30 секунд реалистичное видео. "
             "Мое лицо и тело возьми из фоток загруженных в чат."),
        gen_video("как я бегаю по Angkor Wat. 30 секунд реалистичное видео.", d / "a.mp4",
                  "A realistic 30-second video generated from an image-to-video workflow, featuring a person "
                  "running through the ancient Angkor Wat temple complex."),
        video_file(d / "montage_1_Banteay_Chmar_montage.mp4", "montage_1_Banteay_Chmar_montage.mp4"),
        user("переделай видео montage_1_Banteay_Chmar_montage.mp4 в 2D"),
        gen_video("переделай видео montage_1_Banteay_Chmar_montage.mp4 в 2D", d / "b.mp4",
                  "A 2D animated montage video showcasing a person running through the Banteay Chhmar temple complex. "
                  "The subject, whose face and body are derived from previously uploaded photos, moves dynamically."),
        video_file(d / "cand_4.mp4", "cand_4.mp4"),
    ]


class BackendContextTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-ctxleak-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.IMAGES = self.dir / "images"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.b = app.Backend(app.MessagesModel(QAPP), QAPP)
        self.b.status_timer.stop()
        for pid in ("video", "music", "translator", "image"):
            self.b._plugins.set_enabled(pid, True)
        self.jobs = []
        self.b._start_video = lambda job: self.jobs.append(("video", dict(job)))
        self.b._start_music = lambda job: self.jobs.append(("music", dict(job)))
        self.b._launch_from_history = lambda: self.jobs.append(("chat",))
        self.d = Path(tempfile.mkdtemp(prefix="aigui-ctxleak-src-"))
        (self.d / "cand_4.mp4").write_bytes(b"x")

    def load(self, items):
        self.b._ensure_chat()
        self.b.msgs.reset([dict(m) for m in items])

    def test_new_video_restyle_gets_no_old_scene_context(self):
        self.load(history(self.d))
        self.b.send(REQUEST)
        self.assertEqual(self.jobs[0][0], "video", self.jobs)
        job = self.jobs[0][1]
        self.assertEqual(job["kind"], "v2v")
        self.assertEqual(Path(job["video"]).name, "cand_4.mp4")
        for leak in ("Angkor", "30", "cand_4", "Banteay", "previously uploaded"):
            self.assertNotIn(leak, job["context"])

    def test_new_attachment_with_explicit_back_reference_keeps_context(self):
        self.load(history(self.d))
        self.b.send("переделай это видео в том же стиле, как раньше")
        job = self.jobs[0][1]
        self.assertIn("Angkor Wat", job["context"])

    def test_followup_without_attachment_keeps_previous_scene(self):
        items = history(self.d)[:-1] + [gen_video("мотоциклы на улице", self.d / "c.mp4")]
        self.load(items)
        self.b.send("сделай его быстрее")
        if self.jobs and self.jobs[0][0] == "video":
            self.assertIn("мотоциклы", self.jobs[0][1]["context"])
        else:
            self.skipTest("request not routed to video: %r" % (self.jobs,))

    def test_add_rain_to_previous_video_keeps_context(self):
        items = history(self.d)[:-1] + [user("добавь дождь к прошлому видео")]
        self.load(items)
        ctx = self.b._skill_context("добавь дождь к прошлому видео")
        self.assertIn("переделай видео montage_1_Banteay_Chmar_montage.mp4 в 2D", ctx)


class EnhancerMessageTests(unittest.TestCase):
    def capture(self, fn, reply=GOOD):
        seen = []
        orig = pe.chat_text

        def fake(messages, *a, **k):
            seen.append(messages)
            return reply(len(seen)) if callable(reply) else reply
        pe.chat_text = fake
        try:
            out = fn()
        finally:
            pe.chat_text = orig
        return seen, out

    CTX = ("Prior context:\nUser: сегенерь видео как я бегаю по Angkor Wat. 30 секунд реалистичное видео.\n"
           "User attached video")

    def test_current_request_always_in_messages_with_context(self):
        for fn in (lambda: vg.enhance_prompt(REQUEST, "default", "m", mode="v2v", context=self.CTX),
                   lambda: mg.enhance_prompt("сделай такую же музыку", "default", "m", context=self.CTX),
                   lambda: ig.refine_prompt("измени фон", "m", context=self.CTX)):
            seen, _ = self.capture(fn)
            content = seen[0][-1]["content"]
            self.assertIn("Prior context", content)
            self.assertTrue(REQUEST in content or "сделай такую же музыку" in content or "измени фон" in content,
                            content)

    def test_video_enhancer_retries_without_context_on_leak(self):
        seen, (out, ok) = self.capture(
            lambda: vg.enhance_prompt(REQUEST, "default", "m", mode="v2v", context=self.CTX),
            reply=lambda n: BAD if n == 1 else GOOD)
        self.assertTrue(ok)
        self.assertEqual(len(seen), 2)
        self.assertNotIn("Prior context", seen[1][-1]["content"])
        self.assertIn(REQUEST, seen[1][-1]["content"])
        for leak in ("Angkor", "cand_4", "30-second", "previously uploaded", "video-to-video"):
            self.assertNotIn(leak, out)
        self.assertIn("motorcycles", out)

    def test_image_and_music_guard_strip_meta_leaks(self):
        _, (out, _) = self.capture(lambda: ig.refine_prompt("кот в шляпе", "m"),
                                   reply="A cat in a hat, photo.png, from previously uploaded photos")
        self.assertNotIn("photo.png", out)
        self.assertNotIn("uploaded", out)
        _, (out, _) = self.capture(lambda: mg.enhance_prompt("грустный джаз", "default", "m"),
                                   reply="jazz, slow, melancholic, remix of song.mp3")
        self.assertNotIn("song.mp3", out)


class GuardTests(unittest.TestCase):
    def test_sanitize_reported_prompt(self):
        clean = pe.sanitize_media_prompt(BAD, REQUEST)
        for leak in ("cand_4", ".mp4", "30-second", "video-to-video", "previously uploaded"):
            self.assertNotIn(leak, clean)

    def test_requested_duration_kept(self):
        self.assertIn("30-second", pe.sanitize_media_prompt("A 30-second shot of rain", "дождь 30 секунд"))

    def test_prior_reference_detection(self):
        self.assertFalse(sctx.allow_prior_context(REQUEST, has_current_media=True))
        self.assertTrue(sctx.allow_prior_context("сделай его быстрее", has_current_media=True))
        self.assertTrue(sctx.allow_prior_context("добавь дождь к прошлому видео", has_current_media=False))
        self.assertTrue(sctx.allow_prior_context("переделай это видео в стиле аниме", has_current_media=False))


if __name__ == "__main__":
    unittest.main()
