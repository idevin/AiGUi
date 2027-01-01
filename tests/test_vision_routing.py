"""Visual chat context, media routing, built-in skills and GPU preparation."""
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("AIGUI_HOME", tempfile.mkdtemp(prefix="aigui-vision-test-"))

import app  # noqa: E402
import vision  # noqa: E402
import stems_gen  # noqa: E402
from plugins import video as pv  # noqa: E402
from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

EXACT_PROMPT = """Проанализируй предоставленный видеоматериал и создай новое видео или генерацию изображений/видео, в которых персонажи-гномы бегут по лесной местности.

При выполнении задачи следуй этим инструкциям:
1. **Анализ исходного материала**: Изучи предоставленное видео, определи стиль визуализации, освещение, цветовую палитру и характер движения существующих персонажей.
2. **Концепция сцены**: Опиши детальную концепцию новой сцены, где гномы бегают по лесу. Укажи:
   - Описание леса (тип деревьев, сезон, время суток, погодные условия).
   - Действия и выражения лиц гномов (бегут ли они весело, испуганно, в поисках чего-то?).
   - Динамику движения (скорость бега, взаимодействие между персонажами, наличие препятствий).
3. **Технические параметры**: Если возможно, укажи технические требования к генерации (разрешение, формат файла, длительность для видео или количество кадров/изображений), либо попроси ассистента предложить стандартные настройки для данного типа контента.
4. **Генерация и результат**: Создай итоговый контент, максимально точно соответствующий описанию, сохраняя при этом стиль исходного видео (если это видеомонтаж или стилизация) или создавая новый визуальный ряд с нуля, если исходник используется только как референс по стилю.

Если в исходном видео нет гномов или лесной местности, предложи варианты адаптации: например, добавление таких персонажей через CGI-анимацию или создание совершенно новой сцены, стилизованной под описание из видео. В случае нехватки информации о стиле или деталях, сделай обоснованные предположения и укажи их в ответе."""

BASE = "http://vision.test"


class FakeOllama:
    def __init__(self):
        self.calls = []
        self.caps = {
            "qwen3.5:9b": ["completion", "vision", "tools", "thinking"],
            "qwen3:8b": ["completion", "tools", "thinking"],
            "qwen2.5vl:7b": ["completion", "vision"],
            "gemma3:4b": ["completion", "vision"],
        }
        self.loaded = []

    def __call__(self, base, path, data=None, timeout=5):
        self.calls.append((path, data))
        if path == "/api/show":
            return {"capabilities": self.caps.get(data["model"], [])}
        if path == "/api/tags":
            return {"models": [{"name": n} for n in self.caps]}
        if path == "/api/ps":
            return {"models": self.loaded}
        if path == "/api/chat":
            return {"message": {"content": "A red temple under a golden sky."}}
        return {}

    def of(self, path):
        return [d for p, d in self.calls if p == path]


class Reply(QObject):
    readyRead = Signal()
    finished = Signal()

    def abort(self):
        self.finished.emit()


class Net:
    fallback = None

    def get(self, *args, **kwargs):
        return self.fallback.get(*args, **kwargs)

    def __init__(self):
        self.bodies = []
        self.replies = []

    def post(self, req, data):
        self.bodies.append(json.loads(bytes(data).decode("utf-8")))
        r = Reply()
        self.replies.append(r)
        return r


def pump(cond, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        QAPP.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="aigui-vision-")
        self.dir = Path(self.tmp.name)
        self.saved = (app.DATA, app.CHATS, app.SETTINGS, app.IMAGES, app.VIDEOS)
        app.DATA = self.dir
        app.CHATS = self.dir / "chats"
        app.SETTINGS = self.dir / "settings.json"
        app.IMAGES = self.dir / "images"
        app.VIDEOS = self.dir / "videos"
        app.CHATS.mkdir()
        self.cache = self.dir / "vision-cache"
        vision._caps.clear()
        vision._last_comfy_state.clear()
        self.fake = FakeOllama()
        self.patches = [
            mock.patch.object(vision, "request", side_effect=self.fake),
            mock.patch.dict(os.environ, {"AIGUI_CHAT_PREPARATION": "1", "AIGUI_NO_CHAT_TOPIC": "1"}),
        ]
        for p in self.patches:
            p.start()
        self.b = app.Backend(app.MessagesModel(QAPP), QAPP)
        self.b.status_timer.stop()
        self.b._current_model = "qwen3.5:9b"
        self.b._think = False
        self.original_nam = self.b.nam
        self.net = Net()
        self.net.fallback = self.original_nam
        self.b.nam = self.net
        self.free = mock.patch.object(vision, "free_for_chat", return_value=[])
        self.free_mock = self.free.start()
        self.image = self.dir / "video" / "frame_02s.png"
        self.image.parent.mkdir()
        im = QImage(2000, 1000, QImage.Format.Format_ARGB32)
        im.fill(QColor(200, 40, 30, 255))
        self.assertTrue(im.save(str(self.image), "PNG"))

    def tearDown(self):
        self.b._cancel_chat_prep()
        self.b._reply = None
        self.b._tasks_closing = True
        self.free.stop()
        for p in reversed(self.patches):
            p.stop()
        app.DATA, app.CHATS, app.SETTINGS, app.IMAGES, app.VIDEOS = self.saved
        self.b.nam = self.original_nam
        self.b.deleteLater()
        QAPP.processEvents()
        self.tmp.cleanup()

    def history_body(self, model=None):
        hist, _ = self.b._history()
        return {"model": model or self.b._current_model, "messages": vision.select(hist, "what is this?")}

    def sent(self):
        self.assertTrue(pump(lambda: bool(self.net.bodies)), "chat request was not sent")
        return self.net.bodies[-1]

    def chat_images(self, body):
        return [i for m in body["messages"] for i in m.get("images", [])]

    def test_image_is_base64_downscaled_and_cached(self):
        self.assertTrue(self.b.attachFile(str(self.image)))
        self.b.send("what is in this picture?")
        body = self.sent()
        images = self.chat_images(body)
        self.assertEqual(len(images), 1)
        raw = base64.b64decode(images[0], validate=True)
        self.assertTrue(raw.startswith(b"\xff\xd8"))
        decoded = QImage.fromData(raw)
        self.assertEqual((decoded.width(), decoded.height()), (1280, 640))
        self.assertTrue(all(vision.FIELD not in m for m in body["messages"]))
        self.assertNotIn("_prepare_chat", body)
        system = body["messages"][0]["content"]
        self.assertIn("single still image, not a video", system)
        with mock.patch.object(vision, "_jpeg", side_effect=AssertionError("cache not used")):
            self.assertEqual(vision.encode_image(self.image, cache=self.cache), images[0])
        self.free_mock.assert_called()

    def test_capability_check_is_cached(self):
        for _ in range(3):
            self.assertIn("vision", vision.capabilities("qwen3.5:9b", BASE))
        self.assertNotIn("vision", vision.capabilities("qwen3:8b", BASE))
        self.assertEqual(len(self.fake.of("/api/show")), 2)

    def test_failed_capability_lookup_is_not_cached(self):
        with mock.patch.object(vision, "request", side_effect=urllib.error.URLError("offline")):
            with self.assertRaises(vision.Offline):
                vision.capabilities("qwen3.5:9b", BASE)
        self.assertIn("vision", vision.capabilities("qwen3.5:9b", BASE))

    def test_fallback_caption_and_configurable_model(self):
        self.b.attachFile(str(self.image))
        body = self.history_body("qwen3:8b")
        out = vision.prepare(body, BASE, cache=self.cache)
        calls = self.fake.of("/api/chat")
        self.assertEqual(calls[-1]["model"], "qwen2.5vl:7b")
        self.assertEqual(len(calls[-1]["messages"][0]["images"]), 1)
        self.assertFalse(self.chat_images(out))
        self.assertIn("A red temple under a golden sky.", json.dumps(out))
        self.assertIn("Do not claim", out["messages"][0]["content"])
        out2 = vision.prepare(body, BASE, cache=self.cache, preferred="gemma3:4b")
        self.assertEqual(self.fake.of("/api/chat")[-1]["model"], "gemma3:4b")
        self.assertIn("gemma3:4b", json.dumps(out2))
        app.SETTINGS.write_text(json.dumps({"vision_fallback_model": "gemma3:4b"}))
        self.assertEqual(self.b._vision_preferred(), "gemma3:4b")

    def test_video_attachment_sends_keyframes(self):
        video = self.dir / "clip.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc=size=320x240:rate=10", "-t", "2", "-pix_fmt", "yuv420p", str(video)],
                       check=True, capture_output=True)
        self.b.attachFile(str(video))
        self.b.send("what is happening in this video?")
        body = self.sent()
        images = self.chat_images(body)
        self.assertGreaterEqual(len(images), 3)
        self.assertLessEqual(len(images), 4)
        for i in images:
            self.assertFalse(QImage.fromData(base64.b64decode(i)).isNull())
        self.assertIn("keyframes", json.dumps(body))

    def test_earlier_and_pasted_images_remain_in_context(self):
        encoded = vision.encode_image(self.image, cache=self.cache)
        self.b._ensure_chat()
        self.b.msgs.append({"msgRole": "user", "msgText": "look at this", "images": [str(self.image)]})
        self.b.msgs.append({"msgRole": "assistant", "msgText": "A temple."})
        self.b.send("what color is it?")
        body = self.sent()
        self.assertEqual(self.chat_images(body), [encoded])

        inline = {"model": "qwen3.5:9b", "messages": vision.select(
            [{"role": "user", "content": "pasted",
              vision.FIELD: vision.media_of({"msgRole": "user", "images": ["data:image/png;base64," + encoded]})}],
            "pasted")}
        self.assertEqual(len(self.chat_images(vision.prepare(inline, BASE, cache=self.cache))), 1)

    def test_generated_image_only_when_user_refers_to_it(self):
        self.b._ensure_chat()
        self.b.msgs.append({"msgRole": "assistant", "kind": "image", "msgText": "",
                            "card": {"state": "done", "path": str(self.image), "prompt": "temple"}})
        hist, _ = self.b._history()
        unrelated = vision.select(hist, "Write a poem about autumn")
        self.assertFalse(vision.has_media(unrelated))
        referred = vision.select(hist, "What is in the generated image?")
        out = vision.prepare({"model": "qwen3.5:9b", "messages": referred}, BASE, cache=self.cache)
        self.assertEqual(len(self.chat_images(out)), 1)
        self.assertTrue(all(m["role"] == "user" for m in out["messages"] if m.get("images")))

    def test_exact_prompt_routes_to_image_to_video(self):
        self.b._plugins.set_enabled("video", True)
        jobs = []
        self.b._start_video = lambda job: jobs.append(job)
        self.b.stagePath(str(self.image))
        self.b.send(EXACT_PROMPT)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["kind"], "i2v")
        self.assertEqual(jobs[0]["image"], str(self.image))
        self.assertIn("single still image, not a video", jobs[0]["context"])
        self.assertFalse(self.net.bodies)

    def test_image_generation_routes_without_duplicate_user_message(self):
        self.b._comfy_online = True
        with mock.patch.object(app.ig, "generate", return_value={"path": str(self.image)}), \
             mock.patch.object(app.ig, "refine_prompt", return_value=("gnomes in a forest", True)) as refine:
            self.b.attachFile(str(self.image))
            self.b.send("Проанализируй изображение и создай новую картинку в стиле видео, где гномы бегут по лесу")
            self.assertTrue(pump(lambda: refine.called))
            users = [m for m in self.b.msgs.items
                     if m.get("msgRole") == "user" and (m.get("kind") or "text") == "text"]
            self.assertEqual(len(users), 1)
            self.assertEqual(len([m for m in self.b.msgs.items if m.get("kind") == "image"]), 1)
            self.assertEqual(refine.call_args.kwargs["reference"][0]["path"], str(self.image))
        self.assertFalse(self.net.bodies)

    def test_routing_languages_typos_and_exclusions(self):
        for text, expected in [
            ("Analyze this image and create a new video of running gnomes", "video"),
            ("creat a vedio with gnomes", "video"),
            ("созай новое видео с гномами", "video"),
            ("сгенерируй изображение гномов", "image"),
            ("Analyze the picture, then generate two images", "image"),
            ("Create images or a video based on this", "video"),
            ("Create a picture in the style of the original video", "image"),
            ("what is in this picture?", ""),
            ("Проанализируй предоставленное изображение", ""),
            ("Write a prompt to create a video", ""),
            ("How do I create a video from this image?", ""),
            ("Don't create a video", ""),
        ]:
            self.assertEqual(pv.attached_generation(text), expected, text)
        self.assertEqual(pv.video_route("create a new image", has_image=True), "")
        self.assertEqual(pv.video_route("animate this image", has_image=True), "i2v")

    def test_system_prompt_lists_only_enabled_skills(self):
        for pid in vision.SKILL_TEXT:
            self.b._plugins.set_enabled(pid, True)
        self.b._plugins.set_enabled("music", False)
        self.b.send("hello")
        body = self.sent()
        self.assertEqual(body["messages"][0]["role"], "system")
        system = body["messages"][0]["content"]
        for name in ("Image", "Video", "Stems", "Translator", "Voice"):
            self.assertIn("- " + name + ":", system)
        self.assertNotIn("- Music:", system)
        self.assertIn("Do not direct the user to external services", system)

    def test_stop_during_preparation_discards_late_result(self):
        import threading
        gate = threading.Event()

        def slow(*args, **kwargs):
            gate.wait(5)
            return []

        self.free_mock.side_effect = slow
        self.b.attachFile(str(self.image))
        self.b.send("what is in this picture?")
        self.assertIsNotNone(self.b._chat_prep)
        self.b.stop()
        self.assertFalse(self.b._busy)
        self.assertIsNone(self.b._chat_prep)
        gate.set()
        pump(lambda: False, timeout=0.3)
        self.assertFalse(self.net.bodies)
        self.assertFalse(self.b._busy)

    def test_free_vram_keeps_current_chat_model(self):
        unloaded = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        def urlopen(req, timeout=5):
            if req.full_url.endswith("/api/ps"):
                return Resp(json.dumps({"models": [{"name": "qwen3.5:9b"}, {"name": "qwen3:8b"}]}).encode())
            unloaded.append((req.full_url, json.loads(req.data)))
            return Resp(b"{}")

        with mock.patch.object(stems_gen.urllib.request, "urlopen", side_effect=urlopen):
            stems_gen.free_vram(ollama_url=BASE, comfy_url="http://comfy.test", keep_models=("qwen3.5:9b",))
        models = [d.get("model") for _, d in unloaded if "model" in d]
        self.assertEqual(models, ["qwen3:8b"])
        self.assertTrue(any(u.endswith("/free") for u, _ in unloaded))

    def test_active_comfy_job_is_not_unloaded(self):
        self.free.stop()
        try:
            self.fake.loaded = []

            def req(base, path, data=None, timeout=5):
                if path == "/queue":
                    return {"queue_running": [[1, "job"]], "queue_pending": []}
                return self.fake(base, path, data, timeout)

            with mock.patch.object(vision, "request", side_effect=req), \
                 mock.patch.object(stems_gen, "free_vram") as free:
                vision.free_for_chat("qwen3.5:9b", BASE, "http://comfy.test")
                free.assert_not_called()
        finally:
            self.free.start()


if __name__ == "__main__":
    unittest.main()

