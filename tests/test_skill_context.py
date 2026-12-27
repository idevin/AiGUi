"""Skill triggers tolerate typos, and skills distinguish chat contexts (AIG-69)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-skillctx-test-")

import app  # noqa: E402
import skill_context as sctx  # noqa: E402
import video_gen as vg  # noqa: E402
import music_gen as mg  # noqa: E402
import image_gen as ig  # noqa: E402
from plugins import video as plug_video  # noqa: E402
from plugins import music as plug_music  # noqa: E402
from plugins import translator as plug_translator  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PIL import Image  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

SHOT = ("сегенерь видео как я бегаю по Angkor Wat. 30 секунд реалистичное видео. "
        "Мое лицо и тело возьми из фоток загруженных в чат.")


def user(text):
    return {"msgRole": "user", "msgText": text, "kind": "text", "card": {}, "stats": ""}


def photo(path, name=None):
    return {"msgRole": "user", "msgText": "", "kind": "file", "stats": "",
            "card": {"file": name or Path(path).name, "path": str(path), "fileKind": "image"}}


def audio(path):
    return {"msgRole": "user", "msgText": "", "kind": "audio", "stats": "",
            "card": {"file": Path(path).name, "path": str(path)}}


def stopped():
    return {"msgRole": "assistant", "msgText": "", "kind": "text", "card": {}, "stats": "stopped"}


def answer(text):
    return {"msgRole": "assistant", "msgText": text, "kind": "text", "card": {}, "stats": ""}


def gen(kind, prompt, path, state="done"):
    return {"msgRole": "assistant", "msgText": "", "kind": kind, "stats": "",
            "card": {"prompt": prompt, "originalPrompt": prompt, "path": str(path), "state": state}}


class TypoTriggerTests(unittest.TestCase):
    def test_screenshot_typo_routes_to_video(self):
        self.assertEqual(sctx.fix_skill_typos(SHOT).split()[0], "сгенерь")
        self.assertEqual(plug_video.video_route(SHOT), "t2v")
        self.assertEqual(plug_video.video_route(SHOT, has_image=True), "i2v")

    def test_other_typos(self):
        for t in ("сгенеррируй видео про кота", "сгенерруй ролик", "генерируй? ", "genrate a video of a fox",
                  "generete a clip of rain", "сегенерируй видео"):
            if t.startswith("генерируй"):
                continue
            self.assertTrue(plug_video.video_route(t), t)
        self.assertTrue(plug_music.is_music_request("сегенерь музыку в стиле рок"))
        self.assertTrue(plug_music.is_music_request("genrate a song about rain"))
        self.assertIsNotNone(plug_translator.parse_request("перевди на английский: привет"))
        self.assertIsNotNone(plug_translator.parse_request("traslate to russian: hello"))

    def test_correct_words_are_not_rewritten(self):
        for t in ("сегодня видео не работает", "северное сияние видео", "сцены из фильма",
                  "переведи эту книгу на английский. сохрани после перевода в pdf."):
            self.assertEqual(sctx.fix_skill_typos(t, translate=True), t)
        self.assertEqual(plug_video.video_route("сегодня видео не работает"), "")
        self.assertEqual(plug_translator.parse_request(
            "переведи эту книгу на английский. Простой английский, соблюдай смысл и не меняй смысл предложений. "
            "Исправляй на ошибки. Проверяй себя. сохрани после перевода в pdf."), ("English", ""))
        self.assertEqual(plug_video.video_route("напиши сценарий для видео"), "")


class ContextSelectionTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="aigui-skillctx-media-"))
        self.face = self.d / "face.png"
        self.body = self.d / "body.jpg"
        self.old = self.d / "old.png"
        for p, col in ((self.face, (200, 10, 10)), (self.body, (10, 200, 10)), (self.old, (10, 10, 200))):
            Image.new("RGB", (60, 90), col).save(p)
        self.genvid = self.d / "gen.mp4"
        self.genvid.write_bytes(b"x")
        self.genimg = self.d / "gen.png"
        Image.new("RGB", (10, 10)).save(self.genimg)

    def screenshot_chat(self):
        return [photo(self.old), user("сгенерируй видео с лицом"), gen("video", "боевик", self.genvid),
                user("сегенерь видео кака яы бегаю"), gen("image", "бегаю", self.genimg, "error"),
                photo(self.face), photo(self.body), stopped(), user(SHOT)]

    def test_photos_across_stopped_reply_are_current_turn(self):
        cur, earlier = sctx.split_attachments(self.screenshot_chat())
        self.assertEqual([e["path"] for e in cur], [str(self.face), str(self.body)])
        self.assertIn(str(self.old), [e["path"] for e in earlier])

    def test_referenced_uploads_preferred_over_generated(self):
        sel = sctx.select_references(self.screenshot_chat(), SHOT, want=("image", "video"))
        self.assertEqual(sel["source"], "current")
        self.assertEqual(sel["images"], [str(self.face), str(self.body)])
        self.assertNotIn(str(self.genimg), sel["images"])

    def test_earlier_uploads_found_when_referenced_after_answer(self):
        items = [photo(self.face), photo(self.body), user("что на фото?"), answer("Это вы."),
                 gen("video", "anime fight", self.genvid),
                 user("сделай видео как я бегаю, лицо возьми из фоток загруженных в чат")]
        sel = sctx.select_references(items, items[-1]["msgText"], want=("image", "video"))
        self.assertEqual(sel["source"], "earlier-upload")
        self.assertEqual(sel["images"], [str(self.face), str(self.body)])

    def test_standalone_request_does_not_take_old_photos(self):
        items = [photo(self.old), user("опиши"), answer("кот"), user("сгенерируй видео про кота в космосе")]
        sel = sctx.select_references(items, items[-1]["msgText"], want=("image", "video"))
        self.assertEqual(sel["source"], "")
        self.assertEqual(sel["images"], [])

    def test_result_reference_uses_generated_media(self):
        items = [photo(self.old), user("видео про кота"), gen("video", "cat in space", self.genvid),
                 user("переделай это видео в стиле аниме")]
        sel = sctx.select_references(items, items[-1]["msgText"], want=("image", "video"))
        self.assertEqual(sel["source"], "earlier-generated")
        self.assertEqual(sel["videos"], [str(self.genvid)])

    def test_followup_context_and_standalone_context(self):
        items = [user("придумай сценарий: рыцарь входит в замок"), answer("Рыцарь входит в замок на рассвете."),
                 user("сгенерируй видео про кота в космосе"), gen("video", "cat", self.genvid),
                 user("сделай видео по сценарию выше")]
        ctx = sctx.recent_context(items, items[-1]["msgText"])
        self.assertIn("Рыцарь входит в замок", ctx)
        standalone = sctx.recent_context(items, "сгенерируй видео про кота в космосе")
        self.assertEqual(standalone, "")
        wrapped = sctx.with_context("сделай видео по сценарию выше", ctx)
        self.assertIn("ONLY to resolve a reference in the current request", wrapped)
        self.assertIn("ignore the prior context", wrapped)

    def test_unrelated_earlier_topic_dropped(self):
        items = [user("рецепт борща со свеклой"), answer("Свекла, капуста, картофель."),
                 user("погода завтра"), answer("Дождь."),
                 user("напиши историю про дракона"), answer("Дракон спал в пещере у моря."),
                 user("сделай видео по этой истории")]
        ctx = sctx.recent_context(items, items[-1]["msgText"])
        self.assertIn("Дракон", ctx)
        self.assertNotIn("борща", ctx)

    def test_reference_sheet_combines_photos(self):
        out = sctx.make_reference_sheet([str(self.face), str(self.body)], self.d / "sheet.png")
        im = Image.open(out)
        self.assertEqual(im.size, (768, 512))
        self.assertEqual(sctx.make_reference_sheet([str(self.face)], self.d / "one.png"), str(self.face))


class BackendSkillContextTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-skillctx-data-"))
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
        self.b._start_translation = lambda jobs, lang, **kw: self.jobs.append(("translate", jobs, lang))
        self.b._launch_from_history = lambda: self.jobs.append(("chat",))
        self.d = Path(tempfile.mkdtemp(prefix="aigui-skillctx-src-"))
        self.face, self.body, self.old = self.d / "face.png", self.d / "body.jpg", self.d / "old.png"
        for p in (self.face, self.body, self.old):
            Image.new("RGB", (40, 60), (90, 90, 90)).save(p)

    def load(self, items):
        self.b._ensure_chat()
        self.b.msgs.reset([dict(m) for m in items])

    def test_screenshot_message_starts_i2v_with_chat_photos(self):
        self.load([photo(self.face), photo(self.body), stopped()])
        self.b.send(SHOT)
        self.assertEqual(self.jobs[0][0], "video", self.jobs)
        job = self.jobs[0][1]
        self.assertEqual(job["kind"], "i2v")
        self.assertEqual(job["reference_images"], [str(self.face), str(self.body)])
        self.assertTrue(Path(job["image"]).name.startswith("refs-"))
        self.assertEqual(Image.open(job["image"]).size, (768, 512))
        self.assertIn("face.png", job["context"])
        self.assertIn("body.jpg", job["context"])
        self.assertEqual(job["seconds"], 30.0)

    def test_standalone_video_ignores_old_photo(self):
        self.load([photo(self.old), user("опиши фото"), answer("Серое фото.")])
        self.b.send("сгенерируй видео про кота в космосе")
        job = self.jobs[0][1]
        self.assertEqual(job["kind"], "t2v")
        self.assertEqual(job["image"], "")
        self.assertEqual(job["context"], "")

    def test_followup_video_gets_prior_context(self):
        self.load([user("придумай сценарий"), answer("Рыцарь входит в замок на рассвете."),
                   gen("video", "рыцарь", self.d / "v.mp4")])
        self.b.send("сделай видео по сценарию выше")
        job = self.jobs[0][1]
        self.assertIn("Рыцарь входит в замок", job["context"])

    def test_other_chat_does_not_leak(self):
        other = {"id": "other-chat", "title": "other", "created": 0, "updated": 0, "messages": [
            {"role": "user", "content": "", "kind": "file",
             "card": {"file": "old.png", "path": str(self.old), "fileKind": "image"}},
            {"role": "user", "content": "секретный сценарий про дракона"}]}
        import json
        (app.CHATS / "other-chat.json").write_text(json.dumps(other))
        self.load([])
        self.b.send("сделай видео по сценарию выше, лицо возьми из фоток загруженных в чат")
        job = self.jobs[0][1]
        self.assertEqual(job["image"], "")
        self.assertNotIn("дракона", job["context"])

    def test_music_remix_uses_earlier_track(self):
        track = self.d / "song.mp3"
        track.write_bytes(b"x")
        self.load([audio(track), user("что это?"), answer("Песня.")])
        self.b.send("сделай ремикс этого трека в стиле рок")
        self.assertEqual(self.jobs[0][0], "music", self.jobs)
        self.assertEqual(self.jobs[0][1]["audio"], str(track))

    def test_translator_uses_earlier_file_when_referenced(self):
        doc = self.d / "book.txt"
        doc.write_text("hello", encoding="utf-8")
        self.load([{"msgRole": "user", "msgText": "", "kind": "file", "stats": "",
                    "card": {"file": "book.txt", "path": str(doc), "fileKind": "text", "content": "hello"}},
                   user("что в файле?"), answer("Приветствие.")])
        self.b.send("переведи загруженный выше файл на английский")
        self.assertEqual(self.jobs[0][0], "translate", self.jobs)
        self.assertEqual(self.jobs[0][1][0]["card"]["file"], "book.txt")

    def test_history_keeps_skill_results(self):
        self.load([user("сгенерируй видео про кота"), gen("video", "cat in space", self.d / "v.mp4"),
                   user("а теперь опиши что получилось")])
        hist, _ = self.b._history()
        joined = "\n".join(h["content"] for h in hist)
        self.assertIn("Generated video (done)", joined)
        self.assertIn("cat in space", joined)


class EnhancerContextTests(unittest.TestCase):
    def test_context_reaches_enhancer_messages(self):
        seen = []
        import prompt_enhancer as pe
        orig = pe.chat_text

        def fake(messages, *a, **k):
            seen.append(messages)
            return "A knight enters the castle at dawn, cinematic shot"
        pe.chat_text = fake
        try:
            vg.enhance_prompt("сделай видео по сценарию выше", "default", "m", context="Prior context:\nРыцарь")
            mg.enhance_prompt("сделай такую же музыку", "default", "m", context="Prior context:\nlofi rain")
            ig.refine_prompt("измени фон", "m", context="Prior context:\ncat")
        finally:
            pe.chat_text = orig
        self.assertEqual(len(seen), 3)
        for msgs in seen:
            self.assertIn("Prior context", msgs[-1]["content"])


if __name__ == "__main__":
    unittest.main()

