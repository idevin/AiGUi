"""Whisper non-speech annotations are removed from cards and model context."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-transcript-test-")

import audio_analysis as aa  # noqa: E402
from plugins.voice import VoicePlugin  # noqa: E402


class TranscriptFilterTests(unittest.TestCase):
    def transcribe(self, segments, supported=True):
        calls = []

        def run(cmd, **kw):
            calls.append(list(cmd))
            if cmd[0] == "ffmpeg":
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
            if cmd[1:] == ["--help"]:
                help_text = "  -sns, --suppress-nst  suppress non-speech tokens" if supported else "  -np, --no-prints"
                return SimpleNamespace(returncode=0, stdout="", stderr=help_text)
            base = Path(cmd[cmd.index("-of") + 1])
            base.with_suffix(".json").write_text(json.dumps({
                "result": {"language": "en"},
                "transcription": [{"text": s} for s in segments],
            }))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.object(aa, "whisper_status", return_value={
                "exe": "whisper-cli", "model": "/models/ggml-base.bin", "ready": True}), \
             mock.patch.object(aa.subprocess, "run", side_effect=run):
            result = aa.transcribe("audio.wav")
        return result, calls

    def test_removes_common_nonspeech_annotations(self):
        tags = [
            "[MUSIC]", "[BLANK_AUDIO]", "[Music]", "(music)", "[NOISE]", "[SOUND]",
            "[APPLAUSE]", "[LAUGHTER]", "[SILENCE]", "[inaudible]", "[Indistinct chatter]",
            "(upbeat music playing)", "[soft instrumental music]", "[MUSIC FADES]",
            "[background noise]", "(laughs)", "*music*", "**applause**", "*Laughter*",
            "♪", "♫", "♬", "{music}", "<music>", "【Music】",
            "（music）", "[МУЗЫКА]", "(аплодисменты)", "[No speech]", "<|startoftranscript|>",
            "[00:00:00.000 --> 00:00:02.000]",
        ]
        for tag in tags:
            with self.subTest(tag=tag):
                self.assertEqual(aa.clean_transcript(tag), "")
                self.assertEqual(aa.clean_transcript("Hello " + tag + " world"), "Hello world")

    def test_mixed_transcript_keeps_speech_and_lyrics(self):
        raw = "[MUSIC]\n  Hello   there [BLANK_AUDIO] [APPLAUSE]. ♪ Sing with me ♫ (oh, oh, oh) *laughter*"
        self.assertEqual(aa.clean_transcript(raw), "Hello there. Sing with me (oh, oh, oh)")
        self.assertEqual(aa.clean_transcript("[MUSIC] Hello[BLANK_AUDIO]world [MUSIC]"), "Hello world")

    def test_preserves_real_words_and_meaningful_parentheses(self):
        for text in [
            "I love music and the sound of silence.",
            "Music",
            "Sing along (I love you) [repeat after me] *forever*.",
            "We met in (1999) and recorded 2 * 3 songs.",
            "Это настоящий текст песни.",
            "1234",
        ]:
            with self.subTest(text=text):
                self.assertEqual(aa.clean_transcript(text), text)

    def test_transcription_with_no_speech(self):
        for segments in [
            ["[MUSIC]", "[BLANK_AUDIO]", "[BLANK_AUDIO]", "[MUSIC]"],
            ["♪ ♫", "(music)", "..."],
            [],
            [""],
        ]:
            with self.subTest(segments=segments):
                result, _ = self.transcribe(segments)
                self.assertEqual(result["text"], "")
                self.assertFalse(result["speech_detected"])
                self.assertEqual(result["language"], "")
                context = json.loads(aa.compact_report({"speech": result}))["speech"]
                self.assertEqual(context["text"], "No speech detected")
                self.assertFalse(context["speech_detected"])
                self.assertFalse(context.get("language"))

    def test_transcription_filters_before_length_limit(self):
        result, _ = self.transcribe(["[MUSIC] " * 1000, "These are the lyrics.", "[APPLAUSE]"])
        self.assertEqual(result["text"], "These are the lyrics.")
        self.assertTrue(result["speech_detected"])
        self.assertEqual(result["language"], "en")
        self.assertFalse(result["truncated"])

    def test_transcription_keeps_annotation_delimiters_for_filtering(self):
        result, calls = self.transcribe(["(upbeat music)", "Hello world"])
        command = next(c for c in calls if "-oj" in c)
        # --suppress-nst strips brackets and leaves bare annotation words.
        self.assertNotIn("--suppress-nst", command)
        self.assertEqual(result["text"], "Hello world")

    def test_old_reports_are_cleaned_for_model_without_mutating_saved_data(self):
        old = {"speech": {"available": True, "language": "en", "text": "[MUSIC] [BLANK_AUDIO]",
                          "speech_detected": True}}
        before = copy.deepcopy(old)
        context = json.loads(aa.compact_report(old))
        self.assertEqual(context["speech"]["text"], "No speech detected")
        self.assertNotIn("language", context["speech"])
        self.assertEqual(old, before)

        mixed = json.loads(aa.compact_report({"speech": {
            "language": "en", "text": "[MUSIC] Keep these words [APPLAUSE]"}}))
        self.assertEqual(mixed["speech"]["text"], "Keep these words")
        self.assertEqual(mixed["speech"]["language"], "en")

    def test_unavailable_and_failed_transcription_remain_unchanged(self):
        for speech in [
            {"available": False, "note": "speech recognition was not requested"},
            {"available": True, "error": "whisper-cli failed"},
        ]:
            self.assertEqual(json.loads(aa.compact_report({"speech": speech}))["speech"], speech)

    def test_truncated_old_transcript(self):
        old = {"text": "Hello world [BLANK_AU", "truncated": True, "language": "en"}
        self.assertEqual(aa.normalize_speech(old)["text"], "Hello world")

    def test_voice_tool_uses_filtered_transcription(self):
        host = SimpleNamespace(attached_audio_paths=lambda: ["audio.wav"])
        plugin = VoicePlugin(host, {})
        cases = [
            (["[MUSIC]", "[BLANK_AUDIO]"], "(no speech detected)"),
            (["[MUSIC]", "Hello", "*applause*"], "Hello"),
        ]
        for segments, expected in cases:
            result, _ = self.transcribe(segments)
            with mock.patch.object(aa, "transcribe", return_value=result):
                self.assertEqual(plugin.run_tool("transcribe_audio", {"path": "audio.wav"}), (True, expected))

    def test_saved_chat_and_audio_card_offscreen(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_CONTROLS_STYLE="Fusion")
        env.pop("AIGUI_TEST_LIVE_COMFY", None)
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--ui"],
                              env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("UI checks passed", proc.stdout)


def check_ui():
    import app
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtGui import QColor
    from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
    from PySide6.QtWidgets import QApplication

    qapp = QApplication.instance() or QApplication(sys.argv[:1])
    app.apply_dark_theme(qapp)
    cls = next(v for v in vars(app).values()
               if isinstance(v, type) and "_load_chat_items" in vars(v))
    old = {"state": "done", "file": "instrumental.wav", "path": "/tmp/instrumental.wav",
           "report": {"speech": {"available": True, "language": "en",
                                 "text": "[MUSIC] [BLANK_AUDIO] [MUSIC]", "speech_detected": True}}}
    items = cls._load_chat_items(None, {"messages": [
        {"role": "user", "kind": "audio", "card": old, "content": ""}]})
    speech = items[0]["card"]["report"]["speech"]
    assert speech["text"] == "" and speech["speech_detected"] is False, speech

    history, has_audio = cls._history(SimpleNamespace(msgs=SimpleNamespace(items=items)))
    assert has_audio
    assert "No speech detected" in history[0]["content"], history
    assert "[MUSIC]" not in history[0]["content"] and "[BLANK_AUDIO]" not in history[0]["content"]
    assert "no speech was detected" in app.SYSTEM_AUDIO

    engine = QQmlApplicationEngine()
    msgs = app.MessagesModel(qapp)
    backend = app.Backend(msgs, qapp)
    backend.status_timer.stop()
    app.bind_qml_context(engine, backend, msgs)
    comp = QQmlComponent(engine, QUrl.fromLocalFile(str(ROOT / "src/qml/AudioCard.qml")))
    card = comp.create()
    assert card is not None, [e.toString() for e in comp.errors()]

    def find(name):
        obj = card.findChild(QObject, name)
        assert obj is not None, name
        return obj

    transcript = find("audioCardTranscript")
    title = find("audioCardSpeechTitle")
    card.setProperty("info", items[0]["card"])
    qapp.processEvents()
    assert transcript.property("visible")
    assert transcript.property("text") == "No speech detected", transcript.property("text")
    assert title.property("text") == "Speech (whisper.cpp)", title.property("text")
    assert QColor(transcript.property("color")).name() == "#a1a9b1"
    assert not find("audioCardSpeechNote").property("visible")

    card.setProperty("info", {"state": "done", "report": {"speech": {
        "available": True, "language": "ru", "text": "Привет", "speech_detected": True}}})
    qapp.processEvents()
    assert transcript.property("visible")
    assert transcript.property("text") == "Привет"
    assert title.property("text") == "Speech (ru, whisper.cpp)"

    for sp in [
        {"available": False, "note": "speech recognition was not requested"},
        {"available": True, "error": "whisper-cli failed"},
    ]:
        card.setProperty("info", {"state": "done", "report": {"speech": sp}})
        qapp.processEvents()
        assert not transcript.property("visible")
        assert find("audioCardSpeechNote").property("visible")

    print("UI checks passed", flush=True)
    os._exit(0)


if __name__ == "__main__":
    if "--ui" in sys.argv:
        check_ui()
    else:
        unittest.main()
