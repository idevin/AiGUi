"""Persistent dialog directories and asynchronous KDE file dialogs."""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit

import shiboken6
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QUrl, Signal, Slot, QMetaObject, Qt, Q_ARG
from PySide6.QtGui import QGuiApplication, QWindow

KEY = "dialog_directories"
DEFAULTS = {
    "save_audio": ("Music",),
    "save_image": ("Pictures",),
    "save_video": ("Videos",),
}


def local_path(value):
    if isinstance(value, QUrl):
        return value.toLocalFile() if value.isLocalFile() else ""
    if value is None:
        return ""
    s = str(value)
    if s.startswith("file:"):
        parts = urlsplit(s)
        if parts.netloc not in ("", "localhost"):
            return ""
        return unquote(parts.path)
    if "://" in s:
        return ""
    return os.path.expanduser(s)


def normalize(value):
    p = local_path(value)
    if not p or "\x00" in p or not os.path.isabs(p):
        return ""
    p = os.path.normpath(p)
    if p.startswith("//"):
        p = "/" + p.lstrip("/")
    return p


def file_url(path):
    return QUrl.fromLocalFile(str(path)).toString(QUrl.ComponentFormattingOption.FullyEncoded)


def _is_dir(path):
    try:
        return os.path.isdir(path) and os.access(path, os.R_OK | os.X_OK)
    except (OSError, ValueError):
        return False


def existing_directory(value):
    """The directory itself or its nearest existing parent, never the filesystem root."""
    p = normalize(value)
    while p and p != "/":
        if _is_dir(p):
            return p
        p = os.path.dirname(p)
    return ""


class DialogDirectoryStore:
    def __init__(self, settings_path, home=None):
        self.settings_path = settings_path
        self._home = Path(home) if home is not None else None
        self._lock = threading.RLock()

    @property
    def path(self):
        p = self.settings_path() if callable(self.settings_path) else self.settings_path
        return Path(p)

    @property
    def home(self):
        return self._home or Path.home()

    def _read(self, strict=False):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            if strict:
                raise
            return {}
        if not isinstance(data, dict):
            if strict:
                raise ValueError("Settings must be a JSON object")
            return {}
        return data

    def get(self, purpose):
        data = self._read().get(KEY, {})
        if not isinstance(data, dict):
            data = {}
        purposes = data.get("by_purpose", {})
        if not isinstance(purposes, dict):
            purposes = {}
        for candidate in (purposes.get(purpose), data.get("last")):
            if isinstance(candidate, str):
                found = existing_directory(candidate)
                if found:
                    return found
        home = self.home
        for name in (*DEFAULTS.get(purpose, ()), "Downloads"):
            p = normalize(str(home / name))
            if p and p != "/" and _is_dir(p):
                return p
        found = existing_directory(str(home))
        if found:
            return found
        # Extremely unusual case: even the home directory is unavailable.
        return str(home) if str(home) not in ("", "/") else tempfile.gettempdir()

    def remember(self, purpose, selection, folder=False):
        p = normalize(selection)
        if not p:
            return False
        directory = p if folder else os.path.dirname(p)
        if not directory or directory == "/" or not _is_dir(directory):
            return False
        with self._lock:
            tmp = None
            try:
                data = self._read(strict=True)
                state = data.get(KEY)
                if not isinstance(state, dict):
                    state = {}
                purposes = state.get("by_purpose")
                if not isinstance(purposes, dict):
                    purposes = {}
                purposes[purpose] = directory
                state.update({"last": directory, "by_purpose": purposes})
                data[KEY] = state
                path = self.path
                path.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=str(path.parent))
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
                if path.exists():
                    os.chmod(tmp, path.stat().st_mode & 0o777)
                os.replace(tmp, path)
                tmp = None
                return True
            except (OSError, ValueError) as e:
                print(f"[dialogs] Could not save last directory: {e}", file=sys.stderr)
                return False
            finally:
                if tmp:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass


def external_dialog_env():
    from external_launch import external_env
    return external_env()


def parse_filters(filters):
    result = []
    for value in filters or []:
        text = str(value)
        match = re.match(r"^(.*)\(([^()]*)\)\s*$", text)
        if match:
            patterns = [p for p in re.split(r"[\s;]+", match.group(2)) if p]
            result.append((text, patterns or ["*"]))
        elif text.strip():
            result.append((text, [p for p in re.split(r"[\s;]+", text) if p]))
    return result


class DialogUnavailable(Exception):
    pass


def portal_dialog(request, cancel=None):
    """Run one xdg-desktop-portal FileChooser request. Call from a worker thread."""
    cancel = cancel or threading.Event()
    try:
        from gi.repository import Gio, GLib
    except ImportError as e:
        raise DialogUnavailable(str(e)) from e

    context = GLib.MainContext.new()
    context.push_thread_default()
    conn = None
    subscriptions = []
    destination = "org.freedesktop.portal.Desktop"
    object_path = "/org/freedesktop/portal/desktop"
    interface = "org.freedesktop.portal.FileChooser"

    def call(path, iface, method, params=None, reply=None, timeout=5000, dest=destination):
        return conn.call_sync(dest, path, iface, method, params,
                              GLib.VariantType(reply) if reply else None,
                              Gio.DBusCallFlags.NONE, timeout, None)

    handle = ""
    response = []
    disappeared = []
    try:
        address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        conn = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        version = call(object_path, "org.freedesktop.DBus.Properties", "Get",
                       GLib.Variant("(ss)", (interface, "version")), "(v)").unpack()[0]
        mode = request["mode"]
        if mode == "folder" and int(version) < 3:
            raise DialogUnavailable("Portal does not support folder selection")
        if cancel.is_set():
            return {"status": "cancelled"}

        token = "aigui_" + uuid.uuid4().hex
        sender = conn.get_unique_name().lstrip(":").replace(".", "_")
        handle = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"

        def on_response(_conn, _sender, _path, _iface, _signal, params, *_args):
            response.append(params.unpack())

        def subscribe(path):
            subscriptions.append(conn.signal_subscribe(
                destination, "org.freedesktop.portal.Request", "Response", path,
                None, Gio.DBusSignalFlags.NONE, on_response))

        def on_owner(_conn, _sender, _path, _iface, _signal, params, *_args):
            name, _old, new = params.unpack()
            if name == destination and not new:
                disappeared.append(True)

        subscriptions.append(conn.signal_subscribe(
            "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
            "/org/freedesktop/DBus", destination, Gio.DBusSignalFlags.NONE, on_owner))
        subscribe(handle)

        options = {
            "handle_token": GLib.Variant("s", token),
            "modal": GLib.Variant("b", True),
            "current_folder": GLib.Variant("ay", os.fsencode(request["folder"]) + b"\0"),
        }
        if mode == "folder":
            options["directory"] = GLib.Variant("b", True)
        else:
            filters = [(label, [(0, pattern) for pattern in patterns])
                       for label, patterns in parse_filters(request.get("filters", []))]
            if filters:
                options["filters"] = GLib.Variant("a(sa(us))", filters)
                options["current_filter"] = GLib.Variant("(sa(us))", filters[0])
        if mode == "save":
            options["current_name"] = GLib.Variant("s", request.get("name", ""))
        elif mode == "open":
            options["multiple"] = GLib.Variant("b", bool(request.get("multiple")))

        method = "SaveFile" if mode == "save" else "OpenFile"
        returned = call(object_path, interface, method,
                        GLib.Variant("(ssa{sv})", (request.get("parent", ""), request.get("title", ""), options)),
                        "(o)", timeout=10000).unpack()[0]
        if returned != handle:
            handle = returned
            subscribe(handle)

        while not response:
            while context.pending():
                context.iteration(False)
            if response:
                break
            if cancel.is_set():
                try:
                    call(handle, "org.freedesktop.portal.Request", "Close", timeout=1000)
                except Exception:
                    pass
                return {"status": "cancelled"}
            if disappeared or conn.is_closed():
                raise DialogUnavailable("Desktop portal closed before responding")
            time.sleep(0.03)

        code, results = response[0]
        if code == 1:
            return {"status": "cancelled"}
        if code != 0:
            raise DialogUnavailable(f"Desktop portal ended the request ({code})")
        uris = [str(u) for u in results.get("uris", []) if str(u).startswith("file:")]
        if not uris:
            return {"status": "cancelled"}
        selected_filter = results.get("current_filter")
        patterns = []
        if selected_filter:
            patterns = [str(p) for kind, p in selected_filter[1] if kind == 0]
        return {"status": "accepted", "uris": uris, "patterns": patterns}
    except DialogUnavailable:
        raise
    except Exception as e:
        raise DialogUnavailable(str(e)) from e
    finally:
        if conn is not None:
            for sub in subscriptions:
                try:
                    conn.signal_unsubscribe(sub)
                except Exception:
                    pass
            try:
                conn.close_sync(None)
            except Exception:
                pass
        context.pop_thread_default()


def kdialog_command(executable, request):
    cmd = [executable]
    title = request.get("title", "")
    if title:
        cmd += ["--title", title]
    winid = request.get("winid", 0)
    if winid and request.get("x11"):
        cmd += ["--attach", str(winid)]
    mode = request["mode"]
    start = str(request["folder"]).rstrip("/") + "/"
    if mode == "folder":
        return cmd + ["--getexistingdirectory", start]
    if mode == "save":
        cmd += ["--getsavefilename", start + request.get("name", "")]
    else:
        if request.get("multiple"):
            cmd += ["--multiple", "--separate-output"]
        cmd += ["--getopenfilename", start]
    filters = [label.replace("|", "/") for label, _ in parse_filters(request.get("filters", []))]
    if filters:
        cmd.append("\\n".join(filters))
    return cmd


def window_for(dialog):
    if QGuiApplication.instance():
        return QGuiApplication.focusWindow() or next(
            (w for w in QGuiApplication.topLevelWindows() if w.isVisible()), None)
    return None


def alive(obj):
    try:
        return obj is not None and shiboken6.isValid(obj)
    except RuntimeError:
        return False


class DialogManager(QObject):
    _portalDone = Signal(int, object)

    def __init__(self, settings_path, parent=None, home=None):
        super().__init__(parent)
        self.store = DialogDirectoryStore(settings_path, home=home)
        self.sessions = {}
        self._next = 0
        # Offscreen test runs must never open dialogs on the user's desktop.
        self.external_enabled = QGuiApplication.platformName() not in ("offscreen", "minimal")
        self._portalDone.connect(self._on_portal_done)

    def _find(self, dialog):
        if not alive(dialog):
            return None
        for session in self.sessions.values():
            if session["dialog"] is dialog or (alive(session["dialog"]) and session["dialog"] == dialog):
                return session
        return None

    def open(self, dialog, purpose, suggested=""):
        if not alive(dialog) or self._find(dialog):
            return
        mode = str(dialog.property("dialogMode") or "open")
        purpose = purpose or ("folders" if mode == "folder" else "open")
        folder = self.store.get(purpose)
        name = os.path.basename(str(suggested or "").replace("\x00", ""))
        window = window_for(dialog)
        x11 = QGuiApplication.platformName() == "xcb"
        winid = int(window.winId()) if window is not None and x11 else 0
        request = {
            "mode": mode,
            "purpose": purpose,
            "folder": folder,
            "name": name,
            "title": str(dialog.property("title") or ""),
            "filters": [str(f) for f in (dialog.property("nameFilters") or [])] if mode != "folder" else [],
            "multiple": bool(dialog.property("multipleFiles")) if mode == "open" else False,
            "defaultSuffix": str(dialog.property("defaultSuffix") or "") if mode != "folder" else "",
            "winid": winid,
            "x11": x11,
            "parent": f"x11:{winid:x}" if winid else "",
        }
        self._next += 1
        sid = self._next
        session = {"id": sid, "dialog": dialog, "request": request,
                   "cancel": threading.Event(), "process": None, "fallback": False}
        self.sessions[sid] = session

        def destroyed(*_):
            self.abort(sid)

        session["destroyed"] = destroyed
        dialog.destroyed.connect(destroyed)
        if not self.external_enabled:
            self._fallback(sid)
            return

        def worker():
            try:
                result = portal_dialog(request, session["cancel"])
            except Exception as e:
                result = {"status": "unavailable", "error": str(e)}
            try:
                if alive(self):
                    self._portalDone.emit(sid, result)
            except RuntimeError:
                pass

        threading.Thread(target=worker, name="aigui-file-dialog", daemon=True).start()

    @Slot(int, object)
    def _on_portal_done(self, sid, result):
        session = self.sessions.get(sid)
        if not session:
            return
        if result.get("status") == "unavailable":
            self._kdialog(sid)
        else:
            self._result(sid, result)

    def _kdialog(self, sid):
        session = self.sessions.get(sid)
        if not session:
            return
        executable = shutil.which("kdialog")
        if not executable:
            self._fallback(sid)
            return
        cmd = kdialog_command(executable, session["request"])
        proc = QProcess(self)
        session["process"] = proc
        env = QProcessEnvironment()
        for key, value in external_dialog_env().items():
            env.insert(key, value)
        proc.setProcessEnvironment(env)
        done = [False]

        def finish(exit_code, status):
            if done[0]:
                return
            done[0] = True
            output = os.fsdecode(bytes(proc.readAllStandardOutput()))
            proc.deleteLater()
            if sid not in self.sessions:
                return
            session["process"] = None
            if status != QProcess.ExitStatus.NormalExit:
                self._fallback(sid)
            elif exit_code == 1:
                self._result(sid, {"status": "cancelled"})
            elif exit_code != 0:
                self._fallback(sid)
            else:
                if session["request"].get("multiple"):
                    paths = output.split("\n")
                else:
                    paths = [output[:-1] if output.endswith("\n") else output]
                uris = [file_url(p) for p in paths if p and os.path.isabs(p)]
                self._result(sid, {"status": "accepted", "uris": uris} if uris else {"status": "cancelled"})

        def error(err):
            if err == QProcess.ProcessError.FailedToStart and not done[0]:
                done[0] = True
                proc.deleteLater()
                if sid in self.sessions:
                    session["process"] = None
                    self._fallback(sid)

        proc.finished.connect(finish)
        proc.errorOccurred.connect(error)
        proc.start(cmd[0], cmd[1:])

    def _release(self, sid):
        session = self.sessions.pop(sid, None)
        if session and alive(session["dialog"]):
            try:
                session["dialog"].destroyed.disconnect(session["destroyed"])
            except (RuntimeError, TypeError):
                pass
        return session

    def abort(self, sid):
        session = self.sessions.pop(sid, None)
        if not session:
            return
        session["cancel"].set()
        proc = session.get("process")
        if alive(proc):
            proc.kill()

    def close_all(self):
        for sid in list(self.sessions):
            self.abort(sid)

    def _invoke(self, dialog, method, args):
        return QMetaObject.invokeMethod(dialog, method, Qt.ConnectionType.DirectConnection,
                                       Q_ARG("QVariant", args))

    def _fallback(self, sid):
        session = self.sessions.get(sid)
        if not session:
            return
        dialog = session["dialog"]
        if not alive(dialog):
            self.abort(sid)
            return
        session["fallback"] = True
        req = session["request"]
        directory = self.store.get(req["purpose"])
        suggested = file_url(os.path.join(directory, req["name"])) if req["mode"] == "save" and req["name"] else ""
        ok = self._invoke(dialog, "showDialogFallback", {"folder": file_url(directory), "file": suggested})
        if not ok:
            self._release(sid)

    def _result(self, sid, result):
        session = self._release(sid)
        if not session or not alive(session["dialog"]):
            return
        dialog = session["dialog"]
        req = session["request"]
        if result.get("status") != "accepted":
            dialog.rejected.emit()
            return
        paths = [normalize(u) for u in result.get("uris", [])]
        paths = [p for p in paths if p]
        if not paths:
            dialog.rejected.emit()
            return
        if not req.get("multiple"):
            paths = paths[:1]
        if req["mode"] == "save" and req.get("defaultSuffix") and not session["fallback"]:
            suffix = req["defaultSuffix"].lstrip(".")
            patterns = result.get("patterns") or []
            if len(patterns) == 1 and re.fullmatch(r"\*\.[^*?\[\]]+", patterns[0]):
                suffix = patterns[0][2:]
            if suffix and not os.path.splitext(os.path.basename(paths[0]))[1]:
                paths[0] += "." + suffix
        self.store.remember(req["purpose"], paths[0], folder=req["mode"] == "folder")
        self._invoke(dialog, "deliverDialogResult", [file_url(p) for p in paths])
        if alive(dialog):
            dialog.accepted.emit()

    def fallback_finished(self, dialog, urls, accepted):
        session = self._find(dialog)
        if not session or not session["fallback"]:
            return
        req = session["request"]
        if hasattr(urls, "toVariant"):
            urls = urls.toVariant()
        urls = list(urls or [])
        if req["mode"] != "folder":
            # The file dialog itself emits the fallback signal to its caller.
            self._release(session["id"])
            if accepted and urls:
                self.store.remember(req["purpose"], urls[0])
            return
        self._result(session["id"], {
            "status": "accepted" if accepted else "cancelled",
            "uris": [u.toString() if isinstance(u, QUrl) else str(u) for u in urls],
        })
