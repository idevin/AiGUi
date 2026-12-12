"""Desktop app control tools for the chat model (KDE Plasma on X11).

Order of preference: D-Bus (KWin, MPRIS, Klipper, Plasma, FileManager1),
then the AT-SPI accessibility tree, then a screenshot read by a vision model
plus xdotool input. Read-only tools run directly; every mutating tool must be
approved by the user in the chat first (the app shows an Allow/Deny card).
"""
from __future__ import annotations

import base64
import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

OUTPUT_CAP = 3500
VISION_MODEL = "qwen2.5vl:7b"
OLLAMA = "http://127.0.0.1:11434"

# Words that suggest the user wants to act on the desktop (English + Russian stems).
APP_HINT = re.compile(
    r"\bopen\b|launch|start\b|run\b|window|close\b|minimi[sz]e|focus|switch to|volume|louder|quieter|mute|"
    r"music|song|track|play|pause|resume|next track|previous track|notify|notification|remind|click|press|"
    r"button|type\b|screen|desktop|dolphin|konsole|kcalc|calculator|firefox|browser|clipboard|folder|"
    r"downloads|app\b|apps\b|application|"
    r"откр|запуст|окн|закр|сверн|переключ|громк|тише|звук|музык|песн|трек|пауз|продолж|следующ|предыдущ|"
    r"уведом|напомн|нажм|нажать|кликн|кнопк|напечат|введи|экран|рабоч|дельфин|консол|калькул|браузер|"
    r"буфер|папк|загрузк|приложен|программ", re.I)


def _fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props or {}, "required": required or []}}}


_WIN = {"type": "string", "description": "Window id from list_windows (e.g. 0x03e008e1) or part of its title or app class"}

TOOLS = [
    _fn("list_windows", "List open desktop windows with id, app class, pid and title. Read-only."),
    _fn("focus_window", "Bring a window to the front and focus it.", {"window": _WIN}, ["window"]),
    _fn("close_window", "Close a window gracefully (like clicking its X).", {"window": _WIN}, ["window"]),
    _fn("minimize_window", "Minimize a window.", {"window": _WIN}, ["window"]),
    _fn("launch_app", "Start an installed desktop application by name (resolved through .desktop files), "
        "optionally with file/folder/URL arguments, e.g. name='Dolphin', args=['~/Downloads'].",
        {"name": {"type": "string", "description": "App name, e.g. Dolphin, Konsole, KCalc, Firefox"},
         "args": {"type": "array", "items": {"type": "string"}, "description": "Optional arguments"}}, ["name"]),
    _fn("media_control", "Control media players through MPRIS. action=status is read-only.",
        {"action": {"type": "string", "enum": ["status", "play", "pause", "play_pause", "next", "previous", "stop"]},
         "player": {"type": "string", "description": "Optional player name part, e.g. firefox, spotify"}}, ["action"]),
    _fn("volume", "Read or change the default output volume (PipeWire). action=get is read-only.",
        {"action": {"type": "string", "enum": ["get", "set", "up", "down", "mute", "unmute"]},
         "percent": {"type": "number", "description": "Target level for set, or step for up/down (default 5)"}},
        ["action"]),
    _fn("notify", "Show a desktop notification.",
        {"title": {"type": "string"}, "body": {"type": "string"}}, ["title"]),
    _fn("open_path", "Open a local file or folder with its default application (xdg-open).",
        {"path": {"type": "string"}}, ["path"]),
    _fn("open_url", "Open a web URL in the default browser.", {"url": {"type": "string"}}, ["url"]),
    _fn("dbus_call", "Call a method on a known safe KDE D-Bus service. Allowed: "
        "klipper.get (clipboard text), klipper.set (text), kwin.current_desktop, kwin.set_desktop (number), "
        "kwin.show_desktop (bool), plasma.toggle_dashboard, files.show_folder (path), files.show_item (path), "
        "konsole.new_tab.",
        {"action": {"type": "string", "enum": sorted([
            "klipper.get", "klipper.set", "kwin.current_desktop", "kwin.set_desktop", "kwin.show_desktop",
            "plasma.toggle_dashboard", "files.show_folder", "files.show_item", "konsole.new_tab"])},
         "value": {"type": "string", "description": "Argument for the action, if any"}}, ["action"]),
    _fn("ui_tree", "Read the accessibility tree of an app window as compact text with element ids like e12. "
        "Use before ui_click/ui_set_text. Read-only.",
        {"window": {"type": "string", "description": "App name, window title part or window id"},
         "max_nodes": {"type": "integer", "description": "Default 150"}}, ["window"]),
    _fn("ui_click", "Activate (click) an element by id from the last ui_tree.",
        {"id": {"type": "string", "description": "Element id, e.g. e12"}}, ["id"]),
    _fn("ui_set_text", "Replace the text of an editable element by id from the last ui_tree.",
        {"id": {"type": "string"}, "text": {"type": "string"}}, ["id", "text"]),
    _fn("screen_look", "Take a screenshot of a window or the whole screen and describe it with the vision "
        "model. Use only when D-Bus and ui_tree are not enough. Read-only.",
        {"window": {"type": "string", "description": "Optional window id or title part; empty = whole screen"},
         "question": {"type": "string", "description": "What to look for"}}),
    _fn("x_click", "Fallback: click at absolute screen coordinates with xdotool.",
        {"x": {"type": "integer"}, "y": {"type": "integer"},
         "button": {"type": "string", "enum": ["left", "right", "middle"]}}, ["x", "y"]),
    _fn("x_type", "Fallback: type text into the focused window with xdotool.",
        {"text": {"type": "string"}}, ["text"]),
    _fn("x_key", "Fallback: press a key combination with xdotool, e.g. ctrl+l, Return, alt+F4.",
        {"keys": {"type": "string"}}, ["keys"]),
]
TOOL_NAMES = {t["function"]["name"] for t in TOOLS}

READ_ONLY = {"list_windows", "ui_tree", "screen_look"}


def is_mutating(name, args):
    args = args or {}
    if name in READ_ONLY:
        return False
    if name == "media_control" and args.get("action") == "status":
        return False
    if name == "volume" and args.get("action") == "get":
        return False
    if name == "dbus_call" and args.get("action") in ("klipper.get", "kwin.current_desktop"):
        return False
    return True


def describe(name, args):
    """Short human description for the approval card."""
    a = args or {}
    w = a.get("window", "")
    return {
        "focus_window": f"Focus window “{w}”",
        "close_window": f"Close window “{w}”",
        "minimize_window": f"Minimize window “{w}”",
        "launch_app": f"Launch {a.get('name', '')}" + (f" with {' '.join(map(str, a.get('args') or []))}" if a.get("args") else ""),
        "media_control": f"Media: {a.get('action', '')}" + (f" ({a['player']})" if a.get("player") else ""),
        "volume": f"Volume: {a.get('action', '')}" + (f" {a.get('percent')}%" if a.get("percent") is not None else ""),
        "notify": f"Show notification “{a.get('title', '')}”",
        "open_path": f"Open {a.get('path', '')}",
        "open_url": f"Open {a.get('url', '')}",
        "dbus_call": f"D-Bus {a.get('action', '')}" + (f" = {a.get('value')}" if a.get("value") else ""),
        "ui_click": f"Click {_label(a.get('id'))}",
        "ui_set_text": f"Set text of {_label(a.get('id'))} to “{str(a.get('text', ''))[:60]}”",
        "x_click": f"Click at {a.get('x')},{a.get('y')}",
        "x_type": f"Type “{str(a.get('text', ''))[:60]}”",
        "x_key": f"Press {a.get('keys', '')}",
    }.get(name, name)


def summary(name, args):
    a = args or {}
    for k in ("window", "name", "action", "path", "url", "id", "keys", "title"):
        if a.get(k):
            return str(a[k])
    return ""


def _cap(s):
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    return s if len(s) <= OUTPUT_CAP else s[:OUTPUT_CAP] + "\n[output truncated]"


def _run(cmd, timeout=10, input_text=None):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input_text, env=child_env())
    out = (p.stdout or "").strip()
    if p.returncode != 0:
        raise RuntimeError((p.stderr or out or f"{cmd[0]} failed").strip()[:400])
    return out


# Variables the chat app sets for itself that must not leak into launched apps.
_PRIVATE_ENV = ("QT_SCALE_FACTOR", "QT_QUICK_CONTROLS_STYLE", "QML_DISABLE_DISK_CACHE", "QT_QPA_PLATFORMTHEME",
                "QT_QUICK_CONTROLS_MATERIAL_THEME", "QT_QUICK_CONTROLS_UNIVERSAL_THEME", "AIGUI_ORIG_QPA_PLATFORMTHEME")


def child_env():
    env = dict(os.environ)
    for k in _PRIVATE_ENV:
        env.pop(k, None)
    if env.get("QT_QPA_PLATFORM") == "offscreen":
        env.pop("QT_QPA_PLATFORM", None)
    orig = os.environ.get("AIGUI_ORIG_QPA_PLATFORMTHEME", "")
    if orig and orig != "-":
        env["QT_QPA_PLATFORMTHEME"] = orig
    return env


def _spawn(cmd):
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, cwd=str(Path.home()), env=child_env())


def _need(tool):
    if not shutil.which(tool):
        raise RuntimeError(f"{tool} is not installed")


# ---------- windows ----------
def _windows():
    _need("wmctrl")
    rows = []
    for ln in _run(["wmctrl", "-lpx"]).splitlines():
        parts = ln.split(None, 5)
        if len(parts) < 5:
            continue
        wid, desk, pid, cls = parts[0], parts[1], parts[2], parts[3]
        title = parts[5] if len(parts) > 5 else ""
        if desk == "-1":  # desktop, panels
            continue
        title = title.split(" ", 1)[1] if title.startswith(os.uname().nodename + " ") else title
        rows.append({"id": wid, "pid": int(pid) if pid.isdigit() else 0, "class": cls, "title": title})
    return rows


def _find_window(q):
    q = str(q or "").strip()
    if not q:
        raise RuntimeError("window is required")
    wins = _windows()
    if q.lower().startswith("0x"):
        for w in wins:
            if int(w["id"], 16) == int(q, 16):
                return w
    ql = q.lower()
    for key in ("class", "title"):
        hits = [w for w in wins if ql in w[key].lower()]
        if hits:
            return hits[-1]
    raise RuntimeError(f"no window matches “{q}”")


def t_list_windows(a):
    wins = _windows()
    if not wins:
        return "No windows."
    return "\n".join(f"{w['id']}  {w['class']}  pid {w['pid']}  {w['title']}" for w in wins)


def t_focus_window(a):
    w = _find_window(a.get("window"))
    _run(["wmctrl", "-ia", w["id"]])
    return f"Focused {w['title']}"


def t_close_window(a):
    w = _find_window(a.get("window"))
    _run(["wmctrl", "-ic", w["id"]])
    return f"Asked {w['title']} to close"


def t_minimize_window(a):
    _need("xdotool")
    w = _find_window(a.get("window"))
    _run(["xdotool", "windowminimize", str(int(w["id"], 16))])
    return f"Minimized {w['title']}"


# ---------- apps ----------
def _desktop_dirs():
    home = Path.home()
    dirs = [home / ".local/share/applications"]
    for d in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        dirs.append(Path(d) / "applications")
    dirs += [Path("/var/lib/flatpak/exports/share/applications"), home / ".local/share/flatpak/exports/share/applications",
             Path("/var/lib/snapd/desktop/applications")]
    seen, out = set(), []
    for d in dirs:
        if d.is_dir() and str(d) not in seen:
            seen.add(str(d))
            out.append(d)
    return out


def _read_desktop(path):
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    try:
        cp.read(path, encoding="utf-8")
        e = cp["Desktop Entry"]
    except Exception:
        return None
    if e.get("Type", "Application") != "Application" or e.get("NoDisplay", "false").lower() == "true" \
            or e.get("Hidden", "false").lower() == "true" or not e.get("Exec"):
        return None
    return {"file": str(path), "id": path.stem, "name": e.get("Name", path.stem),
            "generic": e.get("GenericName", ""), "keywords": e.get("Keywords", ""), "exec": e["Exec"]}


def find_app(name):
    q = str(name or "").strip().lower()
    if not q:
        raise RuntimeError("name is required")
    best, best_score = None, 0
    for d in _desktop_dirs():
        for f in d.glob("*.desktop"):
            e = _read_desktop(f)
            if not e:
                continue
            nm, idl = e["name"].lower(), e["id"].lower()
            score = 0
            if q == nm or q == idl or idl.endswith("." + q):
                score = 100
            elif nm.startswith(q) or q in idl.split("."):
                score = 80
            elif q in nm:
                score = 60
            elif q in e["generic"].lower():
                score = 40
            elif q in e["keywords"].lower():
                score = 30
            if score > best_score:
                best, best_score = e, score
    if not best:
        raise RuntimeError(f"no installed app matches “{name}”")
    return best


def _expand(arg):
    s = str(arg)
    if s.startswith("~"):
        s = os.path.expanduser(s)
    return s


def t_launch_app(a):
    e = find_app(a.get("name"))
    args = [_expand(x) for x in (a.get("args") or [])]
    if isinstance(a.get("args"), str):
        args = [_expand(a["args"])]
    parts = []
    used = False
    for tok in shlex.split(e["exec"]):
        if tok in ("%f", "%F", "%u", "%U"):
            parts.extend(args)
            used = True
        elif tok in ("%i", "%c", "%k", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        else:
            parts.append(tok.replace("%%", "%"))
    if args and not used:
        parts.extend(args)
    _spawn(parts)
    return f"Started {e['name']}" + (f" with {' '.join(args)}" if args else "")


# ---------- media / volume ----------
def _gdbus(dest, path, method, *args, timeout=6):
    _need("gdbus")
    return _run(["gdbus", "call", "--session", "--dest", dest, "--object-path", path, "--method", method, *args],
                timeout=timeout)


def _players():
    out = _gdbus("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.ListNames")
    return re.findall(r"'(org\.mpris\.MediaPlayer2\.[^']+)'", out)


def _player_prop(p, prop):
    try:
        out = _gdbus(p, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties.Get",
                     "org.mpris.MediaPlayer2.Player", prop)
    except Exception:
        return ""
    return out


def _player_status(p):
    st = re.search(r"'(Playing|Paused|Stopped)'", _player_prop(p, "PlaybackStatus"))
    meta = _player_prop(p, "Metadata")
    title = re.search(r"'xesam:title': <'((?:[^'\\]|\\.)*)'>", meta)
    artist = re.search(r"'xesam:artist': <\['((?:[^'\\]|\\.)*)'", meta)
    return (st.group(1) if st else "Unknown"), (title.group(1) if title else ""), (artist.group(1) if artist else "")


def t_media_control(a):
    action = a.get("action", "status")
    players = _players()
    if a.get("player"):
        players = [p for p in players if a["player"].lower() in p.lower()] or players
    if not players:
        return "No media players found."
    if action == "status":
        lines = []
        for p in players:
            st, ti, ar = _player_status(p)
            lines.append(f"{p.split('.', 3)[-1]}: {st}" + (f" — {ar + ' – ' if ar else ''}{ti}" if ti else ""))
        return "\n".join(lines)
    method = {"play": "Play", "pause": "Pause", "play_pause": "PlayPause", "next": "Next",
              "previous": "Previous", "stop": "Stop"}.get(action)
    if not method:
        raise RuntimeError(f"unknown media action {action}")
    targets = players
    if action in ("pause", "stop"):
        targets = [p for p in players if _player_status(p)[0] == "Playing"] or players[:1]
    elif not a.get("player"):
        playing = [p for p in players if _player_status(p)[0] == "Playing"]
        targets = playing[:1] or players[:1]
    for p in targets:
        _gdbus(p, "/org/mpris/MediaPlayer2", f"org.mpris.MediaPlayer2.Player.{method}")
    return f"{method} sent to " + ", ".join(p.split(".", 3)[-1] for p in targets)


def get_volume():
    if shutil.which("wpctl"):
        out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        m = re.search(r"([\d.]+)", out)
        return (round(float(m.group(1)) * 100) if m else None), ("MUTED" in out)
    _need("pactl")
    out = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
    m = re.search(r"(\d+)%", out)
    mute = "yes" in _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
    return (int(m.group(1)) if m else None), mute


def set_volume(pct):
    pct = max(0, min(int(round(float(pct))), 100))
    if shutil.which("wpctl"):
        _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{pct / 100:.2f}"])
    else:
        _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"])
    return pct


def t_volume(a):
    action = a.get("action", "get")
    cur, muted = get_volume()
    if action == "get":
        return f"Volume {cur}%" + (" (muted)" if muted else "")
    if action in ("mute", "unmute"):
        flag = "1" if action == "mute" else "0"
        if shutil.which("wpctl"):
            _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", flag])
        else:
            _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", flag])
        return "Muted" if action == "mute" else "Unmuted"
    step = float(a.get("percent") or 5)
    if action == "set":
        if a.get("percent") is None:
            raise RuntimeError("percent is required for set")
        new = set_volume(step)
    elif action == "up":
        new = set_volume((cur or 0) + step)
    elif action == "down":
        new = set_volume((cur or 0) - step)
    else:
        raise RuntimeError(f"unknown volume action {action}")
    return f"Volume {cur}% → {new}%"


# ---------- notify / open ----------
def t_notify(a):
    _need("notify-send")
    _run(["notify-send", "-a", "Ollama Chat", str(a.get("title") or "Ollama Chat"), str(a.get("body") or "")])
    return "Notification shown"


def t_open_path(a):
    p = _expand(a.get("path") or "")
    if not p or not os.path.exists(p):
        raise RuntimeError(f"path not found: {p}")
    _spawn(["xdg-open", p])
    return f"Opened {p}"


def t_open_url(a):
    u = str(a.get("url") or "").strip()
    if not re.match(r"^(https?|mailto):", u):
        if re.match(r"^[\w.-]+\.[a-z]{2,}(/.*)?$", u, re.I):
            u = "https://" + u
        else:
            raise RuntimeError("only http(s) and mailto URLs are allowed")
    _spawn(["xdg-open", u])
    return f"Opened {u}"


# ---------- curated D-Bus ----------
def _qdbus():
    for t in ("qdbus6", "qdbus-qt6", "qdbus"):
        if shutil.which(t):
            return t
    raise RuntimeError("qdbus is not installed")


def t_dbus_call(a):
    act, val = a.get("action", ""), str(a.get("value") or "")
    q = _qdbus()
    if act == "klipper.get":
        return _cap(_run([q, "org.kde.klipper", "/klipper", "org.kde.klipper.klipper.getClipboardContents"]) or "(empty)")
    if act == "klipper.set":
        _run([q, "org.kde.klipper", "/klipper", "org.kde.klipper.klipper.setClipboardContents", val])
        return "Clipboard set"
    if act == "kwin.current_desktop":
        return "Desktop " + _run([q, "org.kde.KWin", "/KWin", "org.kde.KWin.currentDesktop"])
    if act == "kwin.set_desktop":
        _run([q, "org.kde.KWin", "/KWin", "org.kde.KWin.setCurrentDesktop", str(int(val or 1))])
        return f"Switched to desktop {val}"
    if act == "kwin.show_desktop":
        on = "true" if val.lower() in ("", "1", "true", "yes", "on") else "false"
        _run([q, "org.kde.KWin", "/KWin", "org.kde.KWin.showDesktop", on])
        return "Show desktop " + on
    if act == "plasma.toggle_dashboard":
        _run([q, "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell.toggleDashboard"])
        return "Toggled dashboard"
    if act in ("files.show_folder", "files.show_item"):
        p = _expand(val)
        if not os.path.exists(p):
            raise RuntimeError(f"path not found: {p}")
        uri = Path(p).resolve().as_uri()
        m = "ShowFolders" if act == "files.show_folder" else "ShowItems"
        _gdbus("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", f"org.freedesktop.FileManager1.{m}",
               f"['{uri}']", "''")
        return f"Shown {p} in the file manager"
    if act == "konsole.new_tab":
        names = re.findall(r"org\.kde\.konsole-\d+", _run([q]))
        if not names:
            _spawn(["konsole"])
            return "Started Konsole"
        _run([q, names[0], "/Windows/1", "org.kde.konsole.Window.newSession"])
        return "Opened a new Konsole tab"
    raise RuntimeError(f"action {act} is not allowed")


# ---------- AT-SPI ----------
_NODES = {}
_SKIP_ROLES = {"filler", "panel", "section", "unknown", "redundant object", "scroll pane", "viewport",
               "layered pane", "split pane", "glass pane", "root pane", "internal frame", "option pane"}
_ACTION_ROLES = {"push button", "toggle button", "check box", "radio button", "menu item", "check menu item",
                 "radio menu item", "page tab", "link", "combo box", "list item", "tree item", "spin button",
                 "slider", "text", "entry", "password text", "button", "icon", "table cell", "menu"}


def _atspi():
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
        return Atspi
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"AT-SPI is not available ({e}); install gir1.2-atspi-2.0") from e


def _label(eid):
    n = _NODES.get(str(eid or ""))
    if not n:
        return str(eid)
    _, role, name = n
    return f"{role} “{name}”" if name else f"{role} {eid}"


def _find_app_acc(q):
    Atspi = _atspi()
    desk = Atspi.get_desktop(0)
    ql = str(q or "").lower().strip()
    pid = None
    try:
        w = _find_window(q)
        pid = w["pid"]
        ql_cls = w["class"].split(".")[0].lower()
    except Exception:
        ql_cls = ql
    apps = []
    for i in range(desk.get_child_count()):
        app = desk.get_child_at_index(i)
        if app is None:
            continue
        try:
            apps.append((app, (app.get_name() or "").lower(), app.get_process_id()))
        except Exception:
            continue
    for app, nm, apid in apps:
        if pid and apid == pid:
            return app
    for app, nm, _ in apps:
        if nm and (nm == ql or nm == ql_cls):
            return app
    for app, nm, _ in apps:
        if nm and (ql in nm or nm in ql or ql_cls in nm):
            return app
    raise RuntimeError(f"no accessible app matches “{q}”")


def t_ui_tree(a):
    Atspi = _atspi()
    app = _find_app_acc(a.get("window"))
    limit = max(20, min(int(a.get("max_nodes") or 150), 400))
    _NODES.clear()
    lines, count = [], [0]

    def states(acc):
        try:
            ss = acc.get_state_set()
        except Exception:
            return set()
        out = set()
        for nm in ("SHOWING", "FOCUSED", "CHECKED", "SELECTED", "ENABLED", "EDITABLE", "SENSITIVE"):
            st = getattr(Atspi.StateType, nm, None)
            if st is not None and ss.contains(st):
                out.add(nm.lower())
        return out

    def walk(acc, depth):
        if count[0] >= limit or depth > 25 or acc is None:
            return
        try:
            role = acc.get_role_name() or ""
            name = (acc.get_name() or "").strip().replace("\n", " ")
        except Exception:
            return
        st = states(acc)
        if role in ("frame", "window", "dialog") and "showing" not in st:
            return
        shown = role not in _SKIP_ROLES and (name or role in _ACTION_ROLES)
        if shown and "showing" in st:
            count[0] += 1
            eid = f"e{count[0]}"
            _NODES[eid] = (acc, role, name[:60])
            extra = []
            if "focused" in st:
                extra.append("focused")
            if "checked" in st:
                extra.append("checked")
            if "enabled" not in st and "sensitive" not in st:
                extra.append("disabled")
            if role in ("text", "entry", "password text") and role != "password text":
                try:
                    t = acc.get_text_iface()
                    if t:
                        val = Atspi.Text.get_text(acc, 0, min(Atspi.Text.get_character_count(acc), 80))
                        if val and val != name:
                            extra.append(f"value='{val}'")
                except Exception:
                    pass
            lines.append("  " * min(depth, 8) + f"[{eid}] {role} '{name[:60]}'" + (f" ({', '.join(extra)})" if extra else ""))
        try:
            n = acc.get_child_count()
        except Exception:
            return
        for i in range(min(n, 200)):
            try:
                walk(acc.get_child_at_index(i), depth + (1 if shown else 0))
            except Exception:
                continue

    walk(app, 0)
    if not lines:
        return f"{app.get_name()}: no visible accessible elements"
    head = f"App {app.get_name()} (pid {app.get_process_id()}), {count[0]} elements" + \
        (" (limit reached)" if count[0] >= limit else "")
    return _cap(head + "\n" + "\n".join(lines))


def _node(eid):
    n = _NODES.get(str(eid or "").strip())
    if not n:
        raise RuntimeError(f"unknown element id {eid}; call ui_tree first")
    return n[0]


def _center(acc):
    Atspi = _atspi()
    ext = acc.get_extents(Atspi.CoordType.SCREEN)
    if ext.width <= 0 or ext.height <= 0:
        raise RuntimeError("element has no on-screen position")
    return ext.x + ext.width // 2, ext.y + ext.height // 2


def t_ui_click(a):
    Atspi = _atspi()
    acc = _node(a.get("id"))
    try:
        act = acc.get_action_iface()
        if act and act.get_n_actions() > 0:
            names = [act.get_action_name(i) for i in range(act.get_n_actions())]
            idx = next((i for i, n in enumerate(names) if (n or "").lower() in ("click", "press", "activate", "toggle", "jump")), 0)
            if act.do_action(idx):
                return f"Activated {_label(a.get('id'))} ({names[idx]})"
    except Exception:
        pass
    x, y = _center(acc)
    _need("xdotool")
    _run(["xdotool", "mousemove", str(x), str(y), "click", "1"])
    return f"Clicked {_label(a.get('id'))} at {x},{y}"


def t_ui_set_text(a):
    Atspi = _atspi()
    acc = _node(a.get("id"))
    text = str(a.get("text") or "")
    try:
        ed = acc.get_editable_text_iface()
        if ed and ed.set_text_contents(text):
            return f"Set text of {_label(a.get('id'))}"
    except Exception:
        pass
    try:
        comp = acc.get_component_iface()
        if comp:
            comp.grab_focus()
    except Exception:
        pass
    _need("xdotool")
    _run(["xdotool", "key", "--clearmodifiers", "ctrl+a"])
    _run(["xdotool", "type", "--delay", "12", "--", text])
    return f"Typed into {_label(a.get('id'))}"


# ---------- vision fallback ----------
def screenshot(window=""):
    _need("import")
    fd, path = tempfile.mkstemp(prefix="aigui-look-", suffix=".png")
    os.close(fd)
    target = "root"
    if window:
        target = _find_window(window)["id"]
    _run(["import", "-silent", "-window", target, "-resize", "1600x1600>", path], timeout=15)
    return path


def t_screen_look(a):
    path = screenshot(a.get("window") or "")
    try:
        img = base64.b64encode(Path(path).read_bytes()).decode()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    q = a.get("question") or "Describe what is on the screen: windows, visible text, buttons and their approximate positions."
    body = {"model": VISION_MODEL, "prompt": q + " Answer briefly in English.", "images": [img], "stream": False,
            "keep_alive": "2m"}
    req = urllib.request.Request(OLLAMA + "/api/generate", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        out = json.loads(r.read().decode())
    return _cap(out.get("response", "").strip() or "(no description)")


# ---------- xdotool ----------
def t_x_click(a):
    _need("xdotool")
    btn = {"left": "1", "middle": "2", "right": "3"}.get(a.get("button") or "left", "1")
    _run(["xdotool", "mousemove", str(int(a["x"])), str(int(a["y"])), "click", btn])
    return f"Clicked at {a['x']},{a['y']}"


def t_x_type(a):
    _need("xdotool")
    _run(["xdotool", "type", "--delay", "12", "--", str(a.get("text") or "")])
    return "Typed text"


def t_x_key(a):
    _need("xdotool")
    keys = str(a.get("keys") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_+ ]+", keys):
        raise RuntimeError("invalid key combination")
    _run(["xdotool", "key", "--clearmodifiers", *keys.split()])
    return f"Pressed {keys}"


def run(name, args):
    """Run one tool. Returns (ok, text)."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {}
    fn = globals().get("t_" + name)
    if name not in TOOL_NAMES or fn is None:
        return False, f"unknown tool {name}"
    try:
        return True, _cap(fn(args or {}))
    except subprocess.TimeoutExpired:
        return False, f"{name}: timed out"
    except Exception as e:  # noqa: BLE001
        return False, f"{name} failed: {e}"


SYSTEM_APPS = (
    "You can control desktop apps on the user's KDE Plasma (X11) computer with tools. Prefer the most direct "
    "tool: launch_app/open_path/open_url, media_control, volume, notify and dbus_call first; then ui_tree "
    "followed by ui_click/ui_set_text for buttons and fields inside a window; use screen_look and x_click/"
    "x_type/x_key only when nothing else works. Call the tool directly when the user asks for an action: the "
    "app itself asks the user to Allow or Deny each change, so do not ask for confirmation in text. If a tool "
    "returns an error or 'denied by the user', do not retry the same action; explain briefly. Use app tools only "
    "when the user asks to do something on the computer.")
