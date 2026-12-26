"""Top MODEL info card shows the active skill model (AIG-72)."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-top-model-test-")

import app  # noqa: E402
import video_gen as vg  # noqa: E402
import music_gen as mg  # noqa: E402
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])


def user(text):
    return {"msgRole": "user", "msgText": text, "kind": "text", "card": {}, "segments": []}


def answer(text, model="qwen3.5:9b"):
    return {"msgRole": "assistant", "msgText": text, "kind": "text", "card": {}, "segments": [],
            "modelName": model}


def skill(kind, model, label, state="done", uid=None):
    return {"msgRole": "assistant", "msgText": "", "kind": kind, "segments": [], "modelName": label,
            "uid": uid or f"{kind}-{model}",
            "card": {"prompt": "p", "model": model, "label": label, "state": state, "path": ""}}


def translated(model="qwen3.5:9b", streaming=False):
    return {"msgRole": "assistant", "msgText": "" if streaming else "hello", "kind": "text", "card": {},
            "segments": [], "modelName": "Translator", "streaming": streaming, "uid": "tr1",
            "stats": "" if streaming else f"Translator · {model} · → English"}


def attach(name="a.png"):
    return {"msgRole": "user", "msgText": "", "kind": "file", "segments": [],
            "card": {"file": name, "path": "/tmp/" + name, "fileKind": "image"}}


class TopModelBackendTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-top-model-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        self.b._current_model = "qwen3.5:9b"
        self.b._show_cache["qwen3.5:9b"] = {"quant": "Q4_K_M", "params": "9.0B", "size": int(6.1 * 1073741824)}
        self.b._chat = {"id": "c1", "messages": []}

    def info(self):
        return self.b.info

    def test_default_text_chat_shows_ollama_model(self):
        self.msgs.reset([user("hi"), answer("hello")])
        i = self.info()
        self.assertEqual(i["model"], "qwen3.5:9b")
        self.assertEqual(i["quant"], "Q4_K_M")
        self.assertEqual(i["params"], "9.0B")
        self.assertEqual(i["skill"], "")
        self.assertFalse(i["skillNote"])

    def test_empty_chat_shows_ollama_model(self):
        self.msgs.reset([])
        self.assertEqual(self.info()["model"], "qwen3.5:9b")

    def test_running_video_shows_video_model(self):
        self.msgs.reset([user("hi"), answer("hello")])
        self.msgs.append(user("make a video"))
        self.msgs.append(skill("video", "wan-1.3b", vg.model_info("wan-1.3b")["label"], "generating"))
        i = self.info()
        self.assertEqual(i["model"], "Wan 2.1 1.3B (quality, stylized)")
        self.assertEqual(i["skill"], "video")
        self.assertTrue(i["skillNote"].startswith("Video  ·  ComfyUI"))
        self.assertTrue(i["skillRunning"])
        self.assertEqual(i["chatModel"], "qwen3.5:9b")

    def test_finished_video_keeps_video_model_until_text_turn(self):
        self.msgs.reset([user("v"), skill("video", "ltx-2b", vg.model_info("ltx-2b")["label"], "done")])
        self.assertEqual(self.info()["model"], "LTX-Video 2B (fast)")
        # trailing attachments do not change the decision
        self.msgs.append(attach())
        self.assertEqual(self.info()["model"], "LTX-Video 2B (fast)")
        # a normal chat reply brings the Ollama model back
        self.msgs.append(user("thanks"))
        self.msgs.append(answer("You're welcome"))
        i = self.info()
        self.assertEqual(i["model"], "qwen3.5:9b")
        self.assertEqual(i["quant"], "Q4_K_M")

    def test_image_and_music_models(self):
        self.msgs.reset([skill("image", "flux-schnell", "FLUX.1 schnell", "generating")])
        i = self.info()
        self.assertEqual((i["model"], i["skill"]), ("FLUX.1 schnell", "image"))
        self.assertTrue(i["skillNote"].startswith("Image  ·  ComfyUI"))
        self.msgs.reset([skill("music", "ace1", mg.model_info("ace1")["label"], "generating")])
        i = self.info()
        self.assertEqual(i["model"], mg.model_info("ace1")["label"])
        self.assertIn("ACE-Step", i["model"])
        self.assertEqual(i["skill"], "music")
        self.msgs.reset([skill("music", "sao", mg.model_info("sao")["label"], "done")])
        self.assertEqual(self.info()["model"], "Stable Audio Open 1.0 (instrumental, up to 47 s)")
        self.assertTrue(self.info()["skillNote"].startswith("Music  ·  ComfyUI"))

    def test_translator(self):
        self.msgs.reset([user("translate"), translated(streaming=True)])
        i = self.info()
        self.assertEqual(i["skill"], "translator")
        self.assertTrue(i["model"])
        self.assertEqual(i["skillNote"], "Translator  ·  Ollama")
        self.msgs.reset([user("translate"), translated("gemma3:4b")])
        self.assertEqual(self.info()["model"], "gemma3:4b")

    def test_running_skill_wins_over_later_messages(self):
        self.msgs.reset([skill("video", "wan-1.3b", "Wan 2.1 1.3B (quality, stylized)", "generating"),
                         user("q"), answer("a")])
        self.assertEqual(self.info()["skill"], "video")

    def test_switching_chats_follows_each_chat(self):
        chats = {
            "text": [user("hi"), answer("hello")],
            "vid": [user("video"), skill("video", "wan-1.3b", "Wan 2.1 1.3B (quality, stylized)")],
            "mus": [user("song"), skill("music", "ace15", mg.model_info("ace15")["label"])],
        }
        for cid, items in chats.items():
            msgs = []
            for it in items:
                d = {"role": it["msgRole"], "content": it.get("msgText", ""), "kind": it.get("kind", "text"),
                     "card": it.get("card") or {}, "model": it.get("modelName", "")}
                msgs.append(d)
            (app.CHATS / f"{cid}.json").write_text(json.dumps({"id": cid, "title": cid, "messages": msgs}))
        self.b._chat = None
        self.b.openChat("text")
        self.assertEqual(self.info()["model"], "qwen3.5:9b")
        self.b.openChat("vid")
        self.assertEqual(self.info()["model"], "Wan 2.1 1.3B (quality, stylized)")
        self.b.openChat("mus")
        self.assertEqual(self.info()["skill"], "music")
        self.b.openChat("text")
        self.assertEqual(self.info()["model"], "qwen3.5:9b")
        self.b.newChat()
        self.assertEqual(self.info()["model"], "qwen3.5:9b")

    def test_changing_ollama_model_restores_chat_model(self):
        self.msgs.reset([skill("video", "wan-1.3b", "Wan 2.1 1.3B (quality, stylized)")])
        self.assertEqual(self.info()["skill"], "video")
        emits = []
        self.b.infoChanged.connect(lambda: emits.append(1))
        self.b.currentModel = "qwen3:8b"
        self.assertTrue(emits)
        self.assertEqual(self.info()["model"], "qwen3:8b")
        # a new skill job afterwards shows the skill model again
        self.msgs.append(skill("music", "sao", mg.model_info("sao")["label"], "generating", uid="m2"))
        self.assertEqual(self.info()["model"], mg.model_info("sao")["label"])
        self.msgs.update_uid("m2", card=dict(self.msgs.items[-1]["card"], state="done"))
        self.assertEqual(self.info()["skill"], "music")


class TopModelQmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ.get("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop"))
        data = Path(tempfile.mkdtemp(prefix="aigui-top-model-qml-"))
        app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.Backend.checkStatus = lambda self: None
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        cls.backend._current_model = "qwen3.5:9b"
        cls.backend._show_cache["qwen3.5:9b"] = {"quant": "Q4_K_M", "params": "9.0B", "size": int(6.1 * 1073741824)}
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
        assert cls.engine.rootObjects(), "Main.qml failed to load"
        cls.win = cls.engine.rootObjects()[0]
        cls.win.setProperty("width", 1400)
        cls.win.setProperty("height", 900)

    def tile_texts(self):
        from PySide6.QtQuick import QQuickItem
        tile = self.win.findChild(QQuickItem, "infoModel")
        self.assertIsNotNone(tile, "infoModel tile not found")
        out = []
        def walk(item):
            for c in item.childItems():
                t = c.property("text")
                if isinstance(t, str):
                    out.append(t)
                walk(c)
        walk(tile)
        return out

    def settle(self):
        for _ in range(10):
            QAPP.processEvents()
            time.sleep(0.02)

    def test_card_switches_between_skill_and_chat_model(self):
        self.backend.infoPanelOpen = True
        self.msgs.reset([user("hi"), answer("hello")])
        self.settle()
        texts = self.tile_texts()
        self.assertIn("qwen3.5:9b", texts)
        self.assertTrue(any("Q4_K_M" in t for t in texts), texts)
        self.msgs.append(skill("video", "wan-1.3b", "Wan 2.1 1.3B (quality, stylized)", "generating"))
        self.settle()
        texts = self.tile_texts()
        self.assertIn("Wan 2.1 1.3B (quality, stylized)", texts)
        self.assertTrue(any(t.startswith("Video") for t in texts), texts)
        self.assertNotIn("qwen3.5:9b", texts)
        # while the video job runs it stays shown; once done, a normal reply restores the chat model
        last = self.msgs.items[-1]
        self.msgs.update_uid(last["uid"], card=dict(last["card"], state="done"))
        self.msgs.append(answer("done talking"))
        self.settle()
        texts = self.tile_texts()
        self.assertIn("qwen3.5:9b", texts)
        self.assertTrue(any("Q4_K_M" in t for t in texts), texts)


if __name__ == "__main__":
    unittest.main()
