"""Video skill auto-triggers: Russian and English generation, image animation, edits and exclusions."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-video-triggers-test-")

import video_gen as vg  # noqa: E402
from plugins import video as pv  # noqa: E402


def route(text, video=False, image=False):
    return pv.video_route(text, has_video=video, has_image=image)


class TextToVideoTriggers(unittest.TestCase):
    def test_russian_generation(self):
        for t in ["сгенерируй видео с котом", "создай ролик про закат", "сделай видео где кот бежит",
                  "нарисуй анимацию дождя", "сними ролик про город", "анимируй сцену", "оживи рисунок",
                  "отрендери клип", "собери видео из кадров", "сделай мультик про зайца",
                  "сделай короткий фильм", "сгенерируй футаж океана", "сделай шортс", "сделай рилс с котом",
                  "создай таймлапс заката", "сделай интро для канала", "сделай аутро", "сделай тизер",
                  "создай трейлер игры", "сделай заставку", "Сгенерь тестовый ролик: Марио бежит"]:
            self.assertEqual(route(t), "t2v", t)

    def test_english_generation(self):
        for t in ["generate video of a cat", "create a video of rain", "make a clip of waves",
                  "render an animation of a robot", "shoot a short of waves", "produce a movie trailer",
                  "animate a bouncing ball", "make a reel", "create a timelapse of clouds",
                  "make an intro", "generate an outro", "create a promo video", "make a teaser",
                  "text to video: a fox in snow", "/video a dog"]:
            self.assertEqual(route(t), "t2v", t)

    def test_edit_phrase_without_attachment_still_routes_to_video(self):
        for t in ["добавь в видео кота", "вставь в ролик машину", "add a cat to the video",
                  "insert a logo into the clip", "убери из видео человека"]:
            self.assertTrue(route(t), t)


class ImageToVideoTriggers(unittest.TestCase):
    def test_image_attached(self):
        for t in ["animate this image", "bring it to life", "make it move", "turn this into a video",
                  "slow zoom in", "pan left", "dolly in", "camera move forward", "add motion",
                  "оживи картинку", "анимируй это фото", "сделай видео из картинки", "преврати в видео",
                  "заставь её двигаться", "добавь движение", "наезд камеры", "отъезд", "панорама слева направо",
                  "движение камеры"]:
            self.assertEqual(route(t, image=True), "i2v", t)

    def test_image_questions_stay_in_chat(self):
        for t in ["describe this image", "что на картинке?", "what is in this photo?"]:
            self.assertEqual(route(t, image=True), "", t)


class AttachedVideoTriggers(unittest.TestCase):
    def test_object_insertion_and_restyle_are_v2v(self):
        for t in ["добавь в видео кота", "вставь кота", "помести машину справа", "наложи эффект дождя",
                  "дорисуй шляпу", "убери человека", "удали фон", "замени фон на пляж", "перекрась машину",
                  "перестилизуй", "сделай в стиле аниме", "преврати в мультфильм", "add a cat",
                  "insert a dog next to the man", "remove the person", "replace the background",
                  "restyle as anime", "make it look like claymation", "change the car color"]:
            self.assertEqual(route(t, video=True), "v2v", t)

    def test_deterministic_edits_are_ffmpeg(self):
        for t in ["trim video from 1 to 3 s", "обрежь с 1 до 3 секунд", "ускорь в 2 раза", "speed up 2x",
                  "замедли", "slow motion", "reverse", "задом наперёд", "отзеркаль", "mirror it",
                  "поверни на 90 градусов", "rotate left", "переверни", "crop to 16:9", "кадрируй квадратом",
                  "resize to 480p", "стабилизируй", "убери звук", "mute", "размой видео", "blur",
                  "fade in", "добавь надпись \"Привет\"", "add text \"Hello\"", "make it pixel art",
                  "сделай ретро", "склей видео", "добавь музыку", "loop it 3 times"]:
            self.assertEqual(route(t, video=True), "edit", t)
            self.assertTrue(pv.is_edit_request(t, True), t)
            self.assertTrue(vg.parse_edit(t), t)

    def test_questions_and_analysis_stay_in_chat(self):
        for t in ["что на видео?", "опиши видео", "перескажи", "транскрибируй это видео", "какая длина?",
                  "какое разрешение у видео?", "какой кодек?", "расскажи что происходит",
                  "what's in this video?", "describe this video", "summarize the video",
                  "transcribe this video", "explain this video", "analyze this video", "how long is it?",
                  "what happens at the end?", "напиши сценарий для видео"]:
            self.assertEqual(route(t, video=True), "", t)

    def test_small_talk_with_video_stays_in_chat(self):
        for t in ["спасибо", "thanks", "ок", "привет"]:
            self.assertEqual(route(t, video=True), "", t)


class PlainTextExclusions(unittest.TestCase):
    def test_plain_chat_does_not_trigger(self):
        for t in ["расскажи про видеокарту", "какой формат видео лучше?", "посоветуй видеоредактор",
                  "напиши сценарий для видео", "what is a video codec?", "нарисуй кота", "hello",
                  "переведи текст на английский", "write a script for a video", "recommend a video editor",
                  "how do I edit a video?", "что такое видеокодек"]:
            self.assertEqual(route(t), "", t)
            self.assertFalse(pv.is_video_request(t), t)


class EditExecution(unittest.TestCase):
    def test_new_ffmpeg_ops_render(self):
        import subprocess
        d = Path(tempfile.mkdtemp(prefix="aigui-video-edit-"))
        src = d / "src.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=12",
                        "-t", "1.2", "-pix_fmt", "yuv420p", str(src)], check=True)
        for text in ["reverse", "отзеркаль", "поверни на 90", "crop to 1:1", "resize to 120p",
                     "размой", "fade in", "стабилизируй", "loop 2 times"]:
            ops = vg.parse_edit(text)
            self.assertTrue(ops, text)
            out = d / (text.replace(" ", "_") + ".mp4")
            vg.edit_video(src, out, ops)
            self.assertTrue(out.is_file() and out.stat().st_size > 0, text)


if __name__ == "__main__":
    unittest.main()
