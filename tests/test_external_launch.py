"""External desktop apps must receive the original session environment."""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import external_launch as ext  # noqa: E402

CHILD = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
import app
import app_control
app.apply_dark_theme()
app.apply_ui_scale_env()
from unittest import mock
result = {"internal": {k: os.environ.get(k) for k in app.ext.ENV_KEYS}}
with mock.patch.object(app.ext.subprocess, "Popen") as popen, mock.patch.object(app.ext.threading, "Thread"):
    app.launch_external("https://example.com")
    env = popen.call_args.kwargs["env"]
result["external"] = {k: env[k] for k in app.ext.ENV_KEYS if k in env}
result["control"] = {k: v for k, v in app_control.child_env().items() if k in app.ext.ENV_KEYS}
result["restart_present"] = app.ext.RESTART_KEY in env
print(json.dumps(result))
"""


class ExternalEnvTests(unittest.TestCase):
    def child(self, original, restart=None):
        with tempfile.TemporaryDirectory(prefix="aigui-ext-") as td:
            env = dict(os.environ)
            for k in (*ext.ENV_KEYS, ext.RESTART_KEY, "OLLAMA_KDE_UI_SCALE"):
                env.pop(k, None)
            env.update(AIGUI_HOME=td, OLLAMA_KDE_DATA=td, DISPLAY="", WAYLAND_DISPLAY="")
            env.update(original)
            if restart is not None:
                env[ext.RESTART_KEY] = json.dumps(restart)
            p = subprocess.run([sys.executable, "-c", CHILD, str(ROOT / "src")], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout.strip().splitlines()[-1])

    def test_unset_variables_are_removed(self):
        r = self.child({})
        self.assertEqual(r["internal"]["QT_QPA_PLATFORMTHEME"], "generic")
        self.assertEqual(r["external"], {})
        self.assertEqual(r["control"], {})

    def test_original_values_are_restored(self):
        original = {
            "QT_QPA_PLATFORMTHEME": "kde",
            "QT_QUICK_CONTROLS_MATERIAL_THEME": "Light",
            "QT_QUICK_CONTROLS_UNIVERSAL_THEME": "Light",
            "QT_QUICK_CONTROLS_STYLE": "Material",
            "QT_SCALE_FACTOR": "1.8",
            "QT_QPA_PLATFORM": "offscreen",
            "XDG_CACHE_HOME": "/tmp/user-cache",
        }
        r = self.child(original)
        self.assertEqual(r["internal"]["QT_QPA_PLATFORMTHEME"], "generic")
        self.assertEqual(r["external"], original)
        self.assertEqual(r["control"], original)

    def test_restart_preserves_desktop_environment(self):
        original = {"QT_QPA_PLATFORMTHEME": "kde", "XDG_CACHE_HOME": "/tmp/user-cache"}
        r = self.child({**original, "QT_QPA_PLATFORMTHEME": "generic", "QT_SCALE_FACTOR": "1.25",
                        "AIGUI_ORIG_QPA_PLATFORMTHEME": "kde"}, restart=original)
        self.assertEqual(r["external"], original)
        self.assertFalse(r["restart_present"])

    def test_unrelated_variables_are_kept(self):
        with mock.patch.dict(os.environ, {"AIG84_UNRELATED": "yes", "QT_SCALE_FACTOR": "1.5",
                                          "XDG_CACHE_HOME": "/changed"}), \
             mock.patch.dict(ext._ORIGINAL_ENV, {}, clear=True):
            env = ext.external_env()
            self.assertEqual(env["AIG84_UNRELATED"], "yes")
            self.assertNotIn("QT_SCALE_FACTOR", env)
            self.assertNotIn("XDG_CACHE_HOME", env)
            self.assertEqual(os.environ["QT_SCALE_FACTOR"], "1.5")


class LaunchExternalTests(unittest.TestCase):
    def setUp(self):
        self.popen = mock.Mock()
        self.runner = mock.Mock()
        self.thread = mock.Mock()
        fake_subprocess = SimpleNamespace(DEVNULL=subprocess.DEVNULL, SubprocessError=subprocess.SubprocessError,
                                          Popen=self.popen, run=self.runner)
        for patcher in (mock.patch.object(ext, "subprocess", fake_subprocess),
                        mock.patch.object(ext, "threading", SimpleNamespace(Thread=self.thread))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_path_url_and_command(self):
        cases = [
            (Path("/tmp/a b/песня.mp3"), ["xdg-open", "/tmp/a b/песня.mp3"]),
            ("file:///tmp/a%20b.txt", ["xdg-open", "/tmp/a b.txt"]),
            ("https://example.com/?a=1", ["xdg-open", "https://example.com/?a=1"]),
            ("-file", ["xdg-open", os.path.abspath("-file")]),
            (["dolphin", "--version"], ["dolphin", "--version"]),
        ]
        for target, expected in cases:
            with self.subTest(target=target):
                self.assertTrue(ext.launch_external(target))
                self.assertEqual(self.popen.call_args.args[0], expected)
                kw = self.popen.call_args.kwargs
                self.assertEqual(kw["env"], ext.external_env())
                self.assertTrue(kw["start_new_session"])
                self.assertEqual(kw["stdin"], subprocess.DEVNULL)

    def test_failures(self):
        self.assertFalse(ext.launch_external(""))
        self.popen.assert_not_called()
        self.popen.side_effect = FileNotFoundError("xdg-open")
        self.assertFalse(ext.launch_external("/tmp"))
        with self.assertRaises(FileNotFoundError):
            ext.launch_external(["missing-app"], raise_errors=True)

    def test_show_items_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a, b.txt"
            f.write_text("x")
            with mock.patch.object(ext.shutil, "which", side_effect=lambda n: "/usr/bin/" + n if n == "dbus-send" else None), \
                 nullcontext(self.runner) as run:
                run.return_value.returncode = 0
                self.assertTrue(ext._show_items(str(f)))
                cmd = run.call_args.args[0]
                self.assertIn("org.freedesktop.FileManager1.ShowItems", cmd)
                self.assertIn("array:string:" + f.as_uri(), cmd)
                self.assertEqual(run.call_args.kwargs["env"], ext.external_env())
                self.popen.assert_not_called()

                run.return_value.returncode = 1
                self.assertTrue(ext._show_items(str(f)))
                self.assertEqual(self.popen.call_args.args[0], ["xdg-open", td])

                self.popen.reset_mock()
                run.side_effect = subprocess.TimeoutExpired("dbus-send", 6)
                self.assertTrue(ext._show_items(str(f)))
                self.assertEqual(self.popen.call_args.args[0], ["xdg-open", td])

    def test_backend_and_app_control_use_helper(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ):
            os.environ.setdefault("AIGUI_HOME", td)
            import app
            import app_control
            f = Path(td) / "doc.txt"
            f.write_text("x")
            b = mock.Mock()
            self.assertTrue(app.Backend.openFile(b, str(f)))
            self.assertEqual(self.popen.call_args.args[0], ["xdg-open", str(f)])
            self.assertTrue(app.Backend.openLink(b, "https://example.com"))
            self.assertEqual(self.popen.call_args.args[0], ["xdg-open", "https://example.com"])
            app_control.t_open_path({"path": str(f)})
            self.assertEqual(self.popen.call_args.args[0], ["xdg-open", str(f)])
            app_control.t_open_url({"url": "https://example.org"})
            self.assertEqual(self.popen.call_args.args[0], ["xdg-open", "https://example.org"])
            with nullcontext(self.runner) as run:
                run.return_value = subprocess.CompletedProcess([], 0, "", "")
                app_control.t_notify({"title": "Hi", "body": "There"})
                self.assertEqual(run.call_args.args[0][0], "notify-send")
                self.assertEqual(run.call_args.kwargs["env"], ext.external_env())


class NoBypassTests(unittest.TestCase):
    def test_all_external_launches_use_helper(self):
        forbidden = re.compile(
            r"QDesktopServices\s*\.\s*openUrl|Qt\s*\.\s*openUrlExternally|\.openUrl\s*\(|webbrowser\s*\.\s*open")
        openers = {"xdg-open", "kde-open", "kde-open5", "kde-open6", "dolphin", "gio", "gtk-launch",
                   "kioclient", "kioclient5", "kioclient6", "notify-send"}
        for p in (ROOT / "src").rglob("*"):
            if not p.is_file():
                continue
            if p.suffix in (".py", ".qml", ".js"):
                text = p.read_text(encoding="utf-8")
                self.assertIsNone(forbidden.search(text), str(p))
            if p.suffix == ".py" and p.name != "external_launch.py":
                tree = ast.parse(p.read_text(encoding="utf-8"))
                parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
                for n in ast.walk(tree):
                    # Any command literal starting with a desktop opener bypasses the helper.
                    if isinstance(n, (ast.List, ast.Tuple)) and n.elts:
                        first = n.elts[0]
                        if isinstance(first, ast.Constant) and first.value in openers:
                            parent = parents.get(n)
                            # app_control._run always uses the cleaned desktop environment.
                            if p.name == "app_control.py" and isinstance(parent, ast.Call)                                     and ast.unparse(parent.func) in ("_run", "_spawn"):
                                continue
                            self.fail(f"{p}:{n.lineno}: raw {first.value} launch")
                    if p.name == "app_control.py" and isinstance(n, ast.Call):
                        self.assertNotIn(ast.unparse(n.func),
                                         ("subprocess.run", "subprocess.Popen", "subprocess.call", "os.system"),
                                         f"{p}:{n.lineno}")

    def test_packaging_and_audio_preview(self):
        self.assertIn("src/external_launch.py", (ROOT / "Makefile").read_text().split())
        stems = ast.parse((ROOT / "src" / "stems_gen.py").read_text(encoding="utf-8"))
        found = 0
        for n in ast.walk(stems):
            if isinstance(n, ast.List) and n.elts and isinstance(n.elts[0], ast.Constant) \
                    and n.elts[0].value == "ffplay":
                found += 1
                self.assertIn("-nodisp", [e.value for e in n.elts if isinstance(e, ast.Constant)])
        self.assertGreater(found, 0)


if __name__ == "__main__":
    unittest.main()

