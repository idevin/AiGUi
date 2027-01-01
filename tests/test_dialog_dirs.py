import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QUrl, Slot, QMetaObject, Qt
from PySide6.QtQml import QQmlEngine, QQmlComponent
from PySide6.QtWidgets import QApplication

import dialog_dirs as dd
import external_launch  # noqa: F401

QAPP = QApplication.instance() or QApplication([])
RETAINED = []


def pump(condition=lambda: False, timeout=3):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QAPP.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    QAPP.processEvents()
    return bool(condition())


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="aigui-dialog-store-")
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        for name in ("Music", "Pictures", "Videos", "Downloads", "One", "Two"):
            (self.home / name).mkdir()
        self.settings = self.base / "settings.json"
        self.store = dd.DialogDirectoryStore(self.settings, home=self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_without_history(self):
        for purpose, name in (("save_audio", "Music"), ("save_image", "Pictures"),
                              ("save_video", "Videos"), ("open", "Downloads"), ("folders", "Downloads")):
            self.assertEqual(self.store.get(purpose), str(self.home / name))
        for name in ("Music", "Pictures", "Videos", "Downloads"):
            (self.home / name).rmdir()
        for purpose in ("save_audio", "save_image", "save_video", "open", "folders"):
            self.assertEqual(self.store.get(purpose), str(self.home))

    def test_missing_type_default_uses_downloads(self):
        (self.home / "Music").rmdir()
        self.assertEqual(self.store.get("save_audio"), str(self.home / "Downloads"))

    def test_per_purpose_persistence_and_shared_fallback(self):
        self.settings.write_text(json.dumps({"model": "keep", "plugins": {"voice": True}}))
        one, two = self.home / "One", self.home / "Two"
        self.assertTrue(self.store.remember("save_audio", dd.file_url(one / "drums.wav")))
        self.assertTrue(self.store.remember("folders", str(two), folder=True))
        reloaded = dd.DialogDirectoryStore(self.settings, home=self.home)
        self.assertEqual(reloaded.get("save_audio"), str(one))
        self.assertEqual(reloaded.get("folders"), str(two))
        self.assertEqual(reloaded.get("open"), str(two))
        self.assertEqual(reloaded.get("save_image"), str(two))
        data = json.loads(self.settings.read_text())
        self.assertEqual(data["model"], "keep")
        self.assertEqual(data["plugins"], {"voice": True})

    def test_missing_folder_uses_nearest_existing_parent(self):
        parent = self.home / "One"
        nested = parent / "a" / "b"
        nested.mkdir(parents=True)
        self.store.remember("open", nested / "file.txt")
        nested.rmdir()
        nested.parent.rmdir()
        self.assertEqual(self.store.get("open"), str(parent))

    def test_never_root_or_invalid_values(self):
        self.assertFalse(self.store.remember("save_audio", "file:///drums.wav"))
        self.assertFalse(self.store.remember("folders", "file:///", folder=True))
        self.assertFalse(self.store.remember("open", ""))
        self.settings.write_text(json.dumps({dd.KEY: {
            "last": "/", "by_purpose": {"save_audio": "/", "open": "relative", "folders": 42}}}))
        for purpose in ("save_audio", "open", "folders", "save_image", "save_video"):
            self.assertNotEqual(self.store.get(purpose), "/")
        self.assertEqual(self.store.get("save_audio"), str(self.home / "Music"))

        self.store.remember("open", self.home / "One" / "a.txt")
        data = json.loads(self.settings.read_text())
        data[dd.KEY]["by_purpose"]["save_audio"] = "/aigui-nonexistent-top-level/child"
        self.settings.write_text(json.dumps(data))
        self.assertEqual(self.store.get("save_audio"), str(self.home / "One"))

    def test_special_characters_and_corrupt_settings(self):
        folder = self.home / "Музыка #1 %20"
        folder.mkdir()
        self.store.remember("save_audio", dd.file_url(folder / "a #?.wav"))
        self.assertEqual(self.store.get("save_audio"), str(folder))
        self.settings.write_text("{broken")
        self.assertEqual(self.store.get("save_audio"), str(self.home / "Music"))


class FakeBackend(QObject):
    def __init__(self, manager):
        super().__init__()
        self.manager = manager

    @Slot("QVariant", str, str)
    def openRememberedDialog(self, dialog, purpose, suggested):
        self.manager.open(dialog, purpose, suggested)

    @Slot("QVariant", "QVariant", bool)
    def finishFallbackDialog(self, dialog, urls, accepted):
        self.manager.fallback_finished(dialog, urls, accepted)


QML = '''import QtQuick
import QtQuick.Dialogs
Window {
 id: win
 visible: true
 width: 400; height: 300
 property var events: []
 property var received: []
 RememberedFileDialog {
   id: opener
   objectName: "opener"
   title: "Attach file"
   directoryPurpose: "open"
   fileMode: FileDialog.OpenFiles
   nameFilters: ["All files (*)", "Audio (*.mp3 *.wav)"]
   onAccepted: { win.events = win.events.concat(["open"]); win.received = selectedFiles.map(function(u) { return u.toString() }) }
   onRejected: win.events = win.events.concat(["open rejected"])
 }
 RememberedFileDialog {
   id: saver
   objectName: "saver"
   title: "Save music"
   directoryPurpose: "save_audio"
   suggestedName: "drums #1.wav"
   fileMode: FileDialog.SaveFile
   nameFilters: ["WAV audio (*.wav)", "MP3 audio (*.mp3)", "All files (*)"]
   defaultSuffix: "wav"
   onAccepted: { win.events = win.events.concat(["save"]); win.received = [selectedFile.toString()] }
   onRejected: win.events = win.events.concat(["save rejected"])
 }
 RememberedFolderDialog {
   id: folder
   objectName: "folder"
   title: "Attach folder"
   onAccepted: { win.events = win.events.concat(["folder"]); win.received = [chosenFolder.toString()] }
   onRejected: win.events = win.events.concat(["folder rejected"])
 }
}
'''


def js(value):
    return value.toVariant() if hasattr(value, "toVariant") else value


class DialogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="aigui-dialogs-")
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        for name in ("Music", "Downloads", "A", "B"):
            (self.home / name).mkdir()
        self.one = self.home / "A" / "one #1.wav"
        self.two = self.home / "A" / "two.wav"
        self.one.write_text("1")
        self.two.write_text("2")
        self.settings = self.base / "settings.json"
        self.manager = dd.DialogManager(self.settings, home=self.home)
        self.manager.external_enabled = True
        self.backend = FakeBackend(self.manager)
        self.engine = QQmlEngine()
        self.engine.rootContext().setContextProperty("backend", self.backend)
        self.warnings = []
        self.engine.warnings.connect(lambda ws: self.warnings.extend(w.toString() for w in ws))
        path = ROOT / "src" / "qml"
        # Keep dynamically written test files out of the source tree by copying
        # the shared components into the temporary directory.
        for name in ("RememberedFileDialog.qml", "RememberedFolderDialog.qml"):
            (self.base / name).write_bytes((path / name).read_bytes())
        (self.base / "DialogTest.qml").write_text(QML)
        self.component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.base / "DialogTest.qml")))
        self.window = self.component.create()
        self.assertIsNotNone(self.window, self.component.errorString())
        pump(timeout=0.03)

    def tearDown(self):
        self.manager.close_all()
        if self.window is not None:
            self.window.close()
        # Keep Qt objects alive together to avoid ordering problems during teardown.
        RETAINED.append((self.engine, self.component, self.window, self.backend, self.manager))
        self.tmp.cleanup()

    def dialog(self, name):
        return self.window.findChild(QObject, name)

    def open(self, name):
        self.assertTrue(QMetaObject.invokeMethod(self.dialog(name), "open", Qt.ConnectionType.DirectConnection))

    def events(self):
        return list(js(self.window.property("events")) or [])

    def received(self):
        return [dd.local_path(u) for u in (js(self.window.property("received")) or [])]

    def finish(self, count=1):
        self.assertTrue(pump(lambda: len(self.events()) >= count),
                        f"events={self.events()} warnings={self.warnings}")
        pump(timeout=0.03)

    def test_portal_multiselect_is_async_and_remembered(self):
        release = threading.Event()
        started = threading.Event()
        requests = []

        def portal(request, cancel):
            requests.append((dict(request), threading.current_thread() is threading.main_thread()))
            started.set()
            release.wait(3)
            return {"status": "accepted", "uris": [dd.file_url(self.one), dd.file_url(self.two)]}

        with mock.patch.object(dd, "portal_dialog", side_effect=portal):
            try:
                self.open("opener")
                self.assertTrue(pump(started.is_set))
                self.assertEqual(self.events(), [])
                self.open("opener")  # duplicate open is ignored
            finally:
                release.set()
            self.finish()
        self.assertEqual(len(requests), 1)
        req, main_thread = requests[0]
        self.assertFalse(main_thread)
        self.assertEqual(req["mode"], "open")
        self.assertTrue(req["multiple"])
        self.assertEqual(req["filters"], ["All files (*)", "Audio (*.mp3 *.wav)"])
        self.assertEqual(req["folder"], str(self.home / "Downloads"))
        self.assertEqual(self.events(), ["open"])
        self.assertEqual(self.received(), [str(self.one), str(self.two)])
        self.assertEqual(self.manager.store.get("open"), str(self.home / "A"))
        self.assertEqual(self.warnings, [])

    def test_portal_save_and_cancel(self):
        self.manager.store.remember("open", self.one)
        target = self.home / "B" / "mix"
        with mock.patch.object(dd, "portal_dialog", return_value={
                "status": "accepted", "uris": [dd.file_url(target)], "patterns": ["*.mp3"]}) as portal:
            self.open("saver")
            self.finish()
        req = portal.call_args.args[0]
        self.assertEqual(req["mode"], "save")
        self.assertEqual(req["name"], "drums #1.wav")
        self.assertEqual(req["folder"], str(self.home / "A"))
        self.assertEqual(self.received(), [str(target) + ".mp3"])
        self.assertEqual(self.manager.store.get("save_audio"), str(self.home / "B"))

        before = self.settings.read_text()
        with mock.patch.object(dd, "portal_dialog", return_value={"status": "cancelled"}), \
             mock.patch.object(dd.shutil, "which") as which:
            self.open("saver")
            self.finish(2)
            which.assert_not_called()
        self.assertEqual(self.events(), ["save", "save rejected"])
        self.assertEqual(self.settings.read_text(), before)

    def test_portal_folder(self):
        with mock.patch.object(dd, "portal_dialog", return_value={
                "status": "accepted", "uris": [dd.file_url(self.home / "B")]}) as portal:
            self.open("folder")
            self.finish()
        self.assertEqual(portal.call_args.args[0]["mode"], "folder")
        self.assertEqual(self.received(), [str(self.home / "B")])
        self.assertEqual(self.manager.store.get("folders"), str(self.home / "B"))
        self.assertEqual(self.warnings, [])

    def fake_kdialog(self, output, code=0):
        script = self.base / "kdialog"
        record = self.base / "kdialog-record.json"
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            f"with open({str(record)!r}, 'w') as f:\n"
            " json.dump({'args': sys.argv[1:], 'theme': os.environ.get('QT_QPA_PLATFORMTHEME')}, f)\n"
            f"sys.stdout.buffer.write({output.encode()!r})\n"
            f"sys.exit({code})\n")
        script.chmod(0o755)
        return str(script), record

    def test_kdialog_when_portal_unavailable(self):
        exe, record = self.fake_kdialog(f"{self.one}\n{self.two}\n")
        env = {"QT_QPA_PLATFORMTHEME": "generic", "AIGUI_ORIG_QPA_PLATFORMTHEME": "kde"}
        with mock.patch.dict(os.environ, env), \
             mock.patch.dict(sys.modules["external_launch"]._ORIGINAL_ENV, {"QT_QPA_PLATFORMTHEME": "kde"}), \
             mock.patch.object(dd, "portal_dialog", side_effect=dd.DialogUnavailable("no portal")), \
             mock.patch.object(dd.shutil, "which", return_value=exe):
            self.open("opener")
            self.finish()
        self.assertEqual(self.received(), [str(self.one), str(self.two)])
        data = json.loads(record.read_text())
        self.assertEqual(data["theme"], "kde")
        self.assertIn("--multiple", data["args"])
        self.assertIn("--separate-output", data["args"])
        self.assertIn("--getopenfilename", data["args"])
        self.assertIn(str(self.home / "Downloads") + "/", data["args"])
        self.assertIn("All files (*)\\nAudio (*.mp3 *.wav)", data["args"])

    def test_kdialog_save_folder_and_cancel(self):
        target = self.home / "B" / "saved.wav"
        with mock.patch.object(dd, "portal_dialog", side_effect=dd.DialogUnavailable("no portal")):
            exe, record = self.fake_kdialog(str(target) + "\n")
            with mock.patch.object(dd.shutil, "which", return_value=exe):
                self.manager.store.remember("save_audio", self.one)
                self.open("saver")
                self.finish()
            args = json.loads(record.read_text())["args"]
            self.assertEqual(args[args.index("--getsavefilename") + 1], str(self.home / "A" / "drums #1.wav"))
            self.assertEqual(self.received(), [str(target)])

            exe, record = self.fake_kdialog(str(self.home / "A") + "\n")
            with mock.patch.object(dd.shutil, "which", return_value=exe):
                self.open("folder")
                self.finish(2)
            self.assertIn("--getexistingdirectory", json.loads(record.read_text())["args"])
            self.assertEqual(self.received(), [str(self.home / "A")])

            exe, record = self.fake_kdialog("", code=1)
            before = self.settings.read_text()
            with mock.patch.object(dd.shutil, "which", return_value=exe):
                self.open("saver")
                self.finish(3)
            self.assertEqual(self.events()[-1], "save rejected")
            self.assertFalse(self.dialog("saver").property("visible"))
            self.assertEqual(self.settings.read_text(), before)

    def test_qml_fallback_only_when_both_unavailable(self):
        with mock.patch.object(dd, "portal_dialog", side_effect=dd.DialogUnavailable("no portal")), \
             mock.patch.object(dd.shutil, "which", return_value=None):
            saver = self.dialog("saver")
            self.open("saver")
            self.assertTrue(pump(lambda: saver.property("visible")))
            self.assertEqual(dd.local_path(saver.property("currentFolder")), str(self.home / "Music"))
            self.assertEqual(dd.local_path(saver.property("selectedFile")), str(self.home / "Music" / "drums #1.wav"))
            QMetaObject.invokeMethod(saver, "accept", Qt.ConnectionType.DirectConnection)
            self.finish()
            self.assertEqual(self.events(), ["save"])
            self.assertEqual(self.manager.store.get("save_audio"), str(self.home / "Music"))

            opener = self.dialog("opener")
            self.open("opener")
            self.assertTrue(pump(lambda: opener.property("visible")))
            self.assertEqual(dd.local_path(opener.property("currentFolder")), str(self.home / "Music"))
            # Simulate the accepted selection; the offscreen Qt dialog does not
            # copy a programmatically selected multi-file value on accept().
            opener.setProperty("selectedFile", QUrl.fromLocalFile(str(self.one)))
            QMetaObject.invokeMethod(opener, "reject", Qt.ConnectionType.DirectConnection)
            self.finish(2)
            self.manager.store.remember("open", self.one)

            self.open("opener")
            self.assertTrue(pump(lambda: opener.property("visible")))
            self.assertEqual(dd.local_path(opener.property("currentFolder")), str(self.home / "A"))
            QMetaObject.invokeMethod(opener, "reject", Qt.ConnectionType.DirectConnection)
            self.finish(3)

            folder = self.dialog("folder")
            for i, chosen in enumerate(("A", "B")):
                self.manager.store.remember("folders", self.home / chosen, folder=True)
                self.open("folder")
                self.assertTrue(pump(lambda: js(folder.property("fallbackDialog")) is not None
                                     and folder.property("fallbackDialog").property("visible")))
                inner = folder.property("fallbackDialog")
                self.assertEqual(dd.local_path(inner.property("currentFolder")), str(self.home / chosen))
                inner.setProperty("selectedFolder", QUrl.fromLocalFile(str(self.home / chosen)))
                QMetaObject.invokeMethod(inner, "accept", Qt.ConnectionType.DirectConnection)
                self.finish(4 + i)
                self.assertEqual(self.received(), [str(self.home / chosen)])
        self.assertEqual(self.events(), ["save", "open rejected", "open rejected", "folder", "folder"])
        self.assertEqual(self.manager.sessions, {})
        self.assertEqual(self.warnings, [])

    def test_destroyed_dialog_cancels_request(self):
        started = threading.Event()
        cancelled = threading.Event()

        def portal(request, cancel):
            started.set()
            cancel.wait(3)
            cancelled.set()
            return {"status": "cancelled"}

        with mock.patch.object(dd, "portal_dialog", side_effect=portal):
            self.open("saver")
            self.assertTrue(pump(started.is_set))
            from PySide6.QtCore import QEvent
            dialog = self.dialog("saver")
            dialog.deleteLater()
            QAPP.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
            self.assertTrue(pump(cancelled.is_set))
            pump(timeout=0.03)
        self.assertEqual(self.manager.sessions, {})
        self.assertFalse(self.settings.exists())


class PortalProtocolTests(unittest.TestCase):
    def request(self, mode="open", **kw):
        req = {"mode": mode, "folder": "/tmp/music", "name": "drums.wav", "title": "Choose",
               "filters": ["WAV audio (*.wav)", "All files (*)"], "multiple": mode == "open",
               "parent": "x11:abc"}
        req.update(kw)
        return req

    def fake_run(self, request, response=(0, {"uris": ["file:///tmp/music/a.wav"]}), different=False):
        from gi.repository import Gio, GLib
        calls = []
        callbacks = []

        class Conn:
            def get_unique_name(self):
                return ":1.42"

            def signal_subscribe(self, sender, iface, member, path, arg0, flags, cb):
                callbacks.append((iface, member, path, cb))
                return len(callbacks)

            def signal_unsubscribe(self, sub):
                pass

            def is_closed(self):
                return False

            def close_sync(self, cancellable):
                calls.append(("disconnect",))

            def call_sync(self, dest, path, iface, method, params, *args):
                value = params.unpack() if params is not None else None
                calls.append((method, value))
                if method == "Get":
                    return GLib.Variant("(v)", (GLib.Variant("u", 4),))
                if method in ("OpenFile", "SaveFile"):
                    token = value[2]["handle_token"]
                    handle = "/org/freedesktop/portal/desktop/request/1_42/" + token
                    if different:
                        handle = "/org/freedesktop/portal/desktop/request/1_42/legacy"
                    self.pending = handle
                    return GLib.Variant("(o)", (handle,))

        conn = Conn()

        original_sleep = time.sleep

        def deliver(_):
            handle = getattr(conn, "pending", None)
            if handle:
                conn.pending = None
                code, results = response
                packed = {}
                if "uris" in results:
                    packed["uris"] = GLib.Variant("as", results["uris"])
                for iface, member, path, cb in list(callbacks):
                    if path == handle:
                        cb(conn, None, path, iface, member, GLib.Variant("(ua{sv})", (code, packed)))
            original_sleep(0)

        with mock.patch.object(Gio, "dbus_address_get_for_bus_sync", return_value="unix:path=/fake"), \
             mock.patch.object(Gio.DBusConnection, "new_for_address_sync", return_value=conn), \
             mock.patch.object(dd.time, "sleep", side_effect=deliver):
            result = dd.portal_dialog(request)
        return result, calls

    def test_open_save_and_folder_parameters(self):
        result, calls = self.fake_run(self.request("open"))
        self.assertEqual(result["status"], "accepted")
        method, args = next(c for c in calls if c[0] == "OpenFile")
        self.assertEqual(args[0:2], ("x11:abc", "Choose"))
        opts = args[2]
        self.assertTrue(opts["multiple"])
        self.assertEqual(bytes(opts["current_folder"]), b"/tmp/music\0")
        self.assertEqual(opts["filters"], [
            ("WAV audio (*.wav)", [(0, "*.wav")]),
            ("All files (*)", [(0, "*")])])

        _, calls = self.fake_run(self.request("save"), different=True)
        opts = next(c[1][2] for c in calls if c[0] == "SaveFile")
        self.assertEqual(opts["current_name"], "drums.wav")

        _, calls = self.fake_run(self.request("folder"))
        opts = next(c[1][2] for c in calls if c[0] == "OpenFile")
        self.assertTrue(opts["directory"])
        self.assertNotIn("filters", opts)

    def test_cancel_and_portal_error(self):
        result, _ = self.fake_run(self.request(), response=(1, {}))
        self.assertEqual(result["status"], "cancelled")
        with self.assertRaises(dd.DialogUnavailable):
            self.fake_run(self.request(), response=(2, {}))
        from gi.repository import Gio
        with mock.patch.object(Gio, "dbus_address_get_for_bus_sync", side_effect=RuntimeError("no bus")):
            with self.assertRaises(dd.DialogUnavailable):
                dd.portal_dialog(self.request())


class CoverageTests(unittest.TestCase):
    def test_all_qml_dialogs_use_shared_components(self):
        import re
        for path in (ROOT / "src" / "qml").glob("*.qml"):
            if path.name in ("RememberedFileDialog.qml", "RememberedFolderDialog.qml"):
                continue
            self.assertIsNone(re.search(r"\b(?:FileDialog|FolderDialog)\s*\{", path.read_text()), path.name)
        self.assertIn("src/dialog_dirs.py", (ROOT / "Makefile").read_text())


if __name__ == "__main__":
    unittest.main()
