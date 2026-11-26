#!/usr/bin/env python3
"""Ollama Chat — нативный KDE (Qt 6 / QML / Kirigami) клиент для локальной Ollama."""
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QByteArray, QModelIndex, QObject,
                            QTimer, QUrl, Property, Signal, Slot)
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

APP_ID = "ollama-kde"
APP_NAME = "Ollama Chat"
HERE = Path(__file__).resolve().parent
ICON = next((p for p in (HERE / "ollama-kde.svg", HERE.parent / "data" / "ollama-kde.svg") if p.exists()), HERE / "ollama-kde.svg")
VERSION = "0.1.0"
OLLAMA = os.environ.get("OLLAMA_CHAT_URL", "http://127.0.0.1:11434").rstrip("/")
DATA = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share")) / APP_ID
CHATS = DATA / "chats"
SETTINGS = DATA / "settings.json"

FENCE = re.compile(r"```([^\n`]*)\n(.*?)(?:\n?```|\Z)", re.S)


def split_segments(text):
    """Разбить markdown на текстовые куски и блоки кода."""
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
    """Отделить <think>…</think> (если модель пишет его прямо в content)."""
    if "<think>" not in content:
        return "", content
    pre, _, rest = content.partition("<think>")
    if "</think>" in rest:
        th, _, ans = rest.partition("</think>")
        return th.strip(), (pre + ans).lstrip()
    return rest.strip(), pre


class MessagesModel(QAbstractListModel):
    ROLES = ["msgRole", "msgText", "thinking", "segments", "streaming",
             "isNew", "errorText", "modelName", "stats"]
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
    streamUpdated = Signal(str)       # дельта текста ответа (для тестов)
    replyFinished = Signal(str, str)  # (ответ, ошибка)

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

    def _get_chats(self): return self._chats
    chats = Property("QVariantList", _get_chats, notify=chatsChanged)

    def _get_cid(self): return self._chat["id"] if self._chat else ""
    currentChatId = Property(str, _get_cid, notify=currentChatIdChanged)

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
        except Exception:
            pass

    def _save_settings(self):
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps({"model": self._current_model, "think": self._think}))
        except Exception:
            pass

    def _load_index(self):
        chats = []
        for f in CHATS.glob("*.json"):
            try:
                c = json.loads(f.read_text())
                chats.append({"id": c["id"], "title": c.get("title") or "Без названия",
                              "updated": c.get("updated", 0),
                              "when": time.strftime("%d.%m %H:%M", time.localtime(c.get("updated", 0)))})
            except Exception:
                continue
        chats.sort(key=lambda c: c["updated"], reverse=True)
        self._chats = chats
        self.chatsChanged.emit()

    def _persist(self):
        if not self._chat:
            return
        msgs = [{"role": m["msgRole"], "content": m.get("msgText", ""),
                 "thinking": m.get("thinking", ""), "error": m.get("errorText", ""),
                 "model": m.get("modelName", ""), "stats": m.get("stats", "")}
                for m in self.msgs.items if not m.get("streaming")]
        self._chat["messages"] = msgs
        self._chat["updated"] = time.time()
        if not self._chat.get("title"):
            first = next((m["content"] for m in msgs if m["role"] == "user"), "")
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
            self.errorOccurred.emit("Модель не выбрана — Ollama недоступна?")
            return
        if not self._chat:
            self._chat = {"id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
                          "title": "", "created": time.time(), "messages": []}
            self.currentChatIdChanged.emit()
        self.msgs.append({"msgRole": "user", "msgText": text, "segments": [], "isNew": True})
        history = [{"role": m["msgRole"], "content": m["msgText"]} for m in self.msgs.items
                   if m["msgRole"] in ("user", "assistant") and m.get("msgText") and not m.get("errorText")]
        self.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                          "streaming": True, "isNew": True, "modelName": self._current_model})
        self._persist()
        body = {"model": self._current_model, "messages": history, "stream": True,
                "think": self._think}
        self._start(body)

    def _start(self, body):
        self._body = body
        self._buf, self._content, self._thinking, self._err = b"", "", "", ""
        self._aborted, self._t0 = False, time.time()
        self._stats = ""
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
            c, t = m.get("content", ""), m.get("thinking", "")
            self._content += c
            self._thinking += t
            delta += c
            if o.get("done"):
                n, d = o.get("eval_count", 0), o.get("eval_duration", 0)
                if n and d:
                    self._stats = f"{n} ток. · {n / (d / 1e9):.1f} ток/с"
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
        # модель без поддержки thinking — повторить без параметра think
        if err and "think" in err.lower() and "think" in (self._body or {}):
            body = dict(self._body)
            body.pop("think", None)
            self._start(body)
            return
        self.render_timer.stop()
        ans = self._render()
        if self._aborted:
            self._stats = (self._stats + " · " if self._stats else "") + "остановлено"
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
            self.errorOccurred.emit(f"Не удалось открыть чат: {e}")
            return
        items = []
        for m in c.get("messages", []):
            items.append({"msgRole": m.get("role", "user"), "msgText": m.get("content", ""),
                          "thinking": m.get("thinking", ""), "errorText": m.get("error", ""),
                          "modelName": m.get("model", ""), "stats": m.get("stats", ""),
                          "segments": split_segments(m.get("content", "")) if m.get("role") == "assistant" else [],
                          "streaming": False, "isNew": False})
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


def run_backend_test(prompt):
    """Скриптовый тест: стримит короткий ответ qwen3:8b в stdout."""
    import tempfile
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    global DATA, CHATS, SETTINGS
    DATA = Path(tempfile.mkdtemp(prefix="ollama-kde-test-"))
    CHATS, SETTINGS = DATA / "chats", DATA / "settings.json"
    app = QGuiApplication(sys.argv[:1])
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


def main():
    if "--test-backend" in sys.argv:
        i = sys.argv.index("--test-backend")
        prompt = sys.argv[i + 1] if len(sys.argv) > i + 1 else "Ответь одним коротким предложением: что такое Ollama?"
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

    app = QGuiApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setOrganizationName("local")
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID, QIcon(str(ICON))))
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("org.kde.desktop")

    engine = QQmlApplicationEngine()
    msgs = MessagesModel(app)
    backend = Backend(msgs, app)
    ctx = engine.rootContext()
    ctx.setContextProperty("backend", backend)
    ctx.setContextProperty("messagesModel", msgs)
    ctx.setContextProperty("appIconPath", QUrl.fromLocalFile(str(ICON)))
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    if not engine.rootObjects():
        sys.exit(1)
    if "--prompt" in sys.argv:
        i = sys.argv.index("--prompt")
        if len(sys.argv) > i + 1:
            first = sys.argv[i + 1]

            def try_send(n=0):
                if backend.currentModel and backend.status == "online":
                    backend.send(first)
                elif n < 40:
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
    # Чаты сохраняются синхронно; пропускаем разрушение QML-движка при выходе,
    # чтобы не ловить ложные TypeError от биндингов на уже удалённый backend.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(ret)


if __name__ == "__main__":
    main()
