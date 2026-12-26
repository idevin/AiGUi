"""Sidebar busy waves: random per chat, modulated by that chat's streamed response tokens."""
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
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-busy-wave-test-")

import app  # noqa: E402
from PySide6.QtCore import QUrl, QEventLoop, QTimer, QObject, QMetaObject, Q_ARG, Q_RETURN_ARG  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtNetwork import QNetworkReply  # noqa: E402

QAPP = QApplication.instance() or QApplication([])

CHATS = ["wave-a", "wave-b", "wave-c"]


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def walk(item, out):
    for child in item.childItems():
        out.append(child)
        walk(child, out)


class FakeReply:
    def __init__(self):
        self.buf = b""

    def readAll(self):
        d, self.buf = self.buf, b""
        return d

    def abort(self):
        pass

    def deleteLater(self):
        pass

    def attribute(self, _attr):
        return 200

    def error(self):
        return QNetworkReply.NetworkError.NoError

    def errorString(self):
        return ""


def line(content="", thinking="", done=False):
    return (json.dumps({"message": {"content": content, "thinking": thinking}, "done": done}) + "\n").encode()


class BackendPulseTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aigui-busy-wave-data-"))
        app.DATA, app.CHATS, app.SETTINGS = self.dir, self.dir / "chats", self.dir / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        self.msgs = app.MessagesModel(QAPP)
        self.b = app.Backend(self.msgs, QAPP)
        self.b.status_timer.stop()
        for cid in ("chat-a", "chat-b"):
            (app.CHATS / f"{cid}.json").write_text(json.dumps({
                "id": cid, "title": cid, "created": 1, "updated": 1,
                "messages": [{"role": "user", "content": "q " + cid}]}))
        self.b.openChat("chat-a")
        self.pulses = []
        self.busy_emits = []
        self.b.chatTokenPulse.connect(lambda cid, n: self.pulses.append((cid, n)))
        self.b.busyChatIdsChanged.connect(lambda: self.busy_emits.append(1))

    def start_stream(self):
        b = self.b
        b.msgs.append({"msgRole": "user", "msgText": "go", "segments": [], "isNew": True})
        b.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                       "streaming": True, "isNew": True, "modelName": "m", "uid": "s1", "toolLog": []})
        r = FakeReply()
        b._body = {"model": "m", "stream": True}
        b._buf, b._content, b._thinking, b._err = b"", "", "", ""
        b._aborted, b._stream_done, b._tool_calls = False, False, []
        b._reply = r
        b._reply_chat[id(r)] = (r, b._chat["id"])
        b._set_busy(True)
        return r

    def chunk(self, r, content="", thinking="", done=False):
        r.buf += line(content, thinking, done)
        self.b.sender = lambda r=r: r
        try:
            self.b._on_ready()
            if done:
                self.b._on_finished()
        finally:
            del self.b.sender

    def test_foreground_chunks_pulse_their_chat(self):
        r = self.start_stream()
        self.chunk(r, thinking="hmm ")
        self.chunk(r, content="Hello")
        self.assertEqual(self.pulses, [("chat-a", 4), ("chat-a", 5)])

    def test_background_chunks_pulse_origin_chat_only(self):
        ra = self.start_stream()
        self.b.openChat("chat-b")
        rb = self.start_stream()
        self.busy_emits.clear()
        self.chunk(ra, content="A1 ")
        self.chunk(rb, content="B1")
        self.chunk(ra, thinking="think")
        self.assertEqual(self.pulses, [("chat-a", 3), ("chat-b", 2), ("chat-a", 5)])
        # Token pulses never rebuild the sidebar busy list.
        self.assertEqual(self.busy_emits, [])

    def test_empty_chunk_does_not_pulse(self):
        r = self.start_stream()
        self.chunk(r, content="")
        self.assertEqual(self.pulses, [])


class SidebarWaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
        data = Path(tempfile.mkdtemp(prefix="aigui-busy-wave-qml-"))
        app.DATA, app.CHATS, app.SETTINGS = data, data / "chats", data / "settings.json"
        app.CHATS.mkdir(parents=True, exist_ok=True)
        app.Backend.checkStatus = lambda self: None
        cls.engine = QQmlApplicationEngine()
        cls.msgs = app.MessagesModel(QAPP)
        cls.backend = app.Backend(cls.msgs, QAPP)
        cls.backend.status_timer.stop()
        now = time.time()
        chats = [{"id": cid, "title": "Chat " + cid, "updated": now - i * 60, "rowType": "chat"}
                 for i, cid in enumerate(CHATS)]
        for c in chats:
            c["when"] = app.format_when(c["updated"])
        cls.backend._chats = chats
        cls.backend._chat = {"id": CHATS[0], "messages": []}
        cls.backend._sidebar = cls.backend._build_sidebar(chats)
        cls.backend._status = "online"
        app.bind_qml_context(cls.engine, cls.backend, cls.msgs)
        cls.engine.load(QUrl.fromLocalFile(str(ROOT / "src" / "qml" / "Main.qml")))
        assert cls.engine.rootObjects(), "Main.qml failed to load"
        cls.win = cls.engine.rootObjects()[0]
        cls.win.setProperty("width", 1400)
        cls.win.setProperty("height", 900)
        wait(1200)

    def sidebar(self):
        sb = self.win.findChild(QObject, "sidebar")
        self.assertIsNotNone(sb)
        return sb

    def waves(self):
        items = []
        walk(self.sidebar(), items)
        out = {}
        for it in items:
            if it.objectName() == "chatBusyIndicator":
                out[it.property("chatId")] = it
        return out

    def set_busy(self, ids):
        b = self.backend
        ids = list(ids)
        cur = b._visible_cid()
        b._busy = cur in ids
        for cid in CHATS:
            if cid == cur:
                continue
            if cid in ids:
                if cid not in b._bg:
                    st = b._idle_run_state()
                    st["_busy"] = True
                    b._bg[cid] = {"chat": {"id": cid, "messages": []}, "items": [], "state": st}
                b._bg[cid]["state"]["_busy"] = True
            else:
                b._bg.pop(cid, None)
        b._emit_busy_chats()
        wait(80)
        assert sorted(b.busyChatIds) == sorted(ids), (list(b.busyChatIds), ids)

    def waveform(self, wave):
        res = QMetaObject.invokeMethod(wave, "waveform", Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", 24))
        if hasattr(res, "toVariant"):
            res = res.toVariant()
        return [float(v) for v in res]

    def profile(self, cid):
        profiles = self.sidebar().property("waveProfiles")
        if hasattr(profiles, "toVariant"):
            profiles = profiles.toVariant()
        return dict(profiles[cid])

    def test_1_busy_chats_get_distinct_random_waves(self):
        self.set_busy(CHATS)
        waves = self.waves()
        for cid in CHATS:
            self.assertIn(cid, waves)
            self.assertTrue(waves[cid].property("visible"), cid)
        profiles = [self.profile(c) for c in CHATS]
        keys = ("phase0", "freq1", "freq2", "weight2", "speed", "ampScale")
        for i in range(len(profiles)):
            for j in range(i + 1, len(profiles)):
                diff = [k for k in keys if abs(float(profiles[i][k]) - float(profiles[j][k])) > 1e-6]
                self.assertGreaterEqual(len(diff), 3, (profiles[i], profiles[j]))
        for p in profiles:
            self.assertTrue(1.2 <= p["freq1"] <= 2.2)
            self.assertTrue(2.4 <= p["freq2"] <= 3.8)
            self.assertTrue(0.15 <= p["weight2"] <= 0.45)
        # Same chat keeps its profile when asked again.
        again = QMetaObject.invokeMethod(self.sidebar(), "waveProfile", Q_RETURN_ARG("QVariant"),
                                         Q_ARG("QVariant", CHATS[0]))
        if hasattr(again, "toVariant"):
            again = again.toVariant()
        self.assertEqual(dict(again), profiles[0])
        # Rendered shapes differ between chats (freeze clocks at the same value to compare shapes).
        shapes = []
        for cid in CHATS:
            waves[cid].setProperty("clock", 0.37)
            shapes.append(self.waveform(waves[cid]))
        for i in range(len(shapes)):
            for j in range(i + 1, len(shapes)):
                dist = sum(abs(a - b) for a, b in zip(shapes[i], shapes[j])) / len(shapes[i])
                self.assertGreater(dist, 0.15, (CHATS[i], CHATS[j], dist))
                self.assertTrue(all(abs(v) <= 7.0 for v in shapes[i]))

    def test_2_busy_chat_without_tokens_animates_default_wave(self):
        self.set_busy(CHATS)
        waves = self.waves()
        w = waves["wave-c"]
        self.assertFalse(w.property("tokensSeen"))
        self.assertEqual(w.property("energy"), 0)
        c0 = w.property("clock")
        s0 = self.waveform(w)
        wait(400)
        c1 = w.property("clock")
        s1 = self.waveform(w)
        self.assertGreater(c1, c0)
        self.assertGreater(sum(abs(a - b) for a, b in zip(s0, s1)), 0.05)
        self.assertEqual(w.property("energy"), 0)
        self.assertFalse(w.property("tokensSeen"))

    def test_3_tokens_modulate_only_their_chat(self):
        self.set_busy(CHATS)
        waves = self.waves()
        self.backend.chatTokenPulse.emit("wave-b", 12)
        wait(20)
        self.assertGreater(waves["wave-b"].property("energy"), 0.2)
        self.assertTrue(waves["wave-b"].property("tokensSeen"))
        self.assertEqual(waves["wave-a"].property("energy"), 0)
        self.assertEqual(waves["wave-c"].property("energy"), 0)
        self.assertFalse(waves["wave-a"].property("tokensSeen"))
        # Energy decays smoothly between tokens.
        e1 = waves["wave-b"].property("energy")
        wait(350)
        e2 = waves["wave-b"].property("energy")
        self.assertLess(e2, e1)
        self.assertGreater(e2, 0)
        # Token energy changes the drawn shape compared with the unmodulated wave.
        wb = waves["wave-b"]
        self.backend.chatTokenPulse.emit("wave-b", 40)
        clock = wb.property("clock")
        modulated = self.waveform(wb)
        energy = wb.property("energy")
        wb.setProperty("energy", 0)
        plain = self.waveform(wb)
        wb.setProperty("energy", energy)
        self.assertEqual(wb.property("clock"), clock)
        self.assertGreater(sum(abs(a - b) for a, b in zip(modulated, plain)), 0.05)

    def test_4_finishing_resets_token_state(self):
        self.set_busy(CHATS)
        waves = self.waves()
        self.backend.chatTokenPulse.emit("wave-a", 20)
        wait(20)
        self.assertTrue(waves["wave-a"].property("tokensSeen"))
        self.set_busy(["wave-b", "wave-c"])
        self.assertFalse(waves["wave-a"].property("tokensSeen"))
        self.assertEqual(waves["wave-a"].property("energy"), 0)
        self.assertFalse(waves["wave-a"].property("visible"))
        # Next turn starts clean with the same per-chat default wave.
        self.set_busy(CHATS)
        self.assertFalse(waves["wave-a"].property("tokensSeen"))
        self.assertEqual(waves["wave-a"].property("energy"), 0)
        self.set_busy([])


if __name__ == "__main__":
    unittest.main()
