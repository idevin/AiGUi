"""Launch desktop applications with the user's original session environment."""
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from urllib.parse import unquote, urlparse

ENV_KEYS = (
    "QT_QPA_PLATFORMTHEME",
    "AIGUI_ORIG_QPA_PLATFORMTHEME",
    "QT_QUICK_CONTROLS_MATERIAL_THEME",
    "QT_QUICK_CONTROLS_UNIVERSAL_THEME",
    "QT_QUICK_CONTROLS_STYLE",
    "QT_STYLE_OVERRIDE",
    "QT_SCALE_FACTOR",
    "QT_QPA_PLATFORM",
    "QML_DISABLE_DISK_CACHE",
    "XDG_CACHE_HOME",
    "OLLAMA_KDE_COMFY_URL",
    "PYSIDE6_OPTION_PYTHON_ENUM",
)
RESTART_KEY = "AIGUI_RESTART_ENVIRONMENT"


def _capture():
    original = {k: os.environ[k] for k in ENV_KEYS if k in os.environ}
    # AiGUi restarts itself with its own scale factor; carry the desktop values across.
    raw = os.environ.pop(RESTART_KEY, None)
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k in ENV_KEYS and isinstance(v, str)}
    # Restarting from an older AiGUi version that only saved the platform theme.
    legacy = original.get("AIGUI_ORIG_QPA_PLATFORMTHEME")
    if legacy and original.get("QT_QPA_PLATFORMTHEME") == "generic":
        if legacy == "-":
            original.pop("QT_QPA_PLATFORMTHEME", None)
        else:
            original["QT_QPA_PLATFORMTHEME"] = legacy
        original.pop("AIGUI_ORIG_QPA_PLATFORMTHEME", None)
    return original


_ORIGINAL_ENV = _capture()


def external_env():
    """Return the current environment with AiGUi's overrides restored to desktop values."""
    env = dict(os.environ)
    for k in ENV_KEYS:
        if k in _ORIGINAL_ENV:
            env[k] = _ORIGINAL_ENV[k]
        else:
            env.pop(k, None)
    env.pop(RESTART_KEY, None)
    return env


def restart_payload():
    return json.dumps(_ORIGINAL_ENV)


def _command(cmd_or_url):
    if isinstance(cmd_or_url, (list, tuple)):
        return [str(x) for x in cmd_or_url]
    if isinstance(cmd_or_url, os.PathLike):
        return ["xdg-open", os.path.abspath(os.fspath(cmd_or_url))]
    else:
        value = str(cmd_or_url or "")
    if not value:
        return []
    if value.startswith("file:"):
        u = urlparse(value)
        value = unquote(u.path)
        if not value:
            return []
        return ["xdg-open", os.path.abspath(value)]
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value):
        return ["xdg-open", value]
    return ["xdg-open", os.path.abspath(value)]


def launch_external(cmd_or_url, cwd=None, raise_errors=False):
    """Open a path/URL, or run an argument list, detached and with the desktop environment."""
    try:
        cmd = _command(cmd_or_url)
        if not cmd:
            if raise_errors:
                raise ValueError("Nothing to open")
            return False
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True,
                                cwd=cwd, env=external_env())
        # Reap the child so no zombie remains if it exits before AiGUi does.
        threading.Thread(target=proc.wait, daemon=True, name="external-launch").start()
        return True
    except (OSError, ValueError, RuntimeError):
        if raise_errors:
            raise
        return False


def run_external(cmd, timeout=10, input_text=None):
    """Run a desktop command synchronously with the desktop environment."""
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          input=input_text, env=external_env())


def _show_items(path):
    p = Path(os.path.abspath(path))
    uri = p.as_uri()
    cmd = None
    if shutil.which("dbus-send"):
        cmd = ["dbus-send", "--session", "--print-reply", "--reply-timeout=5000",
               "--dest=org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
               "org.freedesktop.FileManager1.ShowItems", "array:string:" + uri, "string:"]
    elif shutil.which("gdbus"):
        cmd = ["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
               "--object-path", "/org/freedesktop/FileManager1",
               "--method", "org.freedesktop.FileManager1.ShowItems", str([uri]), "''"]
    if cmd:
        try:
            if run_external(cmd, timeout=6).returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return launch_external(Path(p.parent))


def show_in_folder(path):
    """Show the containing folder and select the item; fall back to opening the folder."""
    p = Path(os.path.abspath(path))
    if not p.exists():
        return launch_external(Path(p.parent))
    if not (shutil.which("dbus-send") or shutil.which("gdbus")):
        return launch_external(Path(p.parent))
    threading.Thread(target=_show_items, args=(str(p),), daemon=True, name="show-in-folder").start()
    return True

