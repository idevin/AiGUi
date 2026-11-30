#!/usr/bin/env python3
"""Ollama Chat: a native KDE (Qt 6 / QML / Kirigami) client for a local Ollama server."""
import json
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QByteArray, QModelIndex, QObject, Qt,
                            QTimer, QTranslator, QUrl, Property, Signal, Slot)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audacity_bridge as aud  # noqa: E402
import audio_analysis as aa  # noqa: E402
import dsp_executor as dsp  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPalette
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

APP_ID = "ollama-kde"
APP_NAME = "Ollama Chat"
HERE = Path(__file__).resolve().parent
ICON = next((p for p in (HERE / "ollama-kde.svg", HERE.parent / "data" / "ollama-kde.svg") if p.exists()), HERE / "ollama-kde.svg")
PLUS_ICON = next((p for p in (
    HERE / "icons" / "new-chat-plus.svg",
    HERE.parent / "data" / "icons" / "new-chat-plus.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "new-chat-plus.svg")
SEARCH_ICON = next((p for p in (
    HERE / "icons" / "search-chats.svg",
    HERE.parent / "data" / "icons" / "search-chats.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "search-chats.svg")
SETTINGS_ICON = next((p for p in (
    HERE / "icons" / "settings-gear.svg",
    HERE.parent / "data" / "icons" / "settings-gear.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "settings-gear.svg")
VERSION = "0.2.0"
UI_SCALE_PRESETS = (0.75, 0.90, 1.0, 1.10, 1.25, 1.50, 1.75, 2.0)
_APPLIED_UI_SCALE = 1.0
OLLAMA = os.environ.get("OLLAMA_CHAT_URL", "http://127.0.0.1:11434").rstrip("/")
I18N = next((p for p in (HERE / "i18n", HERE.parent / "i18n") if p.is_dir()), HERE / "i18n")
DATA = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share")) / APP_ID
CHATS = DATA / "chats"
SETTINGS = DATA / "settings.json"

SYSTEM_AUDIO = (
    "You are an audio assistant inside the Ollama Chat desktop app (KDE). Reply in the user's language, briefly "
    "and to the point. You cannot hear audio: rely only on the local analysis JSON reports the user attaches "
    "(BS.1770 loudness in LUFS, true peak, clipping, RMS, dynamics, noise floor, silence, spectrum, tempo, key, "
    "transcribed speech). Never invent values that are not in the report; if an estimate is unreliable (e.g. low "
    "key confidence), say so. References: streaming -14 LUFS / true peak -1 dBTP, podcast -16 LUFS, "
    "broadcast EBU R128 -23 LUFS.")
SYSTEM_TOOLS = (
    "You have audacity_* tools for proposing an audio processing chain. Call them ONLY when the user asks to "
    "process, open or export audio. Calls are not executed immediately: the app shows the user a plan made of all "
    "your calls in order, and the user clicks \"Run\". The plan then runs in Audacity 3 through its scripting "
    "pipe. If Audacity is not connected, the same steps are applied locally (ffmpeg / scipy) to a new file; the "
    "source is never overwritten. So call the whole chain at once, in order: audacity_import_file (the absolute "
    "file path from the report), audacity_select_all, then the effects, and audacity_export if needed (next to "
    "the source file, with a _processed suffix — never the original path). Choose parameters from the analysis "
    "report and briefly explain your choice in text. If no tools are needed, just answer.")
# Keywords that enable the Audacity tools for a message (English plus Russian word stems).
TOOL_HINT = re.compile(r"audacity|process|normali[sz]|noise|compress|equali[sz]|\beq\b|fade|export|loud|lufs|"
                       r"limit|silence|pause|filter|bass|treble|master|"
                       r"аудасити|обработ|нормализ|шум|компресс|эквалайз|фейд|затух|нараст|экспорт|громк|лимит|"
                       r"паузы|тишин|фильтр|бас|мастер", re.I)
TOOL_BLOCK = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|\Z)", re.S)
JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.S)


def parse_fallback_tools(text):
    """If the model wrote tool calls as text instead of using tools, extract them. -> (steps, cleaned text)."""
    calls, cleaned = [], text

    def collect(obj):
        if isinstance(obj, list):
            for o in obj:
                collect(o)
        elif isinstance(obj, dict):
            if "tool_calls" in obj:
                collect(obj["tool_calls"])
            elif "steps" in obj and isinstance(obj["steps"], list):
                collect(obj["steps"])
            elif "function" in obj and isinstance(obj["function"], dict):
                collect(obj["function"])
            else:
                name = obj.get("name") or obj.get("tool") or obj.get("action")
                args = obj.get("arguments", obj.get("args", obj.get("parameters", {})))
                if name:
                    calls.append((name, args))
    for rx in (TOOL_BLOCK, JSON_FENCE):
        for m in rx.finditer(text):
            try:
                before = len(calls)
                collect(json.loads(m.group(1)))
                if len(calls) > before:
                    cleaned = cleaned.replace(m.group(0), "")
            except Exception:
                continue
    steps = [st for st in (aud.normalize_step(n, a) for n, a in calls) if st]
    return steps, (cleaned.strip() if steps else text)


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_when(ts):
    """English date label (day Mon HH:MM), independent of the process locale."""
    t = time.localtime(ts)
    return f"{t.tm_mday:02d} {_MONTHS[t.tm_mon - 1]} {t.tm_hour:02d}:{t.tm_min:02d}"



def _dark_palette():
    """High-contrast dark Fusion-style palette used regardless of the desktop scheme."""
    pal = QPalette()
    window, view, alt = QColor("#1b1b1b"), QColor("#141414"), QColor("#242424")
    button, mid = QColor("#2b2b2b"), QColor("#3a3a3a")
    text, disabled, placeholder = QColor("#ececec"), QColor("#8a8a8a"), QColor("#8f8f8f")
    highlight, highlighted = QColor("#3daee9"), QColor("#ffffff")
    tooltip, link, visited = QColor("#2a2a2a"), QColor("#7ec8f5"), QColor("#c5a3e0")
    roles = {
        QPalette.ColorRole.Window: window,
        QPalette.ColorRole.WindowText: text,
        QPalette.ColorRole.Base: view,
        QPalette.ColorRole.AlternateBase: alt,
        QPalette.ColorRole.ToolTipBase: tooltip,
        QPalette.ColorRole.ToolTipText: text,
        QPalette.ColorRole.Text: text,
        QPalette.ColorRole.Button: button,
        QPalette.ColorRole.ButtonText: text,
        QPalette.ColorRole.BrightText: highlighted,
        QPalette.ColorRole.Light: mid,
        QPalette.ColorRole.Midlight: mid,
        QPalette.ColorRole.Mid: mid,
        QPalette.ColorRole.Dark: QColor("#111111"),
        QPalette.ColorRole.Shadow: QColor("#000000"),
        QPalette.ColorRole.Highlight: highlight,
        QPalette.ColorRole.HighlightedText: highlighted,
        QPalette.ColorRole.Link: link,
        QPalette.ColorRole.LinkVisited: visited,
        QPalette.ColorRole.PlaceholderText: placeholder,
    }
    accent = getattr(QPalette.ColorRole, "Accent", None)
    if accent is not None:
        roles[accent] = highlight
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
        for role, color in roles.items():
            pal.setColor(group, role, color)
        if group == QPalette.ColorGroup.Disabled:
            pal.setColor(group, QPalette.ColorRole.WindowText, disabled)
            pal.setColor(group, QPalette.ColorRole.Text, disabled)
            pal.setColor(group, QPalette.ColorRole.ButtonText, disabled)
            pal.setColor(group, QPalette.ColorRole.HighlightedText, disabled)
    return pal


def apply_dark_theme(app=None):
    """Force a dark UI; ignore KDE / Qt color-scheme environment (no light theme, no toggle).

    Must be called before constructing QGuiApplication so the platform theme is not the
    KDE plugin (which would inject a light KColorScheme into Kirigami).
    """
    os.environ["QT_QUICK_CONTROLS_MATERIAL_THEME"] = "Dark"
    os.environ["QT_QUICK_CONTROLS_UNIVERSAL_THEME"] = "Dark"
    # Stop auto-detection of the KDE platform theme (XDG_CURRENT_DESKTOP=KDE, etc.).
    os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
    if app is None:
        return
    hints = app.styleHints()
    setter = getattr(hints, "setColorScheme", None)
    if callable(setter):
        try:
            setter(Qt.ColorScheme.Dark)
        except Exception:
            pass
    pal = _dark_palette()
    app.setPalette(pal)
    QGuiApplication.setPalette(pal)



def snap_ui_scale(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 1.0
    return min(UI_SCALE_PRESETS, key=lambda p: abs(p - x))


def read_saved_ui_scale():
    try:
        return snap_ui_scale(json.loads(SETTINGS.read_text()).get("ui_scale", 1.0))
    except Exception:
        return 1.0


def apply_ui_scale_env():
    """Set QT_SCALE_FACTOR from saved settings before QGuiApplication is created."""
    global _APPLIED_UI_SCALE
    env_override = os.environ.get("OLLAMA_KDE_UI_SCALE")
    if env_override:
        _APPLIED_UI_SCALE = snap_ui_scale(env_override)
        os.environ["QT_SCALE_FACTOR"] = str(_APPLIED_UI_SCALE)
        return _APPLIED_UI_SCALE
    if "QT_SCALE_FACTOR" in os.environ:
        _APPLIED_UI_SCALE = snap_ui_scale(os.environ["QT_SCALE_FACTOR"])
        return _APPLIED_UI_SCALE
    _APPLIED_UI_SCALE = read_saved_ui_scale()
    os.environ["QT_SCALE_FACTOR"] = str(_APPLIED_UI_SCALE)
    return _APPLIED_UI_SCALE


def bind_qml_context(engine, backend, msgs):
    ctx = engine.rootContext()
    ctx.setContextProperty("backend", backend)
    ctx.setContextProperty("messagesModel", msgs)
    ctx.setContextProperty("appIconPath", QUrl.fromLocalFile(str(ICON)))
    ctx.setContextProperty("newChatIconPath", QUrl.fromLocalFile(str(PLUS_ICON)))
    ctx.setContextProperty("searchChatsIconPath", QUrl.fromLocalFile(str(SEARCH_ICON)))
    ctx.setContextProperty("settingsIconPath", QUrl.fromLocalFile(str(SETTINGS_ICON)))


def _image_luma(img):
    """Mean Rec. 709 luma of a grabbed window, 0 = black, 1 = white."""
    if img is None or img.isNull() or img.width() <= 0:
        return None
    scaled = img.scaled(64, 48)
    total, n = 0.0, 0
    for y in range(scaled.height()):
        for x in range(scaled.width()):
            c = QColor(scaled.pixel(x, y))
            total += (0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()) / 255.0
            n += 1
    return total / n if n else None



class Worker(QObject):
    """Signals from background threads (analysis, Audacity); delivered to the GUI thread as queued events."""
    progress = Signal(str, float, str)
    analysisDone = Signal(str, object)
    analysisFailed = Signal(str, str)
    stepUpdate = Signal(str, int, str, str)
    planDone = Signal(str, str)
    planOutput = Signal(str, str)  # uid, output path
    audStatus = Signal(str, str)
    audResult = Signal(bool, str)


FENCE = re.compile(r"```([^\n`]*)\n(.*?)(?:\n?```|\Z)", re.S)


def split_segments(text):
    """Split markdown into text chunks and code blocks."""
    segs, pos = [], 0
    for m in FENCE.finditer(text):
        before = text[pos:m.start()]
        if before.strip():
            segs.append({"type": "text", "text": before.strip("\n"), "lang": ""})
        segs.append({"type": "code", "text": m.group(2).rstrip("\n"), "lang": m.group(1).strip()})
        pos = m.end()
    rest = text[pos:]
    if rest.strip():
        segs.append({"type": "text", "text": rest.strip("\n"), "lang": ""})
    return segs


def split_think(content):
    """Separate <think>...</think> when the model writes it straight into content."""
    if "<think>" not in content:
        return "", content
    pre, _, rest = content.partition("<think>")
    if "</think>" in rest:
        th, _, ans = rest.partition("</think>")
        return th.strip(), (pre + ans).lstrip()
    return rest.strip(), pre


class MessagesModel(QAbstractListModel):
    ROLES = ["msgRole", "msgText", "thinking", "segments", "streaming",
             "isNew", "errorText", "modelName", "stats", "kind", "card", "plan", "uid"]
    BASE = 0x0100 + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []

    def roleNames(self):
        return {self.BASE + i: QByteArray(n.encode()) for i, n in enumerate(self.ROLES)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=0):
        if not index.isValid() or not (0 <= index.row() < len(self.items)):
            return None
        i = role - self.BASE
        if not (0 <= i < len(self.ROLES)):
            return None
        name = self.ROLES[i]
        it = self.items[index.row()]
        if name == "segments":
            return it.get("segments") or []
        if name in ("card", "plan"):
            return it.get(name) or {}
        if name == "kind":
            return it.get("kind") or "text"
        if name in ("streaming", "isNew"):
            return bool(it.get(name, False))
        return it.get(name, "") or ""

    def reset(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def append(self, item):
        n = len(self.items)
        self.beginInsertRows(QModelIndex(), n, n)
        self.items.append(item)
        self.endInsertRows()

    def update_last(self, **fields):
        if not self.items:
            return
        self.items[-1].update(fields)
        idx = self.index(len(self.items) - 1, 0)
        self.dataChanged.emit(idx, idx)

    def row_of(self, uid):
        for i, it in enumerate(self.items):
            if it.get("uid") == uid:
                return i
        return -1

    def update_uid(self, uid, **fields):
        i = self.row_of(uid)
        if i < 0:
            return False
        self.items[i].update(fields)
        idx = self.index(i, 0)
        self.dataChanged.emit(idx, idx)
        return True

    @Slot(int)
    def markSeen(self, row):
        if 0 <= row < len(self.items):
            self.items[row]["isNew"] = False


class Backend(QObject):
    modelsChanged = Signal()
    currentModelChanged = Signal()
    statusChanged = Signal()
    busyChanged = Signal()
    waitingChanged = Signal()
    thinkEnabledChanged = Signal()
    chatsChanged = Signal()
    currentChatIdChanged = Signal()
    errorOccurred = Signal(str)
    streamUpdated = Signal(str)       # reply text delta (for tests)
    replyFinished = Signal(str, str)  # (answer, error)
    audacityChanged = Signal()
    transcribeChanged = Signal()
    planRunningChanged = Signal()
    analysisFinished = Signal(str, str)  # (uid, error), for tests
    planFinished = Signal(str, str)      # (uid, outcome), for tests
    uiScaleChanged = Signal()

    def __init__(self, msgs, parent=None):
        super().__init__(parent)
        self.msgs = msgs
        self.nam = QNetworkAccessManager(self)
        self._models, self._current_model = [], ""
        self._status, self._version = "checking", ""
        self._busy = self._waiting = False
        self._think = True
        self._chats, self._chat = [], None
        self._reply, self._aborted = None, False
        self._buf, self._content, self._thinking, self._err = b"", "", "", ""
        self._body, self._t0 = None, 0.0
        self._tool_calls = []
        self._transcribe = False
        self._aud_status, self._aud_info = "off", ""
        self._plan_running = False
        self._aud_checking = False
        self.pipe = aud.AudacityPipe()
        self.worker = Worker(self)
        self.worker.progress.connect(self._on_progress)
        self.worker.analysisDone.connect(self._on_analysis_done)
        self.worker.analysisFailed.connect(self._on_analysis_failed)
        self.worker.stepUpdate.connect(self._on_step)
        self.worker.planDone.connect(self._on_plan_done)
        self.worker.planOutput.connect(self._on_plan_output)
        self.worker.audStatus.connect(self._on_aud_status)
        self._plan_output = {}
        self._ui_scale = 1.0
        self._applied_ui_scale = _APPLIED_UI_SCALE
        self.worker.audResult.connect(lambda ok, t: self.errorOccurred.emit(t) if not ok else None)
        CHATS.mkdir(parents=True, exist_ok=True)
        self._load_settings()
        self._load_index()
        self.render_timer = QTimer(self)
        self.render_timer.setSingleShot(True)
        self.render_timer.setInterval(70)
        self.render_timer.timeout.connect(self._render)
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(5000)
        self.status_timer.timeout.connect(self.checkStatus)
        self.status_timer.start()
        QTimer.singleShot(0, self.checkStatus)
        self.aud_timer = QTimer(self)
        self.aud_timer.setInterval(3000)
        self.aud_timer.timeout.connect(self.checkAudacity)
        self.aud_timer.start()
        QTimer.singleShot(200, self.checkAudacity)

    # ---------- properties ----------
    def _get_models(self): return self._models
    models = Property("QVariantList", _get_models, notify=modelsChanged)

    def _get_cm(self): return self._current_model
    def _set_cm(self, v):
        if v and v != self._current_model:
            self._current_model = v
            self.currentModelChanged.emit()
            self._save_settings()
    currentModel = Property(str, _get_cm, _set_cm, notify=currentModelChanged)

    def _get_status(self): return self._status
    status = Property(str, _get_status, notify=statusChanged)

    def _get_version(self): return self._version
    version = Property(str, _get_version, notify=statusChanged)

    def _get_busy(self): return self._busy
    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_waiting(self): return self._waiting
    waiting = Property(bool, _get_waiting, notify=waitingChanged)

    def _get_think(self): return self._think
    def _set_think(self, v):
        if bool(v) != self._think:
            self._think = bool(v)
            self.thinkEnabledChanged.emit()
            self._save_settings()
    thinkEnabled = Property(bool, _get_think, _set_think, notify=thinkEnabledChanged)

    def _get_tr(self): return self._transcribe
    def _set_tr(self, v):
        if bool(v) != self._transcribe:
            self._transcribe = bool(v)
            self.transcribeChanged.emit()
            self._save_settings()
    transcribeEnabled = Property(bool, _get_tr, _set_tr, notify=transcribeChanged)

    def _get_wr(self): return bool(aa.whisper_status()["ready"])
    whisperReady = Property(bool, _get_wr, notify=transcribeChanged)

    def _get_as(self): return self._aud_status
    audacityStatus = Property(str, _get_as, notify=audacityChanged)

    def _get_ai(self): return self._aud_info
    audacityInfo = Property(str, _get_ai, notify=audacityChanged)

    def _get_avail(self): return bool(aud.find_audacity())
    audacityAvailable = Property(bool, _get_avail, notify=audacityChanged)

    def _get_backend(self):
        return (os.environ.get("OLLAMA_KDE_AUDACITY_BACKEND") or "auto").strip().lower() or "auto"
    audacityBackend = Property(str, _get_backend, notify=audacityChanged)

    def _get_pr(self): return self._plan_running
    planRunning = Property(bool, _get_pr, notify=planRunningChanged)

    def _get_chats(self): return self._chats
    chats = Property("QVariantList", _get_chats, notify=chatsChanged)

    def _get_cid(self): return self._chat["id"] if self._chat else ""
    currentChatId = Property(str, _get_cid, notify=currentChatIdChanged)

    def _get_ui_scale(self): return self._ui_scale
    def _set_ui_scale(self, v):
        v = snap_ui_scale(v)
        if v != self._ui_scale:
            self._ui_scale = v
            self.uiScaleChanged.emit()
            self._save_settings()
    uiScale = Property(float, _get_ui_scale, _set_ui_scale, notify=uiScaleChanged)

    def _get_applied_ui_scale(self): return self._applied_ui_scale
    appliedUiScale = Property(float, _get_applied_ui_scale, notify=uiScaleChanged)

    def _get_ui_scale_presets(self): return list(UI_SCALE_PRESETS)
    uiScalePresets = Property("QVariantList", _get_ui_scale_presets, constant=True)

    def _set_busy(self, b):
        if b != self._busy:
            self._busy = b
            self.busyChanged.emit()

    def _set_waiting(self, b):
        if b != self._waiting:
            self._waiting = b
            self.waitingChanged.emit()

    # ---------- settings / storage ----------
    def _load_settings(self):
        try:
            s = json.loads(SETTINGS.read_text())
            self._current_model = s.get("model", "")
            self._think = bool(s.get("think", True))
            self._transcribe = bool(s.get("transcribe", False))
            if "ui_scale" in s:
                self._ui_scale = snap_ui_scale(s.get("ui_scale"))
        except Exception:
            pass

    def _save_settings(self):
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps({"model": self._current_model, "think": self._think,
                                               "transcribe": self._transcribe,
                                               "ui_scale": self._ui_scale}))
        except Exception:
            pass

    def _load_index(self):
        chats = []
        for f in CHATS.glob("*.json"):
            try:
                c = json.loads(f.read_text())
                chats.append({"id": c["id"], "title": c.get("title") or "Untitled",
                              "updated": c.get("updated", 0),
                              "when": format_when(c.get("updated", 0))})
            except Exception:
                continue
        chats.sort(key=lambda c: c["updated"], reverse=True)
        self._chats = chats
        self.chatsChanged.emit()

    def _persist(self):
        if not self._chat:
            return
        msgs = []
        for m in self.msgs.items:
            if m.get("streaming"):
                continue
            d = {"role": m["msgRole"], "content": m.get("msgText", ""),
                 "thinking": m.get("thinking", ""), "error": m.get("errorText", ""),
                 "model": m.get("modelName", ""), "stats": m.get("stats", "")}
            for k in ("kind", "card", "plan", "uid"):
                if m.get(k):
                    d[k] = m[k]
            msgs.append(d)
        self._chat["messages"] = msgs
        self._chat["updated"] = time.time()
        if not self._chat.get("title"):
            first = next((m["content"] for m in msgs if m["role"] == "user" and m["content"]), "") or \
                next(("🎵 " + m["card"].get("file", "") for m in msgs if m.get("kind") == "audio"), "")
            t = " ".join(first.split())
            self._chat["title"] = (t[:48] + "…") if len(t) > 48 else t
        path = CHATS / f"{self._chat['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._chat, ensure_ascii=False, indent=1))
        tmp.replace(path)
        self._load_index()

    # ---------- ollama ----------
    def _get(self, path, cb, timeout=4000):
        req = QNetworkRequest(QUrl(OLLAMA + path))
        req.setTransferTimeout(timeout)
        r = self.nam.get(req)
        r.finished.connect(lambda r=r: (cb(r), r.deleteLater()))

    @Slot()
    def checkStatus(self):
        def done(r):
            ok = r.error() == QNetworkReply.NetworkError.NoError
            ver = ""
            if ok:
                try:
                    ver = json.loads(bytes(r.readAll()).decode()).get("version", "")
                except Exception:
                    ok = False
            st = "online" if ok else "offline"
            if st != self._status or ver != self._version:
                self._status, self._version = st, ver
                self.statusChanged.emit()
            if ok and not self._models:
                self.refreshModels()
        self._get("/api/version", done)

    @Slot()
    def refreshModels(self):
        def done(r):
            if r.error() != QNetworkReply.NetworkError.NoError:
                return
            try:
                names = sorted(m["name"] for m in json.loads(bytes(r.readAll()).decode()).get("models", []))
            except Exception:
                return
            self._models = names
            self.modelsChanged.emit()
            if names and self._current_model not in names:
                self._set_cm("qwen3:8b" if "qwen3:8b" in names else names[0])
            else:
                self.currentModelChanged.emit()
        self._get("/api/tags", done)

    @Slot(str)
    def send(self, text):
        text = (text or "").strip()
        if self._busy or not text:
            return
        if not self._current_model:
            self.errorOccurred.emit("No model selected. Is Ollama running?")
            return
        if not self._chat:
            self._chat = {"id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
                          "title": "", "created": time.time(), "messages": []}
            self.currentChatIdChanged.emit()
        self._ensure_chat()
        self.msgs.append({"msgRole": "user", "msgText": text, "segments": [], "isNew": True})
        history, has_audio = self._history()
        use_tools = has_audio or bool(TOOL_HINT.search(text))
        system = SYSTEM_AUDIO if has_audio else ""
        if use_tools:
            system = (system + "\n\n" + SYSTEM_TOOLS).strip()
        if system:
            history.insert(0, {"role": "system", "content": system})
        self.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                          "streaming": True, "isNew": True, "modelName": self._current_model,
                          "uid": uuid.uuid4().hex[:10]})
        self._persist()
        body = {"model": self._current_model, "messages": history, "stream": True,
                "think": self._think}
        if use_tools:
            body["tools"] = aud.ollama_tools()
        self._start(body)

    def _ensure_chat(self):
        if not self._chat:
            self._chat = {"id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
                          "title": "", "created": time.time(), "messages": []}
            self.currentChatIdChanged.emit()

    def _history(self):
        hist, has_audio = [], False
        for m in self.msgs.items:
            kind = m.get("kind") or "text"
            if kind == "audio":
                c = m.get("card") or {}
                if c.get("state") == "done" and c.get("report"):
                    has_audio = True
                    hist.append({"role": "user", "content":
                                 f"[Attached audio file \"{c.get('file')}\", path: {c.get('path')}]\n"
                                 f"Local analysis report (JSON):\n{aa.compact_report(c['report'])}"})
                continue
            if m["msgRole"] not in ("user", "assistant") or m.get("errorText"):
                continue
            content = m.get("msgText") or ""
            plan = m.get("plan") or {}
            if plan.get("steps"):
                st = {"proposed": "proposed, waiting for confirmation", "done": "executed", "failed": "failed",
                      "rejected": "rejected by the user", "running": "running"}.get(plan.get("state"), "")
                content = (content + f"\n\n[Audacity plan: {st}]\n" + aud.plan_summary(plan)).strip()
            if content:
                hist.append({"role": m["msgRole"], "content": content})
        return hist, has_audio

    def _start(self, body):
        self._body = body
        self._buf, self._content, self._thinking, self._err = b"", "", "", ""
        self._aborted, self._t0 = False, time.time()
        self._stats = ""
        self._tool_calls = []
        req = QNetworkRequest(QUrl(OLLAMA + "/api/chat"))
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        r = self.nam.post(req, QByteArray(json.dumps(body).encode()))
        r.readyRead.connect(self._on_ready)
        r.finished.connect(self._on_finished)
        self._reply = r
        self._set_busy(True)
        self._set_waiting(True)

    def _parse_lines(self, final=False):
        *lines, self._buf = self._buf.split(b"\n")
        if final and self._buf.strip():
            lines.append(self._buf)
            self._buf = b""
        delta = ""
        for ln in lines:
            if not ln.strip():
                continue
            try:
                o = json.loads(ln)
            except Exception:
                continue
            if o.get("error"):
                self._err = str(o["error"])
            m = o.get("message") or {}
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                self._tool_calls.append((fn.get("name", ""), fn.get("arguments", {})))
            c, t = m.get("content", ""), m.get("thinking", "")
            self._content += c
            self._thinking += t
            delta += c
            if o.get("done"):
                n, d = o.get("eval_count", 0), o.get("eval_duration", 0)
                if n and d:
                    self._stats = f"{n} tokens · {n / (d / 1e9):.1f} tok/s"
        return delta

    def _on_ready(self):
        r = self.sender()
        if r is not self._reply:
            return
        self._buf += bytes(r.readAll())
        delta = self._parse_lines()
        if self._content or self._thinking:
            self._set_waiting(False)
            if not self.render_timer.isActive():
                self.render_timer.start()
        if delta:
            self.streamUpdated.emit(delta)

    def _render(self):
        th, ans = split_think(self._content)
        thinking = (self._thinking + ("\n" if self._thinking and th else "") + th).strip()
        self.msgs.update_last(msgText=ans, thinking=thinking, segments=split_segments(ans))
        return ans

    def _on_finished(self):
        r = self.sender()
        if r is not self._reply:
            return
        self._buf += bytes(r.readAll())
        delta = self._parse_lines(final=True)
        if delta:
            self.streamUpdated.emit(delta)
        err = ""
        if self._aborted:
            err = ""
        elif r.error() != QNetworkReply.NetworkError.NoError or self._err:
            err = self._err or r.errorString()
        self._reply = None
        r.deleteLater()
        # model without thinking support: retry without the think parameter
        if err and "think" in err.lower() and "think" in (self._body or {}):
            body = dict(self._body)
            body.pop("think", None)
            self._start(body)
            return
        if err and "tools" in err.lower() and "tools" in (self._body or {}):
            body = dict(self._body)
            body.pop("tools", None)
            self._start(body)
            return
        self.render_timer.stop()
        ans = self._render()
        steps = [st for st in (aud.normalize_step(n, a) for n, a in self._tool_calls) if st]
        if not steps and not self._aborted:
            steps, cleaned = parse_fallback_tools(ans)
            if steps:
                ans = cleaned
                self.msgs.update_last(msgText=ans, segments=split_segments(ans))
        if steps:
            self.msgs.update_last(plan={"state": "proposed", "steps": steps,
                                        "via": "tools" if self._tool_calls else "text"})
        if self._aborted:
            self._stats = (self._stats + " · " if self._stats else "") + "stopped"
        self.msgs.update_last(streaming=False, errorText=err, stats=self._stats)
        self._set_waiting(False)
        self._set_busy(False)
        self._persist()
        if err:
            self.errorOccurred.emit(err)
        self.replyFinished.emit(ans, err)

    @Slot()
    def stop(self):
        if self._reply is not None:
            self._aborted = True
            self._reply.abort()

    # ---------- chats ----------
    @Slot()
    def newChat(self):
        self.stop()
        self._chat = None
        self.msgs.reset([])
        self.currentChatIdChanged.emit()

    @Slot(str)
    def openChat(self, cid):
        if self._chat and self._chat["id"] == cid:
            return
        self.stop()
        try:
            c = json.loads((CHATS / f"{cid}.json").read_text())
        except Exception as e:
            self.errorOccurred.emit(f"Could not open the chat: {e}")
            return
        items = []
        for m in c.get("messages", []):
            items.append({"msgRole": m.get("role", "user"), "msgText": m.get("content", ""),
                          "thinking": m.get("thinking", ""), "errorText": m.get("error", ""),
                          "modelName": m.get("model", ""), "stats": m.get("stats", ""),
                          "segments": split_segments(m.get("content", "")) if m.get("role") == "assistant" else [],
                          "streaming": False, "isNew": False,
                          "kind": m.get("kind", "text"), "card": m.get("card") or {},
                          "plan": m.get("plan") or {}, "uid": m.get("uid", "")})
            it = items[-1]
            if it["card"].get("state") == "analyzing":
                it["card"] = dict(it["card"], state="error", error="analysis was interrupted")
            if it["plan"].get("state") == "running":
                it["plan"] = dict(it["plan"], state="failed")
        self._chat = c
        self.msgs.reset(items)
        self.currentChatIdChanged.emit()

    @Slot(str)
    def deleteChat(self, cid):
        try:
            (CHATS / f"{cid}.json").unlink()
        except Exception:
            pass
        if self._chat and self._chat["id"] == cid:
            self.newChat()
        self._load_index()

    @Slot(str)
    def copyText(self, text):
        QGuiApplication.clipboard().setText(text)

    # ---------- audio: attachment and analysis ----------
    @Slot(str, result=bool)
    def attachAudio(self, url):
        path = QUrl(url).toLocalFile() if "://" in url else os.path.expanduser(url)
        if not path or not os.path.isfile(path):
            self.errorOccurred.emit(f"File not found: {url}")
            return False
        if not path.lower().endswith(aa.AUDIO_EXTS):
            self.errorOccurred.emit("Supported audio files: wav, flac, mp3, ogg, m4a ...")
            return False
        self._ensure_chat()
        uid = uuid.uuid4().hex[:10]
        card = {"file": os.path.basename(path), "path": path, "state": "analyzing", "progress": 0.0,
                "stage": "Queued", "report": {}, "waveform": [], "spectrogram": "", "error": "",
                "size_mb": round(os.path.getsize(path) / 1e6, 2)}
        self.msgs.append({"msgRole": "user", "kind": "audio", "card": card, "uid": uid,
                          "msgText": "", "segments": [], "isNew": True})
        self._persist()
        self._run_analysis(uid, path, self._transcribe)
        return True

    def _run_analysis(self, uid, path, asr):
        chat_id = self._chat["id"] if self._chat else ""
        w = self.worker

        def job():
            try:
                res = aa.analyze(path, lambda f, st: w.progress.emit(uid, float(f), st), transcribe_speech=asr)
                res["chat_id"] = chat_id
                w.analysisDone.emit(uid, res)
            except Exception as e:
                w.analysisFailed.emit(uid, str(e) or e.__class__.__name__)
        threading.Thread(target=job, daemon=True, name=f"analyze-{uid}").start()

    def _card(self, uid):
        i = self.msgs.row_of(uid)
        return (i, dict(self.msgs.items[i].get("card") or {})) if i >= 0 else (-1, None)

    def _on_progress(self, uid, frac, stage):
        i, c = self._card(uid)
        if c is not None:
            c.update(progress=frac, stage=stage)
            self.msgs.update_uid(uid, card=c)

    def _on_analysis_done(self, uid, res):
        i, c = self._card(uid)
        fields = {"state": "done", "progress": 1.0, "stage": "Done", "report": res["report"],
                  "waveform": res["waveform"], "spectrogram": res["spectrogram"], "error": ""}
        if c is not None:
            c.update(fields)
            self.msgs.update_uid(uid, card=c)
            self._persist()
        else:
            self._patch_saved(res.get("chat_id"), uid, fields)
        self.analysisFinished.emit(uid, "")

    def _on_analysis_failed(self, uid, err):
        i, c = self._card(uid)
        if c is not None:
            c.update(state="error", error=err, stage="Error")
            self.msgs.update_uid(uid, card=c)
            self._persist()
        self.analysisFinished.emit(uid, err)

    def _patch_saved(self, chat_id, uid, fields):
        try:
            f = CHATS / f"{chat_id}.json"
            c = json.loads(f.read_text())
            for m in c.get("messages", []):
                if m.get("uid") == uid:
                    m.setdefault("card", {}).update(fields)
            f.write_text(json.dumps(c, ensure_ascii=False, indent=1))
        except Exception:
            pass

    @Slot(str)
    def reanalyze(self, uid):
        i, c = self._card(uid)
        if c is None or c.get("state") == "analyzing":
            return
        c.update(state="analyzing", progress=0.0, stage="Queued", error="")
        self.msgs.update_uid(uid, card=c)
        self._run_analysis(uid, c["path"], self._transcribe)

    @Slot(str)
    def copyReport(self, uid):
        i, c = self._card(uid)
        if c and c.get("report"):
            self.copyText(json.dumps(c["report"], ensure_ascii=False, indent=1))

    # ---------- Audacity 3 pipe (default) / local DSP fallback ----------
    def _plan_source(self, plan):
        for st in plan.get("steps") or []:
            if st.get("tool") == "audacity_import_file":
                p = (st.get("args") or {}).get("path")
                if p:
                    return p
        for m in reversed(self.msgs.items):
            if m.get("kind") == "audio":
                p = (m.get("card") or {}).get("path")
                if p:
                    return p
        return None

    @Slot()
    def checkAudacity(self):
        if self._aud_checking or self._plan_running or self._aud_status == "starting":
            return
        self._aud_checking = True
        w, pipe = self.worker, self.pipe

        def job():
            try:
                if not aud.audacity3_running():
                    if aud.AudacityPipe.pipes_exist():
                        aud.clean_stale_pipes()
                        pipe.close()
                    exe = aud.find_audacity()
                    if not exe:
                        hint = "Audacity 3 is not installed (expected /usr/local/bin/audacity3)"
                    elif aud.script_pipe_enabled() is False:
                        hint = "Enable mod-script-pipe: Edit > Preferences > Modules"
                    else:
                        hint = "Audacity 3 is not running"
                    w.audStatus.emit("off", hint)
                    return
                if pipe.alive():
                    w.audStatus.emit("connected", "mod-script-pipe connected")
                elif aud.AudacityPipe.pipes_exist():
                    w.audStatus.emit("off", "Audacity 3 is running but the scripting pipe does not respond")
                else:
                    w.audStatus.emit("off", "Audacity 3 is running; waiting for mod-script-pipe")
            except Exception as e:
                w.audStatus.emit("off", str(e))
        threading.Thread(target=job, daemon=True).start()

    def _on_aud_status(self, st, info):
        self._aud_checking = False
        if (st, info) != (self._aud_status, self._aud_info):
            self._aud_status, self._aud_info = st, info
            self.audacityChanged.emit()

    @Slot()
    def launchAudacity(self):
        if self._aud_status == "starting":
            return
        self._on_aud_status("starting", "starting Audacity 3…")
        w, pipe = self.worker, self.pipe

        def job():
            try:
                exe, _started = aud.launch_audacity(wait=30, pipe=pipe)
                if pipe.alive() or pipe.connect():
                    w.audStatus.emit("connected", f"mod-script-pipe connected ({os.path.basename(exe)})")
                else:
                    w.audStatus.emit("off", "Audacity 3 started but the scripting pipe is not ready")
            except Exception as e:
                w.audStatus.emit("off", str(e))
        threading.Thread(target=job, daemon=True, name="launch-audacity3").start()

    def _open_in_audacity3(self, path):
        """Import into a connected Audacity 3, or launch it with the file."""
        pipe, w = self.pipe, self.worker
        if pipe.alive() or pipe.connect():
            cmd = aud.normalize_step("audacity_import_file", {"path": path})["commands"][0]

            def job():
                try:
                    ok, txt = pipe.command(cmd)
                    last = (txt.splitlines() or [""])[-1]
                    w.audResult.emit(ok, "Audacity 3: " + last)
                except Exception as e:
                    w.audResult.emit(False, f"Audacity 3: {e}")
            threading.Thread(target=job, daemon=True).start()
            return
        exe = aud.find_audacity()
        if not exe:
            raise aud.BridgeError("Audacity 3 is not installed")
        env = os.environ.copy()
        if not env.get("DISPLAY") and os.path.exists("/tmp/.X11-unix/X0"):
            env["DISPLAY"] = ":0"
        subprocess = __import__("subprocess")
        subprocess.Popen([exe, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=env)

    @Slot(str)
    def openInAudacity(self, uid):
        i, c = self._card(uid)
        if not c or not c.get("path"):
            return
        try:
            self._open_in_audacity3(c["path"])
        except Exception as e:
            self.errorOccurred.emit(str(e))

    @Slot(str)
    def openPlanOutput(self, uid):
        i = self.msgs.row_of(uid)
        if i < 0:
            return
        path = (self.msgs.items[i].get("plan") or {}).get("output")
        if not path:
            return
        try:
            self._open_in_audacity3(path)
        except Exception as e:
            self.errorOccurred.emit(str(e))

    def _set_plan_running(self, v):
        if v != self._plan_running:
            self._plan_running = v
            self.planRunningChanged.emit()

    @Slot(str)
    def executePlan(self, uid):
        """Execute a plan. Only called when the user clicks Run."""
        i = self.msgs.row_of(uid)
        if i < 0 or self._plan_running:
            return
        plan = json.loads(json.dumps(self.msgs.items[i].get("plan") or {}))
        if plan.get("state") not in ("proposed", "failed") or not plan.get("steps"):
            return
        for st in plan["steps"]:
            st["state"], st["result"] = "pending", ""
        plan["state"] = "running"
        plan.pop("output", None)
        plan.pop("backend", None)
        self.msgs.update_uid(uid, plan=plan)
        self._set_plan_running(True)
        pipe, w = self.pipe, self.worker
        steps = plan["steps"]
        source = self._plan_source(plan)
        force = self.audacityBackend

        def job():
            use_pipe = False
            if force != "dsp":
                try:
                    use_pipe = bool(pipe.alive() or pipe.connect())
                except Exception:
                    use_pipe = False
            if use_pipe:
                final, output = "done", ""
                for k, st in enumerate(steps):
                    if not st.get("commands"):
                        w.stepUpdate.emit(uid, k, "error", st.get("result") or "invalid parameters")
                        final = "failed"
                        break
                    w.stepUpdate.emit(uid, k, "running", "")
                    out, ok = [], True
                    try:
                        for cmd in st["commands"]:
                            cok, txt = pipe.command(cmd, timeout=600)
                            last = [ln for ln in txt.splitlines() if ln.strip()]
                            out.append(last[-1] if last else "")
                            if not cok:
                                ok = False
                                out = [" ".join(last[-3:])]
                                break
                    except Exception as e:
                        ok, out = False, [str(e)]
                    msg = "; ".join(o for o in out if o)[:300]
                    w.stepUpdate.emit(uid, k, "ok" if ok else "error", msg)
                    if ok and st.get("tool") == "audacity_export":
                        output = (st.get("args") or {}).get("path") or output
                    if not ok:
                        final = "failed"
                        for j in range(k + 1, len(steps)):
                            w.stepUpdate.emit(uid, j, "skipped", "skipped")
                        break
                w.planOutput.emit(uid, json.dumps({"output": output or "", "backend": "pipe"}))
                w.planDone.emit(uid, final)
                return
            if force == "pipe":
                w.planOutput.emit(uid, json.dumps({"output": "", "backend": ""}))
                # Should not happen often: treat as DSP fallback unless explicitly pipe-only.
            res = dsp.execute_plan(steps, source=source, on_step=lambda k, s, r: w.stepUpdate.emit(uid, k, s, r),
                                   open_in_audacity=False)
            w.planOutput.emit(uid, json.dumps({"output": res.get("output") or "", "backend": "dsp"}))
            w.planDone.emit(uid, "done" if res["ok"] else "failed")

        threading.Thread(target=job, daemon=True, name=f"plan-{uid}").start()

    def _on_step(self, uid, k, state, result):
        i = self.msgs.row_of(uid)
        if i < 0:
            return
        plan = json.loads(json.dumps(self.msgs.items[i].get("plan") or {}))
        if 0 <= k < len(plan.get("steps", [])):
            plan["steps"][k]["state"], plan["steps"][k]["result"] = state, result
            self.msgs.update_uid(uid, plan=plan)

    def _on_plan_output(self, uid, payload):
        path, backend = payload, ""
        if payload.startswith("{"):
            try:
                o = json.loads(payload)
                path, backend = o.get("output") or "", o.get("backend") or ""
            except Exception:
                pass
        self._plan_output[uid] = (path, backend)

    def _on_plan_done(self, uid, final):
        i = self.msgs.row_of(uid)
        if i >= 0:
            plan = json.loads(json.dumps(self.msgs.items[i].get("plan") or {}))
            plan["state"] = final
            path, backend = self._plan_output.pop(uid, ("", ""))
            if path:
                plan["output"] = path
            if backend:
                plan["backend"] = backend
            self.msgs.update_uid(uid, plan=plan)
            self._persist()
        self._set_plan_running(False)
        self.planFinished.emit(uid, final)

    @Slot(str)
    def rejectPlan(self, uid):
        i = self.msgs.row_of(uid)
        if i < 0 or self._plan_running:
            return
        plan = dict(self.msgs.items[i].get("plan") or {})
        plan["state"] = "rejected"
        self.msgs.update_uid(uid, plan=plan)
        self._persist()


def run_backend_test(prompt):
    """Scripted test: stream a short qwen3:8b answer to stdout."""
    import tempfile
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    global DATA, CHATS, SETTINGS
    DATA = Path(tempfile.mkdtemp(prefix="ollama-kde-test-"))
    CHATS, SETTINGS = DATA / "chats", DATA / "settings.json"
    apply_dark_theme()
    app = QGuiApplication(sys.argv[:1])
    apply_dark_theme(app)
    msgs = MessagesModel()
    b = Backend(msgs)
    b._current_model = os.environ.get("TEST_MODEL", "qwen3:8b")
    b._think = False
    chunks = []
    b.streamUpdated.connect(lambda d: (chunks.append(d), print(d, end="", flush=True)))
    res = {}

    def fin(ans, err):
        res.update(ans=ans, err=err)
        app.quit()
    b.replyFinished.connect(fin)
    QTimer.singleShot(0, lambda: b.send(prompt))
    QTimer.singleShot(240000, app.quit)
    app.exec()
    print()
    print(f"[test] chunks={len(chunks)} answer_len={len(res.get('ans', ''))} "
          f"error={res.get('err')!r} saved_chats={len(list(CHATS.glob('*.json')))}")
    return 0 if res.get("ans") and not res.get("err") and len(chunks) > 1 else 1


def _arg(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if len(sys.argv) > i + 1 and not sys.argv[i + 1].startswith("--"):
            return sys.argv[i + 1]
        return default
    return None


def run_audio_test(path=None, ask=False, execute=False):
    """Analysis test: generated file (tone+noise+silence+clicks+clipping) -> report; optionally ask the model for a plan."""
    import tempfile
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    global DATA, CHATS, SETTINGS
    DATA = Path(tempfile.mkdtemp(prefix="ollama-kde-test-"))
    CHATS, SETTINGS = DATA / "chats", DATA / "settings.json"
    if not path:
        path = aa.make_test_file(str(DATA / "test-tone.wav"))
    apply_dark_theme()
    app = QGuiApplication(sys.argv[:1])
    apply_dark_theme(app)
    msgs = MessagesModel()
    b = Backend(msgs)
    b._current_model = os.environ.get("TEST_MODEL", "qwen3:8b")
    b._think = False
    res, fails = {}, []

    def analysed(uid, err):
        c = msgs.items[msgs.row_of(uid)]["card"]
        res["card"] = c
        if err:
            fails.append("analysis: " + err)
            app.quit()
            return
        print(json.dumps(c["report"], ensure_ascii=False, indent=1))
        print(f"[test] waveform={len(c['waveform'])} spectrogram={c['spectrogram']}")
        if ask:
            b.send(os.environ.get("TEST_PROMPT", "Process this file in Audacity for streaming: normalize loudness "
                                  "to -14 LUFS, remove rumble below 80 Hz, add a 2 second fade out and export it."))
        else:
            app.quit()

    def answered(ans, err):
        res["ans"], res["err"] = ans, err
        plan = msgs.items[-1].get("plan") or {}
        res["plan"] = plan
        print("\n[test] answer:", (ans or "")[:800])
        print("[test] plan via:", plan.get("via"), "steps:")
        for st in plan.get("steps", []):
            print("   -", st["label"], "|", " && ".join(st.get("commands") or []), "|", st["state"], st["result"])
        if ask and execute and plan.get("steps") and not err:
            uid = msgs.items[-1].get("uid")
            if uid:
                def after_exec(_uid, outcome):
                    res["executed"] = outcome
                    res["exec_plan"] = msgs.items[-1].get("plan") or {}
                    print("[test] executed via", res["exec_plan"].get("backend"), "outcome", outcome)
                    for st in res["exec_plan"].get("steps", []):
                        print("   -", st.get("label"), st.get("state"), st.get("result"))
                    app.quit()
                b.planFinished.connect(after_exec)
                b.executePlan(uid)
                return
        app.quit()
    b.analysisFinished.connect(analysed)
    b.replyFinished.connect(answered)
    b.progress_log = []
    b.worker.progress.connect(lambda u, f, st: print(f"[{f * 100:5.1f}%] {st}", flush=True))
    QTimer.singleShot(0, lambda: b.attachAudio(path))
    QTimer.singleShot(600000, app.quit)
    app.exec()
    rep = (res.get("card") or {}).get("report") or {}
    if "librosa" in (rep.get("rhythm_key") or {}):
        fails.append("librosa exception leaked into the report")
    bpm = (rep.get("rhythm_key") or {}).get("bpm")
    try:
        if bpm is None or not (110 <= float(bpm) <= 130):
            fails.append(f"bpm {bpm} (expected about 120)")
    except (TypeError, ValueError):
        fails.append(f"bpm {bpm}")
    peaks = rep.get("peaks") or {}
    if not (peaks.get("clipping") or (peaks.get("clipping_events") or 0) > 0):
        fails.append(f"clipping not detected: {peaks}")
    sil = rep.get("silence") or {}
    leading = sil.get("leading_s") or 0
    regions = sil.get("regions") or []
    has_lead = leading >= 0.7 or (regions and regions[0] and regions[0][0] == 0 and regions[0][1] >= 0.7)
    if not has_lead:
        fails.append(f"leading silence not detected: {sil}")
    ok = bool(rep.get("loudness", {}).get("integrated_lufs") is not None) and not fails
    if ask:
        steps = (res.get("plan") or {}).get("steps") or []
        if not steps:
            fails.append("model produced no processing plan")
            ok = False
        if res.get("err"):
            fails.append("model error: " + str(res.get("err")))
            ok = False
        print("[test] plan steps:", len(steps), "via", (res.get("plan") or {}).get("via"))
        if execute:
            outcome = res.get("executed")
            exec_plan = res.get("exec_plan") or {}
            if outcome != "done":
                fails.append(f"plan execution {outcome!r}")
                ok = False
            elif exec_plan.get("backend") != "pipe":
                fails.append(f"expected pipe execution, got {exec_plan.get('backend')!r}")
                ok = False
    print(f"[test] result={'OK' if ok else 'FAIL'} {fails}")
    return 0 if ok else 1


def run_audacity_test():
    """Safe Audacity 3 pipe roundtrip: only starts a fresh instance, never touches an existing project.

    If Audacity 3 is already running, abort (exit 3) so a user project is not modified.
    The instance this test starts is closed with Close/Exit; RemoveTracks is never used.
    """
    import tempfile
    if aud.audacity3_running():
        print("[test] REFUSED: Audacity 3 is already running; not touching a possible user project")
        return 3
    d = Path(tempfile.mkdtemp(prefix="ollama-kde-aud-"))
    src = aa.make_test_file(str(d / "aud-test.wav"))
    out = d / "aud-test_processed.wav"
    src_bytes = Path(src).read_bytes()
    aud.clean_stale_pipes()
    pipe = aud.AudacityPipe()
    try:
        exe, started = aud.launch_audacity(wait=45, pipe=pipe)
    except Exception as e:
        print("[test] could not start Audacity 3:", e)
        return 2
    if not started:
        print("[test] REFUSED: did not start a fresh Audacity 3 instance")
        pipe.close()
        return 3
    print(f"[test] started {exe}, testing SelectAll and a processing plan in a new empty project")
    # Fresh instance already has an empty unsaved project (do not send New:, it can hang
    # on a dialog under Xvfb). The first pipe command after launch may time out; that is
    # ignored. SelectAll is verified live after import, once the script server is ready.
    select_all_ok = False
    try:
        ok, txt = pipe.command("Help: CommandName=Help", timeout=6)
        print(f"[test] warmup Help: ok={ok} {(txt.splitlines() or [''])[-1][:100]}")
    except Exception as e:
        print(f"[test] warmup Help: {e}")

    plan = [("audacity_import_file", {"path": src}), ("audacity_select_all", {}),
            ("audacity_high_pass", {"frequency_hz": 80}), ("audacity_normalize", {"peak_db": -1}),
            ("audacity_loudness_normalize", {"lufs": -14}),
            ("audacity_fade_in", {"seconds": 0.2}), ("audacity_fade_out", {"seconds": 0.5}),
            ("audacity_export", {"path": str(out)})]
    bad = 0
    for name, args in plan:
        st = aud.normalize_step(name, args)
        for cmd in st["commands"]:
            t0 = time.time()
            try:
                ok, txt = pipe.command(cmd, timeout=120)
            except Exception as e:
                ok, txt = False, str(e)
            last = [ln for ln in txt.splitlines() if ln.strip()]
            print(f"[{'OK ' if ok else 'ERR'}] {time.time() - t0:5.2f}s {cmd[:90]}  ->  {' | '.join(last[-2:])[:160]}")
            bad += 0 if ok else 1
            if ok and cmd.startswith("SelectAll:"):
                select_all_ok = True
    exists = out.exists() and out.stat().st_size > 1000
    intact = Path(src).read_bytes() == src_bytes
    lufs = None
    if exists:
        rep = aa.analyze(str(out))["report"]
        lufs = rep["loudness"]["integrated_lufs"]
        print(f"[test] exported {out} ({out.stat().st_size} B): LUFS={lufs} "
              f"TP={rep['peaks']['true_peak_dbtp']} dur={rep['format'].get('duration_s')}")
    # Leave the instance we started; never RemoveTracks (that would be unsafe on a user project).
    # Exit: may close the pipe before a reply. If the process we started lingers, reap it.
    try:
        ok, txt = pipe.command("Exit:", timeout=15)
        print(f"[{'OK ' if ok else 'ERR'}] Exit: -> {(txt.splitlines() or [''])[-1][:120]}")
    except Exception as e:
        print(f"[ERR] Exit: -> {e}")
    pipe.close()
    deadline = time.time() + 8
    while time.time() < deadline and aud.audacity3_running():
        time.sleep(0.4)
    if started and aud.audacity3_running():
        for pid in aud.audacity3_pids():
            try:
                os.kill(pid, 15)
            except OSError:
                pass
        time.sleep(1)
        for pid in aud.audacity3_pids():
            try:
                os.kill(pid, 9)
            except OSError:
                pass
    still = aud.audacity3_running()
    if started and not still:
        aud.clean_stale_pipes()
    print(f"[test] errors={bad} exported={exists} source_intact={intact} select_all={select_all_ok} still_running={still} lufs={lufs}")
    return 0 if bad == 0 and exists and intact and select_all_ok and not still else 1



def run_dsp_test():
    """Local processing-plan executor (no Audacity required)."""
    return dsp.run_self_test(open_in_audacity=False)


def run_qml_test(grab_dir=None):
    """Load the QML UI offscreen and grab idle, hover, search and settings frames."""
    import tempfile
    global DATA, CHATS, SETTINGS
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        os.environ["QT_QUICK_CONTROLS_STYLE"] = "org.kde.desktop"
    DATA = Path(tempfile.mkdtemp(prefix="ollama-kde-qml-"))
    CHATS, SETTINGS = DATA / "chats", DATA / "settings.json"
    CHATS.mkdir(parents=True, exist_ok=True)
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    apply_dark_theme()
    app = QGuiApplication(sys.argv[:1])
    apply_dark_theme(app)
    app.setApplicationName(APP_ID)
    QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
    engine = QQmlApplicationEngine()
    msgs = MessagesModel(app)
    backend = Backend(msgs, app)
    backend._chats = [
        {"id": "s1", "title": "Spotify mastering notes", "when": "30 Nov 17:03", "updated": 3},
        {"id": "s2", "title": "Podcast episode 12", "when": "29 Nov 12:00", "updated": 2},
        {"id": "s3", "title": "Audacity mix plan", "when": "28 Nov 09:15", "updated": 1},
    ]
    backend.chatsChanged.emit()
    bind_qml_context(engine, backend, msgs)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    result = {"ok": False, "err": "QML did not load", "paths": []}

    def _dir():
        if grab_dir:
            d = Path(grab_dir)
        else:
            d = Path(tempfile.gettempdir()) / "ollama-kde-qml-test"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save(img, name):
        dest = _dir() / name
        ok = bool(img.save(str(dest)))
        luma = _image_luma(img)
        luma_s = f"{luma:.3f}" if luma is not None else "?"
        print(f"[test] grab {name}: saved={ok} {img.width()}x{img.height()} luma={luma_s} {dest}", flush=True)
        result["paths"].append(str(dest))
        return ok, luma, dest

    def _ok_dark(ok, luma, what):
        if not ok:
            result["err"] = f"{what} grab failed"
            return False
        if luma is None or luma > 0.45:
            result["err"] = f"{what} window is not dark (mean luma {luma})"
            return False
        return True

    def go():
        if not engine.rootObjects():
            app.quit()
            return
        win = engine.rootObjects()[0]
        plus = win.findChild(QObject, "newChatButton")
        search = win.findChild(QObject, "searchChatsButton")
        settings = win.findChild(QObject, "settingsButton")
        search_pop = win.findChild(QObject, "chatSearchPopup")
        settings_pop = win.findChild(QObject, "settingsPopup")
        missing = [n for n, o in (("newChatButton", plus), ("searchChatsButton", search),
                                  ("settingsButton", settings), ("chatSearchPopup", search_pop),
                                  ("settingsPopup", settings_pop)) if o is None]
        if missing:
            result["err"] = "missing QML objects: " + ", ".join(missing)
            app.quit()
            return
        for b in (plus, search, settings):
            b.setProperty("previewState", -1)

        def grab_idle():
            img = win.grabWindow()
            ok, luma, dest = _save(img, "qml-dark.png")
            if not _ok_dark(ok, luma, "idle"):
                app.quit()
                return
            plus.setProperty("previewState", 1)

            def after_hover():
                himg = win.grabWindow()
                hok, hluma, hdest = _save(himg, "qml-dark-hover.png")
                if not _ok_dark(hok, hluma, "hover"):
                    app.quit()
                    return
                plus.setProperty("previewState", -1)
                search_pop.setProperty("previewOpen", True)

                def after_search():
                    simg = win.grabWindow()
                    sok, sluma, sdest = _save(simg, "qml-dark-search.png")
                    if not _ok_dark(sok, sluma, "search"):
                        app.quit()
                        return
                    search_pop.setProperty("previewOpen", False)
                    settings_pop.setProperty("previewOpen", True)

                    def after_settings():
                        gimg = win.grabWindow()
                        gok, gluma, gdest = _save(gimg, "qml-dark-settings.png")
                        if not _ok_dark(gok, gluma, "settings"):
                            app.quit()
                            return
                        result["ok"] = True
                        result["err"] = ""
                        print(f"[test] qml root={type(win).__name__} "
                              f"plus={PLUS_ICON} search={SEARCH_ICON} settings={SETTINGS_ICON}", flush=True)
                        app.quit()
                    QTimer.singleShot(400, after_settings)
                QTimer.singleShot(400, after_search)
            QTimer.singleShot(350, after_hover)
        QTimer.singleShot(350, grab_idle)

    QTimer.singleShot(1500, go)
    QTimer.singleShot(15000, app.quit)
    app.exec()
    if not result["ok"]:
        print("[test] QML smoke test failed:", result["err"])
    return 0 if result["ok"] else 1



def main():
    if "--test-audio" in sys.argv:
        sys.exit(run_audio_test(_arg("--test-audio"), ask="--ask" in sys.argv,
                                 execute="--execute" in sys.argv))
    if "--test-dsp" in sys.argv:
        sys.exit(run_dsp_test())
    if "--test-qml" in sys.argv:
        sys.exit(run_qml_test(_arg("--grab")))
    if "--test-audacity" in sys.argv:
        sys.exit(run_audacity_test())
    if "--test-backend" in sys.argv:
        i = sys.argv.index("--test-backend")
        prompt = sys.argv[i + 1] if len(sys.argv) > i + 1 else "Answer in one short sentence: what is Ollama?"
        sys.exit(run_backend_test(prompt))

    if "--version" in sys.argv:
        print(APP_NAME, VERSION)
        return
    grab = None
    if "--grab" in sys.argv:
        i = sys.argv.index("--grab")
        grab = sys.argv[i + 1]
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    apply_ui_scale_env()
    apply_dark_theme()
    app = QGuiApplication(sys.argv)
    apply_dark_theme(app)
    app.setApplicationName(APP_ID)
    app.setOrganizationName("local")
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID, QIcon(str(ICON))))
    # The UI ships in English only. Translations (i18n/ollama-kde_<lang>.qm) are not
    # selected automatically; OLLAMA_KDE_LANG=<lang> loads one for testing a translation.
    lang = os.environ.get("OLLAMA_KDE_LANG", "").strip()
    if lang and lang != "en":
        translator = QTranslator(app)
        if translator.load(str(I18N / f"{APP_ID}_{lang}.qm")):
            app.installTranslator(translator)
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("org.kde.desktop")

    engine = QQmlApplicationEngine()
    msgs = MessagesModel(app)
    backend = Backend(msgs, app)
    bind_qml_context(engine, backend, msgs)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    if not engine.rootObjects():
        sys.exit(1)
    attach = _arg("--attach")
    if attach:
        QTimer.singleShot(300, lambda: backend.attachAudio(attach))
    if "--prompt" in sys.argv:
        i = sys.argv.index("--prompt")
        if len(sys.argv) > i + 1:
            first = sys.argv[i + 1]

            def analyzing():
                return any((m.get("card") or {}).get("state") == "analyzing" for m in msgs.items) or \
                    (attach and not any(m.get("kind") == "audio" for m in msgs.items))

            def try_send(n=0):
                if backend.currentModel and backend.status == "online" and not analyzing():
                    backend.send(first)
                elif n < 1200:
                    QTimer.singleShot(250, lambda: try_send(n + 1))
            QTimer.singleShot(300, try_send)
    if grab:
        win = engine.rootObjects()[0]

        def do_grab():
            img = win.grabWindow()
            print("grab saved:", img.save(grab), grab, flush=True)
        delay = int(os.environ.get("GRAB_DELAY_MS", "4000"))
        QTimer.singleShot(delay, do_grab)
        if os.environ.get("GRAB_QUIT"):
            QTimer.singleShot(delay + 800, app.quit)
    ret = app.exec()
    # Chats are saved synchronously; skip QML engine teardown on exit to avoid
    # spurious TypeErrors from bindings to an already deleted backend.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(ret)


if __name__ == "__main__":
    main()
