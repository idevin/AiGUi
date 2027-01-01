#!/usr/bin/env python3
"""AiGUi: a native KDE (Qt 6 / QML / Kirigami) client for a local Ollama server."""
import hashlib
import json
from contextlib import contextmanager, nullcontext as _nullcontext
import os
import re
from urllib.parse import quote
import shutil
import sys
import threading
import time
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Capture the desktop environment before Qt or AiGUi changes it.
import external_launch as ext  # noqa: E402
from external_launch import external_env, launch_external  # noqa: E402

from PySide6.QtCore import (QAbstractListModel, QByteArray, QModelIndex, QObject, Qt,
                            QProcess, QProcessEnvironment, QTimer, QTranslator, QUrl,
                            Property, Signal, Slot)
from PySide6.QtQml import qmlRegisterSingletonType

import audio_plan as aplan  # noqa: E402
import audio_analysis as aa  # noqa: E402
import dsp_executor as dsp  # noqa: E402
import image_gen as ig  # noqa: E402
import project_index as pidx  # noqa: E402
import doc_reader  # noqa: E402
import ollama_wait  # noqa: E402
import video_gen as vg  # noqa: E402
import video_long as vl  # noqa: E402
import music_gen as mg  # noqa: E402
import stems_gen as sg  # noqa: E402
import library  # noqa: E402
import stems_mix as sm  # noqa: E402
import prompt_enhancer as pe  # noqa: E402
import chat_topic as ct  # noqa: E402
import pdf_export  # noqa: E402
import app_control as actl  # noqa: E402
import task_state  # noqa: E402
import dialog_dirs  # noqa: E402
import skill_context as sctx  # noqa: E402
import vision  # noqa: E402
import plugins as plug  # noqa: E402
from plugins import translator as plug_translator  # noqa: E402
from plugins import video as plug_video  # noqa: E402
from plugins import music as plug_music  # noqa: E402
from plugins import stems as plug_stems  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPalette
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

APP_ID = "ollama-kde"
APP_NAME = "AiGUi"
HERE = Path(__file__).resolve().parent
# App icon #13 (neon brain squircle). PNG first; the old SVG names are only a fallback for stale installs.
ICON = next((p for p in (HERE / "ollama-kde.png", HERE.parent / "data" / "ollama-kde.png",
                        HERE / "ollama-kde.svg", HERE.parent / "data" / "ollama-kde.svg") if p.exists()),
            HERE / "ollama-kde.png")
ICON_SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)


def app_icon():
    """Window / tray icon: multi-size hicolor PNGs bundled with the app, else the single PNG/SVG file."""
    icon = QIcon()
    for base in (HERE / "icons" / "hicolor", HERE.parent / "data" / "icons" / "hicolor"):
        found = False
        for s in ICON_SIZES:
            f = base / f"{s}x{s}" / "apps" / "ollama-kde.png"
            if f.exists():
                icon.addFile(str(f))
                found = True
        if found:
            return icon
    return QIcon(str(ICON))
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
EMPTY_CLOCK_ICON = next((p for p in (
    HERE / "icons" / "empty-clock.svg",
    HERE.parent / "data" / "icons" / "empty-clock.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "empty-clock.svg")
SEND_ARROW_ICON = next((p for p in (
    HERE / "icons" / "send-arrow.svg",
    HERE.parent / "data" / "icons" / "send-arrow.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "send-arrow.svg")
SEND_STOP_ICON = next((p for p in (
    HERE / "icons" / "send-stop.svg",
    HERE.parent / "data" / "icons" / "send-stop.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "send-stop.svg")
ATTACH_FILE_ICON = next((p for p in (
    HERE / "icons" / "attach-file.svg",
    HERE.parent / "data" / "icons" / "attach-file.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "attach-file.svg")
ATTACH_FOLDER_ICON = next((p for p in (
    HERE / "icons" / "attach-folder.svg",
    HERE.parent / "data" / "icons" / "attach-folder.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "attach-folder.svg")
GENERATE_IMAGE_MENU_ICON = next((p for p in (
    HERE / "icons" / "menu-generate-image.svg",
    HERE.parent / "data" / "icons" / "menu-generate-image.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "menu-generate-image.svg")
PROJECT_BOT_ICON = next((p for p in (
    HERE / "icons" / "project-bot.svg",
    HERE.parent / "data" / "icons" / "project-bot.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "project-bot.svg")
TOOL_ICON = next((p for p in (
    HERE / "icons" / "tool-wrench.svg",
    HERE.parent / "data" / "icons" / "tool-wrench.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "tool-wrench.svg")
THINK_ICON = next((p for p in (
    HERE / "icons" / "think-bulb.svg",
    HERE.parent / "data" / "icons" / "think-bulb.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "think-bulb.svg")
ENHANCE_ICON = next((p for p in (
    HERE / "icons" / "enhance-prompt.svg",
    HERE.parent / "data" / "icons" / "enhance-prompt.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "enhance-prompt.svg")
RETRY_ICON = next((p for p in (
    HERE / "icons" / "retry-anime.svg",
    HERE.parent / "data" / "icons" / "retry-anime.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "retry-anime.svg")
LIBRARY_MENU_ICON = next((p for p in (
    HERE / "icons" / "menu-library.svg",
    HERE.parent / "data" / "icons" / "menu-library.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "menu-library.svg")
ARCHIVE_MENU_ICON = next((p for p in (
    HERE / "icons" / "menu-archive.svg",
    HERE.parent / "data" / "icons" / "menu-archive.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "menu-archive.svg")
UNARCHIVE_MENU_ICON = next((p for p in (
    HERE / "icons" / "menu-unarchive.svg",
    HERE.parent / "data" / "icons" / "menu-unarchive.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "menu-unarchive.svg")
DELETE_MENU_ICON = next((p for p in (
    HERE / "icons" / "menu-delete.svg",
    HERE.parent / "data" / "icons" / "menu-delete.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "menu-delete.svg")
COPY_MENU_ICON = next((p for p in (
    HERE / "icons" / "menu-copy.svg",
    HERE.parent / "data" / "icons" / "menu-copy.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "menu-copy.svg")
EDIT_MENU_ICON = next((p for p in (
    HERE / "icons" / "menu-edit.svg",
    HERE.parent / "data" / "icons" / "menu-edit.svg",
) if p.exists()), HERE.parent / "data" / "icons" / "menu-edit.svg")
def _icon(name):
    return next((p for p in (HERE / "icons" / name, HERE.parent / "data" / "icons" / name) if p.exists()),
                HERE.parent / "data" / "icons" / name)


MODEL_ICONS = {k: _icon(f"model-{k}.svg") for k in ("chip", "check", "info", "unload", "pull", "settings")}
PROJECT_TINTS = ("#3ce7f0", "#ff6eb6", "#b388ff", "#7dffb3", "#ffd166", "#7ab8ff")
MAX_PROJECT_STEPS = 6
MAX_APP_STEPS = 14  # desktop tasks often need one call per click
VERSION = "0.2.0"
UI_SCALE_PRESETS = (0.75, 0.90, 1.0, 1.10, 1.25, 1.50, 1.75, 2.0)
_APPLIED_UI_SCALE = 1.0
OLLAMA = os.environ.get("OLLAMA_CHAT_URL", "http://127.0.0.1:11434").rstrip("/")
I18N = next((p for p in (HERE / "i18n", HERE.parent / "i18n") if p.is_dir()), HERE / "i18n")
AIGUI_HOME = Path(os.environ.get("AIGUI_HOME") or (Path.home() / "AIGUI"))
os.environ.setdefault("XDG_CACHE_HOME", str(AIGUI_HOME / "cache"))


def _default_data_dir() -> Path:
    env = os.environ.get("OLLAMA_KDE_DATA")
    if env:
        return Path(env)
    return AIGUI_HOME / "data"


def migrate_legacy_app_data(dest: Path) -> None:
    """Move leftover XDG app data into ~/AIGUI/data when dest does not already have it."""
    old = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share")) / APP_ID
    try:
        if not old.is_dir() or dest.resolve() == old.resolve():
            return
    except OSError:
        return
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("settings.json", "chats", "images", "whisper"):
        src, dst = old / name, dest / name
        if src.exists() and not dst.exists():
            shutil.move(str(src), str(dst))
    try:
        if old.is_dir() and not any(old.iterdir()):
            old.rmdir()
    except OSError:
        pass


DATA = _default_data_dir()
CHATS = DATA / "chats"
SETTINGS = DATA / "settings.json"
IMAGES = DATA / "images"
VIDEOS = DATA / "videos"
MUSIC = DATA / "music"
STEMS = DATA / "stems"


def _stems_log(message):
    """Keep a small diagnostic log for Stems cancellation reasons and failures."""
    try:
        path = Path(DATA) / "stems.log"
        if path.exists() and path.stat().st_size > 256 * 1024:
            path.replace(path.with_suffix(".log.1"))
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{stamp} {str(message).replace(chr(10), ' ')[:2000]}\n")
    except Exception:
        pass
migrate_legacy_app_data(DATA)

SYSTEM_AUDIO = (
    "You are an audio assistant inside the AiGUi desktop app (KDE). Reply in the user's language, briefly "
    "and to the point. You cannot hear audio: rely only on the local analysis JSON reports the user attaches "
    "(BS.1770 loudness in LUFS, true peak, clipping, RMS, dynamics, noise floor, silence, spectrum, tempo, key, "
    "transcribed speech). If the report says no speech was detected, state that there is no speech or lyrics; do not invent speech or lyrics. Never invent values that are not in the report; if an estimate is unreliable (e.g. low "
    "key confidence), say so. References: streaming -14 LUFS / true peak -1 dBTP, podcast -16 LUFS, "
    "broadcast EBU R128 -23 LUFS.")
SYSTEM_TOOLS = (
    "You have audio_* tools for proposing an audio processing chain. Call them ONLY when the user asks to "
    "process or export audio. Calls are not executed immediately: the app shows the user a plan made of all "
    "your calls in order, and the user clicks \"Run\". The plan is then applied locally (ffmpeg / scipy) to a "
    "new file; the source is never overwritten. So call the whole chain at once, in order: audio_import_file "
    "(the absolute file path from the report), audio_select_all, then the effects, and audio_export if needed "
    "(next to the source file, with a _processed suffix — never the original path). Choose parameters from the "
    "analysis report and briefly explain your choice in text. If no tools are needed, just answer.")
# Keywords that enable the audio processing tools for a message (English plus Russian word stems).
TOOL_HINT = re.compile(r"process|normali[sz]|noise|compress|equali[sz]|\beq\b|fade|export|loud|lufs|"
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
    steps = [st for st in (aplan.normalize_step(n, a) for n, a in calls) if st]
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
    highlight, highlighted = QColor("#C62E3A"), QColor("#ffffff")
    tooltip, link, visited = QColor("#2a2a2a"), QColor("#f07178"), QColor("#c97a80")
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
    # Remember what the desktop had, so apps launched by app control do not inherit our overrides.
    os.environ.setdefault("AIGUI_ORIG_QPA_PLATFORMTHEME", os.environ.get("QT_QPA_PLATFORMTHEME", "") or "-")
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
    qml_dir = HERE / "qml"
    engine.addImportPath(str(qml_dir))
    if not getattr(bind_qml_context, "_theme_registered", False):
        qmlRegisterSingletonType(QUrl.fromLocalFile(str(qml_dir / "Theme.qml")), "AiGUi", 1, 0, "Theme")
        bind_qml_context._theme_registered = True
    ctx = engine.rootContext()
    ctx.setContextProperty("backend", backend)
    ctx.setContextProperty("messagesModel", msgs)
    ctx.setContextProperty("appIconPath", QUrl.fromLocalFile(str(ICON)))
    ctx.setContextProperty("newChatIconPath", QUrl.fromLocalFile(str(PLUS_ICON)))
    ctx.setContextProperty("searchChatsIconPath", QUrl.fromLocalFile(str(SEARCH_ICON)))
    ctx.setContextProperty("settingsIconPath", QUrl.fromLocalFile(str(SETTINGS_ICON)))
    ctx.setContextProperty("emptyClockIconPath", QUrl.fromLocalFile(str(EMPTY_CLOCK_ICON)))
    ctx.setContextProperty("sendArrowIconPath", QUrl.fromLocalFile(str(SEND_ARROW_ICON)))
    ctx.setContextProperty("sendStopIconPath", QUrl.fromLocalFile(str(SEND_STOP_ICON)))
    ctx.setContextProperty("attachFileIconPath", QUrl.fromLocalFile(str(ATTACH_FILE_ICON)))
    ctx.setContextProperty("attachFolderIconPath", QUrl.fromLocalFile(str(ATTACH_FOLDER_ICON)))
    ctx.setContextProperty("generateImageMenuIconPath", QUrl.fromLocalFile(str(GENERATE_IMAGE_MENU_ICON)))
    ctx.setContextProperty("projectBotIconPath", QUrl.fromLocalFile(str(PROJECT_BOT_ICON)))
    ctx.setContextProperty("retryIconPath", QUrl.fromLocalFile(str(RETRY_ICON)))
    ctx.setContextProperty("enhanceIconPath", QUrl.fromLocalFile(str(ENHANCE_ICON)))
    ctx.setContextProperty("libraryMenuIconPath", QUrl.fromLocalFile(str(LIBRARY_MENU_ICON)))
    ctx.setContextProperty("archiveMenuIconPath", QUrl.fromLocalFile(str(ARCHIVE_MENU_ICON)))
    ctx.setContextProperty("unarchiveMenuIconPath", QUrl.fromLocalFile(str(UNARCHIVE_MENU_ICON)))
    ctx.setContextProperty("deleteMenuIconPath", QUrl.fromLocalFile(str(DELETE_MENU_ICON)))
    ctx.setContextProperty("copyMenuIconPath", QUrl.fromLocalFile(str(COPY_MENU_ICON)))
    ctx.setContextProperty("editMenuIconPath", QUrl.fromLocalFile(str(EDIT_MENU_ICON)))
    ctx.setContextProperty("thinkIconPath", QUrl.fromLocalFile(str(THINK_ICON)))
    ctx.setContextProperty("toolIconPath", QUrl.fromLocalFile(str(TOOL_ICON)))
    for k, v in MODEL_ICONS.items():
        ctx.setContextProperty(f"model{k.capitalize()}IconPath", QUrl.fromLocalFile(str(v)))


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
    """Signals from background threads (analysis, plans); delivered to the GUI thread as queued events."""
    progress = Signal(str, float, str)
    analysisDone = Signal(str, object)
    analysisFailed = Signal(str, str)
    stepUpdate = Signal(str, int, str, str)
    planDone = Signal(str, str)
    planOutput = Signal(str, str)  # uid, output path
    comfyStatus = Signal(bool)
    imageDone = Signal(str, object)
    imageFailed = Signal(str, str)
    videoProgress = Signal(str, float, str)
    videoDone = Signal(str, object)
    videoFailed = Signal(str, str)
    videoScenario = Signal(str, str, bool)
    videoDownload = Signal(object)
    musicProgress = Signal(str, float, str)
    musicDone = Signal(str, object)
    musicFailed = Signal(str, str)
    musicDownload = Signal(object)
    stemsProgress = Signal(str, float, str)
    stemsDone = Signal(str, object)
    stemsFailed = Signal(str, str)
    stemsDownload = Signal(object)
    stemsMixDone = Signal(str, object)
    stemsMixFailed = Signal(str, str)
    stemsPlayingSignal = Signal(str)
    stemsEnhanceDone = Signal(str, int, bool, str, str)
    enhanceDone = Signal(int, bool, str, str)  # token, ok, text, error
    editEnhanceDone = Signal(int, bool, str, str)  # token, ok, text, error (inline message editor)
    indexProgress = Signal(str, int, int, str)  # uid, done, total, stage
    indexDone = Signal(str, object)
    indexFailed = Signal(str, str)
    topicDone = Signal(str, str)  # chat id, generated topic ("" on failure)
    libraryDone = Signal(int, str, object)  # token, chat id, library dict
    libraryExtracted = Signal(str, str)  # video path, audio path or error
    chatPrepared = Signal(str, object)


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


def saved_file_link(path):
    """Markdown link to a saved local file: [filename](file:// URL with spaces and Unicode percent-encoded)."""
    p = Path(path)
    try:
        uri = p.resolve().as_uri()
    except (OSError, ValueError):
        uri = "file://" + quote(str(p))
    label = p.name.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    return f"[{label}]({uri})"



def split_think(content):
    """Separate <think>...</think> when the model writes it straight into content."""
    if "<think>" not in content:
        return "", content
    pre, _, rest = content.partition("<think>")
    if "</think>" in rest:
        th, _, ans = rest.partition("</think>")
        return th.strip(), (pre + ans).lstrip()
    return rest.strip(), pre



# ---------- folder attachments ----------
FOLDER_MAX_FILES = 50
FOLDER_MAX_TOTAL_BYTES = 20 * 1024 * 1024
FOLDER_TEXT_PER_FILE = 48 * 1024
FOLDER_CONTEXT_LIMIT = 160 * 1024

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".jsonl",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".log",
    ".xml", ".html", ".htm", ".css", ".scss",
    ".py", ".pyi", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".qml", ".c", ".h", ".cpp", ".hpp", ".cc", ".cxx",
    ".java", ".kt", ".kts", ".go", ".rs", ".rb", ".php",
    ".sh", ".bash", ".zsh", ".fish", ".ps1",
    ".sql", ".r", ".lua", ".pl", ".swift", ".cs",
    ".vue", ".svelte", ".gradle", ".cmake", ".mk",
    ".diff", ".patch",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".svg"}
TEXT_NAMES = {"makefile", "dockerfile", "cmakelists.txt", "readme", "license", "gemfile", "rakefile"}


def _book_stem(path):
    """File name without its document extension ('book.fb2.zip' -> 'book')."""
    path = Path(path)
    if path.name.lower().endswith(".fb2.zip"):
        return path.name[:-len(".fb2.zip")]
    return path.stem


def _local_path(url):
    if url is None:
        return ""
    s = str(url)
    if "://" in s:
        return QUrl(s).toLocalFile()
    return os.path.expanduser(s)


def _classify_attachment(path: Path):
    ext = path.suffix.lower()
    if ext in aa.AUDIO_EXTS:
        return "audio"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in vg.VIDEO_EXTS:
        return "video"
    if ext in TEXT_EXTS or path.name.lower() in TEXT_NAMES:
        return "text"
    if doc_reader.format_of(path) == "document":
        return "text"
    # Any other non-binary file (unknown extension or none) is read as plain text.
    try:
        if path.is_file() and not doc_reader.is_binary_data(path.open("rb").read(8192)):
            return "text"
    except OSError:
        pass
    return None


def _looks_binary(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            chunk = f.read(8192)
    except OSError:
        return True
    return b"\x00" in chunk


def collect_folder_files(root):
    """Return supported files under root, skipping hidden entries, symlinks and binaries.

    Each item: {rel, path, kind, size}. Sorted by relative path.
    """
    root = Path(root)
    found = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            p = Path(dirpath) / fn
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                size = p.stat().st_size
            except OSError:
                continue
            kind = _classify_attachment(p)
            if kind is None:
                continue
            if kind == "text" and _looks_binary(p):
                continue
            rel = str(p.relative_to(root))
            found.append({"rel": rel, "path": str(p), "kind": kind, "size": int(size)})
    found.sort(key=lambda it: it["rel"].lower())
    return found


def apply_folder_limits(files):
    """Keep files until 50 files or 20 MB total. Returns (kept, skipped_count)."""
    kept, total, skipped = [], 0, 0
    for item in files:
        size = int(item.get("size") or 0)
        if len(kept) >= FOLDER_MAX_FILES or (kept and total + size > FOLDER_MAX_TOTAL_BYTES) or (
            not kept and size > FOLDER_MAX_TOTAL_BYTES
        ):
            skipped += 1
            continue
        kept.append(item)
        total += size
    return kept, skipped


def _read_text_snippet(path, limit=FOLDER_TEXT_PER_FILE):
    """Text of an attached file or document (PDF, DOCX, ...), cut to about limit bytes."""
    try:
        return doc_reader.read_snippet(path, limit)
    except doc_reader.DocReadError as e:
        return f"[could not read: {e}]", False
    except OSError as e:
        return f"[could not read: {e}]", False


def folder_context_text(card):
    files = card.get("files") or []
    n = len(files)
    head = (f'[Attached folder "{card.get("folder", "")}", path: {card.get("path", "")}, '
            f'{n} file{"s" if n != 1 else ""}]')
    if card.get("note"):
        head += "\n" + card["note"]
    parts = [head]
    budget = FOLDER_CONTEXT_LIMIT
    for f in files:
        kind = f.get("kind") or "file"
        header = f"- {f.get('rel', '')} ({kind}, {int(f.get('size') or 0)} bytes)"
        if kind == "text" and f.get("content") is not None:
            block = header + "\n" + f["content"]
            if f.get("truncated"):
                block += "\n[truncated]"
        else:
            block = header + f"\npath: {f.get('path', '')}"
        if len(block) > budget:
            parts.append("[remaining files omitted from context]")
            break
        parts.append(block)
        budget -= len(block)
    return "\n".join(parts)



def _chat_project(chat):
    """Project attached to a chat: explicit field, or a folder card in its messages."""
    proj = chat.get("project") or {}
    if proj.get("path"):
        return {"path": str(proj["path"]), "name": proj.get("name") or Path(str(proj["path"])).name}
    for m in chat.get("messages") or []:
        if m.get("kind") == "folder":
            card = m.get("card") or {}
            path = card.get("path") or ""
            if path:
                return {"path": str(path), "name": card.get("folder") or Path(str(path)).name}
    return {}


def _chat_has_files(chat):
    for m in chat.get("messages") or []:
        if m.get("kind") in ("audio", "image"):
            return True
    return False


def _project_tint(path):
    h = int(hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:8], 16)
    return PROJECT_TINTS[h % len(PROJECT_TINTS)]


class MessagesModel(QAbstractListModel):
    ROLES = ["msgRole", "msgText", "thinking", "segments", "streaming",
             "isNew", "errorText", "modelName", "stats", "kind", "card", "plan", "uid", "toolLog"]
    BASE = 0x0100 + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._view_items = []
        # When set, mutations go to a background chat's message list instead of the visible one.
        self._route = None          # list of the background chat
        self._route_owner = None    # parked-session dict that owns the routed list

    @property
    def items(self):
        return self._route if self._route is not None else self._view_items

    @items.setter
    def items(self, value):
        if self._route is not None:
            self._route = value
            if self._route_owner is not None:
                self._route_owner["items"] = value
        else:
            self._view_items = value

    def roleNames(self):
        return {self.BASE + i: QByteArray(n.encode()) for i, n in enumerate(self.ROLES)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._view_items)

    def data(self, index, role=0):
        if not index.isValid():
            return None
        i = role - self.BASE
        if not (0 <= i < len(self.ROLES)):
            return None
        name = self.ROLES[i]
        if not (0 <= index.row() < len(self._view_items)):
            return None
        it = self._view_items[index.row()]
        if name == "segments":
            return it.get("segments") or []
        if name in ("card", "plan"):
            return it.get(name) or {}
        if name == "toolLog":
            return it.get("toolLog") or []
        if name == "kind":
            return it.get("kind") or "text"
        if name in ("streaming", "isNew"):
            return bool(it.get(name, False))
        return it.get(name, "") or ""

    def reset(self, items):
        if self._route is not None:
            self.items = list(items)
            return
        self.beginResetModel()
        self._view_items = items
        self.endResetModel()

    def append(self, item):
        if self._route is not None:
            self._route.append(item)
            return
        n = len(self._view_items)
        self.beginInsertRows(QModelIndex(), n, n)
        self._view_items.append(item)
        self.endInsertRows()

    def _roles_for(self, fields):
        return [self.BASE + self.ROLES.index(k) for k in fields if k in self.ROLES]

    def update_last(self, **fields):
        if not self.items:
            return
        last = self.items[-1]
        # Only notify roles whose value really changed. Re-emitting toolLog or
        # segments on every stream tick rebuilt their Repeaters in QML, which
        # reset tool rows (and their expanded state) while the reply streamed.
        changed = {k: v for k, v in fields.items() if last.get(k) != v}
        last.update(fields)
        if not changed or self._route is not None:
            return
        idx = self.index(len(self.items) - 1, 0)
        self.dataChanged.emit(idx, idx, self._roles_for(changed))

    def row_of(self, uid):
        for i, it in enumerate(self.items):
            if it.get("uid") == uid:
                return i
        return -1

    def remove_row(self, i):
        if not (0 <= i < len(self.items)):
            return False
        if self._route is not None:
            del self.items[i]
            return True
        self.beginRemoveRows(QModelIndex(), i, i)
        del self._view_items[i]
        self.endRemoveRows()
        return True

    def update_uid(self, uid, **fields):
        i = self.row_of(uid)
        if i < 0:
            return False
        # Cards and plans may be mutated in place by callers, so notify every given role.
        self.items[i].update(fields)
        if self._route is not None:
            return True
        idx = self.index(i, 0)
        self.dataChanged.emit(idx, idx, self._roles_for(fields))
        return True

    @Slot(int)
    def markSeen(self, row):
        if 0 <= row < len(self.items):
            self.items[row]["isNew"] = False


def should_minimize_to_tray(close_to_tray, tray_available, quitting):
    """Closing the window hides it to the tray only when the setting is on, a tray exists and we are not quitting."""
    return bool(close_to_tray) and bool(tray_available) and not bool(quitting)


def setup_tray(app, backend, window):
    """Create the AiGUi tray icon (Show AiGUi / Quit). Safe when no tray is available or offscreen."""
    backend._window = window
    try:
        from PySide6.QtWidgets import QSystemTrayIcon, QMenu
        from PySide6.QtGui import QAction
    except Exception:
        return None
    if type(app).__name__ != "QApplication":
        return None  # QGuiApplication: QSystemTrayIcon needs QtWidgets' QApplication
    try:
        if os.environ.get("QT_QPA_PLATFORM", "") == "offscreen" or not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(QIcon.fromTheme(APP_ID, app_icon()), app)
        tray.setToolTip("AiGUi")
        menu = QMenu()
        show_action = QAction("Show AiGUi", menu)
        show_action.triggered.connect(backend.showWindow)
        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(backend.quitApp)
        menu.addAction(show_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        tray._menu = menu

        def activated(reason):
            if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
                backend.toggleWindowFromTray()
        tray.activated.connect(activated)
        backend._tray = tray
        backend._tray_available = True
        backend.trayAvailableChanged.emit()
        tray.setVisible(bool(backend._close_to_tray))
        app.setQuitOnLastWindowClosed(True)
        return tray
    except Exception:
        return None


STEMS_ACTIVE_STATES = ("separating", "starting", "downloading", "generating", "mixing", "exporting", "queued", "remixing", "enhancing")


class Backend(QObject):
    modelsChanged = Signal()
    currentModelChanged = Signal()
    statusChanged = Signal()
    busyChanged = Signal()
    busyChatIdsChanged = Signal()
    appControlChanged = Signal()
    _appToolDone = Signal(int, bool, str)
    previewUserMenuChanged = Signal()
    waitingChanged = Signal()
    thinkEnabledChanged = Signal()
    chatsChanged = Signal()
    currentChatIdChanged = Signal()
    errorOccurred = Signal(str)
    noticeOccurred = Signal(str)
    streamUpdated = Signal(str)       # reply text delta (for tests)
    chatTokenPulse = Signal(str, int)  # chat id, streamed response characters in this chunk
    replyFinished = Signal(str, str)  # (answer, error)
    transcribeChanged = Signal()
    planRunningChanged = Signal()
    analysisFinished = Signal(str, str)  # (uid, error), for tests
    planFinished = Signal(str, str)      # (uid, outcome), for tests
    uiScaleChanged = Signal()
    imageGenChanged = Signal()
    pluginsChanged = Signal()
    stemsPlayingChanged = Signal()
    pluginResult = Signal(str, bool, str)
    pluginOpenRequested = Signal(str, str)
    imageFinished = Signal(str, str)  # (uid, error)
    translationDone = Signal(str, bool, str, str)  # uid, ok, text, note
    translationProgress = Signal(str, str)  # uid, progress line
    projectIndexChanged = Signal()
    infoChanged = Signal()
    infoPanelOpenChanged = Signal()

    def __init__(self, msgs, parent=None):
        super().__init__(parent)
        self.msgs = msgs
        # Top MODEL card: set when the user picks an Ollama chat model, so the card
        # goes back to the chat model even if the chat's last turn was a skill.
        self._top_model_chat_override = False
        for _sig in (msgs.rowsInserted, msgs.rowsRemoved, msgs.modelReset, msgs.dataChanged):
            _sig.connect(self._on_msgs_changed_for_info)
        self._appToolDone.connect(self._on_app_tool_done)
        self.nam = QNetworkAccessManager(self)
        self._models, self._current_model = [], ""
        self._status, self._version = "checking", ""
        self._busy = self._waiting = False
        self._think = True
        self._chats, self._chat = [], None
        self._reply, self._aborted = None, False
        self._restart_silent = False
        self._preview_user_menu = False
        self._editing_index = -1
        self._preview_user_edit = False
        self._app_control = True
        self._app_tools_on = False
        self._thinking_prefix = ""
        self._pending = None
        self._pending_token = 0
        self._buf, self._content, self._thinking, self._err = b"", "", "", ""
        self._body, self._t0 = None, 0.0
        self._tool_calls = []
        self._plugins = plug.PluginManager(self, {})
        self._deferred_image = ""
        self._plan_running = False
        self._plan_chat_id = ""
        # Background chats: chat id -> parked session (chat dict, live message list, generation state).
        self._bg = {}
        self._route_cid = ""        # chat id whose parked session is currently routed, "" = visible chat
        self._deleted_ids = set()
        # Chat staged for deletion while its Undo toast is shown (file stays on disk until committed).
        self._pending_delete = None  # {"id", "title", "composer": {...}}
        self._uid_chat = {}         # media/translation/analysis uid -> originating chat id
        self._token_chat = {}       # agent tool token -> originating chat id
        self._wait_chat = {}        # chat-wait token -> originating chat id
        self._reply_chat = {}       # id(QNetworkReply) -> (reply, originating chat id)
        self._index_roots = {}      # project root -> chat id that started its indexing
        # Roots whose indexing was stopped or whose folder was removed: late progress/results are ignored.
        self._index_halted = set()
        self._removed_attachments = set()   # uids of attachments the user removed
        self._token_seq = 0
        self._deferred_chat = ""
        self._analysis_chats = {}   # uid -> chat id of audio analyses still running
        # Unfinished tasks survive quitting, crashes and reboots (DATA/pending_tasks.json).
        self._tasks = {}
        self._tasks_enabled = os.environ.get("AIGUI_NO_TASK_RESUME", "") != "1"
        self._tasks_closing = False
        self._tasks_resumed = False
        self.imageGenChanged.connect(self.pluginsChanged)
        self.currentModelChanged.connect(self.pluginsChanged)
        self.statusChanged.connect(self.pluginsChanged)
        self.worker = Worker(self)
        self.translationDone.connect(self._on_translation_done)
        self.translationProgress.connect(self._on_translation_progress)
        self._translate_cancel = None
        self.worker.progress.connect(self._on_progress)
        self.worker.analysisDone.connect(self._on_analysis_done)
        self.worker.analysisFailed.connect(self._on_analysis_failed)
        self.worker.stepUpdate.connect(self._on_step)
        self.worker.planDone.connect(self._on_plan_done)
        self.worker.planOutput.connect(self._on_plan_output)
        self._plan_output = {}
        self._ui_scale = 1.0
        self._applied_ui_scale = _APPLIED_UI_SCALE
        self.worker.comfyStatus.connect(self._on_comfy_status)
        self.worker.imageDone.connect(self._on_image_done)
        self.worker.imageFailed.connect(self._on_image_failed)
        self.worker.videoProgress.connect(self._on_video_progress)
        self.worker.videoDone.connect(self._on_video_done)
        self.worker.videoFailed.connect(self._on_video_failed)
        self.worker.videoScenario.connect(self._on_video_scenario)
        self.worker.videoDownload.connect(self._on_video_download)
        self.worker.musicProgress.connect(self._on_music_progress)
        self.worker.musicDone.connect(self._on_music_done)
        self.worker.musicFailed.connect(self._on_music_failed)
        self.worker.musicDownload.connect(self._on_music_download)
        self._music_cancel = None
        self._music_waiting = None
        self._music_downloader = mg.Downloader(on_change=lambda snap: self.worker.musicDownload.emit(snap))
        self.worker.stemsProgress.connect(self._on_stems_progress)
        self.worker.stemsDone.connect(self._on_stems_done)
        self.worker.stemsFailed.connect(self._on_stems_failed)
        self.worker.stemsDownload.connect(self._on_stems_download)
        self.worker.stemsMixDone.connect(self._on_stems_mix_done)
        self.worker.stemsMixFailed.connect(self._on_stems_mix_failed)
        self.worker.stemsPlayingSignal.connect(self._on_stems_playing)
        self.worker.stemsEnhanceDone.connect(self._on_stems_enhance_done)
        self._stems_enhance = {}
        self._stems_cancel = None
        self._stems_waiting = None
        self._stems_playing = ""
        self._stems_downloader = sg.Downloader(on_change=lambda snap: self.worker.stemsDownload.emit(snap))
        self._stem_player = sg.StemPlayer(on_change=lambda key: self.worker.stemsPlayingSignal.emit(key))
        self._library_init()
        self._video_cancel = None
        self.worker.enhanceDone.connect(self._on_enhance_done)
        self.worker.editEnhanceDone.connect(self._on_edit_enhance_done)
        self._edit_enhancing = False
        self._edit_enhance_token = 0
        self._edit_enhance_cancel = None
        # Composer drafts and prompt enhancement are kept per chat id ("" = unsaved new chat).
        self._composer_drafts = {}  # chat id -> composer text
        self._enhance_jobs = {}  # chat id -> {"token", "cancel", "draft"}
        self._enhance_token = 0
        self._enhance_notes = {}  # chat id -> last enhancement error shown in that chat
        self._reverts = {}  # chat id -> pe.RevertState
        # Attachments staged in the composer (not yet sent), per chat id ("" = unsaved new chat).
        self._staged_attachments = {}  # chat id -> [entry dicts]
        # Auto topic: chat id -> fallback title shown until the generated topic arrives.
        self._topic_pending = {}
        self.worker.topicDone.connect(self._on_topic_done)
        self.worker.chatPrepared.connect(self._on_chat_prepared)
        self._chat_prep = None
        self._chat_preps = {}
        self._video_downloader = vg.Downloader(on_change=lambda snap: self.worker.videoDownload.emit(snap))
        self._image_model = "flux-schnell"
        self._image_size = "1024"
        self._image_steps = ig.MODELS["flux-schnell"]["default_steps"]
        self._image_refine = False
        self._comfy_online = False
        self._image_cancel = None
        self._indexes = {}
        self._watchers = {}
        self._collapsed_projects = set()
        self._archived_expanded = False
        self._sidebar = []
        self._embed_pref = ""
        self._index_status = ""
        # Info column (model, context, GPU memory, speed); polled only while it is visible.
        self._info_panel_open = True
        self._close_to_tray = True
        self._tray_available = False
        self._quitting = False
        self._window = None
        self._tray = None
        self._info_active = False
        self._usage = {}
        self._speed_hist = []
        self._ps = {}
        self._show_cache = {}
        self._loaded_models = []
        self._pull_state = {"active": False, "model": "", "status": "", "progress": 0.0}
        self._pull_reply = None
        self._pull_buf = b""
        self._show_pending = set()
        self._gpu = {}
        self._gpu_proc = None
        self._agent_steps = 0
        self._turn_messages = None
        self._answer_prefix = ""
        self._project_tools_on = False
        self.worker.indexProgress.connect(self._on_index_progress)
        self.worker.indexDone.connect(self._on_index_done)
        self.worker.indexFailed.connect(self._on_index_failed)
        CHATS.mkdir(parents=True, exist_ok=True)
        IMAGES.mkdir(parents=True, exist_ok=True)
        self._load_settings()
        if self._plugins.enabled("video"):
            self._video_ensure_download()
        if self._plugins.enabled("music"):
            self._music_ensure_download()
        if self._plugins.enabled("stems"):
            self._stems_ensure_download()
        self._load_index()
        self.render_timer = QTimer(self)
        self.render_timer.setSingleShot(True)
        self.render_timer.setInterval(70)
        self.render_timer.timeout.connect(self._render_tick)
        ig.interrupt_guard = self._allow_comfy_interrupt
        app = QGuiApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._on_about_to_quit)
        if self._tasks_enabled and task_state.pending_path(DATA).exists():
            QTimer.singleShot(0, self.resume_pending_tasks)
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(5000)
        self.status_timer.timeout.connect(self.checkStatus)
        self.status_timer.start()
        self.info_timer = QTimer(self)
        self.info_timer.setInterval(3000)
        self.info_timer.timeout.connect(self._poll_info)
        QTimer.singleShot(0, self.checkStatus)

    # ---------- unfinished tasks: saved to DATA/pending_tasks.json, resumed on the next start ----------
    def _task_put(self, task):
        if not getattr(self, "_tasks_enabled", False) or self._tasks_closing:
            return
        task = dict(task)
        task.setdefault("started", time.time())
        self._tasks[task["id"]] = task
        self._tasks_write()

    def _task_drop(self, task_id):
        if not getattr(self, "_tasks_enabled", False):
            return
        if self._tasks.pop(task_id, None) is not None:
            task_state.drop_checkpoint(DATA, task_id)
            self._tasks_write()

    def _task_drop_uid(self, uid, prefix):
        if uid:
            self._task_drop(f"{prefix}-{uid}")

    def _task_drop_chat(self, cid, types=None):
        if not cid or not getattr(self, "_tasks_enabled", False):
            return
        gone = [tid for tid, t in self._tasks.items()
                if t.get("chat_id") == cid and (types is None or t.get("type") in types)]
        for tid in gone:
            self._tasks.pop(tid, None)
            task_state.drop_checkpoint(DATA, tid)
        if gone:
            self._tasks_write()

    def _tasks_write(self):
        try:
            task_state.save_pending(DATA, list(self._tasks.values()))
        except Exception:
            pass

    def save_pending_tasks(self):
        """Snapshot every unfinished task (and refresh download records) to pending_tasks.json."""
        if not getattr(self, "_tasks_enabled", False):
            return
        self._tasks_sync_downloads()
        self._tasks_write()

    def _tasks_sync_downloads(self):
        for skill, dl, ready in (("video", self._video_downloader, vg.model_ready),
                                 ("music", self._music_downloader, mg.model_ready),
                                 ("stems", self._stems_downloader, sg.model_ready)):
            tid = f"download-{skill}"
            if dl.running and dl.model_id and not ready(dl.model_id):
                self._tasks[tid] = {"id": tid, "type": "download", "skill": skill, "model": dl.model_id,
                                    "started": self._tasks.get(tid, {}).get("started", time.time())}
            elif tid in self._tasks and (not dl.model_id or ready(self._tasks[tid].get("model") or "")):
                self._tasks.pop(tid, None)
        tid = "download-ollama"
        if self._pull_state.get("active") and self._pull_state.get("model"):
            self._tasks[tid] = {"id": tid, "type": "download", "skill": "ollama",
                                "model": self._pull_state["model"], "started": time.time()}

    def _on_about_to_quit(self):
        """Real quit (not closing to the tray): snapshot unfinished tasks, then stop workers."""
        self.save_pending_tasks()
        self._tasks_closing = True
        self._stop_all_chats()
        self.commitPendingDelete()

    def _chat_file_exists(self, cid):
        return bool(cid) and cid not in self._deleted_ids and (CHATS / f"{cid}.json").exists()

    def _load_chat_items(self, c, keep_uids=()):
        items = []
        for m in c.get("messages", []):
            items.append({"msgRole": m.get("role", "user"), "msgText": m.get("content", ""),
                          "thinking": m.get("thinking", ""), "errorText": m.get("error", ""),
                          "modelName": m.get("model", ""), "stats": m.get("stats", ""),
                          "segments": split_segments(m.get("content", "")) if m.get("role") == "assistant" else [],
                          "streaming": False, "isNew": False,
                          "kind": m.get("kind", "text"), "card": m.get("card") or {},
                          "plan": m.get("plan") or {}, "uid": m.get("uid", ""),
                          "toolLog": m.get("toolLog") or [], "usage": m.get("usage") or {}})
            it = items[-1]
            if it["kind"] == "audio":
                rep = it["card"].get("report")
                if isinstance(rep, dict) and isinstance(rep.get("speech"), dict):
                    cleaned = aa.normalize_speech(rep["speech"])
                    if cleaned != rep["speech"]:
                        it["card"] = dict(it["card"], report=dict(rep, speech=cleaned))
            if it["kind"] == "stems" and it["card"].get("state") in STEMS_ACTIVE_STATES:
                live = getattr(self, "_stems_jobs", {}).get(it.get("uid"))
                if live is None or live["cancel"].is_set():
                    interrupted_msg = ("Stem processing was interrupted because AiGUi closed or the task is no longer running. "
                                       "Please retry.")
                    it["card"] = dict(it["card"], state="error", stage="Interrupted",
                                      error=interrupted_msg, interrupted=True)
                    if it["card"].get("stems"):
                        it["card"].update(state="stopped", stage="Interrupted: " + interrupted_msg,
                                          mix_error=interrupted_msg)
            if it.get("uid") and it["uid"] in keep_uids:
                continue
            if it["card"].get("state") == "analyzing":
                it["card"] = dict(it["card"], state="error", error="analysis was interrupted")
            if it["card"].get("state") == "generating":
                it["card"] = dict(it["card"], state="error", error="generation was interrupted")
            if it["plan"].get("state") == "running":
                it["plan"] = dict(it["plan"], state="failed")
        return items

    def _park_chat_from_disk(self, cid, keep_uids=()):
        """Load a saved chat into the background sessions so work can resume there unseen."""
        if cid in self._bg or cid == self._visible_cid():
            return True
        try:
            c = json.loads((CHATS / f"{cid}.json").read_text())
        except Exception:
            return False
        self._bg[cid] = {"chat": c, "items": self._load_chat_items(c, keep_uids), "state": self._idle_run_state()}
        return True

    def resume_pending_tasks(self):
        """Startup: resume every unfinished task saved by the previous run, in its own chat."""
        if not getattr(self, "_tasks_enabled", False) or self._tasks_resumed:
            return []
        self._tasks_resumed = True
        saved = task_state.load_pending(DATA)
        if not saved:
            return []
        resumed = []
        keep = {}
        for t in saved:
            if t.get("uid") and t.get("chat_id"):
                keep.setdefault(t["chat_id"], set()).add(t["uid"])
        downloads = [t for t in saved if t.get("type") == "download"]
        for t in downloads + [t for t in saved if t.get("type") != "download"]:
            tid, typ, cid = t["id"], t.get("type"), t.get("chat_id") or ""
            try:
                if typ == "download":
                    if self._resume_download_task(t):
                        resumed.append(tid)
                        self._tasks[tid] = t
                    continue
                if typ == "index":
                    root = t.get("root") or ""
                    if os.path.isdir(root):
                        self._start_project_index(root, t.get("uid") or "", rebuild=False)
                        resumed.append(tid)
                        self._tasks[tid] = t
                    continue
                if not self._chat_file_exists(cid):
                    task_state.drop_checkpoint(DATA, tid)
                    continue
                if not self._park_chat_from_disk(cid, keep.get(cid, ())):
                    continue
                if cid == self._visible_cid():
                    ok = self._resume_chat_task(t)
                else:
                    with self._route_to(cid):
                        ok = self._resume_chat_task(t)
                if ok:
                    resumed.append(tid)
                    self._tasks[tid] = t
                else:
                    task_state.drop_checkpoint(DATA, tid)
            except Exception:
                pass
        self._tasks_write()
        self._emit_busy_chats()
        return resumed

    def _resume_download_task(self, t):
        skill, model = t.get("skill"), t.get("model") or ""
        if skill == "video" and model in vg.MODELS and not vg.model_ready(model):
            self._video_downloader.start(model)
            return True
        if skill == "music" and model in mg.MODELS and not mg.model_ready(model):
            self._music_downloader.start(model)
            return True
        if skill == "stems" and model in sg.MODELS and not sg.model_ready(model):
            self._stems_downloader.start(model)
            return True
        if skill == "ollama" and model:
            self.pullModel(model)
            return True
        return False

    def _find_uid(self, uid):
        return next((i for i, m in enumerate(self.msgs.items) if m.get("uid") == uid), -1)

    def _resume_chat_task(self, t):
        typ, uid = t.get("type"), t.get("uid") or ""
        if typ == "chat":
            return self._resume_chat_answer(t)
        if typ == "translate":
            for j in t.get("jobs") or []:
                if j.get("kind") == "file":
                    src = (j.get("card") or {}).get("path") or ""
                    if not src or not os.path.isfile(src):
                        return False
            self._start_translation(t.get("jobs") or [], t.get("lang") or "", instructions=t.get("instructions") or "",
                                    out_format=t.get("out_format") or "", resume=t)
            return True
        if typ in ("image", "video", "music"):
            i = self._find_uid(uid)
            job = dict(t.get("job") or {})
            if i < 0:
                return False
            for key in ("image", "video", "audio"):
                src = job.get(key) or ""
                if src and not os.path.isfile(src):
                    return False
            for src in job.get("extra_videos") or []:
                if src and not os.path.isfile(src):
                    return False
            c = dict(self.msgs.items[i].get("card") or {})
            c.update(state="generating", error="", stage="Resuming…")
            self.msgs.update_uid(uid, card=c)
            self._bind_uid(uid)
            self._persist()
            if typ == "image":
                self._resume_image(uid, t)
                return True
            job.update(uid=uid, dest=c.get("path") or job.get("dest"))
            self._set_busy(True)
            if typ == "video":
                self._video_cancel = threading.Event()
                if job.get("kind") != "edit" and not vg.model_ready(job.get("model")):
                    self._video_waiting = job
                    if not (self._video_downloader.running and self._video_downloader.model_id == job.get("model")):
                        self._video_downloader.start(job.get("model"))
                else:
                    self._run_video_job(job)
            else:
                self._music_cancel = threading.Event()
                if job.get("kind") != "fx" and not mg.model_ready(job.get("model")):
                    self._music_waiting = job
                    if not (self._music_downloader.running and self._music_downloader.model_id == job.get("model")):
                        self._music_downloader.start(job.get("model"))
                else:
                    self._run_music_job(job)
            return True
        if typ == "audio":
            i = self._find_uid(uid)
            if i < 0:
                return False
            path = t.get("path") or ""
            if not path or not os.path.isfile(path):
                return False
            c = dict(self.msgs.items[i].get("card") or {})
            c.update(state="analyzing", error="", stage="Resuming…", progress=0.0)
            self.msgs.update_uid(uid, card=c)
            self._run_analysis(uid, path, bool(t.get("asr")))
            return True
        return False

    def _resume_image(self, uid, t):
        prompt = t.get("prompt") or ""
        i, c = self._card(uid)
        dest = Path((c or {}).get("path") or (IMAGES / f"{uid}.png"))
        self._set_busy(True)
        cancel = threading.Event()
        self._image_cancel = cancel
        model_id = t.get("model") or self._image_model
        size = t.get("size") or self._image_size
        steps = int(t.get("steps") or self._image_steps)
        refine = bool(t.get("refine"))
        chat_model = t.get("chat_model") or self._current_model
        image_ctx = t.get("context") or ""
        w = self.worker

        def job():
            try:
                used = prompt
                if refine:
                    w.progress.emit(uid, 0.02, "Refining the prompt")
                    used, ok = ig.refine_prompt(prompt, chat_model, context=image_ctx)
                    if cancel.is_set():
                        raise ig.ComfyError("cancelled")
                res = ig.generate(used, dest, model=model_id, size=size, steps=steps,
                                  on_progress=lambda f, st: w.progress.emit(uid, float(f), st),
                                  cancel=cancel, unload=True)
                res["user_prompt"] = prompt
                w.imageDone.emit(uid, res)
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                if isinstance(e, ig.ComfyOffline):
                    msg = "ComfyUI is not running. Start the comfyui service and try again."
                w.imageFailed.emit(uid, msg)

        threading.Thread(target=job, daemon=True, name=f"image-{uid}").start()

    def _resume_chat_answer(self, t):
        uid = t.get("uid") or ""
        body = t.get("body")
        if not isinstance(body, dict) or not body.get("messages"):
            return False
        items = list(self.msgs.items)
        i = self._find_uid(uid) if uid else -1
        if i >= 0:
            self.msgs.update_uid(uid, streaming=True, msgText="", segments=[], errorText="")
        else:
            slot = {"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                    "streaming": True, "isNew": True, "modelName": body.get("model") or self._current_model,
                    "uid": uid or uuid.uuid4().hex[:10], "toolLog": []}
            # a graceful quit saved the interrupted answer as "stopped": reuse that slot
            last = items[-1] if items else None
            if last is not None and last.get("msgRole") == "assistant" and (last.get("kind") or "text") == "text" \
                    and "stopped" in (last.get("stats") or ""):
                slot["uid"] = last.get("uid") or slot["uid"]
                items[-1] = slot
            else:
                at = t.get("index")
                if not isinstance(at, int) or not 0 <= at <= len(items):
                    at = len(items)
                items.insert(at, slot)
            self.msgs.reset(items)
        self._bind_uid(uid)
        self._agent_steps = 0
        self._answer_prefix = ""
        self._thinking_prefix = ""
        self._project_tools_on = bool(t.get("project_tools"))
        self._app_tools_on = bool(t.get("app_tools"))
        self._turn_messages = list(body.get("messages") or [])
        self._start(dict(body))
        return True

    # ---------- properties ----------
    def _get_models(self): return self._models
    models = Property("QVariantList", _get_models, notify=modelsChanged)

    def _get_cm(self): return self._current_model
    def _set_cm(self, v):
        if v and v != self._current_model:
            self._current_model = v
            self._top_model_chat_override = True
            self.currentModelChanged.emit()
            self.infoChanged.emit()
            self._save_settings()
    currentModel = Property(str, _get_cm, _set_cm, notify=currentModelChanged)

    def _get_status(self): return self._status
    status = Property(str, _get_status, notify=statusChanged)

    def _get_version(self): return self._version
    version = Property(str, _get_version, notify=statusChanged)

    def _get_busy(self): return self._busy
    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_busy_chat_ids(self):
        """Chat ids with a process running: generation in the open chat, a running audio plan, audio analysis."""
        ids = []
        cur = self._visible_cid()
        vis_busy, vis_plan, vis_plan_chat = self._busy, self._plan_running, self._plan_chat_id
        if self._route_cid:
            # Reading while a background chat is routed: the visible chat's state is saved aside.
            saved = getattr(self, "_route_saved_state", None) or {}
            vis_busy = bool(saved.get("_busy"))
            vis_plan = bool(saved.get("_plan_running"))
            vis_plan_chat = saved.get("_plan_chat_id") or ""
        if vis_busy and cur:
            ids.append(cur)
        if vis_plan and vis_plan_chat and vis_plan_chat not in ids:
            ids.append(vis_plan_chat)
        for cid, sess in self._bg.items():
            st = sess["state"]
            if st.get("_busy") and cid not in ids:
                ids.append(cid)
            pc = st.get("_plan_chat_id") or ""
            if st.get("_plan_running") and pc and pc not in ids:
                ids.append(pc)
        for cid in self._analysis_chats.values():
            if cid and cid not in ids and cid not in self._deleted_ids:
                ids.append(cid)
        return ids

    busyChatIds = Property("QVariantList", _get_busy_chat_ids, notify=busyChatIdsChanged)

    def _emit_busy_chats(self):
        ids = self._get_busy_chat_ids()
        if ids != getattr(self, "_last_busy_chat_ids", None):
            self._last_busy_chat_ids = ids
            self.busyChatIdsChanged.emit()

    def _get_stop_anchor(self):
        """Row of the latest user message (text or attachment): the small Stop button sits under it while busy."""
        for i in range(len(self.msgs.items) - 1, -1, -1):
            if self.msgs.items[i].get("msgRole") == "user":
                return i
        return -1
    stopAnchor = Property(int, _get_stop_anchor, notify=busyChanged)

    def _get_waiting(self): return self._waiting
    waiting = Property(bool, _get_waiting, notify=waitingChanged)

    def _get_think(self): return self._think
    def _set_think(self, v):
        if bool(v) != self._think:
            self._think = bool(v)
            self.thinkEnabledChanged.emit()
            self._save_settings()
    thinkEnabled = Property(bool, _get_think, _set_think, notify=thinkEnabledChanged)

    def _get_tr(self): return self._plugins.enabled("voice")
    def _set_tr(self, v):
        self.setPluginEnabled("voice", bool(v))
    transcribeEnabled = Property(bool, _get_tr, _set_tr, notify=transcribeChanged)

    # ---------- close to system tray ----------
    closeToTrayChanged = Signal()
    trayAvailableChanged = Signal()
    showWindowRequested = Signal()

    def _get_ctt(self): return bool(self._close_to_tray)
    def _set_ctt(self, v):
        v = bool(v)
        if v != self._close_to_tray:
            self._close_to_tray = v
            self.closeToTrayChanged.emit()
            self._save_settings()
            self._sync_tray()
            if not v and self._window is not None and not self._window.isVisible():
                self.showWindow()
    closeToTray = Property(bool, _get_ctt, _set_ctt, notify=closeToTrayChanged)

    def _get_tray_avail(self): return bool(self._tray_available)
    trayAvailable = Property(bool, _get_tray_avail, notify=trayAvailableChanged)

    def _get_quitting(self): return bool(self._quitting)
    quitting = Property(bool, _get_quitting)

    def should_minimize_to_tray(self):
        return should_minimize_to_tray(self._close_to_tray, self._tray_available, self._quitting)

    @Slot(result=bool)
    def minimizeToTrayOnClose(self):
        return self.should_minimize_to_tray()

    def _sync_tray(self):
        if self._tray is not None:
            try:
                self._tray.setVisible(bool(self._close_to_tray))
            except RuntimeError:
                pass

    @Slot()
    def showWindow(self):
        w = self._window
        if w is None:
            return
        if w.visibility() == w.Visibility.Minimized or not w.isVisible():
            w.showNormal()
        else:
            w.show()
        w.raise_()
        w.requestActivate()

    @Slot()
    def toggleWindowFromTray(self):
        w = self._window
        if w is None:
            return
        if not w.isVisible() or w.visibility() == w.Visibility.Minimized:
            self.showWindow()
        elif w.isActive():
            w.hide()
        else:
            self.showWindow()

    @Slot()
    def _stop_all_chats(self):
        """App quit: stop the displayed chat's task and every background chat's task."""
        try:
            self._stop_current()
        except Exception:
            pass
        for cid in list(self._bg):
            if cid in self._bg:
                try:
                    with self._route_to(cid):
                        self._stop_current()
                except Exception:
                    pass

    def quitApp(self):
        self._quitting = True
        if self._tray is not None:
            try:
                self._tray.hide()
            except RuntimeError:
                pass
        app = QGuiApplication.instance()
        if app is not None:
            app.quit()

    def _get_ac(self): return self._app_control
    def _set_ac(self, v):
        if bool(v) != self._app_control:
            self._app_control = bool(v)
            self.appControlChanged.emit()
            self._save_settings()
    appControlEnabled = Property(bool, _get_ac, _set_ac, notify=appControlChanged)

    def _get_wr(self): return bool(aa.whisper_status()["ready"])
    whisperReady = Property(bool, _get_wr, notify=transcribeChanged)

    def _get_pr(self): return self._plan_running
    planRunning = Property(bool, _get_pr, notify=planRunningChanged)

    def _get_chats(self): return self._chats
    chats = Property("QVariantList", _get_chats, notify=chatsChanged)

    def _get_sidebar(self):
        if self._sidebar:
            return self._sidebar
        if self._chats:
            return self._build_sidebar(self._chats)
        return []
    sidebarRows = Property("QVariantList", _get_sidebar, notify=chatsChanged)

    def _get_has_projects(self):
        return any(c.get("projectPath") for c in self._chats)
    hasProjects = Property(bool, _get_has_projects, notify=chatsChanged)

    def _build_sidebar(self, chats):
        """Flat chat list unless at least one project exists; then Projects / Chats sections."""
        archived = [c for c in chats if c.get("archived")]
        active = [c for c in chats if not c.get("archived")]
        projects = {}
        plain = []
        for c in active:
            path = c.get("projectPath") or ""
            if path:
                projects.setdefault(path, []).append(c)
            else:
                plain.append(c)
        if not projects:
            rows = [dict(c, rowType="chat", nested=False) for c in active]
            return self._append_archived(rows, archived)
        rows = [{"rowType": "section", "title": "Projects", "id": "section-projects"}]
        ordered = sorted(projects.items(), key=lambda kv: max(x.get("updated", 0) for x in kv[1]), reverse=True)
        for path, items in ordered:
            items = sorted(items, key=lambda x: x.get("updated", 0), reverse=True)
            expanded = path not in self._collapsed_projects
            name = items[0].get("projectName") or Path(path).name
            rows.append({
                "rowType": "project",
                "id": "project:" + path,
                "title": name,
                "projectPath": path,
                "projectName": name,
                "expanded": expanded,
                "tint": _project_tint(path),
                "chatCount": len(items),
            })
            if expanded:
                for c in items:
                    rows.append(dict(c, rowType="chat", nested=True))
        rows.append({"rowType": "section", "title": "Chats", "id": "section-chats"})
        for c in plain:
            rows.append(dict(c, rowType="chat", nested=False))
        return self._append_archived(rows, archived)

    def _append_archived(self, rows, archived):
        if not archived:
            return rows
        expanded = bool(getattr(self, "_archived_expanded", False))
        rows.append({
            "rowType": "archived-section",
            "id": "section-archived",
            "title": "Archived",
            "expanded": expanded,
            "chatCount": len(archived),
        })
        if expanded:
            for c in archived:
                rows.append(dict(c, rowType="chat", nested=False, archived=True))
        return rows

    @Slot(str)
    def toggleProject(self, path):
        if not path:
            return
        if path in self._collapsed_projects:
            self._collapsed_projects.discard(path)
        else:
            self._collapsed_projects.add(path)
        self._sidebar = self._build_sidebar(self._chats)
        self.chatsChanged.emit()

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

    @Slot()
    def restartAndApply(self):
        """Save ui_scale and relaunch this process so QT_SCALE_FACTOR takes effect."""
        self._save_settings()
        test_flags = ("--test-qml", "--test-thinking", "--test-image", "--test-audio", "--test-dsp")
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or any(a in sys.argv for a in test_flags):
            return
        exe = sys.executable
        argv0 = os.path.abspath(sys.argv[0]) if sys.argv else ""
        if argv0 and (os.path.abspath(exe) == argv0 or os.path.basename(exe) == os.path.basename(sys.argv[0])):
            args = sys.argv[1:]
        else:
            args = list(sys.argv)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("QT_SCALE_FACTOR", str(self._ui_scale))
        env.insert(ext.RESTART_KEY, ext.restart_payload())
        proc = QProcess()
        proc.setProgram(exe)
        proc.setArguments(args)
        proc.setWorkingDirectory(os.getcwd())
        proc.setProcessEnvironment(env)
        if not proc.startDetached():
            self.errorOccurred.emit("Could not restart the application.")
            return
        app = QGuiApplication.instance()
        if app is not None:
            QTimer.singleShot(0, app.quit)

    def _get_image_model(self): return self._image_model
    def _set_image_model(self, v):
        v = v if v in ig.MODELS else "flux-schnell"
        if v != self._image_model:
            prev_default = ig.model_info(self._image_model)["default_steps"]
            self._image_model = v
            if self._image_steps == prev_default:
                self._image_steps = ig.model_info(v)["default_steps"]
            self.imageGenChanged.emit()
            self._save_settings()
    imageModel = Property(str, _get_image_model, _set_image_model, notify=imageGenChanged)

    def _get_image_size(self): return self._image_size
    def _set_image_size(self, v):
        v = str(v or "1024")
        if v not in ig.SIZE_PRESETS:
            w, h = ig.parse_size(v)
            v = f"{w}x{h}" if w != h else str(w)
            if v not in ig.SIZE_PRESETS:
                ig.SIZE_PRESETS  # keep custom as 1024 fallback
                v = "1024" if v not in ("512", "768", "1024", "1024x768", "768x1024") else v
        if v != self._image_size:
            self._image_size = v
            self.imageGenChanged.emit()
            self._save_settings()
    imageSize = Property(str, _get_image_size, _set_image_size, notify=imageGenChanged)

    def _get_image_steps(self): return int(self._image_steps)
    def _set_image_steps(self, v):
        v = max(1, min(int(v), 60))
        if v != self._image_steps:
            self._image_steps = v
            self.imageGenChanged.emit()
            self._save_settings()
    imageSteps = Property(int, _get_image_steps, _set_image_steps, notify=imageGenChanged)

    def _get_image_refine(self): return self._image_refine
    def _set_image_refine(self, v):
        if bool(v) != self._image_refine:
            self._image_refine = bool(v)
            self.imageGenChanged.emit()
            self._save_settings()
    imageRefine = Property(bool, _get_image_refine, _set_image_refine, notify=imageGenChanged)

    def _get_comfy_online(self): return self._comfy_online
    comfyOnline = Property(bool, _get_comfy_online, notify=imageGenChanged)

    def _get_image_model_ids(self): return list(ig.MODELS.keys())
    imageModelIds = Property("QVariantList", _get_image_model_ids, constant=True)

    def _get_image_model_labels(self): return [m["label"] for m in ig.MODELS.values()]
    imageModelLabels = Property("QVariantList", _get_image_model_labels, constant=True)

    def _get_image_size_presets(self): return list(ig.SIZE_PRESETS)
    imageSizePresets = Property("QVariantList", _get_image_size_presets, constant=True)

    def _get_embed_pref(self):
        return self._embed_pref or "Auto"
    def _set_embed_pref(self, v):
        v = str(v or "")
        if v in ("Auto", "None"):
            v = "" if v == "Auto" else "__none__"
        if v != self._embed_pref:
            self._embed_pref = v
            self.projectIndexChanged.emit()
            self._save_settings()
    embedModel = Property(str, _get_embed_pref, _set_embed_pref, notify=projectIndexChanged)

    def _get_embed_choices(self):
        names = pidx.ollama_models()
        embeds = []
        for n in names:
            base = n.split(":")[0]
            if "embed" in base or base in ("all-minilm",):
                embeds.append(n)
        return ["Auto"] + embeds
    embedModelChoices = Property("QVariantList", _get_embed_choices, notify=projectIndexChanged)

    def _get_index_status(self):
        proj = self._project_for_chat()
        if not proj.get("path"):
            return "No project attached"
        st = self._index_status or ""
        model = pidx.pick_embedding_model(self._embed_pref if self._embed_pref != "__none__" else "")
        if self._embed_pref == "__none__":
            model = ""
        bits = [proj.get("name") or ""]
        if st:
            bits.append(st)
        if "hybrid" not in st and "text-only" not in st:
            bits.append("hybrid" if model else "text-only")
        if model and model not in " · ".join(bits):
            bits.append(model)
        return " · ".join(b for b in bits if b)
    projectIndexStatus = Property(str, _get_index_status, notify=projectIndexChanged)

    @Slot()
    def rebuildProjectIndex(self):
        proj = self._project_for_chat()
        path = proj.get("path") or ""
        if not path or not os.path.isdir(path):
            self.errorOccurred.emit("No project folder is attached to this chat")
            return
        uid = ""
        uids = self._folder_card_uids(path)
        if uids:
            uid = uids[-1]
        self._index_status = "indexing"
        self.projectIndexChanged.emit()
        self._start_project_index(path, uid, rebuild=True)


    def _get_preview_user_menu(self):
        return self._preview_user_menu

    def _set_preview_user_menu(self, v):
        v = bool(v)
        if v != self._preview_user_menu:
            self._preview_user_menu = v
            self.previewUserMenuChanged.emit()

    previewUserMenu = Property(bool, _get_preview_user_menu, _set_preview_user_menu, notify=previewUserMenuChanged)

    editingMessageIndexChanged = Signal()
    editEnhanceChanged = Signal()
    editEnhanceFinished = Signal(bool, str, str)  # ok, text, error (inline message editor)
    previewUserEditChanged = Signal()

    def _get_editing_index(self):
        return self._editing_index

    def _set_editing_index(self, i):
        i = int(i)
        if i != self._editing_index:
            self._editing_index = i
            if i < 0:
                self.cancelEditEnhance()
            self.editingMessageIndexChanged.emit()

    editingMessageIndex = Property(int, _get_editing_index, notify=editingMessageIndexChanged)

    def _get_preview_user_edit(self):
        return self._preview_user_edit

    previewUserEdit = Property(bool, _get_preview_user_edit, notify=previewUserEditChanged)

    @staticmethod
    def _is_editable_user_message(m):
        return m.get("msgRole") == "user" and (m.get("kind") or "text") == "text"

    def _has_following_attachments(self, row):
        items = self.msgs.items
        nxt = row + 1
        if nxt >= len(items):
            return False
        return (items[nxt].get("kind") or "text") in ("file", "audio", "folder", "image")

    @Slot(int, result=bool)
    def messageHasAttachments(self, row):
        items = self.msgs.items
        if row < 0 or row >= len(items):
            return False
        return self._has_following_attachments(row)

    @Slot(int, result=bool)
    def beginEditMessage(self, row):
        """Put the user message at row into inline edit mode (only one at a time)."""
        items = self.msgs.items
        if self._busy or row < 0 or row >= len(items) or not self._is_editable_user_message(items[row]):
            return False
        self._set_editing_index(row)
        return True

    @Slot()
    def cancelEditMessage(self):
        self._set_editing_index(-1)

    # ---------- inline editor: enhance the edited text ----------
    def _get_edit_enhancing(self):
        return bool(self._edit_enhancing)
    editEnhancing = Property(bool, _get_edit_enhancing, notify=editEnhanceChanged)

    @Slot(str)
    def enhanceEditPrompt(self, text):
        """Enhance the text in the inline message editor; result goes to editEnhanceFinished, not the composer."""
        draft = text or ""
        if self._edit_enhancing or not draft.strip() or self._editing_index < 0:
            return
        self._edit_enhance_token += 1
        token = self._edit_enhance_token
        cancel = threading.Event()
        self._edit_enhance_cancel = cancel
        self._edit_enhancing = True
        self.editEnhanceChanged.emit()
        model = self._current_model
        w = self.worker

        def job():
            try:
                out = pe.enhance(draft, model, cancel=cancel)
                w.editEnhanceDone.emit(token, True, out, "")
            except pe.EnhanceCancelled:
                w.editEnhanceDone.emit(token, False, "", "cancelled")
            except Exception as e:
                w.editEnhanceDone.emit(token, False, "", str(e) or e.__class__.__name__)
        threading.Thread(target=job, daemon=True, name="enhance-edit-prompt").start()

    @Slot()
    def cancelEditEnhance(self):
        if not self._edit_enhancing:
            return
        if self._edit_enhance_cancel is not None:
            self._edit_enhance_cancel.set()
        # Close only the inline editor's request; composer enhancements in any chat keep running.
        pe.abort_active(self._edit_enhance_cancel)
        self._edit_enhance_token += 1
        self._edit_enhancing = False
        self._edit_enhance_cancel = None
        self.editEnhanceChanged.emit()
        self.editEnhanceFinished.emit(False, "", "")

    def _on_edit_enhance_done(self, token, ok, text, err):
        if token != self._edit_enhance_token or not self._edit_enhancing:
            return
        self._edit_enhancing = False
        self._edit_enhance_cancel = None
        self.editEnhanceChanged.emit()
        if self._editing_index < 0 or err == "cancelled":
            self.editEnhanceFinished.emit(False, "", "")
        else:
            self.editEnhanceFinished.emit(bool(ok), text if ok else "", "" if ok else (err or "Could not enhance the prompt"))

    @Slot(int, str, result=bool)
    def editAndResendMessage(self, row, new_text):
        """Replace a user message's text, drop everything after it (keeping its attachments) and resend."""
        items = list(self.msgs.items)
        text = (new_text or "").strip()
        if self._busy or row < 0 or row >= len(items) or not self._is_editable_user_message(items[row]):
            return False
        if not text and not self._has_following_attachments(row):
            return False
        self._set_editing_index(-1)
        edited = dict(items[row])
        edited["msgText"] = text
        items[row] = edited
        # keep through this user message and attachment cards immediately after it (same as retryFromUser)
        end = row + 1
        while end < len(items):
            kind = items[end].get("kind") or "text"
            if kind in ("file", "audio", "folder", "image"):
                end += 1
                continue
            break
        self.msgs.reset(items[:end])
        if text and self._maybe_translate_turn(text):
            self._persist()
            return True
        if text and self._maybe_video_turn(text):
            self._persist()
            return True
        if self._maybe_stems_turn(text):
            self._persist()
            return True
        if text and self._maybe_music_turn(text):
            self._persist()
            return True
        self._launch_from_history()
        self._persist()
        return True

    # ---------- info column ----------
    def _get_info_open(self): return self._info_panel_open
    def _set_info_open(self, v):
        v = bool(v)
        if v != self._info_panel_open:
            self._info_panel_open = v
            self.infoPanelOpenChanged.emit()
            self._save_settings()
    infoPanelOpen = Property(bool, _get_info_open, _set_info_open, notify=infoPanelOpenChanged)

    @Slot(bool)
    def setInfoActive(self, active):
        """The info column asks for live data only while it is on screen."""
        active = bool(active)
        if active == self._info_active:
            return
        self._info_active = active
        if active:
            self._poll_info()
            self.info_timer.start()
        else:
            self.info_timer.stop()

    def _on_msgs_changed_for_info(self, *args):
        # A newly appended skill card ends a manual "show the chat model" override.
        if (self._top_model_chat_override and len(args) >= 3
                and isinstance(args[1], int) and isinstance(args[2], int)):
            try:
                first, last = int(args[1]), int(args[2])
                items = self.msgs._view_items
                for i in range(first, min(last, len(items) - 1) + 1):
                    if self._skill_model_of(items[i]) is not None:
                        self._top_model_chat_override = False
                        break
            except Exception:
                pass
        self.infoChanged.emit()

    def _translator_model(self):
        try:
            tr = self._plugins.get("translator")
            if hasattr(tr, "translation_model"):
                return tr.translation_model() or self._current_model
        except Exception:
            pass
        return self._current_model

    def _skill_model_of(self, m):
        """Describe the skill model behind a message, or None for ordinary chat turns."""
        if m.get("msgRole") != "assistant":
            return None
        kind = m.get("kind") or "text"
        card = m.get("card") or {}
        if kind == "stems":
            mid = card.get("model") or sg.DEFAULT_MODEL
            label = (sg.MODELS.get(mid) or {}).get("label") or mid
            running = card.get("state") in ("separating", "generating", "mixing", "queued", "starting", "downloading", "exporting")
            return {"skill": "stems", "model": label, "note": "Stems  ·  Stem Fission", "running": running}
        if kind in ("video", "music", "image"):
            label = card.get("label") or m.get("modelName") or ""
            mod = {"video": vg, "music": mg, "image": ig}[kind]
            mid = card.get("model") or ""
            if not label and mid:
                label = mod.model_info(mid).get("label", mid)
            bits = [{"video": "Video", "music": "Music", "image": "Image"}[kind]]
            bits.append("ffmpeg" if str(label).startswith("ffmpeg") else "ComfyUI")
            size = 0
            if hasattr(mod, "model_size") and mid in getattr(mod, "MODELS", {}):
                try:
                    size = int(mod.model_size(mid) or 0)
                except Exception:
                    size = 0
            if size > 0:
                bits.append(f"{size / 1073741824:.1f} GB")
            running = card.get("state") in ("generating", "queued", "starting")
            return {"skill": kind, "model": label or bits[0], "note": "  ·  ".join(bits),
                    "running": running}
        stats = str(m.get("stats") or "")
        if m.get("modelName") == "Translator" or stats.startswith("Translator"):
            model = ""
            parts = [x.strip() for x in stats.split("·")]
            if len(parts) >= 2 and parts[0] == "Translator":
                model = parts[1]
            model = model or self._translator_model()
            return {"skill": "translator", "model": model, "note": "Translator  ·  Ollama",
                    "running": bool(m.get("streaming"))}
        return None

    def _top_model_skill(self):
        """Skill whose model the top MODEL card should show for the visible chat, or None."""
        items = self.msgs._view_items
        # 1. A skill job running in the visible chat wins.
        for m in reversed(items):
            info = self._skill_model_of(m)
            if info is not None and info["running"]:
                return info
        if self._top_model_chat_override:
            return None
        # 2. Otherwise the latest assistant turn decides (attachments and the
        #    user's own prompts are skipped).
        for m in reversed(items):
            if m.get("msgRole") != "assistant":
                continue
            return self._skill_model_of(m)
        return None

    def _get_info(self):
        m = self._show_cache.get(self._current_model, {})
        ps = self._ps if self._ps.get("name") == self._current_model else {}
        used = int(self._usage.get("prompt", 0)) + int(self._usage.get("eval", 0))
        total = int(ps.get("context") or 0)
        g = self._gpu
        skill = self._top_model_skill()
        if skill is not None:
            return {
                "model": skill["model"],
                "quant": "", "params": "", "family": "",
                "contextLength": 0, "capabilities": [], "diskBytes": 0,
                "loaded": False,
                "skill": skill["skill"], "skillNote": skill["note"],
                "skillRunning": bool(skill["running"]),
                "chatModel": self._current_model or "",
                "ctxUsed": used, "ctxTotal": total,
                "gpuUsed": int(g.get("used", 0)), "gpuTotal": int(g.get("total", 0)),
                "gpuName": g.get("name", ""), "gpuSource": g.get("source", ""),
                "ollamaVram": int(ps.get("vram") or 0), "ollamaSize": int(ps.get("size") or 0),
                "speed": float(self._usage.get("speed", 0.0)),
                "speedHist": list(self._speed_hist),
            }
        return {
            "model": self._current_model or "",
            "skill": "", "skillNote": "", "skillRunning": False,
            "chatModel": self._current_model or "",
            "quant": m.get("quant", ""),
            "params": m.get("params", ""),
            "family": m.get("family", ""),
            "contextLength": int(m.get("contextLength", 0) or 0),
            "capabilities": list(m.get("capabilities", []) or []),
            "diskBytes": int(m.get("size", 0) or 0),
            "loaded": bool(ps),
            "ctxUsed": used,
            "ctxTotal": total,
            "gpuUsed": int(g.get("used", 0)),
            "gpuTotal": int(g.get("total", 0)),
            "gpuName": g.get("name", ""),
            "gpuSource": g.get("source", ""),
            "ollamaVram": int(ps.get("vram") or 0),
            "ollamaSize": int(ps.get("size") or 0),
            "speed": float(self._usage.get("speed", 0.0)),
            "speedHist": list(self._speed_hist),
        }
    info = Property("QVariantMap", _get_info, notify=infoChanged)

    def _poll_info(self):
        if not self._info_active:
            return
        model = self._current_model
        def ps_done(r):
            ok = r.error() == QNetworkReply.NetworkError.NoError
            ps = {}
            if ok:
                try:
                    for e in json.loads(bytes(r.readAll()).decode()).get("models", []):
                        if e.get("name") == model or e.get("model") == model:
                            ps = {"name": model, "size": e.get("size", 0), "vram": e.get("size_vram", 0),
                                  "context": e.get("context_length", 0)}
                            break
                except Exception:
                    pass
            if ps != self._ps:
                self._ps = ps
                self.infoChanged.emit()
        self._get("/api/ps", ps_done, 2500)
        if model and model not in self._show_cache and model not in self._show_pending:
            self._show_pending.add(model)
            req = QNetworkRequest(QUrl(OLLAMA + "/api/show"))
            req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
            req.setTransferTimeout(4000)
            rr = self.nam.post(req, QByteArray(json.dumps({"model": model}).encode()))
            def show_done(r=rr, model=model):
                self._show_pending.discard(model)
                try:
                    if r.error() == QNetworkReply.NetworkError.NoError:
                        d = json.loads(bytes(r.readAll()).decode())
                        det = d.get("details") or {}
                        mi = d.get("model_info") or {}
                        ctx_len = next((v for k, v in mi.items() if k.endswith(".context_length") and isinstance(v, int)), 0)
                        self._show_cache[model] = {"quant": det.get("quantization_level", ""),
                                                   "params": det.get("parameter_size", ""),
                                                   "family": det.get("family", ""),
                                                   "contextLength": ctx_len,
                                                   "capabilities": list(d.get("capabilities") or [])}
                        self._fill_model_size(model)
                        self.infoChanged.emit()
                except Exception:
                    pass
                r.deleteLater()
            rr.finished.connect(show_done)
        self._poll_gpu()

    def _fill_model_size(self, model):
        def done(r):
            try:
                for e in json.loads(bytes(r.readAll()).decode()).get("models", []):
                    if e.get("name") == model and model in self._show_cache:
                        self._show_cache[model]["size"] = e.get("size", 0)
                        self.infoChanged.emit()
            except Exception:
                pass
        self._get("/api/tags", done, 3000)

    def _poll_gpu(self):
        if self._gpu_proc is not None:
            return
        exe = shutil.which("nvidia-smi")
        if not exe:
            return
        p = QProcess(self)
        self._gpu_proc = p

        def finished(code=0, status=None):
            try:
                out = bytes(p.readAllStandardOutput()).decode(errors="replace").strip().splitlines()
                used, total, name = [x.strip() for x in out[0].split(",", 2)]
                g = {"used": int(float(used)) * 1024 * 1024, "total": int(float(total)) * 1024 * 1024,
                     "name": name.replace("NVIDIA GeForce ", "").replace(" Laptop GPU", ""), "source": "nvidia-smi"}
                if g != self._gpu:
                    self._gpu = g
                    self.infoChanged.emit()
            except Exception:
                pass
            finally:
                self._gpu_proc = None
                try:
                    p.deleteLater()
                except RuntimeError:
                    pass

        def failed(err):
            if err == QProcess.ProcessError.FailedToStart:
                self._gpu_proc = None
        p.finished.connect(finished)
        p.errorOccurred.connect(failed)
        p.start(exe, ["--query-gpu=memory.used,memory.total,name", "--format=csv,noheader,nounits"])

    def _note_usage(self, o):
        n, d = int(o.get("eval_count", 0) or 0), int(o.get("eval_duration", 0) or 0)
        pe = int(o.get("prompt_eval_count", 0) or 0)
        if not (n or pe):
            return
        speed = (n / (d / 1e9)) if n and d else 0.0
        self._usage = {"prompt": pe, "eval": n, "speed": speed}
        if self._route_cid:
            return  # background chat: keep its usage, leave the visible info panel alone
        if speed:
            self._speed_hist = (self._speed_hist + [round(speed, 1)])[-12:]
        self.infoChanged.emit()

    def _set_busy(self, b):
        if b != self._busy:
            self._busy = b
            if b and getattr(self, "_editing_index", -1) != -1 and not self._route_cid:
                self._set_editing_index(-1)
            if not self._route_cid:
                self.busyChanged.emit()
        if not self._route_cid:
            self._emit_busy_chats()

    def _set_waiting(self, b):
        if b != self._waiting:
            self._waiting = b
            if not self._route_cid:
                self.waitingChanged.emit()

    # ---------- settings / storage ----------
    def _load_settings(self):
        try:
            s = json.loads(SETTINGS.read_text())
            self._current_model = s.get("model", "")
            self._think = bool(s.get("think", True))
            self._transcribe = bool(s.get("transcribe", False))
            self._app_control = bool(s.get("app_control", True))
            if "ui_scale" in s:
                self._ui_scale = snap_ui_scale(s.get("ui_scale"))
            if s.get("image_model") in ig.MODELS:
                self._image_model = s["image_model"]
            if s.get("image_size"):
                self._image_size = str(s["image_size"])
            if "image_steps" in s:
                self._image_steps = max(1, min(int(s["image_steps"]), 60))
            self._image_refine = bool(s.get("image_refine", False))
            self._embed_pref = str(s.get("embed_model") or "")
            self._info_panel_open = bool(s.get("info_panel", True))
            self._close_to_tray = bool(s.get("close_to_tray", True))
            saved = s.get("plugins")
            if not isinstance(saved, dict):
                saved = {"voice": {"enabled": bool(s.get("transcribe", False))}}  # migrate the old Speech switch
            self._plugins = plug.PluginManager(self, saved)
        except Exception:
            pass

    def _save_settings(self):
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            try:
                cur = json.loads(SETTINGS.read_text())
                if not isinstance(cur, dict):
                    cur = {}
            except Exception:
                cur = {}
            cur.update({"model": self._current_model, "think": self._think,
                        "transcribe": self._plugins.enabled("voice"),
                        "app_control": self._app_control,
                        "ui_scale": self._ui_scale,
                        "image_model": self._image_model,
                        "image_size": self._image_size,
                        "image_steps": self._image_steps,
                        "image_refine": self._image_refine,
                        "embed_model": self._embed_pref,
                        "info_panel": self._info_panel_open,
                        "close_to_tray": self._close_to_tray,
                        "plugins": self._plugins.to_state()})
            tmp = SETTINGS.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(cur, indent=2))
            os.replace(tmp, SETTINGS)
        except Exception:
            pass

    def _dialog_manager(self):
        manager = getattr(self, "_dialogs", None)
        if manager is None:
            manager = dialog_dirs.DialogManager(lambda: SETTINGS, self)
            self._dialogs = manager
        return manager

    @Slot("QVariant", str, str)
    def openRememberedDialog(self, dialog, purpose, suggested):
        self._dialog_manager().open(dialog, purpose, suggested)

    @Slot("QVariant", "QVariant", bool)
    def finishFallbackDialog(self, dialog, urls, accepted):
        self._dialog_manager().fallback_finished(dialog, urls, accepted)

    def _load_index(self):
        chats = []
        for f in CHATS.glob("*.json"):
            try:
                c = json.loads(f.read_text())
                if c.get("id") in self._deleted_ids:
                    continue  # deleted, or staged for deletion (Undo pending)
                proj = _chat_project(c)
                chats.append({"id": c["id"], "title": c.get("title") or "Untitled",
                              "updated": c.get("updated", 0),
                              "when": format_when(c.get("updated", 0)),
                              "projectPath": proj.get("path", ""),
                              "projectName": proj.get("name", ""),
                              "hasFiles": _chat_has_files(c),
                              "archived": bool(c.get("archived", False))})
            except Exception:
                continue
        chats.sort(key=lambda c: c["updated"], reverse=True)
        self._chats = chats
        self._sidebar = self._build_sidebar(chats)
        self.chatsChanged.emit()

    def _persist(self):
        if not self._chat:
            return
        if self._chat.get("id") in self._deleted_ids:
            return
        msgs = []
        for m in self.msgs.items:
            if m.get("streaming"):
                continue
            d = {"role": m["msgRole"], "content": m.get("msgText", ""),
                 "thinking": m.get("thinking", ""), "error": m.get("errorText", ""),
                 "model": m.get("modelName", ""), "stats": m.get("stats", "")}
            for k in ("kind", "card", "plan", "uid", "toolLog", "usage"):
                if m.get(k):
                    d[k] = m[k]
            msgs.append(d)
        self._chat["messages"] = msgs
        self._chat["updated"] = time.time()
        topic_start = None
        if not self._chat.get("title"):
            first = self._topic_source(msgs)
            t = " ".join(first.split())
            self._chat["title"] = (t[:48] + "…") if len(t) > 48 else t
            if self._chat["title"]:
                topic_start = (self._chat["id"], first, self._chat["title"])
        path = CHATS / f"{self._chat['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._chat, ensure_ascii=False, indent=1))
        tmp.replace(path)
        self._load_index()
        if topic_start is not None:
            self._maybe_start_topic(*topic_start)

    @staticmethod
    def _topic_source(msgs):
        """Text the fallback title and the auto topic are based on: first user text, else attachment name."""
        first = next((m["content"] for m in msgs if m["role"] == "user" and m["content"]), "")
        if first:
            return first
        first = next(("🎵 " + m["card"].get("file", "") for m in msgs
                      if m.get("kind") == "audio" and (m.get("card") or {}).get("file")), "")
        if first:
            return first
        for m in msgs:
            card = m.get("card") or {}
            if m.get("kind") == "file" and card.get("file"):
                return card["file"]
            if m.get("kind") == "folder" and card.get("folder"):
                return card["folder"]
        return ""

    @staticmethod
    def _topic_generation_enabled():
        if os.environ.get("AIGUI_NO_CHAT_TOPIC") == "1":
            return False
        # Unit tests stay offline unless a test opts in and mocks the generator.
        if os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("AIGUI_TEST_CHAT_TOPIC") != "1":
            return False
        return True

    def _maybe_start_topic(self, cid, source, fallback):
        """First request of a chat: ask local Ollama for a short topic in the background."""
        if not cid or cid in self._deleted_ids or not self._topic_generation_enabled():
            return
        if cid in self._topic_pending:
            return
        self._topic_pending[cid] = fallback
        model = ct.pick_model(self._current_model, list(self._models or []))
        w = self.worker

        def job():
            topic = ""
            try:
                topic = ct.generate(source, model)
            except Exception:
                topic = ""
            try:
                w.topicDone.emit(cid, topic or "")
            except RuntimeError:
                pass  # shutting down
        threading.Thread(target=job, daemon=True, name="chat-topic").start()

    def _live_chat_dict(self, cid):
        if self._chat and self._chat.get("id") == cid:
            return self._chat
        sess = self._bg.get(cid)
        if sess is not None:
            return sess.get("chat")
        return None

    def _on_topic_done(self, cid, topic):
        fallback = self._topic_pending.pop(cid, None)
        topic = (topic or "").strip()
        if fallback is None or not topic:
            return
        if cid in self._deleted_ids:
            return  # deleted, or staged for deletion (Undo pending)
        path = CHATS / f"{cid}.json"
        try:
            data = json.loads(path.read_text())
        except Exception:
            return  # chat file is gone
        live = self._live_chat_dict(cid)
        current = (live.get("title") if live is not None else data.get("title")) or ""
        if current != fallback:
            return  # renamed (or otherwise changed) while the topic was generated
        if live is not None:
            live["title"] = topic
        data["title"] = topic
        try:
            tmp = path.with_suffix(".topic.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
            tmp.replace(path)
        except Exception:
            return
        self._load_index()

    # ---------- ollama ----------
    def _get(self, path, cb, timeout=4000):
        req = QNetworkRequest(QUrl(OLLAMA + path))
        req.setTransferTimeout(timeout)
        r = self.nam.get(req)
        r.finished.connect(lambda r=r: (cb(r), r.deleteLater()))

    @Slot()
    def checkStatus(self):
        threading.Thread(target=self._poll_comfy, daemon=True, name="comfy-ping").start()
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
    def refreshPluginModels(self):
        """Re-read /api/tags so skill settings dropdowns list the currently installed models."""
        def done(r):
            if r.error() != QNetworkReply.NetworkError.NoError:
                return
            try:
                models = json.loads(bytes(r.readAll()).decode()).get("models", [])
            except Exception:
                return
            self._ollama_model_caps = {(m.get("name") or m.get("model") or ""): list(m.get("capabilities") or [])
                                       for m in models if isinstance(m, dict)}
            names = sorted(n for n in self._ollama_model_caps if n)
            if names:
                self._models = names
                self.modelsChanged.emit()
            self.pluginsChanged.emit()
        self._get("/api/tags", done)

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
        staged = self._has_staged_here()
        if self._busy or (not text and not staged):
            return
        if text.startswith("/image"):
            prompt = text[6:].strip()
            if not prompt:
                self.errorOccurred.emit("Usage: /image <prompt>")
                return
            self._commit_staged_attachments()
            self.generateImage(prompt)
            return
        if not text:
            # Attachments only: put them into the chat dialog (folders start indexing there).
            self._commit_staged_attachments()
            return
        if not self._current_model and self._status == "online":
            self.errorOccurred.emit("No model selected. Is Ollama running?")
            return
        if not self._chat:
            self._chat = {"id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
                          "title": "", "created": time.time(), "messages": []}
            self._adopt_new_chat_composer_state(self._chat["id"])
            self.currentChatIdChanged.emit()
        self._ensure_chat()
        # Staged composer attachments join the chat right before this message, so the
        # sent turn shows their cards and skills see them as this turn's attachments.
        self._commit_staged_attachments()
        self.msgs.append({"msgRole": "user", "msgText": text, "segments": [], "isNew": True})
        if self._maybe_translate_turn(text):
            return
        if self._maybe_video_turn(text):
            return
        if self._maybe_stems_turn(text):
            return
        if self._maybe_music_turn(text):
            return
        self._launch_from_history()

    def _ensure_chat(self):
        if not self._chat:
            self._chat = {"id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
                          "title": "", "created": time.time(), "messages": []}
            self._adopt_new_chat_composer_state(self._chat["id"])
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
            if kind == "file":
                c = m.get("card") or {}
                name = c.get("file") or ""
                fkind = c.get("fileKind") or "file"
                block = f'[Attached {fkind} file "{name}", path: {c.get("path", "")}]'
                if fkind == "text" and c.get("content"):
                    block += "\n" + c["content"]
                    if c.get("truncated"):
                        block += "\n[truncated]"
                media = vision.media_of(m)
                if media:
                    if media[0]["type"] == "image":
                        block += "\n[Actual attachment type: a single still image, not a video or moving footage.]"
                    else:
                        block += "\n[Actual attachment type: a video file.]"
                entry = {"role": "user", "content": block}
                if media:
                    entry[vision.FIELD] = media
                hist.append(entry)
                continue
            if kind == "folder":
                card = m.get("card") or {}
                name = card.get("folder") or ""
                path = card.get("path") or ""
                state = card.get("indexState") or ""
                n = card.get("indexedFiles") or card.get("count") or 0
                note = f'[Attached project folder "{name}", path: {path}'
                if state == "ready":
                    note += f", {n} files indexed"
                elif state == "indexing":
                    note += ", indexing"
                note += "]"
                hist.append({"role": "user", "content": note})
                continue
            if kind in ("video", "image", "music") and m.get("msgRole") == "assistant":
                c = m.get("card") or {}
                state = c.get("state") or ""
                p = c.get("originalPrompt") or c.get("prompt") or ""
                note = f"[Generated {kind} ({state or 'unknown'})"
                if c.get("modeLabel"):
                    note += f", {c['modeLabel']}"
                note += f": {p}"
                used = c.get("enhancedPrompt") or ""
                if used and used != p:
                    note += f" | prompt used: {used}"
                if state == "done" and c.get("path"):
                    note += f" | file: {c['path']}"
                note += "]"
                entry = {"role": "assistant", "content": note}
                media = vision.media_of(m)
                if media:
                    entry[vision.FIELD] = media
                hist.append(entry)
                continue
            if m["msgRole"] not in ("user", "assistant") or m.get("errorText"):
                continue
            content = m.get("msgText") or ""
            plan = m.get("plan") or {}
            if plan.get("steps"):
                st = {"proposed": "proposed, waiting for confirmation", "done": "executed", "failed": "failed",
                      "rejected": "rejected by the user", "running": "running"}.get(plan.get("state"), "")
                content = (content + f"\n\n[Processing plan: {st}]\n" + aplan.plan_summary(plan)).strip()
            media = vision.media_of(m) if kind in ("text", "image") and m["msgRole"] == "user" else []
            if content or media:
                entry = {"role": m["msgRole"], "content": content}
                if media:
                    entry[vision.FIELD] = media
                hist.append(entry)
        return hist, has_audio

    # ---------- background preparation: visual attachments and GPU memory ----------
    @staticmethod
    def _chat_preparation_enabled():
        if os.environ.get("AIGUI_CHAT_PREPARATION") == "1":
            return True
        if os.environ.get("AIGUI_CHAT_PREPARATION") == "0":
            return False
        if os.environ.get("PYTEST_CURRENT_TEST") or ig._running_under_tests():
            return False
        return True

    def _vision_cache(self):
        if Path(DATA) != Path(AIGUI_HOME) / "data":
            return Path(DATA) / "vision-cache"
        return Path(AIGUI_HOME) / "cache" / "ollama-kde" / "vision"

    def _vision_preferred(self):
        preferred = os.environ.get("AIGUI_VISION_FALLBACK_MODEL", "").strip()
        try:
            saved = json.loads(Path(SETTINGS).read_text(encoding="utf-8"))
            if isinstance(saved, dict) and saved.get("vision_fallback_model"):
                return saved["vision_fallback_model"]
        except (OSError, ValueError):
            pass
        return preferred or None

    def _chat_vram_allowed(self):
        """Don't unload models while another chat or a media job is using them."""
        if self._comfy_jobs_active():
            return False
        others = []
        for cid, sess in self._bg.items():
            if cid != self._route_cid:
                others.append(sess.get("state") or {})
        if self._route_cid:
            others.append(getattr(self, "_route_saved_state", None) or {})
        if self._analysis_chats:
            return False
        for st in others:
            if any(st.get(k) for k in ("_reply", "_chat_prep", "_translate_cancel", "_chat_wait_active", "_pending")):
                return False
        return True

    def _cancel_chat_prep(self):
        prep = getattr(self, "_chat_prep", None)
        if not prep:
            return False
        prep["cancel"].set()
        self._chat_prep = None
        getattr(self, "_chat_preps", {}).pop(prep["token"], None)
        return True

    def _begin_chat_prep(self, body):
        self._restart_silent = False
        self._body = dict(body)
        self._buf = b""
        self._aborted = False
        self._stream_done = False
        self._t0 = time.time()
        token = uuid.uuid4().hex
        cancel = threading.Event()
        cid = self._active_cid()
        prep = {"token": token, "cancel": cancel, "cid": cid}
        self._chat_prep = prep
        if not hasattr(self, "_chat_preps"):
            self._chat_preps = {}
        self._chat_preps[token] = cid
        self._set_busy(True)
        self._set_waiting(True)

        snapshot = json.loads(json.dumps(body))
        base, comfy = OLLAMA, ig.DEFAULT_URL
        cache = self._vision_cache()
        preferred = self._vision_preferred()
        manage = self._chat_vram_allowed()
        w = self.worker

        def job():
            result = {}
            try:
                with vision._prep_lock:
                    vision.check(cancel)
                    work = dict(snapshot)
                    initial = bool(work.pop("_prepare_chat", False))
                    model = work.get("model") or ""
                    media = vision.has_media(work.get("messages"))

                    def free(target):
                        if manage:
                            return vision.free_for_chat(target, base, comfy, cancel=cancel)
                        return []

                    direct = True
                    if media:
                        direct = "vision" in vision.capabilities(model, base)
                    if initial and direct:
                        free(model)
                    if media:
                        work = vision.prepare(work, base, cache=cache, preferred=preferred, cancel=cancel,
                                              free=(lambda target: free(target)) if manage else None)
                    if initial and not direct:
                        free(model)
                    vision.check(cancel)
                    result = {"body": work}
            except vision.Cancelled:
                result = {"cancelled": True}
            except vision.Offline as e:
                result = {"offline": str(e)}
            except Exception as e:
                result = {"error": str(e) or e.__class__.__name__}
            try:
                w.chatPrepared.emit(token, result)
            except RuntimeError:
                pass

        threading.Thread(target=job, daemon=True, name="chat-prepare").start()

    def _on_chat_prepared(self, token, result):
        cid = getattr(self, "_chat_preps", {}).pop(token, None)
        if cid is None or cid in self._deleted_ids:
            return
        if cid != self._active_cid() and cid not in self._bg:
            return
        with self._route_to(cid if cid in self._bg else ""):
            prep = getattr(self, "_chat_prep", None)
            if not prep or prep["token"] != token:
                return
            self._chat_prep = None
            if result.get("cancelled") or prep["cancel"].is_set():
                return
            if "body" in result:
                work = result["body"]
                self._turn_messages = list(work.get("messages") or [])
                if self.msgs.items and self.msgs.items[-1].get("msgRole") == "assistant" \
                        and (self.msgs.items[-1].get("msgText") or "").startswith("Waiting for connection to Ollama"):
                    self.msgs.update_last(msgText="", segments=[])
                self._start(work)
            elif result.get("offline"):
                self._wait_then_resume_chat()
            else:
                err = result.get("error") or "Could not prepare the chat request"
                if self.msgs.items:
                    self.msgs.update_last(streaming=False, errorText=err)
                self._set_waiting(False)
                self._set_busy(False)
                if not self._tasks_closing:
                    self._task_drop(f"chat-{self._active_cid()}")
                self._persist()
                self.errorOccurred.emit(err)
                self.replyFinished.emit("", err)

    def _start(self, body):
        self._cancel_chat_prep()
        if body.get("_prepare_chat") or vision.has_media(body.get("messages")):
            if self._chat_preparation_enabled():
                self._begin_chat_prep(body)
                return
            body = dict(body)
            body.pop("_prepare_chat", None)
            body["messages"] = [{k: v for k, v in m.items() if k != vision.FIELD}
                                for m in body.get("messages") or []]
        self._restart_silent = False
        self._body = body
        self._buf, self._content, self._thinking, self._err = b"", "", "", ""
        self._aborted, self._t0 = False, time.time()
        self._stream_done = False
        self._stats = ""
        self._tool_calls = []
        req = QNetworkRequest(QUrl(OLLAMA + "/api/chat"))
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        r = self.nam.post(req, QByteArray(json.dumps(body).encode()))
        r.readyRead.connect(self._on_ready)
        r.finished.connect(self._on_finished)
        self._reply = r
        self._reply_chat[id(r)] = (r, self._active_cid())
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
                self._stream_done = True
                n, d = o.get("eval_count", 0), o.get("eval_duration", 0)
                if n and d:
                    self._stats = f"{n} tokens · {n / (d / 1e9):.1f} tok/s"
                self._note_usage(o)
        return delta

    def _reply_route(self, r):
        ent = self._reply_chat.get(id(r))
        if ent is None or ent[0] is not r:
            return ""
        return ent[1]

    def _pulse_stream_tokens(self, before):
        """Tell the sidebar that response tokens (content or thinking) arrived for the active chat."""
        added = (len(self._content) - before[0]) + (len(self._thinking) - before[1])
        if added > 0:
            cid = self._active_cid()
            if cid:
                self.chatTokenPulse.emit(cid, int(added))

    def _on_ready(self):
        r = self.sender()
        cid = self._reply_route(r)
        if cid and cid in self._deleted_ids:
            return
        with self._route_to(cid if cid in self._bg else ""):
            self._on_ready_here(r)

    def _on_ready_here(self, r):
        if r is not self._reply:
            return
        self._buf += bytes(r.readAll())
        before = (len(self._content), len(self._thinking))
        delta = self._parse_lines()
        self._pulse_stream_tokens(before)
        if self._content or self._thinking:
            self._set_waiting(False)
            if not self.render_timer.isActive():
                self.render_timer.start()
        if delta:
            self.streamUpdated.emit(delta)

    def _render(self):
        th, ans = split_think(self._content)
        thinking = (self._thinking + ("\n" if self._thinking and th else "") + th).strip()
        if self._thinking_prefix:
            thinking = (self._thinking_prefix + ("\n" if thinking else "") + thinking).strip()
        if self._answer_prefix:
            ans = (self._answer_prefix + ("\n" if ans else "") + ans).strip()
        self.msgs.update_last(msgText=ans, thinking=thinking, segments=split_segments(ans))
        return ans

    def _project_system(self, proj, query, auto=False):
        name = proj.get("name") or Path(proj.get("path") or "").name
        path = proj.get("path") or ""
        parts = [
            f'You are a coding assistant for the attached project "{name}".',
            "You have read-only tools: search_code, read_file, list_dir, find_symbol, callers_of, grep.",
            "Use them to inspect the project before answering questions about the code.",
            "Do not invent files, symbols or behavior that the tools did not show.",
            "Answer in the user's language. Paths you mention must be relative to the project root.",
        ]
        try:
            idx = self._get_index(path)
            repo = idx.repo_map()
        except Exception:
            repo = ""
        if repo:
            parts.append("Repository map (important symbols):\n" + repo)
        if auto and query:
            try:
                idx = self._get_index(path)
                hits = idx.search(query, limit=5)
            except Exception:
                hits = []
            if hits:
                blocks = []
                for h in hits:
                    snippet = h.get("text") or ""
                    if len(snippet) > 1600:
                        snippet = snippet[:1600] + "\n…"
                    label = f"{h.get('rel')}:{h.get('start')}-{h.get('end')}"
                    blocks.append(f"### {label}\n{snippet}")
                parts.append("Relevant code retrieved for this question:\n" + "\n\n".join(blocks))
        return "\n\n".join(parts)

    def _append_tool_log(self, entries):
        if not self.msgs.items or not entries:
            return
        log = list(self.msgs.items[-1].get("toolLog") or [])
        log.extend(entries)
        self.msgs.update_last(toolLog=log)

    def _run_project_tool_calls(self, calls):
        proj = self._project_for_chat()
        path = proj.get("path") or ""
        if not path:
            return []
        idx = self._get_index(path)
        tools = pidx.ProjectTools(idx)
        results = []
        for name, args in calls:
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            out = tools.run(name, args or {})
            summary = ""
            if isinstance(args, dict):
                summary = str(args.get("query") or args.get("name") or args.get("pattern") or args.get("path") or "")
            results.append({"name": name, "summary": summary, "result": out})
        return results

    def _on_finished(self):
        r = self.sender()
        cid = self._reply_route(r)
        self._reply_chat.pop(id(r), None)
        if cid and cid in self._deleted_ids:
            try:
                r.deleteLater()
            except RuntimeError:
                pass
            return
        with self._route_to(cid if cid in self._bg else ""):
            self._on_finished_here(r)

    def _on_finished_here(self, r):
        if r is not self._reply:
            return
        self._buf += bytes(r.readAll())
        before = (len(self._content), len(self._thinking))
        delta = self._parse_lines(final=True)
        self._pulse_stream_tokens(before)
        if delta:
            self.streamUpdated.emit(delta)
        err = ""
        status = r.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        net_err = r.error()
        if self._aborted:
            err = ""
        elif net_err != QNetworkReply.NetworkError.NoError or self._err:
            err = self._err or r.errorString()
        self._reply = None
        r.deleteLater()
        if getattr(self, "_restart_silent", False):
            return
        if (not err and not self._aborted and not self._stream_done and not self._err
                and (self._body or {}).get("stream", True)):
            err = "Ollama connection closed before the answer finished"
            net_err = QNetworkReply.NetworkError.RemoteHostClosedError
        if err and not self._aborted and self._chat_error_is_transient(net_err, status, err):
            self._wait_then_resume_chat()
            return
        # model without thinking support: retry without the think parameter
        if err and "think" in err.lower() and "think" in (self._body or {}):
            body = dict(self._body)
            body.pop("think", None)
            self._start(body)
            return
        if err and "tools" in err.lower() and "tools" in (self._body or {}):
            body = dict(self._body)
            body.pop("tools", None)
            if self._project_tools_on:
                # Model cannot call tools: fall back to automatic retrieval.
                proj = self._project_for_chat()
                query = ""
                for m in reversed(self.msgs.items):
                    if m.get("msgRole") == "user" and (m.get("kind") or "text") == "text" and m.get("msgText"):
                        query = m["msgText"]
                        break
                if proj.get("path"):
                    msgs = list(body.get("messages") or [])
                    extra = self._project_system(proj, query, auto=True)
                    if msgs and msgs[0].get("role") == "system":
                        msgs[0] = dict(msgs[0], content=(msgs[0].get("content") or "") + "\n\n" + extra)
                    else:
                        msgs.insert(0, {"role": "system", "content": extra})
                    body["messages"] = msgs
                self._project_tools_on = False
            self._start(body)
            return
        agent_calls = [(n, a) for n, a in self._tool_calls
                       if n in pidx.PROJECT_TOOL_NAMES or (n in actl.TOOL_NAMES and self._app_tools_on)
                       or n in self._plugins.tool_names()]
        limit = MAX_APP_STEPS if self._app_tools_on else MAX_PROJECT_STEPS
        if agent_calls and not self._aborted and not err and self._agent_steps < limit:
            self._agent_steps += 1
            self._begin_agent_calls(agent_calls)
            return
        self._stop_render_timer()
        ans = self._render()
        steps = [st for st in (aplan.normalize_step(n, a) for n, a in self._tool_calls) if st]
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
        self.msgs.update_last(streaming=False, errorText=err, stats=self._stats, usage=dict(self._usage))
        self._set_waiting(False)
        self._set_busy(False)
        if not self._tasks_closing:
            self._task_drop(f"chat-{self._active_cid()}")
        self._persist()
        if err:
            self.errorOccurred.emit(err)
        self.replyFinished.emit(ans, err)
        if self._deferred_image:
            cid = self._active_cid()
            QTimer.singleShot(250, lambda cid=cid: self._run_deferred_image(cid))


    def _drop_active_reply(self):
        """Remove the in-flight or trailing assistant reply of the current turn."""
        # drop assistant messages after the latest user-side message
        last_user = -1
        for i, m in enumerate(self.msgs.items):
            role = m.get("msgRole")
            kind = m.get("kind") or "text"
            if role == "user" or kind in ("file", "audio", "folder", "image"):
                last_user = i
        if last_user < 0:
            return
        keep = self.msgs.items[: last_user + 1]
        # keep later user messages? For a merge during the current generation,
        # attachments appended after the streaming assistant belong to this turn.
        tail_attach = []
        for m in self.msgs.items[last_user + 1:]:
            kind = m.get("kind") or "text"
            if m.get("msgRole") == "assistant" and kind == "text":
                continue
            if kind in ("file", "audio", "folder", "image"):
                tail_attach.append(m)
                continue
            # later user text is not expected while generating one turn
        self.msgs.reset(keep + tail_attach)

    def _abort_stream_silent(self):
        """Abort the current stream without marking the assistant message as stopped."""
        self._cancel_pending(mark_stopped=False)
        if self._cancel_chat_prep():
            self._set_waiting(False)
            self._set_busy(False)
        if self._reply is None:
            return
        self._restart_silent = True
        self._aborted = True
        self._reply.abort()

    def _launch_from_history(self):
        history, has_audio = self._history()
        query = ""
        for m in reversed(self.msgs.items):
            if m.get("msgRole") == "user" and (m.get("kind") or "text") == "text" and m.get("msgText"):
                query = m["msgText"]
                break
        app_tools = self._app_control and (bool(actl.APP_HINT.search(query))
                                           or bool((self._chat or {}).get("usedAppTools")))
        # Audio plan tools only for audio work; desktop requests like "pause music" go to app tools.
        use_tools = has_audio or (bool(TOOL_HINT.search(query)) and not app_tools)
        system = SYSTEM_AUDIO if has_audio else ""
        system = (system + "\n\n" + vision.system_skills(self._plugins)).strip()
        attachment_facts = []
        for h in history:
            for e in h.get(vision.FIELD) or []:
                fact = (f'"{e["name"]}" is ' + ("a generated " if e.get("generated") else "an attached ")
                        + ("single still image, not a video." if e["type"] == "image" else "video."))
                if fact not in attachment_facts:
                    attachment_facts.append(fact)
        if attachment_facts:
            system += "\n\nVisual attachments in this chat: " + " ".join(attachment_facts[-6:])
            system += (" The actual attachment types override any wording in the user's (possibly enhanced) prompt "
                       "that calls a still image a video or video material. For a still image, analyze only what is "
                       "visible and do not invent motion from other frames. These attachment notes are internal context: do not repeat them "
                       "or start your answer by stating whether the attachment is an image or a video.")
        history = vision.select(history, query)
        if use_tools:
            system = (system + "\n\n" + SYSTEM_TOOLS).strip()
        if app_tools:
            system = (system + "\n\n" + actl.SYSTEM_APPS).strip()
        proj = self._project_for_chat()
        project_tools = False
        if proj.get("path") and os.path.isdir(proj["path"]):
            system = (system + "\n\n" + self._project_system(proj, query, auto=False)).strip()
            project_tools = True
        if system:
            history.insert(0, {"role": "system", "content": system})
        self.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                          "streaming": True, "isNew": True, "modelName": self._current_model,
                          "uid": uuid.uuid4().hex[:10], "toolLog": []})
        self._persist()
        body = {"model": self._current_model, "messages": history, "stream": True,
                "think": self._think, "_prepare_chat": True}
        tools = []
        if use_tools:
            tools.extend(aplan.ollama_tools())
        if project_tools:
            tools.extend(pidx.PROJECT_TOOLS)
        if app_tools:
            tools.extend(actl.TOOLS)
        plugin_tools = self._plugins.tools_for(query, extra=lambda p: p.id != "voice" or has_audio)
        tools.extend(plugin_tools)
        if tools:
            body["tools"] = tools
        self._agent_steps = 0
        self._answer_prefix = ""
        self._thinking_prefix = ""
        self._project_tools_on = project_tools
        self._app_tools_on = app_tools
        self._turn_messages = list(history)
        self._start(body)
        ans_uid = self.msgs.items[-1].get("uid", "") if self.msgs.items else ""
        self._task_put({"id": f"chat-{self._active_cid()}", "type": "chat", "chat_id": self._active_cid(),
                        "uid": ans_uid, "index": len(self.msgs.items) - 1, "model": body.get("model", ""),
                        "body": body, "project_tools": project_tools, "app_tools": app_tools})

    def _append_to_latest_user(self, text):
        text = (text or "").strip()
        if not text:
            return
        sep = "\n\n────────\n\n"
        for i in range(len(self.msgs.items) - 1, -1, -1):
            m = self.msgs.items[i]
            if m.get("msgRole") == "user" and (m.get("kind") or "text") == "text":
                prev = m.get("msgText") or ""
                m["msgText"] = (prev + sep + text) if prev else text
                idx = self.msgs.index(i, 0)
                self.msgs.dataChanged.emit(idx, idx)
                return
        # no user text yet: insert one before the trailing assistant if present
        item = {"msgRole": "user", "msgText": text, "segments": [], "isNew": True, "kind": "text"}
        items = list(self.msgs.items)
        insert_at = len(items)
        for i in range(len(items) - 1, -1, -1):
            if items[i].get("msgRole") == "assistant" and (items[i].get("kind") or "text") == "text":
                insert_at = i
            else:
                break
        items.insert(insert_at, item)
        self.msgs.reset(items)

    @Slot(str)
    def mergeDuringGeneration(self, text):
        """While a reply is generating, fold new text into the latest user message and rerun."""
        text = (text or "").strip()
        if not self._busy:
            if text or self._has_staged_here():
                self.send(text)
            return
        if not text and not self._has_staged_here():
            return
        if self._has_staged_here():
            # Commit staged attachments into this turn, then fold the new text in.
            self._abort_stream_silent()
            self._commit_staged_attachments()
            self._merge_trailing_attachments()
            self._drop_active_reply()
            if text:
                self._append_to_latest_user(text)
            self._launch_from_history()
            return
        self._abort_stream_silent()
        self._drop_active_reply()
        self._append_to_latest_user(text)
        self._launch_from_history()

    def _merge_trailing_attachments(self):
        """Move attachment cards that landed after the streaming assistant into the current user turn."""
        items = list(self.msgs.items)
        asst = -1
        for i in range(len(items) - 1, -1, -1):
            if items[i].get("msgRole") == "assistant" and (items[i].get("kind") or "text") == "text" and items[i].get("streaming"):
                asst = i
                break
        if asst < 0:
            return False
        moved = []
        rest = []
        for m in items[asst + 1:]:
            kind = m.get("kind") or "text"
            if kind in ("file", "audio", "folder", "image"):
                moved.append(m)
            else:
                rest.append(m)
        if not moved:
            return False
        new_items = items[:asst] + moved + [items[asst]] + rest
        self.msgs.reset(new_items)
        return True

    def _restart_if_generating(self):
        if not self._busy:
            return
        self._abort_stream_silent()
        self._merge_trailing_attachments()
        self._drop_active_reply()
        self._launch_from_history()

    @Slot(int)
    def retryFromUser(self, row):
        """Drop answers after this user message and regenerate from it."""
        items = list(self.msgs.items)
        if row < 0 or row >= len(items):
            return
        if self._busy:
            self._abort_stream_silent()
            items = list(self.msgs.items)
        # keep through this user message and attachment cards immediately after it
        end = row + 1
        while end < len(items):
            kind = items[end].get("kind") or "text"
            if kind in ("file", "audio", "folder", "image"):
                end += 1
                continue
            break
        self.msgs.reset(items[:end])
        again = items[row] if row < len(items) else {}
        text = (again.get("msgText") or "").strip()
        if (again.get("kind") or "text") == "text" and text and self._maybe_translate_turn(text):
            self._persist()
            return
        if (again.get("kind") or "text") == "text" and text and self._maybe_video_turn(text):
            self._persist()
            return
        if (again.get("kind") or "text") == "text" and self._maybe_stems_turn(text):
            return
        if (again.get("kind") or "text") == "text" and text and self._maybe_music_turn(text):
            self._persist()
            return
        self._launch_from_history()

    @Slot(int)
    def retryAssistant(self, row):
        """Regenerate the assistant answer at row from the preceding user message."""
        items = list(self.msgs.items)
        if row < 0 or row >= len(items):
            return
        if self._busy:
            self._abort_stream_silent()
            items = list(self.msgs.items)
        # find preceding user-side message
        user_row = -1
        for i in range(row - 1, -1, -1):
            m = items[i]
            kind = m.get("kind") or "text"
            if m.get("msgRole") == "user" or kind in ("file", "audio", "folder", "image"):
                user_row = i
        if user_row < 0:
            return
        # include attachment cards between user and assistant already before row
        self.msgs.reset(items[:row])
        self._launch_from_history()

    # ---------- agent tool calls (project + desktop app control) ----------
    def _begin_agent_calls(self, calls):
        """Queue the model's tool calls. Project and read-only app tools run directly;
        mutating app tools wait for Allow/Deny on their card in the chat."""
        self._stop_render_timer()
        self._render()
        last = self.msgs.items[-1] if self.msgs.items else {}
        log = list(last.get("toolLog") or [])
        allow_all = bool((self._chat or {}).get("appControlAllowed"))
        queue = []
        for name, args in calls:
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            args = args if isinstance(args, dict) else {}
            kind = "project" if name in pidx.PROJECT_TOOL_NAMES else \
                   ("plugin" if self._plugins.owner_of(name) is not None else "app")
            entry = {"name": name, "summary": "", "result": ""}
            approval = "auto"
            if kind == "plugin":
                entry["summary"] = self._plugins.owner_of(name).summary(name, args)
                entry["state"] = "running"
            if kind == "app":
                entry["summary"] = actl.summary(name, args)
                if actl.is_mutating(name, args):
                    approval = "allowed" if allow_all else "pending"
                    entry["desc"] = actl.describe(name, args)
                entry["state"] = "pending" if approval == "pending" else "running"
                if self._chat is not None:
                    self._chat["usedAppTools"] = True
            queue.append({"name": name, "args": args, "kind": kind, "approval": approval,
                          "log": len(log), "result": None})
            log.append(entry)
        self.msgs.update_last(toolLog=log)
        self._token_seq += 1
        self._pending_token = self._token_seq
        self._token_chat[self._pending_token] = self._active_cid()
        self._pending = {"calls": queue, "i": 0, "content": self._content or "",
                         "uid": last.get("uid", ""), "token": self._pending_token}
        self._set_waiting(False)
        self._persist_keep_streaming()
        self._advance_agent()

    def _persist_keep_streaming(self):
        try:
            self._persist()
        except Exception:
            pass

    def _set_tool_entry(self, log_idx, **fields):
        last = self.msgs.items[-1] if self.msgs.items else None
        if not last:
            return
        log = [dict(e) for e in (last.get("toolLog") or [])]
        if 0 <= log_idx < len(log):
            log[log_idx].update(fields)
            self.msgs.update_last(toolLog=log)

    def _advance_agent(self):
        p = self._pending
        if not p:
            return
        calls = p["calls"]
        while p["i"] < len(calls):
            c = calls[p["i"]]
            if c["kind"] == "project":
                results = self._run_project_tool_calls([(c["name"], c["args"])])
                r = results[0] if results else {"name": c["name"], "summary": "", "result": "no project attached"}
                c["result"] = r["result"] or ""
                self._set_tool_entry(c["log"], summary=r["summary"], result=(r["result"] or "")[:4000])
                p["i"] += 1
                continue
            if c["kind"] == "plugin":
                owner = self._plugins.owner_of(c["name"])
                if owner is not None and c["name"] in owner.gui_tools:
                    ok, text = self._plugins.run(c["name"], c["args"])
                    c["result"] = text if ok else f"Error: {text}"
                    self._set_tool_entry(c["log"], state="done" if ok else "error", result=text[:4000])
                    p["i"] += 1
                    continue
                self._set_tool_entry(c["log"], state="running")
                token = p["token"]
                name, args = c["name"], c["args"]

                def pwork(token=token, name=name, args=args):
                    ok, text = self._plugins.run(name, args)
                    self._appToolDone.emit(token, ok, text)
                threading.Thread(target=pwork, daemon=True).start()
                return
            if c["approval"] == "pending":
                return  # waits for approveTool()
            if c["approval"] == "denied":
                c["result"] = "Error: the user denied this action. Do not retry it."
                self._set_tool_entry(c["log"], state="denied", result="Denied by you")
                p["i"] += 1
                continue
            # run the app tool off the GUI thread (vision and launches can take a while)
            self._set_tool_entry(c["log"], state="running")
            token = p["token"]
            name, args = c["name"], c["args"]

            def work(token=token, name=name, args=args):
                ok, text = actl.run(name, args)
                self._appToolDone.emit(token, ok, text)
            threading.Thread(target=work, daemon=True).start()
            return
        self._pending = None
        self._continue_after_tools(calls, p["content"])

    @Slot(int, bool, str)
    def _on_app_tool_done(self, token, ok, text):
        cid = self._token_chat.get(token, "")
        if cid and cid in self._deleted_ids:
            return
        with self._route_to(cid if cid in self._bg else ""):
            self._on_app_tool_done_here(token, ok, text)

    def _on_app_tool_done_here(self, token, ok, text):
        p = self._pending
        if not p or p["token"] != token:
            return
        c = p["calls"][p["i"]]
        c["result"] = text if ok else f"Error: {text}"
        self._set_tool_entry(c["log"], state="done" if ok else "error", result=text[:4000])
        p["i"] += 1
        self._advance_agent()

    @Slot(int, str)
    def approveTool(self, log_idx, mode):
        """mode: allow | chat (allow for this chat) | deny."""
        p = self._pending
        if not p:
            return
        if mode == "chat" and self._chat is not None:
            self._chat["appControlAllowed"] = True
        for c in p["calls"]:
            if c["approval"] != "pending":
                continue
            if c["log"] == log_idx or mode == "chat":
                c["approval"] = "denied" if mode == "deny" else "allowed"
                self._set_tool_entry(c["log"], state="denied" if mode == "deny" else "running")
        self._advance_agent()

    def _continue_after_tools(self, calls, content):
        assistant_msg = {"role": "assistant", "content": content or "",
                         "tool_calls": [{"type": "function", "function": {"name": c["name"], "arguments": c["args"]}}
                                        for c in calls]}
        convo = list(self._turn_messages or (self._body or {}).get("messages") or [])
        convo.append(assistant_msg)
        for c in calls:
            res = c["result"] or ""
            if len(res) > 3500:
                res = res[:3500] + "\n[tool output truncated]"
            convo.append({"role": "tool", "tool_name": c["name"], "content": res})
        self._turn_messages = convo
        # Text the model writes next to tool calls is narration ("let me check..."),
        # so it goes to the Thinking block instead of the answer.
        th, narr = split_think(content or "")
        narr = (th + "\n" + narr).strip() if th else narr.strip()
        if narr:
            self._thinking_prefix = ((self._thinking_prefix + "\n") if self._thinking_prefix else "") + narr
        body = dict(self._body or {})
        body["messages"] = convo
        self._start(body)

    def _cancel_pending(self, mark_stopped):
        p = self._pending
        if not p:
            return False
        self._pending = None
        self._pending_token += 1
        for c in p["calls"][p["i"]:]:
            if c["approval"] == "pending":
                self._set_tool_entry(c["log"], state="denied", result="Cancelled")
        if mark_stopped:
            self._stop_render_timer()
            ans = self._render()
            self._stats = (self._stats + " · " if self._stats else "") + "stopped"
            self.msgs.update_last(streaming=False, stats=self._stats)
            self._set_waiting(False)
            self._set_busy(False)
            self._persist()
            self.replyFinished.emit(ans, "")
        return True

    def _chat_error_is_transient(self, net_err, status, err):
        try:
            code = int(status) if status is not None else 0
        except (TypeError, ValueError):
            code = 0
        if code in (400, 401, 403, 404):
            return False
        if code in ollama_wait.TRANSIENT_HTTP:
            return True
        low = (err or "").lower()
        if "not found" in low or "invalid" in low or "unsupported" in low:
            return False
        NE = QNetworkReply.NetworkError
        transient = {NE.ConnectionRefusedError, NE.RemoteHostClosedError, NE.HostNotFoundError,
                     NE.TimeoutError, NE.TemporaryNetworkFailureError, NE.NetworkSessionFailedError,
                     NE.BackgroundRequestNotAllowedError, NE.UnknownNetworkError, NE.ProxyConnectionRefusedError,
                     NE.ProxyConnectionClosedError, NE.ProxyNotFoundError, NE.ProxyTimeoutError,
                     NE.UnknownProxyError, NE.SslHandshakeFailedError}
        if net_err in transient:
            return True
        if net_err == NE.NoError and self._err:
            # Ollama reported an error inside the stream (e.g. model runner crashed): retry later.
            return any(k in low for k in ("loading", "unavailable", "connection", "eof", "timeout"))
        return net_err != NE.NoError and code == 0

    def _show_chat_status(self, line):
        if self.msgs.items and self.msgs.items[-1].get("msgRole") == "assistant":
            self.msgs.update_last(msgText=line, segments=split_segments(line), streaming=True, errorText="")

    def _wait_then_resume_chat(self):
        started = bool(self._content or self._thinking)
        line = "Connection lost — waiting for Ollama to return…" if started else "Waiting for connection to Ollama…"
        self._stop_render_timer()
        # drop the broken partial fragment; the resumed answer starts clean
        self._content, self._thinking, self._buf = "", "", b""
        self._show_chat_status(line)
        self._set_busy(True)
        self._chat_wait_active = True
        self._token_seq += 1
        self._chat_wait_token = self._token_seq
        token = self._chat_wait_token
        self._wait_chat[token] = self._active_cid()
        self._chat_wait_step = 0
        self._chat_wait_line = line
        QTimer.singleShot(0, lambda: self._poll_chat_wait(token))

    def _poll_chat_wait(self, token):
        cid = self._wait_chat.get(token, "")
        if cid and cid in self._deleted_ids:
            return
        with self._route_to(cid if cid in self._bg else ""):
            self._poll_chat_wait_here(token)

    def _poll_chat_wait_here(self, token):
        if token != getattr(self, "_chat_wait_token", 0) or not getattr(self, "_chat_wait_active", False):
            return
        def done(r):
            cid = self._wait_chat.get(token, "")
            if cid and cid in self._deleted_ids:
                return
            with self._route_to(cid if cid in self._bg else ""):
                done_here(r)

        def done_here(r):
            if token != self._chat_wait_token or not self._chat_wait_active:
                return
            ok = r.error() == QNetworkReply.NetworkError.NoError
            if ok:
                self._chat_wait_active = False
                body = dict(self._body or {})
                if not self._current_model and body.get("model"):
                    pass
                self._start(body)
                return
            delay = ollama_wait.BACKOFF[min(self._chat_wait_step, len(ollama_wait.BACKOFF) - 1)]
            self._chat_wait_step += 1
            QTimer.singleShot(int(delay * 1000), lambda: self._poll_chat_wait(token))
        self._get("/api/version", done, timeout=3000)

    def _finish_chat_wait_stopped(self):
        self._stop_render_timer()
        if self.msgs.items and self.msgs.items[-1].get("msgRole") == "assistant":
            self.msgs.update_last(msgText="", segments=[], streaming=False, stats="stopped")
        self._set_waiting(False)
        self._set_busy(False)
        self._persist()
        self.replyFinished.emit("", "")

    @Slot()
    def stop(self):
        """Stop whatever is running in the displayed chat only: chat generation, tools, translation, image generation."""
        if self._visible_cid() in self._enhance_jobs:
            self.cancelEnhance()
        self._stop_current()
        if not self._tasks_closing:
            # explicit Stop: this chat's unfinished work must not come back on the next start
            self._task_drop_chat(self._visible_cid(), types=("chat", "translate", "image", "video", "music"))

    def _stop_current(self):
        """Stop the task of the chat whose state is currently active (visible, or routed background chat)."""
        if self._translate_cancel is not None:
            self._translate_cancel.set()
            plug_translator.abort_active_requests(self._translate_cancel)
        if self._image_cancel is not None:
            self._image_cancel.set()
            ig.interrupt()
            # The image worker may never report back (job not started yet, or still in "Starting").
            # Mark the card stopped now so Stop always clears the busy state.
            self._stop_image_cards()
        else:
            self._stop_image_cards(only_if_generating=True)
        if self._video_cancel is not None:
            self._video_cancel.set()
            ig.interrupt()
            waiting = getattr(self, "_video_waiting", None)
            if waiting:
                self._video_waiting = None
                self._finish_video(waiting["uid"], None, "stopped")
        if self._music_cancel is not None:
            self._music_cancel.set()
            ig.interrupt()
            waiting = getattr(self, "_music_waiting", None)
            if waiting:
                self._music_waiting = None
                self._finish_music(waiting["uid"], None, "stopped")
        self._stop_stems()
        if hasattr(self, "_stem_player") and self._stem_player is not None:
            self._stem_player.stop()
        if self._cancel_chat_prep():
            self._finish_chat_wait_stopped()
            return
        if getattr(self, "_chat_wait_active", False):
            self._chat_wait_active = False
            self._chat_wait_token += 1
            self._finish_chat_wait_stopped()
            return
        if self._reply is not None:
            self._aborted = True
            self._reply.abort()
        elif self._pending:
            self._cancel_pending(mark_stopped=True)


    # ---------- background chats: keep running processes alive across chat switches ----------
    _RUN_FIELDS = (
        "_reply", "_buf", "_content", "_thinking", "_err", "_aborted", "_t0", "_stream_done", "_stats",
        "_tool_calls", "_body", "_restart_silent", "_pending", "_pending_token",
        "_translate_cancel", "_image_cancel", "_video_cancel", "_video_waiting",
        "_music_cancel", "_music_waiting", "_stems_cancel", "_stems_waiting", "_chat_wait_active", "_chat_wait_token", "_chat_wait_step",
        "_chat_wait_line", "_thinking_prefix", "_answer_prefix", "_agent_steps", "_project_tools_on",
        "_app_tools_on", "_turn_messages", "_deferred_image", "_usage", "_waiting",
        "_plan_running", "_plan_chat_id", "_busy", "_chat_prep",
    )

    def _idle_run_state(self):
        return {
            "_reply": None, "_buf": b"", "_content": "", "_thinking": "", "_err": "", "_aborted": False,
            "_t0": 0.0, "_stream_done": False, "_stats": "", "_tool_calls": [], "_body": None,
            "_restart_silent": False, "_pending": None, "_pending_token": 0,
            "_translate_cancel": None, "_image_cancel": None, "_video_cancel": None, "_video_waiting": None,
            "_music_cancel": None, "_music_waiting": None, "_stems_cancel": None, "_stems_waiting": None, "_chat_wait_active": False,
            "_chat_wait_token": 0, "_chat_wait_step": 0, "_chat_wait_line": "",
            "_thinking_prefix": "", "_answer_prefix": "", "_agent_steps": 0, "_project_tools_on": False,
            "_app_tools_on": False, "_turn_messages": None, "_deferred_image": "", "_usage": {},
            "_waiting": False, "_plan_running": False, "_plan_chat_id": "", "_busy": False,
            "_chat_prep": None,
        }

    def _snapshot_run_state(self):
        return {k: getattr(self, k, None) for k in self._RUN_FIELDS}

    def _apply_run_state(self, st):
        for k, v in st.items():
            setattr(self, k, v)

    def _visible_cid(self):
        return self._chat["id"] if self._chat else ""

    def _active_cid(self):
        """Chat id that the code currently running belongs to (background route or visible chat)."""
        return self._route_cid or self._visible_cid()

    def _chat_is_running(self, cid):
        if not cid:
            return False
        if cid == self._visible_cid() and not self._route_cid:
            busy = self._busy or self._plan_running
        elif cid in self._bg:
            st = self._bg[cid]["state"]
            busy = bool(st.get("_busy") or st.get("_plan_running"))
        else:
            busy = False
        if busy:
            return True
        if cid in self._analysis_chats.values():
            return True
        items = self.msgs._view_items if (cid == self._visible_cid() and not self._route_cid) else \
            (self._bg.get(cid) or {}).get("items", [])
        for m in items:
            if m.get("kind") == "folder" and (m.get("card") or {}).get("indexState") == "indexing":
                return True
        return False

    def _park_visible_chat(self):
        """Keep the visible chat's live state if it has a running process."""
        cid = self._visible_cid()
        if not cid or not self._chat_is_running(cid):
            return
        self._bg[cid] = {"chat": self._chat, "items": self.msgs._view_items, "state": self._snapshot_run_state()}

    def _leave_visible_chat(self):
        self._park_visible_chat()
        self._apply_run_state(self._idle_run_state())
        self._kick_render_timer()

    def _take_parked(self, cid):
        return self._bg.pop(cid, None)

    @contextmanager
    def _route_to(self, cid):
        """Run a block as if chat cid were the visible chat, if it is parked in the background."""
        if not cid or cid not in self._bg or self._route_cid == cid:
            yield
            return
        sess = self._bg[cid]
        saved_state = self._snapshot_run_state()
        saved_chat = self._chat
        saved_route, saved_owner, saved_cid = self.msgs._route, self.msgs._route_owner, self._route_cid
        self._route_saved_state = saved_state
        self._apply_run_state(sess["state"])
        self._chat = sess["chat"]
        self.msgs._route = sess["items"]
        self.msgs._route_owner = sess
        self._route_cid = cid
        try:
            yield
        finally:
            sess["state"] = self._snapshot_run_state()
            sess["chat"] = self._chat
            self._apply_run_state(saved_state)
            self._chat = saved_chat
            self.msgs._route = saved_route
            self.msgs._route_owner = saved_owner
            self._route_cid = saved_cid
            self._route_saved_state = None
            if not self._chat_is_running(cid) and cid in self._bg:
                # finished in the background: its state is on disk; drop the parked session
                self._bg.pop(cid, None)
            self._emit_busy_chats()

    def _chat_of_uid(self, uid):
        cid = self._uid_chat.get(uid)
        if cid:
            return cid
        for c, sess in self._bg.items():
            if any(m.get("uid") == uid for m in sess["items"]):
                return c
        return ""

    def _bind_uid(self, uid):
        cid = self._active_cid()
        if uid and cid:
            self._uid_chat[uid] = cid

    def _owner_of_uid(self, uid):
        """Chat id that owns uid, if that chat is parked in the background; else ""."""
        cid = self._chat_of_uid(uid) or self._analysis_chats.get(uid, "")
        if cid and cid in self._bg and cid != self._route_cid:
            return cid
        return ""

    def _uid_deleted(self, uid):
        cid = self._uid_chat.get(uid) or self._analysis_chats.get(uid, "")
        return bool(cid) and cid in self._deleted_ids

    def _stream_active_here(self):
        return self._reply is not None

    def _any_stream_active(self):
        if self._reply is not None and not self._route_cid:
            return True
        if self._route_cid and (getattr(self, "_route_saved_state", None) or {}).get("_reply") is not None:
            return True
        return any(sess["state"].get("_reply") is not None for sess in self._bg.values())

    def _stop_render_timer(self):
        self.render_timer.stop()
        self._kick_render_timer()

    def _kick_render_timer(self):
        if self._any_stream_active() and not self.render_timer.isActive():
            self.render_timer.start()

    def _render_tick(self):
        """Render streamed text for the visible chat and every background chat that is streaming."""
        if not self._route_cid and self._reply is not None:
            self._render()
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is not None and sess["state"].get("_reply") is not None:
                with self._route_to(cid):
                    self._render()

    def _comfy_jobs_active(self):
        def n(st):
            return sum(1 for k in ("_image_cancel", "_video_cancel", "_music_cancel", "_stems_cancel") if st.get(k) is not None)
        total = n(self._snapshot_run_state())
        if self._route_cid:
            total += n(getattr(self, "_route_saved_state", None) or {})
        for sess in self._bg.values():
            total += n(sess["state"])
        return total

    def _allow_comfy_interrupt(self):
        # Interrupting ComfyUI stops whatever it is rendering now, so skip it while another
        # chat's image/video/music job may be the one running. The cancelled job still ends.
        return self._comfy_jobs_active() <= 1

    # ---------- chats ----------
    @Slot()
    def newChat(self):
        self._set_editing_index(-1)
        self._top_model_chat_override = False
        # A running process in the current chat keeps running in the background.
        self._leave_visible_chat()
        self._chat = None
        self.msgs.reset([])
        self._usage = {}
        self.infoChanged.emit()
        self.currentChatIdChanged.emit()
        self.busyChanged.emit()
        self.waitingChanged.emit()
        self._emit_busy_chats()
        self._composer_chat_changed()
        self._sync_project_watcher()

    @Slot(str)
    def openChat(self, cid):
        if self._chat and self._chat["id"] == cid:
            return
        self._set_editing_index(-1)
        self._top_model_chat_override = False
        parked = self._bg.get(cid)
        c = None
        if parked is None:
            try:
                c = json.loads((CHATS / f"{cid}.json").read_text())
            except Exception as e:
                self.errorOccurred.emit(f"Could not open the chat: {e}")
                return
        # A running process in the current chat keeps running in the background.
        self._leave_visible_chat()
        parked = self._take_parked(cid)
        if parked is not None:
            self._show_parked(parked)
            return
        if c is None:
            try:
                c = json.loads((CHATS / f"{cid}.json").read_text())
            except Exception as e:
                self.errorOccurred.emit(f"Could not open the chat: {e}")
                return
        keep = {t.get("uid") for t in list(self._tasks.values()) + task_state.load_pending(DATA)
                if t.get("chat_id") == cid and t.get("uid")} if self._tasks_enabled else set()
        items = self._load_chat_items(c, keep)
        self._chat = c
        self.msgs.reset(items)
        last_usage = next((it["usage"] for it in reversed(items) if it.get("usage")), {})
        self._usage = dict(last_usage)
        self.infoChanged.emit()
        self.currentChatIdChanged.emit()
        self.busyChanged.emit()
        self.waitingChanged.emit()
        self._emit_busy_chats()
        self._composer_chat_changed()
        proj = _chat_project(c)
        if proj.get("path"):
            self._chat["project"] = proj
            # refresh index in background if the folder is still there
            uid = ""
            for m in items:
                if m.get("kind") == "folder" and m.get("uid"):
                    uid = m["uid"]
                    break
            if os.path.isdir(proj["path"]):
                self._start_project_index(proj["path"], uid, rebuild=False)
        self._sync_project_watcher()


    def _show_parked(self, sess):
        """Show a chat that kept running in the background, with its live messages and state."""
        self._chat = sess["chat"]
        self.msgs.reset(sess["items"])
        self._apply_run_state(sess["state"])
        self.infoChanged.emit()
        self.currentChatIdChanged.emit()
        self.busyChanged.emit()
        self.waitingChanged.emit()
        self.planRunningChanged.emit()
        self._emit_busy_chats()
        self._composer_chat_changed()
        self._kick_render_timer()
        if self._reply is not None:
            self._render()
        proj = _chat_project(self._chat)
        if proj.get("path"):
            self._chat["project"] = proj
        self._sync_project_watcher()

    @Slot()
    def toggleArchivedSection(self):
        self._archived_expanded = not bool(getattr(self, "_archived_expanded", False))
        self._sidebar = self._build_sidebar(self._chats)
        self.chatsChanged.emit()

    def _write_chat_flag(self, cid, key, value):
        path = CHATS / f"{cid}.json"
        try:
            data = json.loads(path.read_text())
        except Exception as e:
            self.errorOccurred.emit(f"Could not update the chat: {e}")
            return False
        data[key] = bool(value)
        if cid in self._bg:
            self._bg[cid]["chat"][key] = bool(value)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        tmp.replace(path)
        if self._chat and self._chat.get("id") == cid:
            self._chat[key] = bool(value)
        self._load_index()
        return True

    @Slot(str)
    def archiveChat(self, cid):
        self._write_chat_flag(cid, "archived", True)

    @Slot(str)
    def unarchiveChat(self, cid):
        self._write_chat_flag(cid, "archived", False)

    # ---------- staged chat deletion with temporary Undo ----------
    DELETE_UNDO_MS = 10000
    pendingDeleteChanged = Signal()

    def _get_pending_delete_id(self):
        return (self._pending_delete or {}).get("id", "")
    pendingDeleteId = Property(str, _get_pending_delete_id, notify=pendingDeleteChanged)

    def _get_pending_delete_title(self):
        return (self._pending_delete or {}).get("title", "")
    pendingDeleteTitle = Property(str, _get_pending_delete_title, notify=pendingDeleteChanged)

    def _get_delete_undo_ms(self):
        return self.DELETE_UNDO_MS
    deleteUndoMs = Property(int, _get_delete_undo_ms, constant=True)

    def _ensure_pending_timer(self):
        t = getattr(self, "_pending_delete_timer", None)
        if t is None:
            t = self._pending_delete_timer = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self.commitPendingDelete)
        return t

    def _snapshot_composer_state(self, cid):
        job = self._enhance_jobs.pop(cid, None)
        if job is not None:
            # A running enhancement of a staged chat is cancelled; its draft text is kept.
            job["cancel"].set()
            pe.abort_active(job["cancel"])
        snap = {}
        for name in ("_composer_drafts", "_enhance_notes", "_reverts", "_staged_attachments"):
            d = getattr(self, name)
            if cid in d:
                snap[name] = d.pop(cid)
        self.stagedAttachmentsChanged.emit()
        return snap

    def _restore_composer_state(self, cid, snap):
        for name, value in (snap or {}).items():
            getattr(self, name)[cid] = value
        self.stagedAttachmentsChanged.emit()

    @Slot(str)
    def stageDeleteChat(self, cid):
        """Hide a chat and offer Undo for a few seconds; the file is removed only on commit."""
        cid = str(cid or "")
        if not cid or cid in self._deleted_ids or not (CHATS / f"{cid}.json").exists():
            return
        # Only the latest deleted chat can be undone: finalize the previous one first.
        self.commitPendingDelete()
        title = ""
        try:
            title = json.loads((CHATS / f"{cid}.json").read_text()).get("title") or ""
        except Exception:
            pass
        if self._chat and self._chat.get("id") == cid and self._chat.get("title"):
            title = self._chat["title"]
        composer = self._snapshot_composer_state(cid)
        # Stop only this chat's task, and never let a late result write the file back.
        self._deleted_ids.add(cid)
        self._task_drop_chat(cid)
        if self._chat and self._chat["id"] == cid:
            self._stop_current()
            self._bg.pop(cid, None)
            self.newChat()
        elif cid in self._bg:
            with self._route_to(cid):
                self._stop_current()
            self._bg.pop(cid, None)
        self._pending_delete = {"id": cid, "title": title or "Untitled", "composer": composer}
        self._ensure_pending_timer().start(self.DELETE_UNDO_MS)
        self._emit_busy_chats()
        self._load_index()
        self.pendingDeleteChanged.emit()

    @Slot(result=bool)
    def undoDeleteChat(self):
        """Cancel the pending permanent deletion and bring the staged chat back, opened."""
        p = self._pending_delete
        if not p:
            return False
        self._ensure_pending_timer().stop()
        self._pending_delete = None
        cid = p["id"]
        self._deleted_ids.discard(cid)
        self._restore_composer_state(cid, p.get("composer"))
        self._load_index()
        self.pendingDeleteChanged.emit()
        if (CHATS / f"{cid}.json").exists():
            self.openChat(cid)
            return True
        return False

    @Slot()
    def commitPendingDelete(self):
        """Permanently delete the staged chat (timer expired, dismissed, another delete, or quit)."""
        p = self._pending_delete
        if not p:
            return
        self._ensure_pending_timer().stop()
        self._pending_delete = None
        cid = p["id"]
        self._deleted_ids.add(cid)
        self._drop_composer_state(cid)
        self._task_drop_chat(cid)
        self._bg.pop(cid, None)
        try:
            (CHATS / f"{cid}.json").unlink()
        except Exception:
            pass
        self._load_index()
        self.pendingDeleteChanged.emit()

    @Slot(str)
    def deleteChat(self, cid):
        # Stop only this chat's task, and never let a late result write the file back.
        if self._pending_delete and self._pending_delete["id"] == cid:
            self.commitPendingDelete()
            return
        self._deleted_ids.add(cid)
        self._drop_composer_state(cid)
        self._task_drop_chat(cid)
        if self._chat and self._chat["id"] == cid:
            self._stop_current()
            self._bg.pop(cid, None)
            try:
                (CHATS / f"{cid}.json").unlink()
            except Exception:
                pass
            self.newChat()
        else:
            if cid in self._bg:
                with self._route_to(cid):
                    self._stop_current()
                self._bg.pop(cid, None)
            try:
                (CHATS / f"{cid}.json").unlink()
            except Exception:
                pass
        self._emit_busy_chats()
        self._load_index()

    @Slot(str)
    def copyText(self, text):
        QGuiApplication.clipboard().setText(text)

    @Slot(str, result=bool)
    def openFile(self, path):
        """Open a local file (or folder) with the desktop's default application."""
        path = str(path or "")
        if path.startswith("file://"):
            path = QUrl(path).toLocalFile()
        if path and os.path.exists(path):
            ok = launch_external(Path(path))
            if not ok:
                self.errorOccurred.emit(f"Could not open {os.path.basename(path)}")
            return ok
        self.errorOccurred.emit("File not found")
        return False

    @Slot(str, result=bool)
    def openLink(self, link):
        """Open a link from a chat message."""
        link = str(link or "")
        if link.startswith("file:"):
            return self.openFile(link)
        if not link or not QUrl(link).scheme():
            return False
        ok = launch_external(link)
        if not ok:
            self.errorOccurred.emit("Could not open link")
        return ok

    @Slot(str, str)
    def saveFileAs(self, src, dest):
        src = QUrl(src).toLocalFile() if src and "://" in src else src
        dest = QUrl(dest).toLocalFile() if dest and "://" in dest else dest
        if not src or not os.path.isfile(src):
            self.errorOccurred.emit("File not found")
            return False
        if not dest:
            return False
        try:
            shutil.copy2(src, dest)
            return True
        except Exception as e:
            self.errorOccurred.emit(f"Could not save the file: {e}")
            return False

    def _poll_comfy(self):
        ok = bool(ig.ping().get("ok"))
        self.worker.comfyStatus.emit(ok)

    def _on_comfy_status(self, ok):
        if bool(ok) != self._comfy_online:
            self._comfy_online = bool(ok)
            self.imageGenChanged.emit()

    @Slot(str)
    def _image_context(self, prompt):
        """Prior context of this chat for the Image prompt refiner, plus uploaded reference photos
        the request points to (described by name; the image model itself is text-to-image)."""
        try:
            sel = sctx.select_references(self.msgs.items, prompt, want=("image",))
            return self._skill_context(prompt, sel if sel["source"] else None)
        except Exception:
            return ""

    def generateImage(self, prompt):
        prompt = (prompt or "").strip()
        if self._busy or not prompt:
            return
        if prompt.startswith("/image"):
            prompt = prompt[6:].strip()
        if not prompt:
            self.errorOccurred.emit("Usage: /image <prompt>")
            return
        if not self._plugins.enabled("image"):
            self.errorOccurred.emit("The Image skill is turned off. Turn it on under Skills.")
            return
        if not self._comfy_online and not ig.ping().get("ok"):
            self.errorOccurred.emit("ComfyUI is not running. Start the comfyui service and try again.")
            return
        self._comfy_online = True
        self.imageGenChanged.emit()
        self._ensure_chat()
        if not getattr(self, "_reuse_image_user_message", False):
            self.msgs.append({"msgRole": "user", "msgText": prompt, "segments": [], "isNew": True})
        uid = uuid.uuid4().hex[:10]
        dest = IMAGES / f"{uid}.png"
        self._bind_uid(uid)
        card = {"prompt": prompt, "path": str(dest), "url": QUrl.fromLocalFile(str(dest)).toString(),
                "model": self._image_model, "label": ig.model_info(self._image_model)["label"],
                "width": ig.parse_size(self._image_size)[0], "height": ig.parse_size(self._image_size)[1],
                "steps": int(self._image_steps), "state": "generating", "progress": 0.0,
                "stage": "Starting", "error": "", "elapsed_s": 0, "seed": 0}
        self.msgs.append({"msgRole": "assistant", "kind": "image", "card": card, "uid": uid,
                          "msgText": "", "segments": [], "isNew": True,
                          "modelName": card["label"]})
        image_ctx = self._image_context(prompt)
        self._persist()
        self._set_busy(True)
        cancel = threading.Event()
        self._image_cancel = cancel
        model_id, size, steps = self._image_model, self._image_size, int(self._image_steps)
        refine = self._image_refine
        chat_model = self._current_model
        image_refs = []
        if getattr(self, "_reuse_image_user_message", False) and chat_model and self._chat_preparation_enabled():
            ref_sel = sctx.select_references(self.msgs.items, prompt, want=("image",))
            for ref_path in (ref_sel.get("images") or [])[:2]:
                image_refs.append({"type": "image", "path": ref_path, "name": Path(ref_path).name})
            if image_refs:
                refine = True
        self._task_put({"id": f"image-{uid}", "type": "image", "chat_id": self._active_cid(), "uid": uid,
                        "prompt": prompt, "model": model_id, "size": size, "steps": steps,
                        "refine": bool(refine), "chat_model": chat_model, "context": image_ctx})
        w = self.worker

        def job():
            try:
                used = prompt
                if refine:
                    w.progress.emit(uid, 0.02, "Refining the prompt")
                    if image_refs:
                        used, ok = ig.refine_prompt(prompt, chat_model, context=image_ctx, reference=image_refs)
                    else:
                        used, ok = ig.refine_prompt(prompt, chat_model, context=image_ctx)
                    if ok:
                        i, c = self._card(uid)
                        if c is not None:
                            c["prompt"] = used
                            # card update must happen on GUI thread via signals; stash on result
                    if cancel.is_set():
                        raise ig.ComfyError("cancelled")
                def prog(frac, stage):
                    w.progress.emit(uid, float(frac), stage)
                res = ig.generate(used, dest, model=model_id, size=size, steps=steps,
                                  on_progress=prog, cancel=cancel, unload=True)
                res["user_prompt"] = prompt
                w.imageDone.emit(uid, res)
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                if isinstance(e, ig.ComfyOffline):
                    msg = "ComfyUI is not running. Start the comfyui service and try again."
                w.imageFailed.emit(uid, msg)

        threading.Thread(target=job, daemon=True, name=f"image-{uid}").start()


    def _stop_image_cards(self, only_if_generating=False):
        """Turn every generating image card in the active chat into Stopped and clear busy."""
        changed = False
        for it in list(self.msgs.items):
            if (it.get("kind") or "") != "image":
                continue
            c = dict(it.get("card") or {})
            if c.get("state") != "generating":
                continue
            uid = it.get("uid") or ""
            c.update(state="stopped", stage="Stopped", error="")
            if uid:
                self.msgs.update_uid(uid, card=c)
                if not self._tasks_closing:
                    self._task_drop_uid(uid, "image")
            changed = True
        if changed or not only_if_generating:
            if self._image_cancel is not None:
                self._image_cancel.set()
            self._image_cancel = None
            self._set_busy(False)
            if changed:
                self._persist()
        return changed

    def _image_card_stopped(self, uid):
        i, c = self._card(uid)
        return c is not None and c.get("state") == "stopped"

    def _on_image_done(self, uid, res):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_image_done_here(uid, res)
        return self._on_image_done_here(uid, res)

    def _on_image_done_here(self, uid, res):
        if self._image_card_stopped(uid):
            return
        self._task_drop_uid(uid, "image")
        self._image_cancel = None
        self._set_busy(False)
        i, c = self._card(uid)
        fields = {"state": "done", "progress": 1.0, "stage": "Done", "error": "",
                  "path": res.get("path", ""), "url": QUrl.fromLocalFile(res.get("path", "")).toString(),
                  "prompt": res.get("prompt") or (c or {}).get("prompt", ""),
                  "label": res.get("label") or (c or {}).get("label", ""),
                  "model": res.get("model") or (c or {}).get("model", ""),
                  "width": res.get("width"), "height": res.get("height"),
                  "steps": res.get("steps"), "seed": res.get("seed"),
                  "elapsed_s": res.get("elapsed_s") or 0}
        if c is not None:
            c.update(fields)
            self.msgs.update_uid(uid, card=c)
            self._persist()
        self.imageFinished.emit(uid, "")

    def _on_image_failed(self, uid, err):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_image_failed_here(uid, err)
        return self._on_image_failed_here(uid, err)

    def _on_image_failed_here(self, uid, err):
        if self._image_card_stopped(uid):
            return
        if not self._tasks_closing:
            self._task_drop_uid(uid, "image")
        self._image_cancel = None
        self._set_busy(False)
        if not self._comfy_online or "not running" in (err or ""):
            self._comfy_online = False
            self.imageGenChanged.emit()
        i, c = self._card(uid)
        cancelled = (err or "").strip().lower() in ("cancelled", "canceled", "stopped")
        if c is not None:
            if cancelled:
                c.update(state="stopped", stage="Stopped", error="")
            else:
                c.update(state="error", stage="Failed", error=err or "generation failed")
            self.msgs.update_uid(uid, card=c)
            self._persist()
        self.imageFinished.emit(uid, "" if cancelled else (err or "generation failed"))


    # ---------- video skill ----------
    def video_download_snapshot(self):
        return self._video_downloader.snapshot()

    def _video_model(self):
        p = self._plugins.get("video")
        m = p.get("model") if p is not None else vg.DEFAULT_MODEL
        return m if m in vg.MODELS else vg.DEFAULT_MODEL

    def _video_ensure_download(self):
        model = self._video_model()
        if vg.model_ready(model):
            return False
        return self._video_downloader.start(model)

    def _on_video_download(self, snap):
        self._note_download_task("video", snap)
        self._on_video_download_here(snap)
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is not None and sess["state"].get("_video_waiting"):
                with self._route_to(cid):
                    self._on_video_download_here(snap, emit=False)

    def _on_video_download_here(self, snap, emit=True):
        if emit:
            self.pluginsChanged.emit()
        job = getattr(self, "_video_waiting", None)
        if not job:
            return
        if snap.get("model") != job["model"]:
            return
        uid = job["uid"]
        if self._video_cancel is not None and self._video_cancel.is_set():
            return
        if snap.get("state") == "waiting_network":
            self._video_status(uid, f"Waiting for network… ({snap.get('percent', 0)}%)")
        elif snap.get("state") == "downloading":
            self._video_status(uid, f"Downloading video model {snap.get('percent', 0)}% "
                                    f"({vg.fmt_mb(snap.get('done'))} / {vg.fmt_mb(snap.get('total'))})…")
        elif snap.get("state") == "done" or vg.model_ready(job["model"]):
            self._video_waiting = None
            self._run_video_job(job)
        elif snap.get("state") in ("error", "cancelled"):
            if self._video_downloader.running and self._video_downloader.model_id == job["model"]:
                return  # a newer download of the same model is running
            self._video_waiting = None
            msg = ("Video model download failed: " + (snap.get("error") or "")) if snap.get("state") == "error" \
                else "Video model download was cancelled."
            self._finish_video(uid, None, msg)

    @Slot()
    def cancelVideoDownload(self):
        self._video_downloader.cancel()

    @Slot()
    def retryVideoDownload(self):
        if self._plugins.enabled("video"):
            self._video_downloader.start(self._video_model())

    def _turn_attachments(self):
        current, _earlier = sctx.split_attachments(self.msgs.items)
        images = [e["path"] for e in current if e["type"] == "image"]
        videos = [e["path"] for e in current if e["type"] == "video"]
        audios = [e["path"] for e in current if e["type"] == "audio"]
        return images, videos, audios

    def _skill_context(self, text, sel=None):
        """Prior context of THIS chat for a skill prompt enhancer (follow-ups only) + reference note."""
        current, _earlier = sctx.split_attachments(self.msgs.items)
        has_current_media = any(e.get("type") in ("image", "video", "audio") for e in current)
        # A request sent with a new attachment is about that attachment: earlier scenes are only
        # background when the request explicitly refers back to earlier turns.
        ctx = (sctx.recent_context(self.msgs.items, text)
               if sctx.allow_prior_context(text, has_current_media) else "")
        note = sctx.refs_note(sel) if sel else ""
        parts = []
        if ctx:
            parts.append(sctx.CONTEXT_INSTRUCTION + "Prior context:\n" + ctx)
        if note:
            parts.append(note)
        return "\n\n".join(parts)

    def _maybe_image_turn(self, text):
        """Route an explicit request for a new image based on an attached image to the Image skill."""
        if not text or not self._plugins.enabled("image"):
            return False
        targets = plug_video.attached_generation_targets(text)
        if "image" not in targets:
            return False
        if "video" in targets and self._plugins.enabled("video"):
            return False
        images, videos, _audios = self._turn_attachments()
        if videos:
            return False
        if not images:
            sel = sctx.select_references(self.msgs.items, sctx.fix_skill_typos(text), want=("image",))
            images = list(sel.get("images") or [])
        if not images:
            return False
        self._reuse_image_user_message = True
        try:
            self.generateImage(text)
        finally:
            self._reuse_image_user_message = False
        return True

    def _maybe_video_turn(self, text):
        if self._plugins.enabled("image"):
            targets = plug_video.attached_generation_targets(text)
            if targets == ["image"] or (targets and "image" in targets and not self._plugins.enabled("video")):
                images, videos, _ = self._turn_attachments()
                if not images and not videos:
                    sel = sctx.select_references(self.msgs.items, sctx.fix_skill_typos(text), want=("image",))
                    images = list(sel.get("images") or [])
                if images and not videos:
                    return self._maybe_image_turn(text)
        if not self._plugins.enabled("video"):
            return False
        images, videos, audios = self._turn_attachments()
        sel = None
        if not images and not videos:
            sel = sctx.select_references(self.msgs.items, sctx.fix_skill_typos(text), want=("image", "video"))
            if sel["source"]:
                images, videos = list(sel["images"]), list(sel["videos"])
        route = plug_video.video_route(text, has_video=bool(videos), has_image=bool(images))
        if not route:
            return False
        text = sctx.fix_skill_typos(text)
        ref_image = images[0] if images else ""
        if route == "i2v" and len(images) > 1:
            sheet = sctx.make_reference_sheet(images, IMAGES / ("refs-" + uuid.uuid4().hex[:10] + ".png"))
            ref_image = sheet or ref_image
        if sel is None:
            cur, _e = sctx.split_attachments(self.msgs.items)
            sel = {"refs": [e for e in cur if e["type"] in ("image", "video")], "source": "current"}
        skill_ctx = self._skill_context(text, sel if images else None)
        p = self._plugins.get("video")
        model = self._video_model()
        # No Style setting any more: the style comes only from the prompt text (and the prompt enhancer).
        # A stale "style" left in saved settings is ignored.
        style = plug_video.detect_style(text) or "default"
        import video_long as vl
        seconds, duration_note = vl.resolve_duration(
            text, p.get("duration"), is_edit=plug_video.is_edit_request(text, bool(videos)))
        try:
            strength = float(p.get("strength") or 0.6)
        except (TypeError, ValueError):
            strength = 0.6
        job = {"model": model, "style": style, "seconds": seconds, "strength": strength,
               "durationNote": duration_note, "request": text,
               "enhance": bool(p.get("enhance")) if p.get("enhance") is not None else True,
               "chat_model": self._current_model,
               "prompt": plug_video.clean_prompt(text), "image": ref_image,
               "video": videos[-1] if videos else "", "edit": None, "context": skill_ctx,
               "reference_images": list(images),
               "extra_videos": videos[:-1] if len(videos) > 1 else [],
               "audio": audios[-1] if audios else ""}
        job["kind"] = route
        if route == "edit":
            job["edit"] = vg.parse_edit(text)
        if job["kind"] == "i2v" and "i2v" not in vg.model_info(model)["modes"]:
            job["model"] = "ltx-2b"  # Wan 2.1 1.3B is text-to-video only
        self._start_video(job)
        return True

    def _video_status(self, uid, line):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._video_status_here(uid, line)
        return self._video_status_here(uid, line)

    def _video_status_here(self, uid, line):
        i, c = self._card(uid)
        if c is not None and c.get("state") == "generating":
            c.update(stage=line)
            self.msgs.update_uid(uid, card=c)

    def _start_video(self, job):
        uid = uuid.uuid4().hex[:10]
        self._bind_uid(uid)
        VIDEOS.mkdir(parents=True, exist_ok=True)
        dest = VIDEOS / f"{uid}.mp4"
        labels = {"t2v": "Text to video", "i2v": "Image to video", "v2v": "Video restyle", "edit": "Video edit"}
        info = vg.model_info(job["model"])
        job["seconds"] = float(vg.positive(job.get("seconds"), vg.DEFAULT_SECONDS))
        card = {"prompt": job["prompt"], "path": str(dest), "url": "", "poster": "", "posterUrl": "",
                "model": job["model"], "label": "ffmpeg" if job["kind"] == "edit" else info["label"],
                "mode": job["kind"], "modeLabel": labels[job["kind"]],
                "style": (vg.STYLES.get(job["style"]) or {}).get("label", ""),
                "width": 0, "height": 0, "duration": 0, "state": "generating", "progress": 0.0,
                "stage": "Starting…", "error": "", "elapsed_s": 0,
                "originalPrompt": job["prompt"], "enhancedPrompt": "", "enhanced": False,
                "durationNote": job.get("durationNote") or "", "scenario": "", "targetSeconds": job["seconds"]}
        self.msgs.append({"msgRole": "assistant", "kind": "video", "card": card, "uid": uid,
                          "msgText": "", "segments": [], "isNew": True, "modelName": card["label"]})
        self._persist()
        self._set_busy(True)
        self._video_cancel = threading.Event()
        job.update(uid=uid, dest=str(dest))
        self._task_put({"id": f"video-{uid}", "type": "video", "chat_id": self._active_cid(), "uid": uid,
                        "job": json.loads(json.dumps(job))})
        if job["kind"] != "edit" and not vg.model_ready(job["model"]):
            self._video_waiting = job
            snap = self._video_downloader.snapshot()
            if not (self._video_downloader.running and snap.get("model") == job["model"]):
                self._video_downloader.start(job["model"])
            snap = self._video_downloader.snapshot()
            self._video_status(uid, f"Downloading video model {snap.get('percent', 0)}% "
                                    f"({vg.fmt_mb(snap.get('done'))} / {vg.fmt_mb(snap.get('total'))})…")
            return
        self._run_video_job(job)

    def _render_long_video(self, job, dest, cancel, prog, visual_enabled, visual_vram):
        """Videos longer than 30 s: scenario from the chat model, chained scenes, exact length."""
        uid = job["uid"]
        used, enhanced = job["prompt"], False
        chat_model = job.get("chat_model") or ""

        def free_for_llm():
            if chat_model:
                try:
                    vision.free_for_chat(chat_model, OLLAMA, ig.DEFAULT_URL, cancel=cancel)
                except vision.Cancelled:
                    raise vg.VideoCancelled("cancelled")

        if job.get("enhance") and chat_model:
            prog(0.0, "Enhancing the prompt…")
            visual = {}
            if visual_enabled and job.get("image") and job["kind"] == "i2v":
                visual["reference"] = [{"type": "image", "path": job["image"], "name": Path(job["image"]).name}]
            if visual_vram:
                free_for_llm()
            used, enhanced = vg.enhance_prompt(job["prompt"], job["style"], chat_model, mode=job["kind"],
                                               cancel=cancel, context=job.get("context") or "", **visual)

        def on_scenario(text, written):
            self.worker.videoScenario.emit(uid, text, bool(written))

        work = Path(dest).parent / f"{Path(dest).stem}_scenes"
        res = vl.render_long(used, dest, float(vg.positive(job.get("seconds"), vg.DEFAULT_SECONDS)), model_id=job["model"], style=job["style"],
                             mode=job["kind"], image_path=job["image"], strength=job["strength"],
                             on_progress=prog, cancel=cancel, work_dir=work, on_scenario=on_scenario,
                             user_request=job.get("request") or job["prompt"], chat_model=chat_model,
                             context=job.get("context") or "", free_for_llm=free_for_llm)
        res["_used"], res["_enhanced"] = used, enhanced
        return res

    def _run_video_job(self, job):
        job["seconds"] = float(vg.positive(job.get("seconds"), vg.DEFAULT_SECONDS))
        uid, dest, cancel = job["uid"], Path(job["dest"]), self._video_cancel
        w = self.worker
        visual_enabled = self._chat_preparation_enabled()
        visual_vram = visual_enabled and self._comfy_jobs_active() <= 1

        def prog(frac, stage):
            w.videoProgress.emit(uid, float(frac), str(stage))

        def job_fn():
            try:
                if cancel is not None and cancel.is_set():
                    raise vg.VideoCancelled("cancelled")
                if job["kind"] == "edit":
                    prog(0.05, "Editing video…")
                    vg.edit_video(job["video"], dest, job["edit"], overlay_image=job["image"],
                                  cancel=cancel, on_progress=prog,
                                  extra_videos=job.get("extra_videos") or [], audio_path=job.get("audio") or "")
                    res = {"path": str(dest), **vg.probe(dest)}
                elif job["kind"] in ("t2v", "i2v") and float(vg.positive(job.get("seconds"), vg.DEFAULT_SECONDS)) > vl.LONG_THRESHOLD:
                    res = self._render_long_video(job, dest, cancel, prog, visual_enabled, visual_vram)
                    used, enhanced = res.pop("_used"), res.pop("_enhanced")
                else:
                    used = job["prompt"]
                    enhanced = False
                    if job.get("enhance") and job.get("chat_model"):
                        prog(0.01, "Enhancing the prompt…")
                        visual = {}
                        if visual_enabled:
                            ref = job.get("image") if job["kind"] == "i2v" else job.get("video") if job["kind"] == "v2v" else ""
                            if ref:
                                visual["reference"] = [{"type": "image" if job["kind"] == "i2v" else "video",
                                                        "path": ref, "name": Path(ref).name}]
                            if visual_vram:
                                try:
                                    vision.free_for_chat(job["chat_model"], OLLAMA, ig.DEFAULT_URL, cancel=cancel)
                                except vision.Cancelled:
                                    raise vg.VideoCancelled("cancelled")
                        used, enhanced = vg.enhance_prompt(job["prompt"], job["style"], job["chat_model"],
                                                           mode=job["kind"], cancel=cancel,
                                                           context=job.get("context") or "", **visual)
                    prog(0.03, "Generating video…")
                    res = vg.generate(used, dest, model_id=job["model"], style=job["style"],
                                      seconds=job["seconds"], mode=job["kind"], image_path=job["image"],
                                      video_path=job["video"], strength=job["strength"],
                                      on_progress=prog, cancel=cancel)
                # Use a separate name: assigning to `dest` here would make it local to job_fn,
                # so the earlier uses of the captured `dest` raised UnboundLocalError.
                out = Path(res["path"]) if res.get("path") else dest
                poster = vg.poster(out, out.with_suffix(".jpg"))
                res["poster"] = str(poster) if poster else ""
                if job["kind"] != "edit":
                    res["enhancedPrompt"] = used if enhanced else ""
                    res["enhanced"] = enhanced
                    res["sentPrompt"] = vg.style_prompt(used, job["style"])
                w.videoDone.emit(uid, res)
            except vg.VideoCancelled:
                w.videoFailed.emit(uid, "stopped")
            except Exception as e:
                if cancel is not None and cancel.is_set():
                    w.videoFailed.emit(uid, "stopped")
                else:
                    w.videoFailed.emit(uid, str(e) or e.__class__.__name__)
        threading.Thread(target=job_fn, daemon=True, name=f"video-{uid}").start()

    def _on_video_progress(self, uid, frac, stage):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_video_progress_here(uid, frac, stage)
        return self._on_video_progress_here(uid, frac, stage)

    def _on_video_progress_here(self, uid, frac, stage):
        i, c = self._card(uid)
        if c is not None and c.get("state") == "generating":
            if stage.startswith("Step"):
                stage = "Generating video… " + stage[0].lower() + stage[1:]
            c.update(progress=frac, stage=stage)
            self.msgs.update_uid(uid, card=c)

    def _on_video_scenario(self, uid, text, written):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_video_scenario_here(uid, text, written)
        return self._on_video_scenario_here(uid, text, written)

    def _on_video_scenario_here(self, uid, text, written):
        i, c = self._card(uid)
        if c is not None:
            c.update(scenario=text, scenarioWritten=bool(written))
            self.msgs.update_uid(uid, card=c)
            self._persist()

    def _finish_video(self, uid, res, err):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._finish_video_here(uid, res, err)
        return self._finish_video_here(uid, res, err)

    def _finish_video_here(self, uid, res, err):
        if not self._tasks_closing:
            self._task_drop_uid(uid, "video")
        self._video_cancel = None
        self._set_busy(False)
        i, c = self._card(uid)
        if c is not None:
            if res is not None:
                path = res.get("path") or c.get("path", "")
                poster = res.get("poster") or ""
                c.update(state="done", progress=1.0, stage="Done", error="", path=path,
                         url=QUrl.fromLocalFile(path).toString(), poster=poster,
                         posterUrl=QUrl.fromLocalFile(poster).toString() if poster else "",
                         enhancedPrompt=res.get("enhancedPrompt") or "", enhanced=bool(res.get("enhanced")),
                         sentPrompt=res.get("sentPrompt") or "",
                         width=res.get("width") or 0, height=res.get("height") or 0,
                         duration=res.get("duration") or 0, elapsed_s=res.get("elapsed_s") or 0)
            elif err == "stopped":
                c.update(state="stopped", stage="Stopped", error="")
            else:
                c.update(state="error", stage="Failed", error=err or "video generation failed")
            if res is not None and res.get("partial"):
                c.update(modeLabel="Stopped · partial clip")
            if res is not None and res.get("scenario"):
                c.update(scenario=res.get("scenario") or "", scenes=int(res.get("scenes") or 0),
                         scenarioWritten=bool(res.get("scenarioWritten")))
            self.msgs.update_uid(uid, card=c)
            self._persist()

    def _on_video_done(self, uid, res):
        self._finish_video(uid, res, "")

    def _on_video_failed(self, uid, err):
        self._finish_video(uid, None, err)


    # ---------- music skill ----------
    def music_download_snapshot(self):
        return self._music_downloader.snapshot()

    def _music_model(self):
        p = self._plugins.get("music")
        m = p.get("model") if p is not None else mg.DEFAULT_MODEL
        return m if m in mg.MODELS else mg.DEFAULT_MODEL

    def _music_ensure_download(self):
        model = self._music_model()
        if mg.model_ready(model):
            return False
        return self._music_downloader.start(model)

    def _on_music_download(self, snap):
        self._note_download_task("music", snap)
        self._on_music_download_here(snap)
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is not None and sess["state"].get("_music_waiting"):
                with self._route_to(cid):
                    self._on_music_download_here(snap, emit=False)

    def _on_music_download_here(self, snap, emit=True):
        if emit:
            self.pluginsChanged.emit()
        job = getattr(self, "_music_waiting", None)
        if not job:
            return
        if snap.get("model") != job["model"]:
            return
        uid = job["uid"]
        if self._music_cancel is not None and self._music_cancel.is_set():
            return
        if snap.get("state") == "waiting_network":
            self._music_status(uid, f"Waiting for network… ({snap.get('percent', 0)}%)")
        elif snap.get("state") == "downloading":
            self._music_status(uid, f"Downloading music model {snap.get('percent', 0)}% "
                                    f"({mg.fmt_mb(snap.get('done'))} / {mg.fmt_mb(snap.get('total'))})…")
        elif snap.get("state") == "done" or mg.model_ready(job["model"]):
            self._music_waiting = None
            self._run_music_job(job)
        elif snap.get("state") in ("error", "cancelled"):
            if self._music_downloader.running and self._music_downloader.model_id == job["model"]:
                return
            self._music_waiting = None
            msg = ("Music model download failed: " + (snap.get("error") or "")) if snap.get("state") == "error" \
                else "Music model download was cancelled."
            self._finish_music(uid, None, msg)

    @Slot()
    def cancelMusicDownload(self):
        self._music_downloader.cancel()

    @Slot()
    def retryMusicDownload(self):
        if self._plugins.enabled("music"):
            self._music_downloader.start(self._music_model())

    def _turn_audio_attachments(self):
        current, _earlier = sctx.split_attachments(self.msgs.items)
        return [e["path"] for e in current if e["type"] == "audio"]

    def _maybe_music_turn(self, text, _source="", _capture=False):
        if not self._plugins.enabled("music"):
            return False
        audio = [_source] if _source else self._turn_audio_attachments()
        msel = None
        if not audio and (sctx.references_result(text) or sctx.references_file(text)
                          or re.search(r"remix|ремикс", text, re.I)):
            msel = sctx.select_references(self.msgs.items, text, want=("audio",))
            if msel["source"]:
                audio = list(msel["audios"])
            elif re.search(r"remix|ремикс", text, re.I):
                _cur, earlier = sctx.split_attachments(self.msgs.items)
                tracks = [e for e in earlier if e["type"] == "audio"]
                if tracks:
                    audio = [tracks[-1]["path"]]
                    msel = {"refs": [tracks[-1]], "source": "earlier-" + tracks[-1]["origin"]}
        if not plug_music.is_music_request(text, has_audio=bool(audio)):
            return False
        text = sctx.fix_skill_typos(text)
        music_ctx = self._skill_context(text, msel if (msel and audio) else None)
        p = self._plugins.get("music")
        model = self._music_model()
        # No Style setting any more: the style comes only from the prompt (and the prompt enhancer).
        # A stale "style" left in saved settings is ignored.
        style = plug_music.detect_style(text) or "default"
        try:
            seconds = float(p.get("duration") or 30)
        except (TypeError, ValueError):
            seconds = 30.0  # "match" (default): 30 s for text-to-music, source length for a remix
        m = re.search(r"(\d+)\s*(?:s\b|sec\w*|seconds?\b|сек\w*|с\b)", text.lower())
        if m and 5 <= int(m.group(1)) <= 240 and not audio:
            seconds = float(m.group(1))
        try:
            strength = float(p.get("strength") or 0.55)
        except (TypeError, ValueError):
            strength = 0.55
        fmt = p.get("format") if p.get("format") in mg.FORMATS else "mp3"
        if re.search(r"\bwav\b", text, re.I):
            fmt = "wav"
        elif re.search(r"\bmp3\b", text, re.I) and not audio:
            fmt = "mp3"
        job = {"model": model, "style": style, "seconds": seconds, "strength": strength, "format": fmt,
               "enhance": bool(p.get("enhance")) if p.get("enhance") is not None else True,
               "chat_model": self._current_model,
               "prompt": plug_music.clean_prompt(text), "audio": audio[-1] if audio else "",
               "context": music_ctx,
               "lyrics": plug_music.extract_lyrics(text), "language": plug_music.detect_language(text) or "en",
               "effects": None}
        if audio and plug_music.is_effect_request(text, True) and not re.search(r"remix|ремикс", text, re.I):
            job["kind"] = "fx"
            job["effects"] = mg.parse_effects(text)
            src_ext = Path(audio[-1]).suffix.lower().lstrip(".")
            if not re.search(r"\b(?:wav|mp3)\b", text, re.I) and src_ext == "wav":
                job["format"] = "wav"
        elif audio:
            job["kind"] = "remix"
        else:
            job["kind"] = "t2m"
        if _capture:
            return job
        self._start_music(job)
        return True

    def _music_status(self, uid, line):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._music_status_here(uid, line)
        return self._music_status_here(uid, line)

    def _music_status_here(self, uid, line):
        i, c = self._card(uid)
        if c is not None and c.get("state") == "generating":
            c.update(stage=line)
            self.msgs.update_uid(uid, card=c)

    def _start_music(self, job):
        uid = uuid.uuid4().hex[:10]
        self._bind_uid(uid)
        MUSIC.mkdir(parents=True, exist_ok=True)
        dest = MUSIC / f"{uid}.{job['format']}"
        labels = {"t2m": "Text to music", "remix": "Remix", "fx": "Audio effect"}
        info = mg.model_info(job["model"])
        src_name = Path(job["audio"]).name if job["audio"] else ""
        card = {"prompt": job["prompt"], "title": src_name or job["prompt"], "path": str(dest), "url": "",
                "source": src_name, "model": job["model"],
                "label": "ffmpeg / sox" if job["kind"] == "fx" else info["label"],
                "mode": job["kind"], "modeLabel": labels[job["kind"]],
                "style": (mg.STYLES.get(job["style"]) or {}).get("label", ""),
                "effects": mg.effects_label(job["effects"]) if job["effects"] else "",
                "format": job["format"], "duration": 0, "state": "generating", "progress": 0.0,
                "stage": "Starting…", "error": "", "elapsed_s": 0,
                "originalPrompt": job["prompt"], "enhancedPrompt": "", "enhanced": False, "sentPrompt": ""}
        self.msgs.append({"msgRole": "assistant", "kind": "music", "card": card, "uid": uid,
                          "msgText": "", "segments": [], "isNew": True, "modelName": card["label"]})
        self._persist()
        self._set_busy(True)
        self._music_cancel = threading.Event()
        job.update(uid=uid, dest=str(dest))
        self._task_put({"id": f"music-{uid}", "type": "music", "chat_id": self._active_cid(), "uid": uid,
                        "job": json.loads(json.dumps(job))})
        if job["kind"] != "fx" and not mg.model_ready(job["model"]):
            self._music_waiting = job
            snap = self._music_downloader.snapshot()
            if not (self._music_downloader.running and snap.get("model") == job["model"]):
                self._music_downloader.start(job["model"])
            snap = self._music_downloader.snapshot()
            self._music_status(uid, f"Downloading music model {snap.get('percent', 0)}% "
                                    f"({mg.fmt_mb(snap.get('done'))} / {mg.fmt_mb(snap.get('total'))})…")
            return
        self._run_music_job(job)

    def _run_music_job(self, job):
        uid, dest, cancel = job["uid"], Path(job["dest"]), self._music_cancel
        w = self.worker

        def prog(frac, stage):
            w.musicProgress.emit(uid, float(frac), str(stage))

        def job_fn():
            t0 = time.time()
            try:
                if cancel is not None and cancel.is_set():
                    raise mg.MusicCancelled("cancelled")
                if job["kind"] == "fx":
                    prog(0.05, "Applying effects…")
                    res = mg.apply_effects(job["audio"], dest, job["effects"], fmt=job["format"],
                                           cancel=cancel, on_progress=prog)
                    res["elapsed_s"] = round(time.time() - t0, 1)
                else:
                    used = job["prompt"]
                    enhanced = False
                    if job.get("enhance") and job.get("chat_model"):
                        prog(0.01, "Enhancing the music prompt…")
                        used, enhanced = mg.enhance_prompt(job["prompt"], job["style"], job["chat_model"],
                                                           mode=job["kind"], cancel=cancel,
                                                           context=job.get("context") or "")
                    prog(0.03, "Remixing the track…" if job["kind"] == "remix" else "Generating music…")
                    res = mg.generate(used, dest, model_id=job["model"], style=job["style"],
                                      seconds=job["seconds"], mode=job["kind"], audio_path=job["audio"],
                                      strength=job["strength"], lyrics=job["lyrics"], language=job["language"],
                                      fmt=job["format"], on_progress=prog, cancel=cancel)
                    res["enhancedPrompt"] = used if enhanced else ""
                    res["enhanced"] = enhanced
                    res["sentPrompt"] = mg.style_prompt(used, job["style"])
                w.musicDone.emit(uid, res)
            except mg.MusicCancelled:
                w.musicFailed.emit(uid, "stopped")
            except Exception as e:
                if cancel is not None and cancel.is_set():
                    w.musicFailed.emit(uid, "stopped")
                else:
                    w.musicFailed.emit(uid, str(e) or e.__class__.__name__)
        threading.Thread(target=job_fn, daemon=True, name=f"music-{uid}").start()

    def _on_music_progress(self, uid, frac, stage):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_music_progress_here(uid, frac, stage)
        return self._on_music_progress_here(uid, frac, stage)

    def _on_music_progress_here(self, uid, frac, stage):
        i, c = self._card(uid)
        if c is not None and c.get("state") == "generating":
            if stage.startswith("Step"):
                stage = "Generating music… " + stage[0].lower() + stage[1:]
            c.update(progress=frac, stage=stage)
            self.msgs.update_uid(uid, card=c)

    def _finish_music(self, uid, res, err):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._finish_music_here(uid, res, err)
        return self._finish_music_here(uid, res, err)

    def _finish_music_here(self, uid, res, err):
        if not self._tasks_closing:
            self._task_drop_uid(uid, "music")
        self._music_cancel = None
        self._set_busy(False)
        i, c = self._card(uid)
        if c is not None:
            if res is not None:
                path = res.get("path") or c.get("path", "")
                c.update(state="done", progress=1.0, stage="Done", error="", path=path,
                         url=QUrl.fromLocalFile(path).toString(),
                         enhancedPrompt=res.get("enhancedPrompt") or "", enhanced=bool(res.get("enhanced")),
                         sentPrompt=res.get("sentPrompt") or "",
                         effects=res.get("effects") or c.get("effects", ""),
                         format=res.get("format") or c.get("format", "mp3"),
                         duration=res.get("duration") or 0, elapsed_s=res.get("elapsed_s") or 0)
                if res.get("length_note"):
                    c["modeLabel"] = (c.get("modeLabel") or "Remix") + " · " + res["length_note"]
            elif err == "stopped":
                c.update(state="stopped", stage="Stopped", error="")
            else:
                c.update(state="error", stage="Failed", error=err or "music generation failed")
            self.msgs.update_uid(uid, card=c)
            self._persist()

    def _on_music_done(self, uid, res):
        self._finish_music(uid, res, "")

    def _on_music_failed(self, uid, err):
        self._finish_music(uid, None, err)

    @Slot(str, str, str)
    def saveAudioAs(self, src, dest, fmt):
        """Save a generated track, converting to mp3 or wav when the chosen name asks for it."""
        src = QUrl(src).toLocalFile() if src and "://" in src else src
        dest = QUrl(dest).toLocalFile() if dest and "://" in dest else dest
        if not src or not os.path.isfile(src):
            self.errorOccurred.emit("File not found")
            return False
        if not dest:
            return False
        try:
            if Path(dest).suffix.lower() != Path(src).suffix.lower():
                if not Path(dest).suffix:
                    dest = dest + Path(src).suffix
                    shutil.copy2(src, dest)
                else:
                    mg.convert_audio(src, dest)
            else:
                shutil.copy2(src, dest)
            return True
        except Exception as e:
            self.errorOccurred.emit(f"Could not save the file: {e}")
            return False


    # ---------- composer: per-chat drafts and prompt enhancement ----------
    enhanceChanged = Signal()
    enhanceFinished = Signal(bool, str, str)  # ok, text, error (text empty when cancelled)
    composerDraftChanged = Signal()  # the visible chat changed: reload the composer from composerDraft

    def _revert_for(self, cid):
        rv = self._reverts.get(cid)
        if rv is None:
            rv = self._reverts[cid] = pe.RevertState()
        return rv

    def _get_enhancing(self):
        """True only while the composer of the visible chat is being enhanced."""
        return self._visible_cid() in self._enhance_jobs
    enhancing = Property(bool, _get_enhancing, notify=enhanceChanged)

    def _get_can_revert(self):
        return bool(self._revert_for(self._visible_cid()).available)
    canRevertEnhance = Property(bool, _get_can_revert, notify=enhanceChanged)

    def _get_composer_draft(self):
        return self._composer_drafts.get(self._visible_cid(), "")
    composerDraft = Property(str, _get_composer_draft, notify=composerDraftChanged)

    def _get_composer_enhance_note(self):
        return self._enhance_notes.get(self._visible_cid(), "")
    composerEnhanceNote = Property(str, _get_composer_enhance_note, notify=composerDraftChanged)

    def _adopt_new_chat_composer_state(self, cid):
        """The unsaved new chat (key "") just got an id: move its draft, revert and note under that id."""
        if self._route_cid or not cid:
            return
        for d in (self._composer_drafts, self._enhance_notes, self._reverts, self._enhance_jobs,
                  self._staged_attachments):
            if "" in d and cid not in d:
                d[cid] = d.pop("")
            else:
                d.pop("", None)

    def _composer_chat_changed(self):
        """The visible chat changed: the composer shows the new chat's own draft and enhance state."""
        self.composerDraftChanged.emit()
        self.enhanceChanged.emit()
        self.stagedAttachmentsChanged.emit()

    def _drop_composer_state(self, cid):
        job = self._enhance_jobs.pop(cid, None)
        if job is not None:
            job["cancel"].set()
            pe.abort_active(job["cancel"])
        self._composer_drafts.pop(cid, None)
        self._enhance_notes.pop(cid, None)
        self._reverts.pop(cid, None)
        self._staged_attachments.pop(cid, None)
        self.stagedAttachmentsChanged.emit()

    @Slot(str)
    def enhancePrompt(self, text):
        draft = text or ""
        cid = self._visible_cid()
        if cid in self._enhance_jobs or not draft.strip():
            return
        self._enhance_token += 1
        token = self._enhance_token
        cancel = threading.Event()
        self._enhance_jobs[cid] = {"token": token, "cancel": cancel, "draft": draft}
        self._composer_drafts[cid] = draft
        self._enhance_notes.pop(cid, None)
        self.enhanceChanged.emit()
        model = self._current_model
        w = self.worker
        extra = {}
        if self._chat_preparation_enabled():
            staged = list(self._staged_attachments.get(cid) or [])
            attachments = []
            for e in staged:
                if e.get("kind") in ("image", "video"):
                    attachments.append({"type": e["kind"], "path": e.get("path"), "name": e.get("name") or ""})
            if not staged:
                # An attachment sent on its own just before the draft belongs to the next request.
                trailing = []
                for m in reversed(self.msgs.items):
                    if m.get("msgRole") == "user" and (m.get("kind") or "text") in ("file", "image", "audio", "folder"):
                        trailing[0:0] = vision.media_of(m)
                    else:
                        break
                attachments = trailing
            if attachments:
                extra["attachments"] = attachments

        def job():
            try:
                out = pe.enhance(draft, model, cancel=cancel, **extra)
                w.enhanceDone.emit(token, True, out, "")
            except pe.EnhanceCancelled:
                w.enhanceDone.emit(token, False, "", "cancelled")
            except Exception as e:
                w.enhanceDone.emit(token, False, "", str(e) or e.__class__.__name__)
        threading.Thread(target=job, daemon=True, name="enhance-prompt").start()

    @Slot()
    def cancelEnhance(self):
        """Cancel the enhancement of the visible chat's composer only."""
        cid = self._visible_cid()
        job = self._enhance_jobs.pop(cid, None)
        if job is None:
            return
        job["cancel"].set()
        pe.abort_active(job["cancel"])
        self.enhanceChanged.emit()
        self.enhanceFinished.emit(False, "", "")

    def _on_enhance_done(self, token, ok, text, err):
        cid = next((c for c, j in self._enhance_jobs.items() if j["token"] == token), None)
        if cid is None:
            return  # cancelled, or its chat was deleted
        job = self._enhance_jobs.pop(cid)
        if cid in self._deleted_ids:
            return
        visible = cid == self._visible_cid()
        if ok:
            # Always keep the result in that chat's own draft; touch the live composer only if it is shown.
            self._composer_drafts[cid] = text
            self._revert_for(cid).set(job["draft"], text)
            self._enhance_notes.pop(cid, None)
        elif err != "cancelled":
            self._enhance_notes[cid] = err or "Could not enhance the prompt"
        if not visible:
            return
        self.enhanceChanged.emit()
        if err == "cancelled":
            self.enhanceFinished.emit(False, "", "")
        else:
            self.enhanceFinished.emit(bool(ok), text if ok else "", "" if ok else (err or "Could not enhance the prompt"))

    @Slot(str)
    def composerTextChanged(self, text):
        cid = self._visible_cid()
        self._composer_drafts[cid] = text or ""
        rv = self._revert_for(cid)
        if rv.available:
            rv.text_changed(text or "")
            if not rv.available:
                self.enhanceChanged.emit()

    @Slot()
    def composerCleared(self):
        """The composer was emptied by sending (or generating an image) in the visible chat."""
        cid = self._visible_cid()
        self._composer_drafts.pop(cid, None)
        self._enhance_notes.pop(cid, None)

    @Slot(str)
    def setComposerEnhanceNote(self, note):
        cid = self._visible_cid()
        if note:
            self._enhance_notes[cid] = note
        else:
            self._enhance_notes.pop(cid, None)

    @Slot(result=str)
    def revertEnhancedPrompt(self):
        cid = self._visible_cid()
        text = self._revert_for(cid).revert()
        if text is not None:
            self._composer_drafts[cid] = text
        self.enhanceChanged.emit()
        return text if text is not None else ""

    @Slot()
    def clearEnhanceRevert(self):
        rv = self._revert_for(self._visible_cid())
        if rv.available:
            rv.clear()
            self.enhanceChanged.emit()


    # ---------- stems skill ----------
    def _get_stems_playing(self):
        return getattr(self, "_stems_playing", "")
    stemsPlaying = Property(str, _get_stems_playing, notify=stemsPlayingChanged)

    def _on_stems_playing(self, key):
        key = str(key or "")
        if key != self._stems_playing:
            self._stems_playing = key
            self.stemsPlayingChanged.emit()

    def stems_download_snapshot(self):
        return self._stems_downloader.snapshot()

    def _stems_model(self):
        p = self._plugins.get("stems")
        m = p.get("model") if p is not None else sg.DEFAULT_MODEL
        return m if m in sg.MODELS else sg.DEFAULT_MODEL

    def _stems_dereverb(self):
        p = self._plugins.get("stems")
        return bool(p.get("dereverb")) if p is not None else False

    def _stems_ensure_download(self):
        model = self._stems_model()
        dereverb = self._stems_dereverb()
        if sg.model_ready(model, dereverb=dereverb):
            return False
        return self._stems_downloader.start(model, dereverb=dereverb)

    @contextmanager
    def _route_to_uid(self, uid):
        owner = self._owner_of_uid(uid)
        with (self._route_to(owner) if owner else _nullcontext()):
            yield

    def _stems_message(self, uid):
        i = self.msgs.row_of(uid)
        return i, (self.msgs.items[i] if i >= 0 else None)

    def _stems_registry(self):
        if not hasattr(self, "_stems_jobs"):
            self._stems_jobs = {}
        return self._stems_jobs

    def _stems_new_job(self, uid, kind):
        self._ensure_chat()
        self._bind_uid(uid)
        cancel = sg.StemsCancel()
        self._stems_registry()[uid] = {"cancel": cancel, "kind": kind, "token": uuid.uuid4().hex}
        self._stems_cancel = cancel
        self._set_busy(True)
        return self._stems_jobs[uid]

    def _stems_release(self, uid):
        job = self._stems_registry().pop(uid, None)
        if job is not None and self._stems_cancel is job["cancel"]:
            self._stems_cancel = None
        waiting = getattr(self, "_stems_waiting", None)
        if waiting and waiting.get("uid") == uid:
            self._stems_waiting = None
        active = []
        for m in self.msgs.items:
            if m.get("kind") == "stems":
                live = self._stems_jobs.get(m.get("uid"))
                if live is not None and not live["cancel"].is_set():
                    active.append(live)
        self._stems_cancel = active[-1]["cancel"] if active else (
            self._stems_cancel if job is None else None)
        other = any(getattr(self, k, None) is not None for k in
                    ("_translate_cancel", "_image_cancel", "_video_cancel", "_music_cancel"))
        other = other or getattr(self, "_reply", None) is not None
        if not active and not other:
            self._stems_cancel = None
            self._set_busy(False)

    @Slot(str)
    def stopStems(self, uid):
        with self._route_to_uid(uid):
            self._stop_stems(uid)

    def _stop_stems(self, only_uid=None):
        """Immediately stop Stems jobs, including jobs that have not started a worker."""
        jobs = self._stems_registry()
        uids = []
        for m in self.msgs.items:
            uid = m.get("uid")
            if m.get("kind") != "stems" or (only_uid is not None and uid != only_uid):
                continue
            if (m.get("card") or {}).get("state") in STEMS_ACTIVE_STATES or uid in jobs:
                uids.append(uid)
        waiting = getattr(self, "_stems_waiting", None)
        if waiting and (only_uid is None or waiting.get("uid") == only_uid):
            if waiting["uid"] not in uids:
                uids.append(waiting["uid"])
        legacy = getattr(self, "_stems_cancel", None)
        if not uids:
            if only_uid is None and legacy is not None:
                legacy.set()
                self._stems_cancel = None
                if not any(getattr(self, k, None) is not None for k in
                           ("_translate_cancel", "_image_cancel", "_video_cancel", "_music_cancel", "_reply")):
                    self._set_busy(False)
                    self._persist()
            return

        for uid in uids:
            job = jobs.get(uid)
            cancel = job["cancel"] if job is not None else (legacy if only_uid is None or len(uids) == 1 else None)
            if cancel is not None:
                if isinstance(cancel, sg.StemsCancel):
                    cancel.cancel()
                else:
                    cancel.set()
            waiting = getattr(self, "_stems_waiting", None)
            if waiting and waiting.get("uid") == uid:
                self._stems_waiting = None
                dl = getattr(self, "_stems_downloader", None)
                shared = False
                states = [sess.get("state") or {} for sess in self._bg.values()]
                if self._route_cid and self._route_saved_state:
                    states.append(self._route_saved_state)
                for uid2, other in jobs.items():
                    if uid2 == uid or other["cancel"].is_set():
                        continue
                    for st in states + [self._snapshot_run_state()]:
                        w = st.get("_stems_waiting")
                        if w and w.get("uid") == uid2 and w.get("model") == waiting.get("model"):
                            shared = True
                if (dl is not None and not shared and dl.model_id == waiting.get("model")
                        and not getattr(self, "_tasks_closing", False)):
                    try:
                        dl.cancel()
                        self._task_drop("download-stems")
                    except Exception:
                        pass
            _, m = self._stems_message(uid)
            if m:
                c = dict(m.get("card") or {})
                stage = "Stopped"
                if c.get("stems"):
                    kind = (job or {}).get("kind")
                    stage = {"export": "Export stopped", "remix": "Remix stopped",
                             "enhancing": "Enhance stopped"}.get(kind, "AI Mix stopped")
                _stems_log(f"{uid}: stop requested by the app or user at progress {float(c.get('progress') or 0):.2f} "
                           f"({(job or {}).get('kind') or c.get('state')})")
                c.update(state="stopped", stage=stage, error="", interrupted=False)
                self.msgs.update_uid(uid, card=c)
            self._stems_release(uid)
        self._persist()

    def _stems_watch_download(self):
        timer = getattr(self, "_stems_download_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(500)
            timer.timeout.connect(self._stems_poll_downloads)
            self._stems_download_timer = timer
        timer.start()

    def _stems_poll_downloads(self):
        snap = self._stems_downloader.snapshot()
        if getattr(self, "_stems_waiting", None):
            self._on_stems_download_here(snap, emit=False)
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is not None and sess["state"].get("_stems_waiting"):
                with self._route_to(cid):
                    self._on_stems_download_here(snap, emit=False)
        if not getattr(self, "_stems_waiting", None) and not any(
                sess["state"].get("_stems_waiting") for sess in self._bg.values()):
            self._stems_download_timer.stop()

    def _on_stems_download(self, snap):
        self._note_download_task("stems", snap)
        self._on_stems_download_here(snap)
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is not None and sess["state"].get("_stems_waiting"):
                with self._route_to(cid):
                    self._on_stems_download_here(snap, emit=False)

    def _on_stems_download_here(self, snap, emit=True):
        if emit:
            self.pluginsChanged.emit()
        job = getattr(self, "_stems_waiting", None)
        if not job:
            return
        uid = job["uid"]
        live = self._stems_registry().get(uid)
        if live is not None and live["cancel"].is_set():
            self._stems_waiting = None
            return
        try:
            # Use the current state: queued notifications can belong to an earlier download.
            dl = self._stems_downloader
            current = dl.snapshot()
            if current.get("model"):
                snap = current
            state = snap.get("state")
            if sg.model_ready(job["model"], dereverb=job.get("dereverb", False)):
                if state not in ("downloading", "waiting_network") or snap.get("model") != job["model"] or not dl.running:
                    self._stems_waiting = None
                    self._run_stems_job(job)
                    return
            if snap.get("model") != job["model"]:
                self._stems_waiting = None
                self._finish_stems(uid, None,
                    f"Stem Fission download failed: the download switched from {job['model']} to {snap.get('model')}.")
                return
            pct = max(0, min(100, int(snap.get("percent") or 0)))
            if state == "waiting_network":
                self._stems_status(uid, f"Downloading model… {job['model']} — waiting for network ({pct}%)", pct / 100)
            elif state == "downloading":
                self._stems_status(uid, f"Downloading model… {job['model']} {pct}% "
                                   f"({sg.fmt_mb(snap.get('done'))} / {sg.fmt_mb(snap.get('total'))})", pct / 100)
            elif state in ("error", "cancelled", "done", "idle"):
                self._stems_waiting = None
                if state == "cancelled":
                    msg = "Stem Fission download was cancelled."
                elif state == "error":
                    msg = "Stem Fission download failed: " + (snap.get("error") or "unknown error")
                else:
                    msg = f"Stem Fission download failed: {job['model']} weights are missing or incomplete."
                self._finish_stems(uid, None, msg)
                return
            _, m = self._stems_message(uid)
            if m and self._stems_waiting is job:
                c = dict(m.get("card") or {})
                if c.get("state") != "downloading":
                    c["state"] = "downloading"
                    self.msgs.update_uid(uid, card=c)
            if getattr(self, "_stems_waiting", None) is job and not dl.running:
                # The worker ended between reading its state and checking whether it is alive.
                latest = dl.snapshot()
                if latest.get("state") not in ("downloading", "waiting_network"):
                    if latest != snap:
                        self._on_stems_download_here(latest, emit=False)
                else:
                    self._stems_waiting = None
                    self._finish_stems(uid, None, "Stem Fission download failed: the download worker stopped unexpectedly.")
        except Exception as exc:
            self._stems_waiting = None
            self._finish_stems(uid, None, f"Stem Fission download failed: {exc or exc.__class__.__name__}")

    @Slot()
    def cancelStemsDownload(self):
        self._stems_downloader.cancel()

    @Slot()
    def retryStemsDownload(self):
        if self._plugins.enabled("stems"):
            self._stems_downloader.start(self._stems_model(), dereverb=self._stems_dereverb())

    def _stems_status(self, uid, stage, frac=None):
        _, m = self._stems_message(uid)
        if not m:
            return
        c = dict(m.get("card") or {})
        if c.get("state") not in STEMS_ACTIVE_STATES:
            return
        c["stage"] = stage
        if frac is not None:
            c["progress"] = float(frac)
        self.msgs.update_uid(uid, card=c)
        # Save occasional checkpoints so an interrupted card retains its last known progress.
        live = self._stems_registry().get(uid)
        if live is not None and live.get("kind") == "separate":
            now = time.monotonic()
            if now - live.get("_saved_at", 0.0) >= 30.0:
                live["_saved_at"] = now
                self._persist()

    def _find_stems_source(self, text):
        """Find attached audio or video from the current turn (or referenced earlier turn)."""
        current, earlier = sctx.split_attachments(self.msgs.items)
        for e in reversed(current):
            if e["type"] in ("audio", "video"):
                return e["path"], e["type"]
        if sctx.references_result(text) or sctx.references_file(text) or plug_stems.is_stems_request(text, has_audio=True):
            for e in reversed(earlier):
                if e["type"] in ("audio", "video"):
                    return e["path"], e["type"]
        return None, None

    def _maybe_stems_turn(self, text):
        if not self._plugins.enabled("stems"):
            return False
        src_path, src_type = self._find_stems_source(text or "")
        has_audio = src_type == "audio"
        has_video = src_type == "video"
        if not src_path or not Path(src_path).is_file():
            return False
        if not plug_stems.is_stems_request(text or "", has_audio=has_audio, has_video=has_video):
            return False

        p = self._plugins.get("stems")
        model = self._stems_model()
        quality = (p.get("quality") if p is not None else None) or sg.DEFAULT_QUALITY
        preset_def = (p.get("stems") if p is not None else None) or "all"
        preset = plug_stems.detect_preset_override(text or "", default_preset=preset_def)
        dereverb = self._stems_dereverb()

        uid = uuid.uuid4().hex[:12]
        out_dir = STEMS / uid
        wants_remix = bool(re.search(r"\b(?:remix(?:es|ed|ing)?|re-mix)\b|ремикс", text or "", re.I))
        if re.search(r"(?:\bno\b|\bwithout\b|\bdon't\b|\bdo not\b|без|не нужно|не надо|не)\s+(?:make\s+|do\s+|делать\s+|делай\s+)?(?:a\s+)?(?:remix|ремикс)", text or "", re.I):
            wants_remix = False
        remix_job = None
        notice = ""
        remix_mode = ""
        if wants_remix:
            # The remix is built from the separated stems (tempo, pitch, filters, effects),
            # never generated as an unrelated new track, and keeps the source length.
            remix_mode = "stems_remix"
            notice = "Separating stems first. Then a remix will be built from these stems."
        elif plug_stems.wants_ai_mix(text or ""):
            remix_mode = "stems_mix"
            notice = "Separating stems first. Then AI Mix will process each stem and build a mix."
        if model == "v1-Large" and quality in ("high", "highest"):
            slow = (f"v1-Large ({quality}) can take many minutes for a full track. "
                    "The card will show chunk progress and estimated time left. "
                    "Choose Medium quality or v1-Small in Stems settings for faster results.")
            notice = (notice + " " + slow).strip()
        card = {
            "state": "separating",
            "title": Path(src_path).name,
            "file": Path(src_path).name,
            "source": str(src_path),
            "out_dir": str(out_dir),
            "model": model,
            "quality": quality,
            "preset": preset,
            "dereverb": dereverb,
            "progress": 0.0,
            "stage": "Starting Stem Fission...",
            "stems": [],
            "error": "",
            "notice": notice,
        }
        self.msgs.append({"msgRole": "assistant", "kind": "stems", "uid": uid, "card": card,
                          "modelName": model, "content": ""})
        self._stems_new_job(uid, "separate")
        job = {
            "uid": uid,
            "source": str(src_path),
            "out_dir": str(out_dir),
            "model": model,
            "quality": quality,
            "preset": preset,
            "dereverb": dereverb,
            "remix_mode": remix_mode,
            "remix_job": remix_job,
            "request": text or "",
        }
        self._stems_jobs[uid]["spec"] = job
        try:
            if not sg.model_ready(model, dereverb=dereverb):
                self._stems_waiting = job
                card = dict(card, state="downloading", stage="Downloading model… (0%)")
                self.msgs.update_uid(uid, card=card)
                dl = self._stems_downloader
                snap = dl.snapshot()
                if not (dl.running and snap.get("model") == model and dl.dereverb == dereverb
                        and snap.get("state") in ("downloading", "waiting_network") and not dl._cancel.is_set()):
                    dl.start(model, dereverb=dereverb)
                if self._stems_waiting is job:
                    self._on_stems_download_here(dl.snapshot(), emit=False)
                if self._stems_waiting is job:
                    self._stems_watch_download()
            else:
                self._run_stems_job(job)
        except Exception as exc:
            self._finish_stems(uid, None, f"Could not start Stems: {exc or exc.__class__.__name__}")
        self._persist()
        return True

    def _run_stems_job(self, job):
        uid = job["uid"]
        live = self._stems_registry().get(uid)
        if live is None:
            return
        cancel = live["cancel"]
        if cancel.is_set() or live.get("started"):
            return
        live["started"] = True
        self._stems_status(uid, "Starting Stem Fission...", 0.0)
        _, m = self._stems_message(uid)
        if m:
            self.msgs.update_uid(uid, card=dict(m["card"], state="separating"))
        ollama_url = getattr(self, "_url", None) or sg.OLLAMA_URL
        token = live["token"]

        def progress(f, stage):
            if not cancel.is_set():
                self.worker.stemsProgress.emit(uid, float(f), token + "\x1f" + str(stage))

        def _work():
            try:
                if cancel.is_set():
                    return
                res = sg.separate_audio(
                    job["source"],
                    job["out_dir"],
                    model=job["model"],
                    quality=job["quality"],
                    preset=job["preset"],
                    dereverb=job["dereverb"],
                    cancel=cancel,
                    on_progress=progress,
                    ollama_url=ollama_url,
                )
                if not isinstance(res, dict) or not res.get("stems"):
                    raise sg.StemsError("Stem Fission finished without producing any stems.")
                self.worker.stemsDone.emit(uid, dict(res, _stems_token=token))
            except sg.StemsCancelled:
                if cancel.is_set():
                    self.worker.stemsFailed.emit(uid, token + "\x1f" + "stopped")
                else:
                    _stems_log(f"{uid}: separation ended unexpectedly without a cancellation request")
                    self.worker.stemsFailed.emit(
                        uid, token + "\x1f" + "Stem separation ended unexpectedly. Please retry.")
            except Exception as exc:
                message = str(exc) or exc.__class__.__name__
                _stems_log(f"{uid}: separation failed: {message}")
                self.worker.stemsFailed.emit(uid, token + "\x1f" + message)


        try:
            threading.Thread(target=_work, daemon=True, name=f"stems-{uid}").start()
        except Exception as exc:
            self._finish_stems(uid, None, f"Could not start Stem Fission worker: {exc or exc.__class__.__name__}")

    def _stems_token_text(self, uid, value):
        """Return untagged text, or None when the notification belongs to an old job."""
        value = str(value or "")
        if "\x1f" not in value:
            return value
        token, value = value.split("\x1f", 1)
        live = self._stems_registry().get(uid)
        if live is None or live["token"] != token:
            return None
        return value

    def _on_stems_progress(self, uid, frac, stage):
        if self._uid_deleted(uid):
            return
        with self._route_to_uid(uid):
            stage = self._stems_token_text(uid, stage)
            if stage is not None:
                self._stems_status(uid, stage, frac)

    def _finish_stems(self, uid, res, err):
        if self._uid_deleted(uid):
            live = self._stems_registry().pop(uid, None)
            if live is not None:
                live["cancel"].cancel()
            return
        with self._route_to_uid(uid):
            _, m = self._stems_message(uid)
            live = self._stems_registry().get(uid)
            if not m:
                return
            c = dict(m.get("card") or {})
            if c.get("state") not in STEMS_ACTIVE_STATES:
                return
            if live is None and c.get("state") not in ("separating", "starting"):
                return
            if isinstance(res, dict) and res.get("_stems_token"):
                if live is None or res["_stems_token"] != live["token"]:
                    return
            spec = (live or {}).get("spec") or {}
            if res is not None and (not isinstance(res, dict) or not res.get("stems")):
                res, err = None, "Stem Fission finished without producing any stems."
            if res is not None:
                c.update(
                    state="done",
                    progress=1.0,
                    stage="Done",
                    error="",
                    out_dir=res.get("out_dir") or c.get("out_dir", ""),
                    stems=res.get("stems") or [],
                    elapsed_s=res.get("elapsed_s") or 0.0,
                    vram_peak_mb=res.get("vram_peak_mb") or 0.0,
                    device=res.get("device") or "",
                )
                if res.get("model"):
                    c["model"] = res["model"]
                if res.get("notice"):
                    c["notice"] = res["notice"]
                else:
                    c["notice"] = ""
            elif err == "stopped" and (live is None or live["cancel"].is_set()):
                c.update(state="stopped", stage="Stopped", error="")
            else:
                if err == "stopped":
                    err = "Stem separation ended unexpectedly. Please retry."
                c.update(state="error", stage="Failed", error=err or "Separation failed")
            if res is None and spec.get("remix_mode"):
                action = "AI Mix" if spec.get("remix_mode") == "stems_mix" else "remix"
                c["notice"] = f"Stem separation did not finish, so the {action} was not started."
            self.msgs.update_uid(uid, card=c)
            self._stems_release(uid)
            if res is not None and spec.get("remix_mode"):
                is_mix = spec.get("remix_mode") == "stems_mix"
                try:
                    _, cur = self._stems_message(uid)
                    if is_mix:
                        instruction = ("Process each individual stem with its own suitable EQ, compression, levels and effects, "
                                       "then combine the processed stems into one balanced mix. User request: "
                                       + spec.get("request", ""))
                        self._start_stems_mix(uid, dict(cur["card"]), instruction=instruction, remix=False, auto_mix=True)
                        live_mix = self._stems_registry().get(uid)
                        if live_mix is None:
                            raise sg.StemsError("another task is still running. Start AI Mix from this card when it finishes.")
                        notice = "Stems are ready. AI Mix is processing each stem and building a mix…"
                    else:
                        self._start_stems_mix(uid, dict(cur["card"]), instruction=spec.get("request", ""), remix=True)
                        notice = "Stems are ready. Building a remix from these stems…"
                except Exception as exc:
                    action = "AI Mix" if is_mix else "remix"
                    notice = f"Stems are ready. The {action} could not be started: {exc or exc.__class__.__name__}"
                if res.get("notice"):
                    notice += " " + res["notice"]
                _, updated = self._stems_message(uid)
                if updated:
                    self.msgs.update_uid(uid, card=dict(updated["card"], notice=notice))
            self._persist()

    def _on_stems_done(self, uid, res):
        if res is None:
            self._finish_stems(uid, None, "Stem Fission finished without producing any stems.")
        else:
            self._finish_stems(uid, res, "")

    def _on_stems_failed(self, uid, err):
        if self._uid_deleted(uid):
            self._finish_stems(uid, None, str(err))
            return
        with self._route_to_uid(uid):
            value = self._stems_token_text(uid, err)
            if value is not None:
                self._finish_stems(uid, None, value)

    def _stems_card_by_uid(self, uid):
        _, m = self._stems_message(uid)
        return dict(m.get("card") or {}) if m else None

    @Slot(str, str)
    def updateStemsMixState(self, uid, state_json):
        """Persist slider/solo/mute edits from StemsCard into the chat history."""
        _, m = self._stems_message(uid)
        if not m:
            return
        try:
            patch = json.loads(state_json or "{}")
        except Exception:
            return
        c = dict(m.get("card") or {})
        if isinstance(patch.get("stems"), list):
            c["stems"] = patch["stems"]
        self.msgs.update_uid(uid, card=c)
        self._persist()

    @Slot(str, str)
    def playStem(self, uid, stem_name):
        c = self._stems_card_by_uid(uid)
        if not c:
            return
        key = f"{uid}:{stem_name}"
        for s in c.get("stems") or []:
            if s.get("name") == stem_name and s.get("path") and Path(s["path"]).is_file():
                try:
                    self._stem_player.play(key, s["path"])
                except Exception as exc:
                    self.errorOccurred.emit(str(exc))
                return

    @Slot(str)
    def playStemsSync(self, uid):
        key = f"{uid}:__all__"
        if self._stem_player.playing_key == key:
            self._stem_player.stop()
            return
        c = self._stems_card_by_uid(uid)
        if not c or not c.get("stems"):
            return
        stems_map = {s["name"]: s["path"] for s in c["stems"] if s.get("path")}
        plan = {"stems": {s["name"]: {
            "gain_db": s.get("gain_db", 0.0),
            "pan": s.get("pan", 0.0),
            "mute": bool(s.get("mute", False)),
            "solo": bool(s.get("solo", False)),
        } for s in c["stems"]}}

        def _render_and_play():
            try:
                tmp = Path(tempfile.gettempdir()) / f"aigui-sync-{uid}.wav"
                res = sg.render_mix(stems_map, plan, tmp, fmt="wav", normalize_master=False)
                self._stem_player.play(key, res["path"], cleanup_path=res["path"])
            except Exception as exc:
                self.worker.stemsMixFailed.emit(uid, str(exc))

        threading.Thread(target=_render_and_play, daemon=True, name=f"stems-sync-{uid}").start()

    @Slot(str)
    def playStemsMix(self, uid):
        c = self._stems_card_by_uid(uid)
        if c and c.get("mix_path") and Path(c["mix_path"]).is_file():
            try:
                self._stem_player.play(f"{uid}:__mix__", c["mix_path"])
            except Exception as exc:
                self.errorOccurred.emit(str(exc))

    @Slot()
    def stopStemPlayback(self):
        self._stem_player.stop()

    def _stems_labels(self, c):
        return {st.get("name"): st.get("label") for st in c.get("stems") or [] if st.get("label")}

    def _start_stems_mix(self, uid, c, instruction=None, fmt="", remix=False, auto_mix=False):
        if self._busy or uid in self._stems_registry():
            self.errorOccurred.emit("Wait for the current task to finish or stop it before mixing or exporting stems.")
            return
        p = self._plugins.get("stems")
        fmt = (fmt or (p.get("export_format") if p is not None else "wav") or "wav").lower()
        stems_map = {st["name"]: st["path"] for st in c["stems"] if st.get("path")}
        out_dir = Path(c.get("out_dir") or (STEMS / uid))
        ai = instruction is not None and not remix
        mode = "remix" if remix else ("ai_mix" if ai else "export")
        mix_model = (p.get("mix_model") if p is not None else None) or sg.DEFAULT_MIX_MODEL
        ollama_url = getattr(self, "_url", None) or sg.OLLAMA_URL
        source = c.get("source") or ""

        plan = dict(c.get("last_plan") or {})
        stems_cfg = dict(plan.get("stems") or {})
        for st in c["stems"]:
            cur = dict(stems_cfg.get(st["name"]) or {})
            cur.update(gain_db=st.get("gain_db", 0.0), pan=st.get("pan", 0.0),
                       mute=bool(st.get("mute", False)), solo=bool(st.get("solo", False)))
            stems_cfg[st["name"]] = cur
        plan["stems"] = stems_cfg

        live = self._stems_new_job(uid, mode)
        if auto_mix:
            live["auto_mix"] = True
        cancel, token = live["cancel"], live["token"]
        stage = {"remix": f"Remix: planning from stems with {mix_model}...",
                 "ai_mix": f"AI Mix: analyzing stems & asking {mix_model}..."}.get(mode, "Exporting mix...")
        state = {"remix": "remixing", "ai_mix": "mixing"}.get(mode, "exporting")
        c = dict(c, state=state, stage=stage, progress=0.2 if mode != "export" else 0.1,
                 error="", mix_error="", interrupted=False)
        self.msgs.update_uid(uid, card=c)
        labels = self._stems_labels(c)
        frames_hint = int(c.get("source_frames") or 0)

        def _work():
            mix_dir = None
            try:
                if frames_hint > 0:
                    target, _sr = frames_hint, None
                else:
                    target, _sr = sm.source_frames(source, stems_map)
                mix_dir, n = sm.next_mix_dir(out_dir)
                if remix:
                    rplan = sm.plan_remix(stems_map, instruction or "", model=mix_model,
                                          ollama_url=ollama_url, cancel=cancel)
                    if cancel.is_set():
                        raise sg.StemsCancelled("cancelled")
                    self.worker.stemsProgress.emit(uid, 0.45, token + "\x1f" + "Remix: processing stems...")

                    def prog(f, st):
                        if not cancel.is_set():
                            self.worker.stemsProgress.emit(uid, float(f), token + "\x1f" + str(st))
                    res = sm.render_remix_bundle(stems_map, rplan, mix_dir, target_frames=target, fmt=fmt,
                                                 labels=labels, cancel=cancel, on_progress=prog)
                    res["plan"] = dict(res.get("plan") or {}, summary=(res.get("plan") or {}).get("summary", ""))
                else:
                    render_plan = plan
                    if ai:
                        try:
                            render_plan = sg.generate_ai_mix_plan(
                                stems_map, model=mix_model, ollama_url=ollama_url,
                                instruction=instruction or "", cancel=cancel)
                        except sg.StemsCancelled:
                            raise
                        except Exception as exc:
                            if not live.get("auto_mix") or cancel.is_set():
                                raise
                            _stems_log(f"{uid}: automatic AI Mix used local DSP fallback: {exc}")
                            render_plan = plug_stems.default_ai_mix_plan(stems_map.keys())
                            render_plan["summary"] = (
                                f"AI Mix could not get a plan from {mix_model} ({exc}). "
                                "Used local DSP processing for each stem instead.")
                            render_plan["fallback"] = True
                    if cancel.is_set():
                        raise sg.StemsCancelled("cancelled")
                    if ai:
                        self.worker.stemsProgress.emit(uid, 0.7, token + "\x1f" + "AI Mix: rendering DSP mix and processed stems...")
                    res = sm.render_mix_bundle(stems_map, render_plan, mix_dir, target_frames=target, fmt=fmt,
                                               normalize_master=True, labels=labels, cancel=cancel)
                    if ai:
                        res["plan"] = render_plan
                    else:
                        res["plan"] = dict(render_plan, summary="")
                if not isinstance(res, dict) or not res.get("path") or not Path(res["path"]).is_file():
                    raise sg.StemsError("The mixer finished without producing an audio file.")
                res = dict(res, mode=mode, mix_index=n, source=source, _stems_token=token)
                if cancel.is_set():
                    raise sg.StemsCancelled("cancelled")
                self.worker.stemsMixDone.emit(uid, res)
            except Exception as exc:
                if mix_dir is not None:
                    shutil.rmtree(mix_dir, ignore_errors=True)
                if not cancel.is_set():
                    self.worker.stemsMixFailed.emit(uid, token + "\x1f" + (str(exc) or exc.__class__.__name__))

        try:
            threading.Thread(target=_work, daemon=True, name=f"stems-{mode}-{uid}").start()
        except Exception as exc:
            self._on_stems_mix_failed(uid, token + "\x1f" + f"Could not start mixer: {exc or exc.__class__.__name__}")
        self._persist()

    # ---- AI Mix instruction enhancer (wand) ----
    @Slot(str, str)
    def enhanceStemsMix(self, uid, text):
        draft = (text or "").strip()
        if not draft or uid in self._stems_enhance:
            return
        _, m = self._stems_message(uid)
        if not m:
            return
        c = dict(m.get("card") or {})
        if c.get("state") in STEMS_ACTIVE_STATES:
            return
        p = self._plugins.get("stems")
        mix_model = (p.get("mix_model") if p is not None else None) or sg.DEFAULT_MIX_MODEL
        ollama_url = getattr(self, "_url", None) or None
        live = self._stems_new_job(uid, "enhancing")
        cancel = live["cancel"]
        self._stems_enhance[uid] = {"cancel": cancel, "prev": c.get("state") or "done", "draft": draft}
        self.msgs.update_uid(uid, card=dict(c, state="enhancing", stage="Enhancing mix instruction…",
                                            progress=0.0, enhance_error=""))

        def job():
            try:
                out = sm.enhance_mix_instruction(draft, mix_model, cancel=cancel, base=ollama_url)
                self.worker.stemsEnhanceDone.emit(uid, id(cancel), True, out, "")
            except pe.EnhanceCancelled:
                self.worker.stemsEnhanceDone.emit(uid, id(cancel), False, "", "cancelled")
            except Exception as exc:
                self.worker.stemsEnhanceDone.emit(uid, id(cancel), False, "", str(exc) or exc.__class__.__name__)
        threading.Thread(target=job, daemon=True, name=f"stems-enhance-{uid}").start()

    @Slot(str)
    def cancelStemsMixEnhance(self, uid):
        job = self._stems_enhance.get(uid)
        if job is None:
            return
        with self._route_to_uid(uid):
            self._stop_stems(uid)

    def _on_stems_enhance_done(self, uid, token, ok, text, err):
        job = self._stems_enhance.get(uid)
        if job is None or id(job["cancel"]) != token:
            return
        self._stems_enhance.pop(uid, None)
        with self._route_to_uid(uid):
            _, m = self._stems_message(uid)
            live = self._stems_registry().get(uid)
            stopped = job["cancel"].is_set() or err == "cancelled"
            if m:
                c = dict(m.get("card") or {})
                if c.get("state") == "enhancing":
                    c.update(state=job["prev"], stage="Done", progress=1.0)
                if ok and not stopped:
                    c["enhanced_instruction"] = text
                    c["enhance_original"] = job["draft"]
                    c["enhance_error"] = ""
                    c["enhance_seq"] = int(c.get("enhance_seq") or 0) + 1
                elif not stopped:
                    c["enhance_error"] = err or "Could not enhance the instruction"
                self.msgs.update_uid(uid, card=c)
            if live is not None and live.get("kind") == "enhancing":
                self._stems_release(uid)
            self._persist()

    @Slot(str, str)
    def exportStemsMix(self, uid, fmt):
        c = self._stems_card_by_uid(uid)
        if c and c.get("stems"):
            self._start_stems_mix(uid, c, fmt=fmt)

    @Slot(str, str)
    def aiMixStems(self, uid, instruction):
        c = self._stems_card_by_uid(uid)
        if c and c.get("stems"):
            self._start_stems_mix(uid, c, instruction=instruction or "")

    def _on_stems_mix_done(self, uid, res):
        with self._route_to_uid(uid):
            _, m = self._stems_message(uid)
            live = self._stems_registry().get(uid)
            if (self._uid_deleted(uid) or not m or live is None or live["cancel"].is_set()
                    or live["kind"] not in ("ai_mix", "export", "remix")
                    or res.get("_stems_token") != live["token"]):
                if live is None or live["cancel"].is_set() or (
                        res.get("_stems_token") and res.get("_stems_token") != live["token"]):
                    path = res.get("path") if isinstance(res, dict) else None
                    if path and res.get("_stems_token"):
                        try:
                            if isinstance(res, dict) and res.get("out_dir") and sm.MIX_DIR_RE.match(Path(res["out_dir"]).name):
                                shutil.rmtree(res["out_dir"], ignore_errors=True)
                            else:
                                Path(path).unlink(missing_ok=True)
                        except OSError:
                            pass
                return
            if m:
                c = dict(m.get("card") or {})
                c.update(state="done", stage="Done", progress=1.0, error="", mix_error="")
                plan = res.get("plan") or {}
                if plan.get("stems"):
                    c["last_plan"] = plan
                    if res.get("mode") == "ai_mix":
                        c["ai_summary"] = plan.get("summary") or ""
                        new_stems = []
                        for s in c.get("stems") or []:
                            sc = dict(s)
                            ps = plan["stems"].get(sc["name"]) or {}
                            if "gain_db" in ps:
                                sc["gain_db"] = ps["gain_db"]
                            if "pan" in ps:
                                sc["pan"] = ps["pan"]
                            if "mute" in ps:
                                sc["mute"] = bool(ps["mute"])
                            new_stems.append(sc)
                        c["stems"] = new_stems
                self.msgs.update_uid(uid, card=c)

            path = res.get("path") or ""
            if path and Path(path).is_file() and res.get("stems"):
                # Deliver the mix together with its processed stems as a new Stems card.
                mix_uid = uuid.uuid4().hex[:12]
                mode = res.get("mode")
                n = res.get("mix_index") or 1
                kind_label = {"ai_mix": "AI Mix", "remix": "Remix"}.get(mode, "Exported mix")
                plan = res.get("plan") or {}
                src_name = Path(res.get("source") or c.get("source") or c.get("file") or "track").name
                bits = [f"{kind_label} {n}", "built from stems" if mode == "remix" else "DSP mixer"]
                if res.get("lufs") is not None:
                    bits.append(f"{res['lufs']} LUFS")
                if res.get("peak_db") is not None:
                    bits.append(f"Peak {res['peak_db']} dB")
                dur = float(res.get("duration") or 0)
                bits.append(f"{int(dur // 60)}:{dur % 60:04.1f} · same length as the source")
                mcard = {
                    "state": "done", "progress": 1.0, "stage": "Done",
                    "title": f"{kind_label} {n} · {src_name}",
                    "file": src_name,
                    "source": res.get("source") or c.get("source") or "",
                    "source_frames": int(res.get("frames") or 0),
                    "out_dir": res.get("out_dir") or "",
                    "parent_uid": uid,
                    "result_kind": mode,
                    "mix_index": n,
                    "mix_path": path,
                    "mix_url": QUrl.fromLocalFile(path).toString(),
                    "mix_label": "  ·  ".join(bits),
                    "mix_summary": plan.get("summary") or "",
                    "model": plan.get("model") or "DSP",
                    "quality": "",
                    "stems": res.get("stems") or [],
                    "error": "", "mix_error": "",
                    "notice": (f"{kind_label} built from the separated stems, delivered with its processed stems. "
                                if mode == "remix" else
                                f"{kind_label} delivered with its processed stems. ")
                               + "Play, mute, solo or adjust each processed stem and mix again.",
                }
                if mode == "remix":
                    mcard["ai_summary"] = plan.get("summary") or ""
                self.msgs.append({"msgRole": "assistant", "kind": "stems", "uid": mix_uid, "card": mcard,
                                  "modelName": f"{kind_label} (stems)", "content": ""})
                self._bind_uid(mix_uid)
            self._stems_release(uid)
            self._persist()

    def _on_stems_mix_failed(self, uid, err):
        if self._uid_deleted(uid):
            return
        with self._route_to_uid(uid):
            if "\x1f" not in str(err):
                self.errorOccurred.emit(f"Stem playback failed: {err}")
                return
            err = self._stems_token_text(uid, err)
            if err is None:
                return
            _, m = self._stems_message(uid)
            if m:
                c = dict(m.get("card") or {})
                if c.get("state") in ("mixing", "exporting"):
                    c.update(state="done", stage="Done", mix_error=f"Stem mix failed: {err}")
                    self.msgs.update_uid(uid, card=c)
            self._stems_release(uid)
            self._persist()
            self.errorOccurred.emit(f"Stem mix failed: {err}")

    # ---------- chat Library ----------
    libraryChanged = Signal()
    libraryOpenRequested = Signal(str)          # chat id whose Library should be shown
    libraryJumpRequested = Signal(str, int)     # uid, row of the message to scroll to
    libraryExtractDone = Signal(str, str)       # video path, extracted audio path

    def _library_init(self):
        self._library = {"chatId": "", "title": "", "items": [], "count": 0, "totalSize": 0, "totalSizeText": ""}
        self._library_token = 0
        self._library_open_cid = ""
        self.worker.libraryDone.connect(self._on_library_done)
        self.worker.libraryExtracted.connect(self._on_library_extracted)

    def _get_library(self):
        return self._library
    library = Property("QVariantMap", _get_library, notify=libraryChanged)

    def _library_source(self, cid):
        """(chat dict, in-memory messages or None) for chat cid, visible, parked or on disk."""
        cid = str(cid or "")
        if self._chat and self._chat.get("id") == cid and self.msgs._route is None:
            return self._chat, list(self.msgs._view_items)
        if cid in self._bg:
            sess = self._bg[cid]
            return sess["chat"], list(sess.get("items") or [])
        try:
            return json.loads((CHATS / f"{cid}.json").read_text()), None
        except Exception:
            return None, None

    @Slot(str)
    def requestLibrary(self, cid):
        """Ask the UI to open the Library of a chat (from the sidebar chat menu)."""
        cid = str(cid or "") or self._visible_cid()
        if cid:
            self.libraryOpenRequested.emit(cid)

    @Slot(str)
    def loadLibrary(self, cid):
        """Build the Library of chat cid in a background thread; libraryChanged fires when ready."""
        cid = str(cid or "") or self._visible_cid()
        self._library_open_cid = cid
        self._library_token += 1
        token = self._library_token
        chat, items = self._library_source(cid)
        chat = dict(chat or {"id": cid})
        thumbs = DATA / "thumbs"

        def _work():
            try:
                lib = library.collect(chat, items, thumbs_dir=thumbs, make_thumbs=True)
            except Exception as exc:
                lib = {"chatId": cid, "title": chat.get("title") or "", "items": [], "count": 0,
                       "totalSize": 0, "totalSizeText": "", "error": str(exc)}
            self.worker.libraryDone.emit(token, cid, lib)

        threading.Thread(target=_work, daemon=True, name="library-index").start()

    def _on_library_done(self, token, cid, lib):
        if token != self._library_token or cid != self._library_open_cid:
            return
        self._library = lib
        self.libraryChanged.emit()

    @Slot()
    def refreshLibrary(self):
        if self._library_open_cid:
            self.loadLibrary(self._library_open_cid)

    def _library_item(self, path):
        p = library.norm_path(path)
        for it in self._library.get("items") or []:
            if it.get("path") == p:
                return it
        return None

    def _library_ensure_chat(self, cid):
        """Make chat cid the visible chat (Library actions attach to its composer)."""
        cid = str(cid or "")
        if cid and cid != self._visible_cid():
            self.openChat(cid)
        return not cid or cid == self._visible_cid()

    @Slot(str, result=bool)
    def libraryOpen(self, path):
        return self.openFile(library.norm_path(path))

    @Slot(str, result=bool)
    def libraryShowInFolder(self, path):
        p = Path(library.norm_path(path))
        folder = p if p.is_dir() else p.parent
        if not folder.is_dir():
            self.errorOccurred.emit("Folder not found")
            return False
        if p.is_dir():
            return launch_external(p)
        return ext.show_in_folder(str(p))

    @Slot(str)
    def libraryCopyPath(self, path):
        QGuiApplication.clipboard().setText(library.norm_path(path))
        self.noticeOccurred.emit("Path copied")

    @Slot(str, str, result=bool)
    def libraryJump(self, cid, path):
        it = self._library_item(path)
        if not it:
            return False
        if not self._library_ensure_chat(cid):
            return False
        uid = it.get("uid") or ""
        row = self.msgs.row_of(uid) if uid else -1
        if row < 0:
            row = int(it.get("row", -1))
        if row < 0 or row >= len(self.msgs._view_items):
            self.errorOccurred.emit("The message for this file is no longer in the chat")
            return False
        self.libraryJumpRequested.emit(uid, row)
        return True

    def _library_edit_chat(self, cid, fn):
        """Apply fn(chat, items_or_None) to chat cid wherever it lives, then save it."""
        cid = str(cid or "")
        if self._chat and self._chat.get("id") == cid and self.msgs._route is None:
            fn(self._chat, self.msgs)
            self._persist()
            return True
        if cid in self._bg:
            with self._route_to(cid):
                fn(self._chat, self.msgs)
                self._persist()
            return True
        path = CHATS / f"{cid}.json"
        try:
            data = json.loads(path.read_text())
        except Exception as e:
            self.errorOccurred.emit(f"Could not update the chat: {e}")
            return False
        fn(data, None)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        tmp.replace(path)
        self._load_index()
        return True

    @Slot(str, str, result=bool)
    def libraryRemove(self, cid, path):
        """Remove a file from the chat Library (and detach attachment cards). The file stays on disk."""
        p = library.norm_path(path)
        it = self._library_item(p)
        refs = list((it or {}).get("refs") or [])

        def _apply(chat, model):
            removed = list(chat.get("libraryRemoved") or [])
            if p not in removed:
                removed.append(p)
            chat["libraryRemoved"] = removed
            if model is None:
                msgs = chat.get("messages") or []
                drop = []
                for ref in refs:
                    if ref.get("kind") == "card":
                        for i, m in enumerate(msgs):
                            if (ref.get("uid") and m.get("uid") == ref.get("uid")) or (
                                    not ref.get("uid") and i == ref.get("row")):
                                if (m.get("kind") in ("file", "audio", "folder")) and i not in drop:
                                    drop.append(i)
                    elif ref.get("kind") == "stem":
                        for m in msgs:
                            if m.get("kind") == "stems" and m.get("uid") == ref.get("uid"):
                                c = dict(m.get("card") or {})
                                c["stems"] = [s for s in (c.get("stems") or []) if s.get("name") != ref.get("stem")]
                                m["card"] = c
                for i in sorted(drop, reverse=True):
                    del msgs[i]
                chat["messages"] = msgs
                return
            drop_uids = []
            for ref in refs:
                if ref.get("kind") == "card":
                    i = model.row_of(ref.get("uid")) if ref.get("uid") else int(ref.get("row", -1))
                    if 0 <= i < len(model.items) and model.items[i].get("kind") in ("file", "audio", "folder"):
                        drop_uids.append(i)
                elif ref.get("kind") == "stem":
                    i = model.row_of(ref.get("uid")) if ref.get("uid") else -1
                    if i >= 0:
                        c = dict(model.items[i].get("card") or {})
                        c["stems"] = [s for s in (c.get("stems") or []) if s.get("name") != ref.get("stem")]
                        if ref.get("uid"):
                            model.update_uid(ref["uid"], card=c)
                        else:
                            model.items[i]["card"] = c
            for i in sorted(set(drop_uids), reverse=True):
                m = model.items[i]
                if m.get("uid"):
                    self._removed_attachments.add(m["uid"])
                model.remove_row(i)

        ok = self._library_edit_chat(cid, _apply)
        if ok:
            self.loadLibrary(cid)
        return ok

    @Slot(str, str, result=bool)
    def libraryDeleteFile(self, cid, path):
        """Delete a file from disk (after explicit confirmation in the UI) and drop it from the Library."""
        p = Path(library.norm_path(path))
        if p.is_dir():
            self.errorOccurred.emit("Folders are not deleted from the Library")
            return False
        try:
            if p.exists():
                p.unlink()
        except OSError as e:
            self.errorOccurred.emit(f"Could not delete the file: {e}")
            return False
        self.libraryRemove(cid, str(p))
        self.noticeOccurred.emit(f"Deleted {p.name}")
        return True

    @Slot(str, str, str, result=bool)
    def libraryStage(self, cid, path, prompt):
        """Stage a Library file in the chat composer and optionally prefill the prompt."""
        p = library.norm_path(path)
        if not os.path.exists(p):
            self.errorOccurred.emit("File not found")
            return False
        if not self._library_ensure_chat(cid):
            return False
        ok = self.stagePath(p)
        prompt = str(prompt or "")
        if ok and prompt:
            self._composer_drafts[self._visible_cid()] = prompt
            self.composerDraftChanged.emit()
        return ok

    @Slot(str, result=bool)
    def libraryPlay(self, path):
        """Play/pause an audio file with the local ffplay preview player."""
        p = library.norm_path(path)
        if not os.path.isfile(p):
            self.errorOccurred.emit("File not found")
            return False
        try:
            self._stem_player.play("library:" + p, p)
        except Exception as exc:
            self.errorOccurred.emit(str(exc))
            return False
        return True

    @Slot(result=str)
    def libraryPlaying(self):
        key = getattr(self._stem_player, "playing_key", "") or ""
        return key[len("library:"):] if key.startswith("library:") else ""

    @Slot(str)
    def libraryExtractAudio(self, path):
        p = library.norm_path(path)
        if not os.path.isfile(p):
            self.errorOccurred.emit("File not found")
            return

        def _work():
            try:
                out = library.extract_audio(p, DATA / "library")
                self.worker.libraryExtracted.emit(p, out)
            except Exception as exc:
                self.worker.libraryExtracted.emit(p, "\x1f" + (str(exc) or "Could not extract audio"))

        threading.Thread(target=_work, daemon=True, name="library-extract-audio").start()

    def _on_library_extracted(self, src, out):
        if out.startswith("\x1f"):
            self.errorOccurred.emit(f"Could not extract audio: {out[1:]}")
            self.libraryExtractDone.emit(src, "")
            return
        cid = self._library_open_cid
        self._library_ensure_chat(cid)
        self.stagePath(out)
        self._composer_drafts[self._visible_cid()] = "Analyze this audio"
        self.composerDraftChanged.emit()
        self.noticeOccurred.emit(f"Audio extracted: {Path(out).name}")
        self.libraryExtractDone.emit(src, out)
        self.loadLibrary(cid)

    @Slot(str, result=str)
    def libraryTextPreview(self, path):
        return library.text_preview(library.norm_path(path))

    # ---------- plugins (skills) ----------
    def _get_plugins(self):
        return self._plugins.describe(lambda n: QUrl.fromLocalFile(str(_icon(n))).toString() if n else "")
    plugins = Property("QVariantList", _get_plugins, notify=pluginsChanged)

    @Slot(str, bool)
    def setPluginEnabled(self, pid, on):
        if self._plugins.set_enabled(pid, bool(on)):
            if pid == "voice":
                self.transcribeChanged.emit()
            if pid == "video":
                if on:
                    self._video_ensure_download()
                else:
                    self._video_downloader.cancel()
            if pid == "music":
                if on:
                    self._music_ensure_download()
                else:
                    self._music_downloader.cancel()
            if pid == "stems":
                if on:
                    self._stems_ensure_download()
                else:
                    self._stems_downloader.cancel()
            self.pluginsChanged.emit()
            self._save_settings()

    @Slot(str, str, "QVariant")
    def setPluginSetting(self, pid, key, value):
        p = self._plugins.get(pid)
        if p is not None and p.set(key, value):
            self.pluginsChanged.emit()
            if pid == "image":
                self.imageGenChanged.emit()
            if pid == "video" and key == "model" and self._plugins.enabled("video"):
                self._video_ensure_download()
            if pid == "music" and key == "model" and self._plugins.enabled("music"):
                self._music_ensure_download()
            if pid == "stems" and key in ("model", "dereverb") and self._plugins.enabled("stems"):
                self._stems_ensure_download()
            self.pluginsChanged.emit()
            self._save_settings()

    @Slot(str, str)
    def openPlugin(self, pid, text):
        """Ask the window to open a skill popup (optionally with text, e.g. a message to translate)."""
        if self._plugins.get(pid) is not None:
            self.pluginOpenRequested.emit(pid, text or "")

    @Slot(str, str, str)
    def translateText(self, rid, text, language):
        """Translate on a worker thread; the answer arrives through pluginResult(rid, ok, text)."""
        if not self._plugins.enabled("translator"):
            self.pluginResult.emit(rid, False, "The Translator skill is turned off.")
            return
        translator = self._plugins.get("translator")
        model = translator.translation_model() if hasattr(translator, "translation_model") else self._current_model
        lang = language or translator.get("target")

        def work():
            try:
                self.pluginResult.emit(rid, True, plug_translator.translate(text, lang, model))
            except Exception as e:
                self.pluginResult.emit(rid, False, str(e) or e.__class__.__name__)
        threading.Thread(target=work, daemon=True, name="translate").start()

    def attached_audio_paths(self):
        return [(m.get("card") or {}).get("path", "") for m in self.msgs.items if (m.get("kind") or "") == "audio"]

    def queue_image_from_tool(self, prompt):
        prompt = (prompt or "").strip()
        if not prompt:
            return False, "empty prompt"
        if not self._comfy_online and not ig.ping().get("ok"):
            return False, "ComfyUI is not running"
        self._deferred_image = prompt
        return True, "Image generation will start when this reply is finished; the picture appears in the chat."

    def _run_deferred_image(self, cid=""):
        if cid and cid in self._deleted_ids:
            return
        with self._route_to(cid if cid in self._bg else ""):
            self._run_deferred_image_here()

    def _run_deferred_image_here(self):
        prompt, self._deferred_image = self._deferred_image, ""
        if prompt and not self._busy:
            self.generateImage(prompt)


    # ---------- Translator skill: deterministic routing of chat translation requests ----------
    def _turn_files(self):
        """Text files attached to the current (latest) user turn (a stopped / empty reply in between
        does not detach them)."""
        items = self.msgs.items
        a = sctx.anchor_index(items)
        idx = set()
        j = a - 1
        while j >= 0 and (sctx._is_attachment(items[j]) or sctx._transparent(items[j])):
            idx.add(j)
            j -= 1
        j = a + 1
        while j < len(items) and sctx._is_attachment(items[j]):
            idx.add(j)
            j += 1
        return [items[i] for i in sorted(idx) if (items[i].get("kind") or "") == "file"
                and (items[i].get("card") or {}).get("fileKind") == "text"]

    def _previous_message_text(self):
        for m in reversed(self.msgs.items[:-1]):
            if (m.get("kind") or "text") == "text" and (m.get("msgText") or "").strip():
                # skip the user request itself
                if m is self.msgs.items[-1]:
                    continue
                return m["msgText"].strip()
        return ""

    def _maybe_translate_turn(self, text):
        if not self._plugins.enabled("translator"):
            return False
        req = plug_translator.parse_request(text)
        if req is None:
            return False
        lang, payload = req
        files = self._turn_files()
        if not files and sctx.references_file(text):
            earlier = sctx.earlier_text_files(self.msgs.items)
            if earlier:
                files = [earlier[-1]]
        jobs = []
        if files and payload and not re.search(r"[:：\"\u201c\u00ab]", text):
            # with a file attached, leftover words such as "and save as pdf" are not text to translate
            payload = ""
        if payload:
            jobs.append({"kind": "text", "text": payload})
        for f in files:
            jobs.append({"kind": "file", "card": f.get("card") or {}})
        if not jobs:
            prev = self._previous_message_text()
            if not prev:
                return False
            jobs.append({"kind": "text", "text": prev})
        instructions = plug_translator.extract_instructions(text, bool(files))
        out_format = plug_translator.detect_output_format(text)
        self._start_translation(jobs, lang, instructions=instructions, out_format=out_format)
        return True

    def _start_translation(self, jobs, lang, instructions="", out_format="", resume=None):
        tr = self._plugins.get("translator")
        lang = lang or tr.get("target") or "English"
        model = tr.translation_model() if hasattr(tr, "translation_model") else self._current_model
        if resume:
            uid = resume["uid"]
            model = resume.get("model") or model
            if not any(m.get("uid") == uid for m in self.msgs.items):
                self.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                                  "streaming": True, "isNew": True, "modelName": "Translator", "uid": uid,
                                  "toolLog": [], "stats": ""})
            else:
                self.msgs.update_uid(uid, streaming=True, msgText="", segments=[])
        else:
            uid = uuid.uuid4().hex[:10]
            self.msgs.append({"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                              "streaming": True, "isNew": True, "modelName": "Translator", "uid": uid,
                              "toolLog": [], "stats": ""})
        self._bind_uid(uid)
        task_id = f"translate-{uid}"
        ckpt = (task_state.load_checkpoint(DATA, task_id) if resume else None) or {}
        ck_lock = threading.Lock()
        ckpt.setdefault("outputs", [])
        ckpt.setdefault("notes", [])
        ckpt.setdefault("chunks", [])
        ckpt.setdefault("job", 0)
        self._task_put({"id": task_id, "type": "translate", "chat_id": self._active_cid(), "uid": uid,
                        "jobs": jobs, "lang": lang, "instructions": instructions, "out_format": out_format,
                        "model": model})
        self._persist()
        self._set_busy(True)
        cancel = threading.Event()
        self._translate_cancel = cancel

        def fmt_time(sec):
            sec = int(max(0, sec))
            if sec < 60:
                return f"{sec} s"
            if sec < 3600:
                return f"{sec // 60} min"
            return f"{sec // 3600} h {sec % 3600 // 60} min"

        def progress_line(done, total, elapsed, label=""):
            if total <= 1:
                return ""
            pct = int(done * 100 / total)
            line = f"Translating part {min(done + 1, total)}/{total} ({pct}%)"
            if done >= 1 and done < total:
                line += f" · ~{fmt_time(elapsed / done * (total - done))} left"
            elif elapsed >= 1:
                line += f" · {fmt_time(elapsed)} elapsed"
            return (f"{label}: " if label else "") + line + "…"

        def save_ck():
            with ck_lock:
                task_state.save_checkpoint(DATA, task_id, json.loads(json.dumps(ckpt)))

        def job():
            outputs, notes = list(ckpt["outputs"]), list(ckpt["notes"])
            try:
                for ji, j in enumerate(jobs):
                    if ji < int(ckpt.get("job") or 0):
                        continue
                    resume_chunks = list(ckpt["chunks"]) if ji == int(ckpt.get("job") or 0) else []
                    if cancel.is_set():
                        raise plug_translator.TranslationCancelled()
                    if j["kind"] == "text":
                        def prog_text(done, total, elapsed):
                            line = progress_line(done, total, elapsed)
                            if line:
                                self.translationProgress.emit(uid, line)
                        def wait_text(i, total):
                            line = (f"Connection lost at part {i + 1}/{total} — waiting to resume…" if total > 1
                                    else "Connection lost — waiting for Ollama to return…")
                            self.translationProgress.emit(uid, line)
                        try:
                            def chunk_text(i, piece, ji=ji):
                                with ck_lock:
                                    ckpt["job"] = ji
                                    ckpt["chunks"].append(piece)
                                save_ck()
                                cid = self._chat_of_uid(uid)
                                if cid and piece:
                                    self.chatTokenPulse.emit(cid, len(piece))
                            outputs.append(plug_translator.translate_long(
                                j["text"], lang, model, progress=prog_text, cancelled=cancel.is_set,
                                instructions=instructions, cancel=cancel, on_wait=wait_text,
                                on_chunk=chunk_text, resume_chunks=resume_chunks))
                            with ck_lock:
                                ckpt["outputs"] = list(outputs)
                                ckpt["chunks"] = []
                                ckpt["job"] = ji + 1
                            save_ck()
                        except plug_translator.TranslationCancelled as c:
                            if c.partial.strip():
                                outputs.append(c.partial.strip())
                                outputs.append(f"Translation stopped after {c.done} of {c.total} parts.")
                                self.translationDone.emit(uid, True, "\n\n".join(outputs),
                                                          "\n".join(notes) + f"\x00{lang}\x00{model}")
                                return
                            raise RuntimeError("cancelled")
                        continue
                    card = j["card"]
                    src = Path(card.get("path") or "")
                    name = card.get("file") or src.name
                    try:
                        content = doc_reader.extract_text(src)
                    except doc_reader.DocReadError as e:
                        outputs.append(f"**{name}**: {e}")
                        notes.append(f"{src.name}: {e}")
                        continue
                    except OSError as e:
                        raise RuntimeError(f"could not read {src.name}: {e}")
                    if not content.strip():
                        outputs.append(f"**{name}**: the file contains no text.")
                        continue
                    code = plug_translator.LANG_CODES.get(lang, lang.lower()[:2])

                    def prog_file(done, total, elapsed, label=name):
                        line = progress_line(done, total, elapsed, label if len(jobs) > 1 else "")
                        if line:
                            self.translationProgress.emit(uid, line)

                    def wait_file(i, total):
                        line = (f"Connection lost at part {i + 1}/{total} — waiting to resume…" if total > 1
                                else "Connection lost — waiting for Ollama to return…")
                        self.translationProgress.emit(uid, line)
                    stopped = None
                    try:
                        def chunk_file(i, piece, ji=ji):
                            with ck_lock:
                                ckpt["job"] = ji
                                ckpt["chunks"].append(piece)
                            save_ck()
                            cid = self._chat_of_uid(uid)
                            if cid and piece:
                                self.chatTokenPulse.emit(cid, len(piece))
                        translated = plug_translator.translate_long(
                            content, lang, model, progress=prog_file, cancelled=cancel.is_set,
                            instructions=instructions, cancel=cancel, on_wait=wait_file,
                            on_chunk=chunk_file, resume_chunks=resume_chunks)
                    except plug_translator.TranslationCancelled as c:
                        stopped = c
                        translated = c.partial
                    n_parts = len(plug_translator.split_chunks(content))
                    saved = ""
                    save_error = ""
                    if translated.strip():
                        if out_format == "pdf":
                            dest = src.with_name(f"{_book_stem(src)}.{code}{'.partial' if stopped else ''}.pdf")
                            try:
                                pdf_export.write_pdf(translated, dest, title=_book_stem(src),
                                                     subtitle=f"{lang} translation" + (" (partial)" if stopped else ""))
                                saved = str(dest)
                            except pdf_export.PdfExportError as e:
                                save_error = str(e)
                        if not saved:
                            dest = doc_reader.translated_path(src, code)
                            if out_format == "md":
                                dest = dest.with_suffix(".md")
                            elif out_format == "txt":
                                dest = dest.with_suffix(".txt")
                            if stopped:
                                dest = dest.with_name(f"{dest.stem}.partial{dest.suffix}")
                            try:
                                dest.write_text(translated, encoding="utf-8")
                                saved = str(dest)
                            except OSError as e:
                                save_error = save_error or str(e)
                    head = f"**{name}** → {lang}"
                    if stopped:
                        summary = [head, "",
                                   f"Translation stopped after {stopped.done} of {stopped.total} parts."]
                        if saved:
                            summary.append(f"Partial translation saved: {saved_file_link(saved)}")
                        outputs.append("\n".join(summary))
                        if saved:
                            notes.append(f"Partial translation saved: {saved}")
                        self.translationDone.emit(uid, True, "\n\n".join(outputs),
                                                  "\n".join(notes) + f"\x00{lang}\x00{model}")
                        return
                    if len(translated) > 20_000:
                        excerpt = translated.strip()[:600].rstrip()
                        if len(translated.strip()) > 600:
                            excerpt += "…"
                        block = [head, "",
                                 f"Translated {n_parts} of {n_parts} parts, {len(translated):,} characters.".replace(",", " ")]
                        if saved:
                            block.append(f"Saved: {saved_file_link(saved)}")
                        block += ["", "Beginning:", "", excerpt]
                        outputs.append("\n".join(block))
                    else:
                        outputs.append((head + "\n\n" if len(jobs) > 1 or jobs[0]["kind"] == "text" else "")
                                       + translated.strip())
                        if saved:
                            outputs[-1] += f"\n\nSaved: {saved_file_link(saved)}"
                    if saved:
                        notes.append(f"Saved: {saved}")
                    if save_error and saved:
                        notes.append(f"PDF export failed ({save_error}); saved as text instead.")
                        outputs[-1] += f"\n\nPDF export failed ({save_error}); saved as text instead."
                    elif save_error:
                        outputs[-1] += f"\n\nCould not save the translation: {save_error}"
                    with ck_lock:
                        ckpt["outputs"] = list(outputs)
                        ckpt["notes"] = list(notes)
                        ckpt["chunks"] = []
                        ckpt["job"] = ji + 1
                    save_ck()
                self.translationDone.emit(uid, True, "\n\n".join(outputs), "\n".join(notes) + f"\x00{lang}\x00{model}")
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                self.translationDone.emit(uid, False, "", msg + f"\x00{lang}\x00{model}")
        threading.Thread(target=job, daemon=True, name=f"translate-{uid}").start()

    @Slot(str, str)
    def _on_translation_progress(self, uid, line):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_translation_progress_here(uid, line)
        return self._on_translation_progress_here(uid, line)

    def _on_translation_progress_here(self, uid, line):
        idx = next((i for i, m in enumerate(self.msgs.items) if m.get("uid") == uid), -1)
        if idx < 0 or not self.msgs.items[idx].get("streaming"):
            return
        self.msgs.update_uid(uid, msgText=line, segments=split_segments(line))

    @Slot(str, bool, str, str)
    def _on_translation_done(self, uid, ok, text, meta):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_translation_done_here(uid, ok, text, meta)
        return self._on_translation_done_here(uid, ok, text, meta)

    def _on_translation_done_here(self, uid, ok, text, meta):
        parts = meta.split("\x00")
        note = parts[0] if parts else ""
        lang = parts[1] if len(parts) > 1 else ""
        model = parts[2] if len(parts) > 2 else ""
        self._translate_cancel = None
        if not self._tasks_closing:
            self._task_drop_uid(uid, "translate")
        idx = next((i for i, m in enumerate(self.msgs.items) if m.get("uid") == uid), -1)
        self._set_busy(False)
        if idx < 0:
            return
        if not ok and note == "cancelled":
            body = "Translation stopped."
        elif not ok:
            body = f"Translation failed: {note}"
            note = ""
        else:
            body = text
        stats = f"Translator · {model} · → {lang}" + (" · stopped" if note == "" and not ok and body.endswith("stopped.") else "")
        self.msgs.update_uid(uid, msgText=body, segments=split_segments(body), streaming=False, stats=stats,
                             errorText="" if ok else body)
        if note and ok:
            self.noticeOccurred.emit(note.replace("\n", "  "))
        self._persist()
        self.replyFinished.emit(body, "" if ok else body)

    @Slot(int)
    def translateMessage(self, row):
        """Bubble menu 'Translate': translate that user message into the default target and append the result."""
        items = self.msgs.items
        if row < 0 or row >= len(items) or self._busy:
            return
        text = (items[row].get("msgText") or "").strip()
        if not text:
            return
        if not self._plugins.enabled("translator"):
            self.errorOccurred.emit("The Translator skill is turned off. Turn it on under Skills.")
            return
        self._start_translation([{"kind": "text", "text": text}], "")


    # ---------- composer: staged attachments (shown inside the input box until sent) ----------
    stagedAttachmentsChanged = Signal()

    def _staged_list(self):
        return self._staged_attachments.get(self._visible_cid()) or []

    def _has_staged_here(self):
        return bool(self._staged_list())

    def _get_staged_attachments(self):
        return [dict(e) for e in self._staged_list()]
    stagedAttachments = Property("QVariantList", _get_staged_attachments, notify=stagedAttachmentsChanged)

    def _get_has_staged_attachments(self):
        return self._has_staged_here()
    hasStagedAttachments = Property(bool, _get_has_staged_attachments, notify=stagedAttachmentsChanged)

    @staticmethod
    def _staged_size_label(size):
        size = float(size or 0)
        if size >= 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} MB"
        if size >= 1024:
            return f"{size / 1024:.1f} KB"
        return f"{int(size)} B"

    def _stage_entry(self, entry):
        cid = self._visible_cid()
        lst = self._staged_attachments.setdefault(cid, [])
        if any(e.get("path") == entry.get("path") for e in lst):
            self.stagedAttachmentsChanged.emit()
            return True
        entry["id"] = uuid.uuid4().hex[:10]
        lst.append(entry)
        self.stagedAttachmentsChanged.emit()
        return True

    @Slot(str, result=bool)
    def stagePath(self, url):
        """Stage a dropped, pasted or chosen path in the composer: a folder, audio, or a file."""
        path = _local_path(url)
        if path and os.path.isdir(path):
            return self.stageFolder(url)
        if not path or not os.path.isfile(path):
            self.errorOccurred.emit(f"File not found: {url}")
            return False
        p = Path(path)
        kind = _classify_attachment(p)
        if kind not in ("text", "image", "video", "audio"):
            self.errorOccurred.emit("Unsupported file. Attach documents, text, code, images, videos or audio.")
            return False
        if kind == "text":
            try:
                doc_reader.read_snippet(p, FOLDER_TEXT_PER_FILE)
            except doc_reader.DocReadError as e:
                self.errorOccurred.emit(f"Could not read {p.name}: {e}")
                return False
        label = {"text": "document", "image": "image", "video": "video", "audio": "audio"}[kind]
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        return self._stage_entry({
            "kind": kind,
            "name": p.name,
            "path": str(p),
            "meta": f"{label} · {self._staged_size_label(size)}",
            "preview": QUrl.fromLocalFile(str(p)).toString() if kind == "image" else "",
        })

    @Slot(str, result=bool)
    def stageFolder(self, url):
        """Stage a folder in the composer; it is attached and indexed when the message is sent."""
        path = _local_path(url)
        if not path or not os.path.isdir(path):
            self.errorOccurred.emit(f"Folder not found: {url}")
            return False
        root = Path(path).resolve()
        return self._stage_entry({
            "kind": "folder",
            "name": root.name or str(root),
            "path": str(root),
            "meta": "folder",
            "preview": "",
        })

    @Slot(str, result=bool)
    def removeStagedAttachment(self, entry_id):
        """Remove one staged attachment from the composer before sending."""
        entry_id = str(entry_id or "")
        lst = self._staged_attachments.get(self._visible_cid()) or []
        keep = [e for e in lst if e.get("id") != entry_id]
        if not entry_id or len(keep) == len(lst):
            return False
        if keep:
            self._staged_attachments[self._visible_cid()] = keep
        else:
            self._staged_attachments.pop(self._visible_cid(), None)
        self.stagedAttachmentsChanged.emit()
        return True

    def _clipboard_attachment_urls(self):
        cb = QGuiApplication.clipboard()
        md = cb.mimeData() if cb is not None else None
        if md is None:
            return [], False
        urls = []
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile() and os.path.exists(u.toLocalFile()):
                    urls.append(u.toLocalFile())
        has_image = bool(md.hasImage()) and not cb.image().isNull()
        return urls, has_image

    @Slot(result=bool)
    def clipboardHasAttachment(self):
        """True when the clipboard holds files/folders or an image that can be staged."""
        try:
            urls, has_image = self._clipboard_attachment_urls()
        except Exception:
            return False
        return bool(urls) or has_image

    @Slot(result=int)
    def stageClipboard(self):
        """Paste files/folders or an image from the clipboard into the composer strip."""
        urls, has_image = self._clipboard_attachment_urls()
        n = 0
        for path in urls:
            if self.stagePath(path):
                n += 1
        if n == 0 and has_image:
            img = QGuiApplication.clipboard().image()
            folder = DATA / "pasted"
            try:
                folder.mkdir(parents=True, exist_ok=True)
                dest = folder / (time.strftime("pasted-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6] + ".png")
                if img.save(str(dest), "PNG") and self.stagePath(str(dest)):
                    n += 1
            except OSError as e:
                self.errorOccurred.emit(f"Could not save the pasted image: {e}")
        return n

    def _commit_staged_attachments(self):
        """Move the visible chat's staged attachments into the chat dialog (cards with Open and x)."""
        cid = self._visible_cid()
        items = list(self._staged_attachments.pop(cid, None) or [])
        if not items:
            return 0
        self.stagedAttachmentsChanged.emit()
        n = 0
        for e in items:
            path = e.get("path") or ""
            kind = e.get("kind")
            if kind == "folder":
                ok = self.attachFolder(path)
            elif kind == "audio":
                ok = self.attachAudio(path)
            else:
                ok = self.attachFile(path)
            if ok:
                n += 1
        # Attaching may have created the chat and moved composer state under its id.
        if self._chat:
            self._staged_attachments.pop(self._chat["id"], None)
        self.stagedAttachmentsChanged.emit()
        return n

    @Slot(result=int)
    def commitStagedAttachments(self):
        """Commit staged attachments without a text message (e.g. while a reply is generating)."""
        n = self._commit_staged_attachments()
        if n and self._busy:
            self._abort_stream_silent()
            self._merge_trailing_attachments()
            self._drop_active_reply()
            self._launch_from_history()
        return n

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
        self._task_put({"id": f"audio-{uid}", "type": "audio", "chat_id": self._active_cid(), "uid": uid,
                        "path": path, "asr": bool(self._get_tr())})
        self._run_analysis(uid, path, self._get_tr())
        self._restart_if_generating()
        return True

    def _url_to_path(self, url):
        return _local_path(url)

    @Slot(str, result=bool)
    def attachPath(self, url):
        """Attach a dropped or chosen path: a folder, audio, or a supported text/image file."""
        path = _local_path(url)
        if path and os.path.isdir(path):
            return self.attachFolder(url)
        kind = _classify_attachment(Path(path)) if path and os.path.isfile(path) else None
        if kind == "audio":
            return self.attachAudio(url)
        if kind in ("text", "image", "video"):
            return self.attachFile(url)
        self.errorOccurred.emit("Unsupported file. Attach documents, text, code, images, videos or audio.")
        return False

    @Slot(str, result=bool)
    def attachFile(self, url):
        """Attach a text, code or image file and share it with the model as context."""
        path = _local_path(url)
        if not path or not os.path.isfile(path):
            self.errorOccurred.emit(f"File not found: {url}")
            return False
        p = Path(path)
        kind = _classify_attachment(p)
        if kind not in ("text", "image", "video"):
            self.errorOccurred.emit("Unsupported file. Attach documents, text, code, images, videos or audio.")
            return False
        content, truncated = ("", False)
        if kind == "text":
            try:
                content, truncated = doc_reader.read_snippet(p, FOLDER_TEXT_PER_FILE)
            except doc_reader.DocReadError as e:
                self.errorOccurred.emit(f"Could not read {p.name}: {e}")
                return False
        self._ensure_chat()
        uid = uuid.uuid4().hex[:10]
        card = {
            "file": p.name,
            "path": str(p),
            "fileKind": kind,
            "size_kb": round(p.stat().st_size / 1024, 1),
            "content": content,
            "truncated": truncated,
        }
        self.msgs.append({"msgRole": "user", "kind": "file", "card": card, "uid": uid,
                          "msgText": "", "segments": [], "isNew": True})
        self._persist()
        self._restart_if_generating()
        return True

    @Slot(str, result=bool)
    def attachFolder(self, url):
        """Attach a folder as a project and build its local index in the background."""
        path = _local_path(url)
        if not path or not os.path.isdir(path):
            self.errorOccurred.emit(f"Folder not found: {url}")
            return False
        root = Path(path).resolve()
        self._ensure_chat()
        uid = uuid.uuid4().hex[:10]
        self._bind_uid(uid)
        card = {
            "folder": root.name or str(root),
            "path": str(root),
            "files": [],
            "count": 0,
            "indexState": "indexing",
            "indexDone": 0,
            "indexTotal": 0,
            "indexedFiles": 0,
            "note": "",
        }
        self._chat["project"] = {"path": str(root), "name": root.name or str(root)}
        self.msgs.append({"msgRole": "user", "kind": "folder", "card": card, "uid": uid,
                          "msgText": "", "segments": [], "isNew": True})
        self._persist()
        self._start_project_index(str(root), uid, rebuild=False)
        self._sync_project_watcher()
        self._restart_if_generating()
        return True

    def _project_for_chat(self):
        if not self._chat:
            return {}
        return _chat_project(self._chat)

    # ---- model menu (header model icon) ----
    loadedModelsChanged = Signal()
    pullStateChanged = Signal()

    def _get_loaded(self): return list(self._loaded_models)
    loadedModels = Property("QVariantList", _get_loaded, notify=loadedModelsChanged)

    def _get_pull(self): return dict(self._pull_state)
    pullState = Property("QVariantMap", _get_pull, notify=pullStateChanged)

    def _set_pull(self, **kw):
        self._pull_state.update(kw)
        self.pullStateChanged.emit()

    @Slot()
    def refreshModelMenu(self):
        """Refresh the installed model list, which models are in memory, and the current model's details."""
        self.refreshModels()

        def ps_done(r):
            names = []
            try:
                if r.error() == QNetworkReply.NetworkError.NoError:
                    for e in json.loads(bytes(r.readAll()).decode()).get("models", []):
                        n = e.get("name") or e.get("model")
                        if n:
                            names.append(n)
            except Exception:
                pass
            if names != self._loaded_models:
                self._loaded_models = names
                self.loadedModelsChanged.emit()
        self._get("/api/ps", ps_done, 2500)
        model = self._current_model
        if model:
            # Always re-fetch so context length / capabilities are present even for cached entries.
            req = QNetworkRequest(QUrl(OLLAMA + "/api/show"))
            req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
            req.setTransferTimeout(4000)
            rr = self.nam.post(req, QByteArray(json.dumps({"model": model}).encode()))

            def show_done(r=rr, model=model):
                try:
                    if r.error() == QNetworkReply.NetworkError.NoError:
                        d = json.loads(bytes(r.readAll()).decode())
                        det = d.get("details") or {}
                        mi = d.get("model_info") or {}
                        ctx_len = next((v for k, v in mi.items() if k.endswith(".context_length") and isinstance(v, int)), 0)
                        e = self._show_cache.setdefault(model, {})
                        e.update({"quant": det.get("quantization_level", ""), "params": det.get("parameter_size", ""),
                                  "family": det.get("family", ""), "contextLength": ctx_len,
                                  "capabilities": list(d.get("capabilities") or [])})
                        self._fill_model_size(model)
                        self.infoChanged.emit()
                except Exception:
                    pass
                r.deleteLater()
            rr.finished.connect(show_done)

    @Slot()
    def unloadCurrentModel(self):
        model = self._current_model
        if not model or model not in self._loaded_models:
            return
        req = QNetworkRequest(QUrl(OLLAMA + "/api/generate"))
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        req.setTransferTimeout(15000)
        rr = self.nam.post(req, QByteArray(json.dumps({"model": model, "keep_alive": 0}).encode()))

        def done(r=rr, model=model):
            if r.error() == QNetworkReply.NetworkError.NoError:
                self.noticeOccurred.emit(f"Unloaded {model} from memory.")
            else:
                self.errorOccurred.emit(f"Could not unload {model}.")
            r.deleteLater()
            QTimer.singleShot(400, self.refreshModelMenu)
        rr.finished.connect(done)

    @Slot(str)
    def pullModel(self, name):
        name = (name or "").strip()
        if not name or self._pull_state.get("active"):
            return
        if ":" not in name:
            name += ":latest"
        req = QNetworkRequest(QUrl(OLLAMA + "/api/pull"))
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        r = self.nam.post(req, QByteArray(json.dumps({"model": name, "stream": True}).encode()))
        self._pull_reply = r
        self._pull_buf = b""
        self._pull_state = {"active": True, "model": name, "status": "starting…", "progress": 0.0, "error": "", "done": False}
        self._task_put({"id": "download-ollama", "type": "download", "skill": "ollama", "model": name})
        self.pullStateChanged.emit()

        def parse(chunk):
            for line in chunk.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line.decode())
                except Exception:
                    continue
                if d.get("error"):
                    self._set_pull(error=str(d["error"]), status=str(d["error"]))
                    continue
                kw = {"status": str(d.get("status", ""))}
                tot, comp = d.get("total") or 0, d.get("completed") or 0
                if tot:
                    kw["progress"] = max(0.0, min(1.0, comp / tot))
                self._set_pull(**kw)

        def ready(r=r):
            try:
                self._pull_buf += bytes(r.readAll())
            except RuntimeError:
                return
            *lines, self._pull_buf = self._pull_buf.split(b"\n")
            parse(b"\n".join(lines))

        def finished(r=r, name=name):
            ready(r)
            parse(self._pull_buf)
            err = self._pull_state.get("error", "")
            cancelled = r.error() == QNetworkReply.NetworkError.OperationCanceledError
            if cancelled:
                self._set_pull(active=False, status="cancelled", done=False)
            elif err or r.error() != QNetworkReply.NetworkError.NoError or self._pull_state.get("status") != "success":
                self._set_pull(active=False, done=False, error=err or r.errorString(), status=err or r.errorString())
            else:
                self._set_pull(active=False, done=True, status="success", progress=1.0)
                self.noticeOccurred.emit(f"Pulled {name}.")
                self.refreshModelMenu()
            self._pull_reply = None
            if not (self._tasks_closing and cancelled):
                self._task_drop("download-ollama")
            r.deleteLater()
        r.readyRead.connect(ready)
        r.finished.connect(finished)

    @Slot()
    def cancelPull(self):
        r = self._pull_reply
        if r is not None:
            try:
                r.abort()
            except RuntimeError:
                pass

    @Slot()
    def resetPullState(self):
        if not self._pull_state.get("active"):
            self._pull_state = {"active": False, "model": "", "status": "", "progress": 0.0, "error": "", "done": False}
            self.pullStateChanged.emit()

    def _get_index(self, root):
        key = str(Path(root).resolve())
        idx = self._indexes.get(key)
        if idx is None:
            model = pidx.pick_embedding_model(self._embed_pref)
            idx = pidx.ProjectIndex(key, DATA, embed_model=model)
            self._indexes[key] = idx
        else:
            idx.embed_model = pidx.pick_embedding_model(self._embed_pref)
        return idx

    def _start_project_index(self, root, uid, rebuild=False):
        root = str(Path(root).resolve())
        self._index_halted.discard(root)
        if uid:
            self._bind_uid(uid)
            self._index_roots[root] = self._active_cid()
        w = self.worker

        def job():
            try:
                idx = self._get_index(root)
                if rebuild:
                    idx.cancel()
                def progress(done, total, stage):
                    if root in self._index_halted:
                        idx.cancel()
                        return
                    w.indexProgress.emit(uid or "", int(done), int(total), str(stage))
                stats = idx.index(progress=progress, embed=bool(idx.embed_model))
                stats["root"] = root
                stats["uid"] = uid or ""
                if root in self._index_halted:
                    stats["cancelled"] = True
                try:
                    # File list for the expandable folder card (collected off the UI thread).
                    listing, _skipped = apply_folder_limits(collect_folder_files(root))
                    stats["listing"] = [{"rel": f["rel"], "kind": f["kind"], "size": f["size"]} for f in listing]
                except Exception:
                    stats["listing"] = []
                w.indexDone.emit(uid or "", stats)
            except Exception as e:
                w.indexFailed.emit(uid or "", str(e) or e.__class__.__name__)

        threading.Thread(target=job, daemon=True, name="project-index").start()
        self._task_put({"id": "index-" + hashlib.sha1(root.encode()).hexdigest()[:12], "type": "index",
                        "chat_id": self._active_cid(), "uid": uid or "", "root": root})

    def _folder_card_uids(self, root):
        root = str(Path(root).resolve())
        uids = []
        for m in self.msgs.items:
            if m.get("kind") != "folder":
                continue
            card = m.get("card") or {}
            try:
                same = str(Path(card.get("path") or "").resolve()) == root
            except Exception:
                same = False
            if same and m.get("uid"):
                uids.append(m["uid"])
        return uids

    def _set_folder_index_fields(self, root, **fields):
        for uid in self._folder_card_uids(root):
            i = self.msgs.row_of(uid)
            if i < 0:
                continue
            card = dict(self.msgs.items[i].get("card") or {})
            card.update(fields)
            self.msgs.update_uid(uid, card=card)

    def _on_index_progress(self, uid, done, total, stage):
        self._on_index_progress_here(uid, done, total, stage)
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is None or not any(m.get("kind") == "folder" for m in sess["items"]):
                continue
            with self._route_to(cid):
                self._on_index_progress_here(uid, done, total, stage)

    def _on_index_progress_here(self, uid, done, total, stage):
        root = ""
        if uid:
            i = self.msgs.row_of(uid)
            if i >= 0:
                root = (self.msgs.items[i].get("card") or {}).get("path") or ""
        if not root:
            proj = self._project_for_chat()
            root = proj.get("path") or ""
        if not root:
            return
        try:
            if str(Path(root).resolve()) in self._index_halted:
                return
        except Exception:
            pass
        self._set_folder_index_fields(root, indexState="indexing", indexDone=int(done),
                                      indexTotal=int(total), indexStage=stage)
        self._index_status = f"indexing {done}/{total}"
        self.projectIndexChanged.emit()

    def _on_index_done(self, uid, stats):
        self._on_index_done_here(uid, stats)
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is None or not any(m.get("kind") == "folder" for m in sess["items"]):
                continue
            with self._route_to(cid):
                self._on_index_done_here(uid, stats)

    def _on_index_done_here(self, uid, stats):
        self._task_drop("index-" + hashlib.sha1(str(stats.get("root") or "").encode()).hexdigest()[:12])
        stats = stats or {}
        root = stats.get("root") or ""
        files = int(stats.get("files") or 0)
        halted = False
        if root:
            try:
                halted = str(Path(root).resolve()) in self._index_halted
            except Exception:
                halted = False
        if halted or stats.get("cancelled"):
            # Stopped or removed by the user: keep the card as it is (or "stopped"), never flip to ready.
            if root and self._folder_card_uids(root):
                fields = {"indexState": "stopped", "indexedFiles": files}
                if stats.get("listing") is not None:
                    fields["files"] = stats.get("listing") or []
                self._set_folder_index_fields(root, **fields)
                self._index_status = "indexing stopped"
                self.projectIndexChanged.emit()
                self._persist()
            return
        if root:
            extra = {}
            if stats.get("listing") is not None:
                extra["files"] = stats.get("listing") or []
            self._set_folder_index_fields(
                root, indexState="ready", indexedFiles=files, count=files,
                indexDone=files, indexTotal=files,
                note="", **extra)
        mode = stats.get("searchMode") or ""
        embedded = stats.get("embeddedVectors")
        bits = [f"{files} files indexed"]
        if mode:
            bits.append(mode)
        self._index_status = " · ".join(bits)
        if root:
            self._set_folder_index_fields(root, searchMode=mode or "text-only")
        self.projectIndexChanged.emit()
        self._persist()

    def _on_index_failed(self, uid, err):
        self._on_index_failed_here(uid, err)
        for cid in list(self._bg):
            sess = self._bg.get(cid)
            if sess is None or not any(m.get("kind") == "folder" for m in sess["items"]):
                continue
            with self._route_to(cid):
                self._on_index_failed_here(uid, err)

    def _on_index_failed_here(self, uid, err):
        if uid and uid in self._removed_attachments:
            return
        if uid:
            i = self.msgs.row_of(uid)
            if i >= 0:
                card = dict(self.msgs.items[i].get("card") or {})
                card["indexState"] = "error"
                card["note"] = err
                self.msgs.update_uid(uid, card=card)
        self._index_status = "index error"
        self.projectIndexChanged.emit()
        self.errorOccurred.emit(f"Could not index the project: {err}")


    # ---------- removing attachments from the chat dialog ----------
    ATTACHMENT_KINDS = ("file", "audio", "folder")

    def _find_attachment(self, uid):
        """(chat id or '' for the visible chat, row) of the attachment uid, visible or parked."""
        if not uid:
            return None, -1
        if self.msgs._route is None:
            i = self.msgs.row_of(uid)
            if i >= 0:
                return "", i
        for cid, sess in list(self._bg.items()):
            for j, m in enumerate(list(sess.get("items") or [])):
                if m.get("uid") == uid:
                    return cid, j
        return None, -1

    def _halt_folder_index(self, root):
        root = str(Path(root).resolve())
        self._index_halted.add(root)
        idx = self._indexes.get(root)
        if idx is not None:
            try:
                idx.cancel()
            except Exception:
                pass
        self._task_drop("index-" + hashlib.sha1(root.encode()).hexdigest()[:12])

    def _detach_folder_project(self, root):
        """Forget the chat's project when no folder card for it is left in the chat."""
        if not self._chat:
            return
        try:
            root = str(Path(root).resolve())
        except Exception:
            return
        if self._folder_card_uids(root):
            return
        proj = self._chat.get("project") or {}
        try:
            same = bool(proj.get("path")) and str(Path(str(proj["path"])).resolve()) == root
        except Exception:
            same = False
        if same or not proj.get("path"):
            self._chat.pop("project", None)
        elif not any(m.get("kind") == "folder" for m in self.msgs.items):
            self._chat.pop("project", None)
        self._sync_project_watcher()

    def _remove_attachment_here(self, uid):
        i = self.msgs.row_of(uid)
        if i < 0:
            return False
        m = self.msgs.items[i]
        kind = m.get("kind") or "text"
        if kind not in self.ATTACHMENT_KINDS:
            return False
        card = m.get("card") or {}
        self._removed_attachments.add(uid)
        if kind == "folder":
            root = card.get("path") or ""
            if root:
                others = [u for u in self._folder_card_uids(root) if u != uid]
                if not others:
                    self._halt_folder_index(root)
        if kind == "audio":
            self._analysis_chats.pop(uid, None)
        self.msgs.remove_row(i)
        if kind == "folder" and card.get("path"):
            self._detach_folder_project(card["path"])
            self._index_status = ""
            self.projectIndexChanged.emit()
        self._emit_busy_chats()
        self._persist()
        return True

    @Slot(str, result=bool)
    def removeAttachment(self, uid):
        """Remove an attached file, audio or folder card from the chat, the saved chat and later requests."""
        uid = str(uid or "")
        cid, row = self._find_attachment(uid)
        if row < 0:
            return False
        if cid:
            with self._route_to(cid):
                return self._remove_attachment_here(uid)
        return self._remove_attachment_here(uid)

    def _cancel_folder_index_here(self, uid):
        i = self.msgs.row_of(uid)
        if i < 0 or self.msgs.items[i].get("kind") != "folder":
            return False
        card = dict(self.msgs.items[i].get("card") or {})
        if card.get("indexState") != "indexing":
            return False
        root = card.get("path") or ""
        if root:
            self._halt_folder_index(root)
        card["indexState"] = "stopped"
        card["indexStage"] = ""
        self.msgs.update_uid(uid, card=card)
        self._index_status = "indexing stopped"
        self.projectIndexChanged.emit()
        self._emit_busy_chats()
        self._persist()
        return True

    @Slot(str, result=bool)
    def cancelFolderIndex(self, uid):
        """Stop indexing an attached folder; the folder stays attached to the chat."""
        uid = str(uid or "")
        cid, row = self._find_attachment(uid)
        if row < 0:
            return False
        if cid:
            with self._route_to(cid):
                return self._cancel_folder_index_here(uid)
        return self._cancel_folder_index_here(uid)

    def _sync_project_watcher(self):
        proj = self._project_for_chat()
        path = proj.get("path") or ""
        # stop watchers for other projects
        for key, watcher in list(self._watchers.items()):
            if key != path:
                watcher.stop()
                self._watchers.pop(key, None)
        if not path or not os.path.isdir(path):
            return
        if path in self._watchers:
            return
        try:
            idx = self._get_index(path)
        except Exception:
            return
        watcher = pidx.ProjectWatcher(idx)
        if watcher.start():
            self._watchers[path] = watcher

    def _run_analysis(self, uid, path, asr):
        chat_id = self._active_cid()
        self._analysis_chats[uid] = chat_id
        self._bind_uid(uid)
        self._emit_busy_chats()
        try:
            aa.TRANSCRIBE_MAX_SECONDS = int(self._plugins.get("voice").get("max_seconds"))
        except Exception:
            pass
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
        if i >= 0:
            return (i, dict(self.msgs.items[i].get("card") or {}))
        if self.msgs._route is None:
            for sess in list(self._bg.values()):
                for j, it in enumerate(list(sess["items"])):
                    if it.get("uid") == uid:
                        return (j, dict(it.get("card") or {}))
        return (-1, None)

    def _on_progress(self, uid, frac, stage):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_progress_here(uid, frac, stage)
        return self._on_progress_here(uid, frac, stage)

    def _on_progress_here(self, uid, frac, stage):
        i, c = self._card(uid)
        if c is not None and c.get("state") == "stopped":
            return
        if c is not None:
            c.update(progress=frac, stage=stage)
            self.msgs.update_uid(uid, card=c)

    def _on_analysis_done(self, uid, res):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_analysis_done_here(uid, res)
        return self._on_analysis_done_here(uid, res)

    def _on_analysis_done_here(self, uid, res):
        i, c = self._card(uid)
        fields = {"state": "done", "progress": 1.0, "stage": "Done", "report": res["report"],
                  "waveform": res["waveform"], "spectrogram": res["spectrogram"], "error": ""}
        if c is not None:
            c.update(fields)
            self.msgs.update_uid(uid, card=c)
            self._persist()
        else:
            self._patch_saved(res.get("chat_id"), uid, fields)
        self._analysis_chats.pop(uid, None)
        self._task_drop_uid(uid, "audio")
        self._emit_busy_chats()
        self.analysisFinished.emit(uid, "")

    def _on_analysis_failed(self, uid, err):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_analysis_failed_here(uid, err)
        return self._on_analysis_failed_here(uid, err)

    def _on_analysis_failed_here(self, uid, err):
        i, c = self._card(uid)
        if c is not None:
            c.update(state="error", error=err, stage="Error")
            self.msgs.update_uid(uid, card=c)
            self._persist()
        self._analysis_chats.pop(uid, None)
        if not self._tasks_closing:
            self._task_drop_uid(uid, "audio")
        self._emit_busy_chats()
        self.analysisFinished.emit(uid, err)

    def _patch_saved(self, chat_id, uid, fields):
        if chat_id in self._deleted_ids:
            return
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
    def _note_download_task(self, skill, snap):
        """Remember an active model download so the next start can resume its .part file."""
        if not getattr(self, "_tasks_enabled", False):
            return
        tid = f"download-{skill}"
        state = (snap or {}).get("state")
        if state in ("downloading", "waiting_network"):
            if tid not in self._tasks:
                self._task_put({"id": tid, "type": "download", "skill": skill, "model": snap.get("model") or ""})
        elif state in ("done", "cancelled", "error") and not (self._tasks_closing and state == "cancelled"):
            self._task_drop(tid)

    def reanalyze(self, uid):
        i, c = self._card(uid)
        if c is None or c.get("state") == "analyzing":
            return
        c.update(state="analyzing", progress=0.0, stage="Queued", error="")
        self.msgs.update_uid(uid, card=c)
        self._task_put({"id": f"audio-{uid}", "type": "audio", "chat_id": self._active_cid(), "uid": uid,
                        "path": c["path"], "asr": bool(self._get_tr())})
        self._run_analysis(uid, c["path"], self._get_tr())

    @Slot(str)
    def copyReport(self, uid):
        i, c = self._card(uid)
        if c and c.get("report"):
            report = c["report"]
            if isinstance(report.get("speech"), dict):
                report = dict(report, speech=aa.normalize_speech(report["speech"]))
            self.copyText(json.dumps(report, ensure_ascii=False, indent=1))

    # ---------- local processing plans ----------
    def _plan_source(self, plan):
        for st in plan.get("steps") or []:
            if aplan.canonical_tool(st.get("tool") or "") == "audio_import_file":
                pth = (st.get("args") or {}).get("path")
                if pth:
                    return pth
        for m in reversed(self.msgs.items):
            if m.get("kind") == "audio":
                pth = (m.get("card") or {}).get("path")
                if pth:
                    return pth
        return None

    def _set_plan_running(self, v):
        if v != self._plan_running:
            self._plan_running = v
            if not self._route_cid:
                self.planRunningChanged.emit()
        if not self._route_cid:
            self._emit_busy_chats()

    @Slot(str)
    def executePlan(self, uid):
        """Execute a plan locally. Only called when the user clicks Run."""
        i = self.msgs.row_of(uid)
        if i < 0 or self._plan_running:
            return
        plan = json.loads(json.dumps(self.msgs.items[i].get("plan") or {}))
        if plan.get("state") not in ("proposed", "failed") or not plan.get("steps"):
            return
        for st in plan["steps"]:
            st["state"], st["result"] = "pending", ""
            st["tool"] = aplan.canonical_tool(st.get("tool") or "")
        plan["state"] = "running"
        plan.pop("output", None)
        plan.pop("backend", None)
        self.msgs.update_uid(uid, plan=plan)
        self._plan_chat_id = self._active_cid()
        self._bind_uid(uid)
        self._set_plan_running(True)
        w = self.worker
        steps = plan["steps"]
        source = self._plan_source(plan)

        def job():
            res = dsp.execute_plan(steps, source=source, on_step=lambda k, s, r: w.stepUpdate.emit(uid, k, s, r))
            w.planOutput.emit(uid, json.dumps({"output": res.get("output") or "", "backend": "dsp"}))
            w.planDone.emit(uid, "done" if res["ok"] else "failed")

        threading.Thread(target=job, daemon=True, name=f"plan-{uid}").start()

    def _on_step(self, uid, k, state, result):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_step_here(uid, k, state, result)
        return self._on_step_here(uid, k, state, result)

    def _on_step_here(self, uid, k, state, result):
        i = self.msgs.row_of(uid)
        if i < 0:
            return
        plan = json.loads(json.dumps(self.msgs.items[i].get("plan") or {}))
        if 0 <= k < len(plan.get("steps", [])):
            plan["steps"][k]["state"], plan["steps"][k]["result"] = state, result
            self.msgs.update_uid(uid, plan=plan)

    def _on_plan_output(self, uid, payload):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_plan_output_here(uid, payload)
        return self._on_plan_output_here(uid, payload)

    def _on_plan_output_here(self, uid, payload):
        path, backend = payload, ""
        if payload.startswith("{"):
            try:
                o = json.loads(payload)
                path, backend = o.get("output") or "", o.get("backend") or ""
            except Exception:
                pass
        self._plan_output[uid] = (path, backend)

    def _on_plan_done(self, uid, final):
        if self._uid_deleted(uid):
            return
        owner = self._owner_of_uid(uid)
        if owner:
            with self._route_to(owner):
                return self._on_plan_done_here(uid, final)
        return self._on_plan_done_here(uid, final)

    def _on_plan_done_here(self, uid, final):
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
            b.send(os.environ.get("TEST_PROMPT", "Process this file for streaming: normalize loudness "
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
            elif exec_plan.get("backend") != "dsp":
                fails.append(f"expected local execution, got {exec_plan.get('backend')!r}")
                ok = False
    print(f"[test] result={'OK' if ok else 'FAIL'} {fails}")
    return 0 if ok else 1


def run_dsp_test():
    """Local processing-plan executor."""
    return dsp.run_self_test()


def run_qml_test(grab_dir=None):
    """Load the QML UI offscreen and grab empty, idle, hover, search and settings frames."""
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
    backend._chats = []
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
        send = win.findChild(QObject, "sendButton")
        empty_clock = win.findChild(QObject, "emptyClock")
        attach_menu = win.findChild(QObject, "attachMenu")
        missing = [n for n, o in (("newChatButton", plus), ("searchChatsButton", search),
                                  ("settingsButton", settings), ("chatSearchPopup", search_pop),
                                  ("settingsPopup", settings_pop), ("sendButton", send),
                                  ("emptyClock", empty_clock), ("attachMenu", attach_menu)) if o is None]
        if missing:
            result["err"] = "missing QML objects: " + ", ".join(missing)
            app.quit()
            return
        for b in (plus, search, settings):
            b.setProperty("previewState", -1)

        def grab_empty():
            img = win.grabWindow()
            ok, luma, dest = _save(img, "qml-dark-empty.png")
            if not _ok_dark(ok, luma, "empty"):
                app.quit()
                return
            backend._chats = [
                {"id": "s1", "title": "Spotify mastering notes", "when": "30 Nov 17:03", "updated": 3},
                {"id": "s2", "title": "Podcast episode 12", "when": "29 Nov 12:00", "updated": 2},
                {"id": "s3", "title": "Audio mix plan", "when": "28 Nov 09:15", "updated": 1},
            ]
            backend.chatsChanged.emit()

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
                        backend.uiScale = 1.25
                        settings_pop.setProperty("previewState", 1)
                        settings_pop.setProperty("previewOpen", True)

                        def after_settings():
                            gimg = win.grabWindow()
                            gok, gluma, gdest = _save(gimg, "qml-dark-settings.png")
                            if not _ok_dark(gok, gluma, "settings"):
                                app.quit()
                                return
                            settings_pop.setProperty("previewOpen", False)
                            attach_menu.setProperty("previewState", 1)

                            def after_attach():
                                aimg = win.grabWindow()
                                aok, aluma, adest = _save(aimg, "qml-dark-attach.png")
                                if not _ok_dark(aok, aluma, "attach"):
                                    app.quit()
                                    return
                                attach_menu.setProperty("previewState", -1)
                                # Default sidebar: plain chats, no section headers.
                                backend._chats = [
                                    {"id": "s1", "title": "Spotify mastering notes", "when": "30 Nov 17:03", "updated": 3},
                                    {"id": "s2", "title": "Podcast episode 12", "when": "29 Nov 12:00", "updated": 2},
                                    {"id": "s3", "title": "Audio mix plan", "when": "28 Nov 09:15", "updated": 1},
                                ]
                                backend._sidebar = backend._build_sidebar(backend._chats)
                                backend.chatsChanged.emit()

                                def grab_sidebar_default():
                                    dimg = win.grabWindow()
                                    dok, dluma, ddest = _save(dimg, "qml-dark-sidebar-default.png")
                                    if not _ok_dark(dok, dluma, "sidebar-default"):
                                        app.quit()
                                        return
                                    backend._chats = [
                                        {"id": "p1", "title": "Where is the ComfyUI client?", "when": "8 Dec 02:40",
                                         "updated": 5, "projectPath": "/home/id/AIGUI/repo", "projectName": "repo"},
                                        {"id": "p2", "title": "Index the project", "when": "8 Dec 02:10",
                                         "updated": 4, "projectPath": "/home/id/AIGUI/repo", "projectName": "repo"},
                                        {"id": "s1", "title": "Spotify mastering notes", "when": "30 Nov 17:03", "updated": 3},
                                        {"id": "s2", "title": "Podcast episode 12", "when": "29 Nov 12:00", "updated": 2},
                                    ]
                                    backend._sidebar = backend._build_sidebar(backend._chats)
                                    backend.chatsChanged.emit()
                                    backend.msgs.reset([
                                        {"msgRole": "user", "kind": "folder", "uid": "fold1", "msgText": "",
                                         "segments": [], "isNew": False,
                                         "card": {"folder": "repo", "path": "/home/id/AIGUI/repo",
                                                  "indexState": "ready", "indexDone": 35, "indexTotal": 35,
                                                  "indexedFiles": 35, "count": 35, "files": [],
                                                  "searchMode": "hybrid"}},
                                        {"msgRole": "assistant", "kind": "text", "uid": "ans1",
                                         "msgText": "The ComfyUI client is in src/image_gen.py.",
                                         "thinking": "", "segments": split_segments("The ComfyUI client is in src/image_gen.py."),
                                         "streaming": False, "isNew": False, "modelName": "qwen3:8b",
                                         "toolLog": [
                                             {"name": "search_code", "summary": "ComfyUI client",
                                              "result": "src/image_gen.py:231-293 [generate]"},
                                             {"name": "read_file", "summary": "src/image_gen.py",
                                              "result": "def generate(...)"},
                                         ]},
                                    ])

                                    def grab_sidebar_split():
                                        simg = win.grabWindow()
                                        sok, sluma, sdest = _save(simg, "qml-dark-sidebar-projects.png")
                                        if not _ok_dark(sok, sluma, "sidebar-projects"):
                                            app.quit()
                                            return
                                        backend._chat = {"id": "p1", "title": "Where is the ComfyUI client?",
                                                         "project": {"path": "/home/id/AIGUI/repo", "name": "repo"},
                                                         "messages": []}
                                        backend._index_status = "35 files indexed · hybrid"
                                        backend.projectIndexChanged.emit()
                                        settings_pop.setProperty("previewState", 1)
                                        settings_pop.setProperty("previewOpen", True)

                                        def grab_hybrid_settings():
                                            himg = win.grabWindow()
                                            hok, hluma, hdest = _save(himg, "qml-dark-hybrid-settings.png")
                                            if not _ok_dark(hok, hluma, "hybrid-settings"):
                                                app.quit()
                                                return
                                            settings_pop.setProperty("previewOpen", False)
                                            settings_pop.setProperty("previewState", 0)
                                            backend._current_model = "qwen3:30b-a3b-fast"
                                            backend.currentModelChanged.emit()
                                            backend.msgs.reset([
                                                {"msgRole": "user", "msgText": "Where is the ComfyUI client?",
                                                 "segments": [], "streaming": False, "isNew": False, "kind": "text"},
                                                {"msgRole": "assistant", "msgText": "", "thinking": "", "segments": [],
                                                 "streaming": True, "isNew": False, "modelName": "qwen3:30b-a3b-fast",
                                                 "uid": "stream1"},
                                            ])

                                            def grab_streaming():
                                                simg = win.grabWindow()
                                                sok, sluma, sdest = _save(simg, "qml-dark-model-streaming.png")
                                                if not _ok_dark(sok, sluma, "model-streaming"):
                                                    app.quit()
                                                    return
                                                # crop bottom-left sidebar footer
                                                crop = simg.copy(0, max(0, simg.height() - 140), min(420, simg.width()), 140)
                                                cok = bool(crop.save(str(_dir() / "qml-dark-settings-model.png")))
                                                print(f"[test] grab qml-dark-settings-model.png: saved={cok}", flush=True)
                                                backend.msgs.reset([
                                                    {"msgRole": "user", "msgText": "Where is the ComfyUI client?",
                                                     "segments": [], "streaming": False, "isNew": False, "kind": "text"},
                                                    {"msgRole": "assistant",
                                                     "msgText": "The ComfyUI client is in src/image_gen.py.",
                                                     "thinking": "",
                                                     "segments": split_segments("The ComfyUI client is in src/image_gen.py."),
                                                     "streaming": False, "isNew": False,
                                                     "modelName": "qwen3:30b-a3b-fast",
                                                     "stats": "42 tokens · 18.0 tok/s", "uid": "done1"},
                                                ])

                                                def grab_finished():
                                                    fimg = win.grabWindow()
                                                    fok, fluma, fdest = _save(fimg, "qml-dark-model-finished.png")
                                                    if not _ok_dark(fok, fluma, "model-finished"):
                                                        app.quit()
                                                        return
                                                    backend.msgs.reset([
                                                        {"msgRole": "user", "msgText": "Explain the index",
                                                         "segments": [], "streaming": False, "isNew": False, "kind": "text"},
                                                        {"msgRole": "assistant",
                                                         "msgText": "The project index is stored locally.",
                                                         "thinking": "The user asks about the index. It lives in SQLite under the data folder.",
                                                         "segments": split_segments("The project index is stored locally."),
                                                         "streaming": False, "isNew": False,
                                                         "modelName": "qwen3:8b", "uid": "think1"},
                                                    ])

                                                    def grab_thinking_collapsed():
                                                        cimg = win.grabWindow()
                                                        cok, cluma, cdest = _save(cimg, "qml-dark-thinking-collapsed.png")
                                                        if not _ok_dark(cok, cluma, "thinking-collapsed"):
                                                            app.quit()
                                                            return
                                                        headers = []
                                                        def walk(item):
                                                            if item.objectName() == "thinkingHeader":
                                                                headers.append(item)
                                                            for ch in item.childItems():
                                                                walk(ch)
                                                        walk(win.contentItem())
                                                        from PySide6.QtCore import QMetaObject
                                                        clicked = []
                                                        for h in headers:
                                                            if h.isVisible() and h.width() > 0:
                                                                clicked.append(bool(QMetaObject.invokeMethod(h, "click")))
                                                        print(f"[test] thinking visible clicks={clicked} total={len(headers)}", flush=True)
                                                        def grab_thinking_expanded():
                                                            eimg = win.grabWindow()
                                                            eok, eluma, edest = _save(eimg, "qml-dark-thinking-expanded.png")
                                                            if not _ok_dark(eok, eluma, "thinking-expanded"):
                                                                app.quit()
                                                                return
                                                            backend._chat = {"id": "s1", "title": "Spotify mastering notes", "messages": []}
                                                            backend.currentChatIdChanged.emit()
                                                            backend._archived_expanded = True
                                                            backend._chats = [
                                                                {"id": "s1", "title": "Spotify mastering notes", "when": "30 Nov 17:03", "updated": 3},
                                                                {"id": "s2", "title": "Podcast episode 12", "when": "29 Nov 12:00", "updated": 2},
                                                                {"id": "s3", "title": "Audio mix plan", "when": "28 Nov 09:15", "updated": 1, "archived": True},
                                                            ]
                                                            backend._sidebar = backend._build_sidebar(backend._chats)
                                                            backend.chatsChanged.emit()
                                                            sb = win.findChild(QObject, "sidebar")
                                                            if sb is not None:
                                                                sb.setProperty("previewMenuChatId", "s1")

                                                            def grab_red_selected():
                                                                rimg = win.grabWindow()
                                                                rok, rluma, rdest = _save(rimg, "qml-dark-selected-red.png")
                                                                if not _ok_dark(rok, rluma, "selected-red"):
                                                                    app.quit()
                                                                    return
                                                                def grab_actions_menu():
                                                                    mimg = win.grabWindow()
                                                                    mok, mluma, mdest = _save(mimg, "qml-dark-chat-actions-menu.png")
                                                                    if not _ok_dark(mok, mluma, "chat-actions-menu"):
                                                                        app.quit()
                                                                        return
                                                                    if sb is not None:
                                                                        sb.setProperty("previewMenuChatId", "")
                                                                    backend._set_busy(True)
                                                                    inp = win.findChild(QObject, "chatInput")
                                                                    if inp is not None:
                                                                        inp.setProperty("text", "")
                                                                    backend.msgs.reset([
                                                                        {"msgRole": "user", "msgText": "Explain the index",
                                                                         "segments": [], "streaming": True, "isNew": False, "kind": "text"},
                                                                        {"msgRole": "assistant", "msgText": "", "thinking": "Looking through the project index.",
                                                                         "segments": [], "streaming": True, "isNew": False,
                                                                         "modelName": "qwen3:8b", "uid": "busy1"},
                                                                    ])

                                                                    def grab_stop_button():
                                                                        simg = win.grabWindow()
                                                                        _save(simg, "qml-dark-thinking-stop.png")
                                                                        if inp is not None:
                                                                            inp.setProperty("text", "Also include the folder layout")

                                                                        def grab_send_button():
                                                                            simg2 = win.grabWindow()
                                                                            _save(simg2, "qml-dark-thinking-send.png")
                                                                            backend._set_busy(False)
                                                                            backend.msgs.reset([
                                                                                {"msgRole": "user",
                                                                                 "msgText": "Explain the index\n\n────────\n\nAlso include the folder layout",
                                                                                 "segments": [], "streaming": False, "isNew": False, "kind": "text"},
                                                                                {"msgRole": "assistant",
                                                                                 "msgText": "The index lives locally and covers the folder layout.",
                                                                                 "thinking": "",
                                                                                 "segments": split_segments("The index lives locally and covers the folder layout."),
                                                                                 "streaming": False, "isNew": False,
                                                                                 "modelName": "qwen3:8b", "uid": "merged1"},
                                                                            ])

                                                                            def grab_merged():
                                                                                mrg = win.grabWindow()
                                                                                _save(mrg, "qml-dark-merged-bubble.png")
                                                                                backend.msgs.reset([
                                                                                    {"msgRole": "user", "msgText": "Explain the index",
                                                                                     "segments": [], "streaming": False, "isNew": False, "kind": "text"},
                                                                                    {"msgRole": "assistant",
                                                                                     "msgText": "Partial answer before stop.",
                                                                                     "thinking": "Started explaining the index.",
                                                                                     "segments": split_segments("Partial answer before stop."),
                                                                                     "streaming": False, "isNew": False,
                                                                                     "modelName": "qwen3:8b",
                                                                                     "stats": "12 tokens · stopped", "uid": "stopped1"},
                                                                                ])

                                                                                def grab_stopped():
                                                                                    st = win.grabWindow()
                                                                                    _save(st, "qml-dark-stopped-retry.png")
                                                                                    from PySide6.QtCore import QMetaObject
                                                                                    from PySide6.QtCore import QMetaObject, Qt
                                                                                    menus, side_menus = [], []
                                                                                    seen = set()
                                                                                    def walk_all(obj):
                                                                                        if obj is None or id(obj) in seen:
                                                                                            return
                                                                                        seen.add(id(obj))
                                                                                        name = obj.objectName()
                                                                                        if name == "userMessageMenu":
                                                                                            menus.append(obj)
                                                                                        if name == "chatActionsMenu":
                                                                                            side_menus.append(obj)
                                                                                        if hasattr(obj, "childItems"):
                                                                                            for ch in obj.childItems():
                                                                                                walk_all(ch)
                                                                                        for ch in obj.children():
                                                                                            walk_all(ch)
                                                                                    walk_all(win)
                                                                                    for mnu in side_menus:
                                                                                        QMetaObject.invokeMethod(mnu, "close")
                                                                                    opened = []
                                                                                    for mnu in menus:
                                                                                        opened.append(bool(mnu.setProperty("visible", True)))
                                                                                        opened.append(bool(QMetaObject.invokeMethod(mnu, "open")))
                                                                                    print(f"[test] user menus={len(menus)} opened={opened} side={len(side_menus)} visited={len(seen)}", flush=True)

                                                                                    backend.previewUserMenu = True
                                                                                    if sb is not None:
                                                                                        sb.setProperty("previewMenuChatId", "")

                                                                                    def grab_user_menu():
                                                                                        um = win.grabWindow()
                                                                                        _save(um, "qml-dark-user-retry-menu.png")
                                                                                        result["ok"] = True
                                                                                        result["err"] = ""
                                                                                        print(f"[test] thinking headers={len(headers)} sidebar={sb is not None}", flush=True)
                                                                                        app.quit()
                                                                                    QTimer.singleShot(600, grab_user_menu)
                                                                                QTimer.singleShot(500, grab_stopped)
                                                                            QTimer.singleShot(500, grab_merged)
                                                                        QTimer.singleShot(500, grab_send_button)
                                                                    QTimer.singleShot(500, grab_stop_button)
                                                                QTimer.singleShot(700, grab_actions_menu)
                                                            QTimer.singleShot(400, grab_red_selected)
                                                        QTimer.singleShot(500, grab_thinking_expanded)
                                                    QTimer.singleShot(500, grab_thinking_collapsed)
                                                QTimer.singleShot(500, grab_finished)
                                            QTimer.singleShot(500, grab_streaming)
                                        QTimer.singleShot(500, grab_hybrid_settings)
                                    QTimer.singleShot(500, grab_sidebar_split)
                                QTimer.singleShot(400, grab_sidebar_default)
                            QTimer.singleShot(400, after_attach)
                        QTimer.singleShot(400, after_settings)
                    QTimer.singleShot(400, after_search)
                QTimer.singleShot(350, after_hover)
            QTimer.singleShot(400, grab_idle)
        QTimer.singleShot(350, grab_empty)

    QTimer.singleShot(1500, go)
    QTimer.singleShot(35000, app.quit)
    app.exec()
    if not result["ok"]:
        print("[test] QML smoke test failed:", result["err"])
    return 0 if result["ok"] else 1



def run_thinking_test(grab_dir=None):
    """Regression for AIG-16: Thinking stays collapsed by default, toggling it does
    not reset tool rows, and stream updates keep the open state of both."""
    import tempfile
    global DATA, CHATS, SETTINGS
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        os.environ["QT_QUICK_CONTROLS_STYLE"] = "org.kde.desktop"
    DATA = Path(tempfile.mkdtemp(prefix="ollama-kde-think-"))
    CHATS, SETTINGS = DATA / "chats", DATA / "settings.json"
    CHATS.mkdir(parents=True, exist_ok=True)
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtCore import QMetaObject
    apply_dark_theme()
    app = QGuiApplication(sys.argv[:1])
    apply_dark_theme(app)
    QQuickStyle.setStyle(os.environ["QT_QUICK_CONTROLS_STYLE"])
    engine = QQmlApplicationEngine()
    msgs = MessagesModel(app)
    backend = Backend(msgs, app)
    backend._chats = []
    bind_qml_context(engine, backend, msgs)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    fails = []
    out = Path(grab_dir) if grab_dir else None
    if out:
        out.mkdir(parents=True, exist_ok=True)

    # backend part: unchanged roles are not re-emitted
    emitted = []
    msgs.dataChanged.connect(lambda a, b, roles=[]: emitted.append(list(roles)))
    msgs.reset([{"msgRole": "assistant", "msgText": "", "thinking": "a", "toolLog": [{"name": "list_dir"}],
                 "segments": [], "streaming": True}])
    msgs.update_last(thinking="ab", toolLog=[{"name": "list_dir"}])
    tl_role = MessagesModel.BASE + MessagesModel.ROLES.index("toolLog")
    if not emitted or tl_role in emitted[-1]:
        fails.append("update_last re-emitted an unchanged toolLog role")

    msgs.reset([
        {"msgRole": "user", "msgText": "What is in the repo root?", "segments": [], "isNew": False, "kind": "text"},
        {"msgRole": "assistant", "msgText": "", "thinking": "I will call list_dir on the project root.",
         "segments": [], "streaming": True, "isNew": False, "modelName": "qwen3:8b", "uid": "t1",
         "toolLog": [{"name": "list_dir", "summary": "", "result": "src/\ndata/\nREADME.md"}]},
    ])
    win = engine.rootObjects()[0] if engine.rootObjects() else None

    def find(name):
        res = []
        def walk(it):
            if it.objectName() == name and it.isVisible():
                res.append(it)
            for c in it.childItems():
                walk(c)
        walk(win.contentItem())
        return res

    def body_h():
        b = find("thinkingBody")
        return b[0].parentItem().height() if b else -1

    def grab(name):
        if out:
            win.grabWindow().save(str(out / name))

    def step1():
        if body_h() > 1:
            fails.append("Thinking is open by default while streaming")
        grab("thinking-collapsed-default.png")
        for h in find("thinkingHeader"):
            QMetaObject.invokeMethod(h, "click")
        for h in find("toolRowHeader"):
            QMetaObject.invokeMethod(h, "click")
        QTimer.singleShot(600, step2)

    def step2():
        if body_h() < 2:
            fails.append("Thinking did not open on click")
        grab("thinking-expanded.png")
        # stream ticks
        for i in range(5):
            msgs.update_last(thinking=msgs.items[-1]["thinking"] + f" step {i}.")
        backend._append_tool_log([{"name": "read_file", "summary": "README.md", "result": "# AiGUi"}])
        QTimer.singleShot(400, step3)

    def step3():
        if body_h() < 2:
            fails.append("Thinking closed itself after stream updates")
        for h in find("thinkingHeader"):
            QMetaObject.invokeMethod(h, "click")
        QTimer.singleShot(600, step4)

    def step4():
        rows = find("toolRow")
        icons = find("toolRowIcon")
        if len(rows) != 2:
            fails.append(f"expected 2 tool rows, got {len(rows)}")
        if len(icons) != len(rows):
            fails.append("tool row lost its icon")
        if rows and not rows[0].property("expanded"):
            fails.append("tool row lost its expanded state after toggling Thinking")
        if body_h() > 1:
            fails.append("Thinking did not collapse on second click")
        grab("thinking-toggled-tools.png")
        app.quit()

    if win is None:
        fails.append("QML did not load")
    else:
        QTimer.singleShot(1200, step1)
        QTimer.singleShot(20000, app.quit)
        app.exec()
    for f in fails:
        print("[test] FAIL:", f)
    print("[test] thinking:", "ok" if not fails else "failed")
    return 0 if not fails else 1


def run_image_test(grab_dir=None, prompt=None):
    """Generate a real image through ComfyUI and optionally grab the QML card."""
    import tempfile
    prompt = prompt or (
        "A small ceramic fox figurine sitting on a wooden desk beside a cup of tea, "
        "soft morning window light, shallow depth of field, photorealistic"
    )
    st = ig.ping()
    print(f"[test] comfy ping ok={st.get('ok')} version={st.get('version') or '-'} "
          f"err={st.get('error') or '-'}", flush=True)
    if not st.get("ok"):
        print("[test] image test failed: ComfyUI is not running")
        return 1
    out_dir = Path(grab_dir) if grab_dir else Path(tempfile.gettempdir()) / "ollama-kde-image-test"
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / "sample-fox.png"

    def prog(frac, stage):
        print(f"[test] {frac:.2f} {stage}", flush=True)

    t0 = time.time()
    try:
        res = ig.generate(prompt, dest, model="flux-schnell", size="1024", steps=4,
                          seed=42, on_progress=prog, unload=True)
    except Exception as e:
        print("[test] image test failed:", e)
        return 1
    elapsed = time.time() - t0
    if not dest.is_file() or dest.stat().st_size < 10000:
        print("[test] image test failed: output missing or too small")
        return 1
    print(f"[test] image ok {dest.stat().st_size} bytes {res['width']}x{res['height']} "
          f"in {res['elapsed_s']}s (wall {elapsed:.1f}s) seed={res['seed']}", flush=True)

    if not grab_dir:
        return 0

    global DATA, CHATS, SETTINGS, IMAGES
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        os.environ["QT_QUICK_CONTROLS_STYLE"] = "org.kde.desktop"
    DATA = Path(tempfile.mkdtemp(prefix="ollama-kde-image-qml-"))
    CHATS, SETTINGS, IMAGES = DATA / "chats", DATA / "settings.json", DATA / "images"
    CHATS.mkdir(parents=True, exist_ok=True)
    IMAGES.mkdir(parents=True, exist_ok=True)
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
    url = QUrl.fromLocalFile(str(dest)).toString()
    msgs.append({"msgRole": "user", "msgText": prompt, "segments": [], "isNew": False})
    msgs.append({"msgRole": "assistant", "kind": "image", "uid": "img1",
                 "msgText": "", "segments": [], "isNew": False,
                 "modelName": res["label"],
                 "card": {"prompt": prompt, "path": str(dest), "url": url,
                          "model": res["model"], "label": res["label"],
                          "width": res["width"], "height": res["height"],
                          "steps": res["steps"], "state": "done", "progress": 1.0,
                          "stage": "Done", "error": "", "elapsed_s": res["elapsed_s"],
                          "seed": res["seed"]}})
    bind_qml_context(engine, backend, msgs)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    result = {"ok": False, "err": "QML did not load"}

    def go():
        if not engine.rootObjects():
            app.quit()
            return
        win = engine.rootObjects()[0]
        img = win.grabWindow()
        dest_grab = out_dir / "qml-dark-image.png"
        ok = bool(img.save(str(dest_grab)))
        luma = _image_luma(img)
        luma_s = f"{luma:.3f}" if luma is not None else "?"
        print(f"[test] grab qml-dark-image.png: saved={ok} {img.width()}x{img.height()} "
              f"luma={luma_s} {dest_grab}", flush=True)
        if not ok:
            result["err"] = "grab failed"
        elif luma is not None and luma > 0.45:
            result["err"] = f"window is not dark (mean luma {luma})"
        else:
            result["ok"] = True
            result["err"] = ""
        app.quit()

    QTimer.singleShot(1500, go)
    QTimer.singleShot(8000, app.quit)
    app.exec()
    if not result["ok"]:
        print("[test] image QML grab failed:", result["err"])
        return 1
    return 0



def run_folder_test():
    """Attach a folder as a project and check indexing, sidebar grouping and sandbox."""
    import tempfile
    global DATA, CHATS, SETTINGS
    tmp = Path(tempfile.mkdtemp(prefix="aigui-folder-src-"))
    (tmp / "a-notes.md").write_text("# Notes\nhello folder\n", encoding="utf-8")
    (tmp / "src").mkdir()
    (tmp / "src" / "main.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    (tmp / ".hidden").mkdir()
    (tmp / ".hidden" / "secret.txt").write_text("nope\n", encoding="utf-8")
    (tmp / "blob.bin").write_bytes(b"\x00\x01\x02binary")

    fails = []
    DATA = Path(tempfile.mkdtemp(prefix="aigui-folder-data-"))
    CHATS, SETTINGS = DATA / "chats", DATA / "settings.json"
    CHATS.mkdir(parents=True, exist_ok=True)
    from PySide6.QtCore import QEventLoop
    from PySide6.QtGui import QGuiApplication as _QGA
    app = _QGA.instance() or _QGA([])
    msgs = MessagesModel(app)
    backend = Backend(msgs, app)
    done = []
    backend.worker.indexDone.connect(lambda uid, stats: done.append(stats))
    backend.worker.indexFailed.connect(lambda uid, err: done.append({"error": err}))

    ok = backend.attachFolder(str(tmp))
    if not ok:
        fails.append("attachFolder returned false")
    loop = QEventLoop()
    if not done:
        backend.worker.indexDone.connect(lambda *_: loop.quit())
        backend.worker.indexFailed.connect(lambda *_: loop.quit())
        QTimer.singleShot(15000, loop.quit)
        loop.exec()
    if not done:
        fails.append("index did not finish")
    else:
        stats = done[-1]
        print("[test] index:", {k: stats.get(k) for k in ("files", "symbols", "chunks", "error")})
        if stats.get("error"):
            fails.append(stats["error"])
        if int(stats.get("files") or 0) < 2:
            fails.append(f"indexed files {stats.get('files')}")
    proj = (backend._chat or {}).get("project") or {}
    if Path(proj.get("path") or "").resolve() != tmp.resolve():
        fails.append(f"project not stored: {proj}")
    if not backend.hasProjects:
        fails.append("hasProjects is false")
    types = [r.get("rowType") for r in backend.sidebarRows]
    print("[test] sidebar:", types)
    if "section" not in types or "project" not in types:
        fails.append(f"sidebar not split: {types}")

    folder_msgs = [m for m in msgs.items if m.get("kind") == "folder"]
    if len(folder_msgs) != 1:
        fails.append(f"folder messages {len(folder_msgs)}")
    else:
        card = folder_msgs[0].get("card") or {}
        print("[test] chip state:", card.get("indexState"), "indexed", card.get("indexedFiles"))
        if card.get("indexState") != "ready":
            fails.append(f"indexState {card.get('indexState')}")
    hist, _ = backend._history()
    ctx = "\n".join(h["content"] for h in hist)
    if "Attached project folder" not in ctx:
        fails.append("project note missing from context")
    if "hello folder" in ctx:
        fails.append("raw folder contents still injected")

    idx = backend._get_index(str(tmp))
    tools = pidx.ProjectTools(idx)
    outside = tools.run("read_file", {"path": "../../etc/passwd"})
    if "outside" not in outside.lower() and "error" not in outside.lower():
        fails.append(f"sandbox failed: {outside[:120]}")
    hits = idx.search("greet", 3)
    if not any("main.py" in (h.get("rel") or "") for h in hits):
        fails.append("search did not find greet in src/main.py")

    # default sidebar: chats without a project stay a plain list
    backend.newChat()
    backend._chat = {"id": "plain1", "title": "Plain chat", "created": time.time(), "messages": [
        {"role": "user", "content": "hello"}
    ]}
    backend._persist()
    # remove project chats from index view by deleting project chat files? keep both and check builder
    plain_only = [c for c in backend._chats if not c.get("projectPath")]
    rows = backend._build_sidebar(plain_only)
    if any(r.get("rowType") == "section" for r in rows):
        fails.append("plain chats unexpectedly split")
    print("[test] plain sidebar:", [r.get("rowType") for r in rows])

    if fails:
        print("[test] folder test failed:", "; ".join(fails))
        return 1
    print("[test] folder attach ok")
    return 0



def run_index_test():
    """Index a temp project and the AiGUi repo; check symbols, search, tools and sandbox."""
    import tempfile
    fails = []
    tmp = Path(tempfile.mkdtemp(prefix="aigui-index-src-"))
    (tmp / "app.py").write_text(
        "def comfy_client():\n    return 'comfy'\n\n"
        "def main():\n    return comfy_client()\n", encoding="utf-8")
    (tmp / "util.js").write_text("export function helper() { return 1 }\n", encoding="utf-8")
    data = Path(tempfile.mkdtemp(prefix="aigui-index-data-"))
    idx = pidx.ProjectIndex(tmp, data, embed_model="")
    st = idx.index(embed=False)
    print("[test] temp index:", st)
    if st["files"] < 2:
        fails.append("temp files")
    sym = pidx.ProjectTools(idx).run("find_symbol", {"name": "comfy_client"})
    print("[test] symbol:", sym.splitlines()[0] if sym else "")
    if "comfy_client" not in sym:
        fails.append("symbol comfy_client missing")
    callers = pidx.ProjectTools(idx).run("callers_of", {"name": "comfy_client"})
    print("[test] callers:", callers.replace("\n", " | ")[:200])
    denied = pidx.ProjectTools(idx).run("read_file", {"path": "../etc/passwd"})
    if "outside" not in denied.lower():
        fails.append(f"sandbox: {denied[:160]}")

    repo = Path(__file__).resolve().parent.parent
    if not (repo / "src" / "app.py").exists():
        cand = Path("/home/id/AIGUI/repo")
        repo = cand if (cand / "src" / "app.py").exists() else Path(__file__).resolve().parent
    rdata = Path(tempfile.mkdtemp(prefix="aigui-index-repo-"))
    ridx = pidx.ProjectIndex(repo, rdata, embed_model="")
    rst = ridx.index(embed=False)
    print("[test] repo index:", rst)
    hits = ridx.search("ComfyUI client", 5)
    print("[test] search:", [(h.get("rel"), h.get("start")) for h in hits])
    if not any("image_gen" in (h.get("rel") or "") for h in hits):
        fails.append("search missed image_gen")
    tools = pidx.ProjectTools(ridx)
    found = tools.run("find_symbol", {"name": "attachFolder"})
    if "attachFolder" not in found:
        fails.append("attachFolder symbol missing")
    if fails:
        print("[test] index test failed:", "; ".join(fails))
        return 1
    print("[test] index ok")
    return 0



def run_hybrid_test():
    """RRF unit checks plus FTS-only vs hybrid comparison on the AiGUi repo."""
    import tempfile
    fails = []
    fused = pidx.reciprocal_rank_fusion([[1, 2, 3], [3, 4, 1]], k=60)
    order = [cid for cid, _s in fused]
    print("[test] rrf order:", order)
    if order[0] != 1 or 3 not in order[:2]:
        fails.append(f"rrf unexpected {order}")
    # a doc ranked first in both lists beats a doc ranked first in only one
    fused2 = pidx.reciprocal_rank_fusion([[10, 11], [10, 12]], k=60)
    if fused2[0][0] != 10:
        fails.append("rrf did not rank consensus first")

    repo = Path(__file__).resolve().parent.parent
    if not (repo / "src" / "app.py").exists():
        cand = Path("/home/id/AIGUI/repo")
        repo = cand if (cand / "src" / "app.py").exists() else Path(__file__).resolve().parent
    data = Path(tempfile.mkdtemp(prefix="aigui-hybrid-"))
    model = pidx.pick_embedding_model()
    print("[test] embedding model:", model or "(none)")
    idx = pidx.ProjectIndex(repo, data, embed_model=model)
    t0 = time.time()
    st = idx.index(embed=False)
    index_s = time.time() - t0
    print("[test] index (no embed):", {k: st.get(k) for k in ("files", "chunks", "elapsed_s")})
    t1 = time.time()
    embedded = idx.embed_missing() if model else 0
    embed_s = time.time() - t1
    mode = idx.search_mode()
    print(f"[test] embed: chunks_embedded={embedded} seconds={embed_s:.1f} mode={mode} dim={idx.embed_dim}")

    query = "where do we turn a prompt into a picture"
    fts_ids = idx.fts_search(query, 8)
    def rows_for(ids):
        out = []
        for cid in ids:
            row = idx.db.execute(
                "SELECT f.rel, c.start_line, c.symbol FROM chunks c JOIN files f ON f.id=c.file_id WHERE c.id=?",
                (cid,)).fetchone()
            if row:
                out.append(f"{row[0]}:{row[1]}" + (f" [{row[2]}]" if row[2] else ""))
        return out
    print("[test] FTS-only:", rows_for(fts_ids)[:5])
    saved = idx.embed_model
    idx.embed_model = ""
    fts_hits = idx.search(query, 5)
    idx.embed_model = saved
    print("[test] search FTS path:", [(h["rel"], h["start"], h["via"]) for h in fts_hits])
    hyb = idx.search(query, 5)
    print("[test] search hybrid:", [(h["rel"], h["start"], h["via"]) for h in hyb])
    if model and mode != "hybrid":
        fails.append(f"expected hybrid mode, got {mode}")
    if model and not any("image_gen" in (h.get("rel") or "") for h in hyb):
        fails.append("hybrid search missed image_gen for semantic query")
    if fails:
        print("[test] hybrid test failed:", "; ".join(fails))
        return 1
    print(f"[test] hybrid ok index_s={index_s:.2f} embed_s={embed_s:.1f}")
    return 0



def main():
    if "--test-audio" in sys.argv:
        sys.exit(run_audio_test(_arg("--test-audio"), ask="--ask" in sys.argv,
                                 execute="--execute" in sys.argv))
    if "--test-dsp" in sys.argv:
        sys.exit(run_dsp_test())
    if "--test-thinking" in sys.argv:
        sys.exit(run_thinking_test(_arg("--grab")))
    if "--test-qml" in sys.argv:
        sys.exit(run_qml_test(_arg("--grab")))
    if "--test-image" in sys.argv:
        sys.exit(run_image_test(_arg("--grab"), prompt=_arg("--prompt")))
    if "--test-hybrid" in sys.argv:
        sys.exit(run_hybrid_test())
    if "--test-folder" in sys.argv or "--test-index" in sys.argv:
        sys.exit(run_index_test() if "--test-index" in sys.argv else run_folder_test())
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
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication(sys.argv)  # QSystemTrayIcon needs QtWidgets' QApplication
    except Exception:
        app = QGuiApplication(sys.argv)
    apply_dark_theme(app)
    # Only one AiGUi per user and data directory: a second launch raises the running window and exits.
    import single_instance
    instance_guard = single_instance.SingleInstance(DATA, app)
    if not instance_guard.acquire():
        return

    app.setApplicationName(APP_ID)
    app.setOrganizationName("local")
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID, app_icon()))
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
    setup_tray(app, backend, engine.rootObjects()[0])
    instance_guard.activated.connect(backend.showWindow)
    app.aboutToQuit.connect(instance_guard.close)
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
