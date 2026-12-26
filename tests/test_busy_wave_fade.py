"""Busy wave look: smooth fade-out at both ends, motion trail, halo/core/highlight,
plus the sidebar three-dots slot staying reserved and slightly smaller."""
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
os.environ["AIGUI_HOME"] = tempfile.mkdtemp(prefix="aigui-busy-wave-fade-")

import app  # noqa: E402
from PySide6.QtCore import QUrl, QEventLoop, QTimer, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

QAPP = QApplication.instance() or QApplication([])
CHATS = ["fade-a", "fade-b", "fade-c"]
BG = (24, 24, 29)


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def walk(item, out):
    for child in item.childItems():
        out.append(child)
        walk(child, out)


WIN = None


def grab(item):
    """Crop the item's rectangle out of an offscreen grab of the whole window."""
    img = WIN.grabWindow()
    dpr = img.width() / WIN.width()
    pos = item.mapToItem(None, 0, 0)
    x = int(round(pos.x() * dpr))
    y = int(round(pos.y() * dpr))
    w = int(round(item.property("width") * dpr))
    h = int(round(item.property("height") * dpr))
    return img.copy(x, y, w, h)


def pixels(img):
    img = img.convertToFormat(img.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            c = img.pixelColor(x, y)
            row.append((c.red(), c.green(), c.blue(), c.alpha()))
        rows.append(row)
    return rows


class WaveLookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.apply_dark_theme(QAPP)
        QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
        data = Path(tempfile.mkdtemp(prefix="aigui-busy-wave-fade-data-"))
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
        global WIN
        WIN = cls.win
        cls.win.setProperty("height", 900)
        wait(1200)

    def sidebar(self):
        sb = self.win.findChild(QObject, "sidebar")
        self.assertIsNotNone(sb)
        return sb

    def items(self, name):
        items = []
        walk(self.sidebar(), items)
        return [it for it in items if it.objectName() == name]

    def waves(self):
        return {it.property("chatId"): it for it in self.items("chatBusyIndicator")}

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
        wait(120)

    def column_strength(self, rows):
        """Per-column wave strength above the row background behind the wave
        (estimated from the crop corners, where the wave has faded out)."""
        h, w = len(rows), len(rows[0])
        corners = [rows[0][0], rows[0][-1], rows[-1][0], rows[-1][-1]]
        bg = [sorted(c[i] for c in corners)[1] for i in range(3)]
        cols = []
        for x in range(w):
            best = 0
            for y in range(h):
                r, g, b, a = rows[y][x]
                best = max(best, abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]))
            cols.append(best)
        return cols

    def test_edges_fade_smoothly_to_transparent(self):
        self.set_busy(CHATS)
        waves = self.waves()
        for cid, w in waves.items():
            w.setProperty("clock", 0.62)
        wait(150)
        for cid, w in waves.items():
            rows = pixels(grab(w))
            cols = self.column_strength(rows)
            n = len(cols)
            peak = max(cols)
            self.assertGreater(peak, 120, (cid, cols))
            # Both ends are (almost) fully transparent: no square-clipped ends.
            self.assertLessEqual(cols[0], 12, (cid, cols))
            self.assertLessEqual(cols[-1], 12, (cid, cols))
            self.assertLessEqual(cols[1], 0.25 * peak, (cid, cols))
            self.assertLessEqual(cols[-2], 0.25 * peak, (cid, cols))
            # The fade is gradual: strength rises from the left edge toward the middle.
            left = cols[: max(2, n // 4)]
            self.assertGreaterEqual(sum(1 for a, b in zip(left, left[1:]) if b >= a - 8), len(left) - 2, (cid, cols))
        self.set_busy([])

    def test_trail_halo_core_and_highlight_colors(self):
        self.set_busy(["fade-b"])
        w = self.waves()["fade-b"]
        w.setProperty("clock", 0.62)
        wait(150)
        rows = pixels(grab(w))
        flat = [p for row in rows for p in row]
        # Core crimson around #E04050 and a brighter highlight toward #FF6B7A.
        self.assertTrue(any(p[0] > 200 and 45 < p[1] < 95 and 60 < p[2] < 110 for p in flat), "core colour missing")
        self.assertTrue(any(p[0] > 215 and p[1] > 72 and p[2] > 86 for p in flat), "highlight missing")
        # Soft halo / trail: faint crimson pixels away from the bright core.
        faint = [p for p in flat if 12 < (abs(p[0] - BG[0]) + abs(p[1] - BG[1]) + abs(p[2] - BG[2])) < 110 and p[0] > p[1] + 8]
        self.assertGreater(len(faint), 10, "halo/trail missing")
        # Trail echoes are time-lagged: the painted extent is taller than a single thin stroke.
        h = len(rows)
        painted_rows = [y for y in range(h) if any(
            abs(p[0] - BG[0]) + abs(p[1] - BG[1]) + abs(p[2] - BG[2]) > 20 for p in rows[y])]
        self.assertGreaterEqual(len(painted_rows), 5)
        layers = w.property("trailLayers")
        if hasattr(layers, "toVariant"):
            layers = layers.toVariant()
        self.assertEqual(len(layers), 4)
        alphas = [float(l[1]) for l in layers]
        self.assertEqual(alphas, sorted(alphas, reverse=True))
        lags = [float(l[0]) for l in layers]
        self.assertEqual(lags, sorted(lags))
        self.assertEqual(w.property("coreColor").name().upper(), "#E04050")
        self.assertEqual(w.property("highlightColor").name().upper(), "#FF6B7A")
        self.assertEqual(w.property("haloColor").name().upper(), "#C62E3A")
        self.set_busy([])

    def test_existing_token_and_profile_api_kept(self):
        self.set_busy(CHATS)
        waves = self.waves()
        w = waves["fade-a"]
        for prop in ("chatId", "active", "profile", "clock", "energy", "tokensSeen", "pulseCount"):
            self.assertIsNotNone(w.property(prop), prop)
        self.backend.chatTokenPulse.emit("fade-a", 30)
        wait(30)
        self.assertGreater(w.property("energy"), 0.2)
        self.assertTrue(w.property("tokensSeen"))
        self.assertEqual(waves["fade-b"].property("energy"), 0)
        self.set_busy([])
        self.assertEqual(w.property("energy"), 0)

    def test_three_dots_slot_reserved_and_smaller(self):
        self.set_busy(CHATS)
        buttons = self.items("chatMoreButton")
        self.assertGreaterEqual(len(buttons), 3)
        for b in buttons:
            # Slightly smaller than the old 28 px / 20 px glyph, still clickable.
            self.assertLessEqual(b.property("width"), 24)
            self.assertGreaterEqual(b.property("width"), 18)
            self.assertLessEqual(b.property("font").pixelSize(), 17)
            # The slot stays in the layout even while the dots are not shown.
            self.assertTrue(b.property("visible"))
        waves = self.waves()
        for cid, w in waves.items():
            if not w.property("visible"):
                continue
            wr = w.mapToItem(None, w.property("width"), 0)
            wx = wr.x() if hasattr(wr, "x") else wr["x"]
            best = None
            for b in buttons:
                br = b.mapToItem(None, 0, 0)
                bx = br.x() if hasattr(br, "x") else br["x"]
                if bx >= wx - 1 and (best is None or bx < best):
                    best = bx
            self.assertIsNotNone(best, cid)
            self.assertGreaterEqual(best - wx, 3.0, (cid, best, wx))
        self.set_busy([])


if __name__ == "__main__":
    unittest.main()
