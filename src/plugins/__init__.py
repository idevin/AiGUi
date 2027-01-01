"""Local add-on (plugin) system for the chat app.

A plugin is a small class that describes one skill: id, name, description, icon, a settings schema,
a status line, and optionally tools that the chat model may call. Plugins can be switched on and off;
a disabled plugin is hidden from the UI actions and from the model (its tools are never sent).
Enabled state and per-plugin settings are stored in settings.json under "plugins".

To add a plugin, drop a module into this package that defines a Plugin subclass with a unique id;
PluginManager picks it up automatically. Everything runs locally; nothing is downloaded.
"""
from __future__ import annotations

import importlib
import pkgutil
import re


class Plugin:
    id = ""
    name = ""
    description = ""
    icon = ""                 # file name in data/icons (bundled SVG)
    default_enabled = True
    hint = None               # compiled regex: send this plugin's tools only when the user message matches
    tools = ()                # OpenAI-style function specs exposed to the chat model
    gui_tools = ()            # tool names that must run on the GUI thread (they touch app state)
    settings = ()             # schema: dicts with key, label, type (choice|int|bool|text), default, ...
    panel = ""                # name of the custom QML panel shown in the plugin popup ("" = none)

    def __init__(self, host, store):
        self.host = host
        self._store = store   # dict for this plugin's own settings values

    # --- settings -------------------------------------------------------------
    def field(self, key):
        return next((f for f in self.settings if f["key"] == key), None)

    def get(self, key):
        f = self.field(key)
        if f is None:
            return None
        return self._store.get(key, f.get("default"))

    def set(self, key, value):
        f = self.field(key)
        if f is None:
            return False
        t = f.get("type")
        if t == "bool":
            value = bool(value)
        elif t == "int":
            try:
                value = int(value)
            except (TypeError, ValueError):
                return False
            value = max(int(f.get("min", value)), min(int(f.get("max", value)), value))
        elif t == "choice":
            if str(value) not in [str(c["value"]) for c in f.get("choices", [])]:
                return False
        else:
            value = str(value)
        self._store[key] = value
        return True

    # --- runtime --------------------------------------------------------------
    def status(self):
        """-> (ok, one-line status for the skill card)"""
        return True, "Ready"

    def summary(self, name, args):
        return name

    def run_tool(self, name, args):
        """-> (ok, text). Runs on a worker thread unless the name is listed in gui_tools."""
        return False, f"unknown tool {name}"


class PluginManager:
    def __init__(self, host, saved=None):
        saved = saved if isinstance(saved, dict) else {}
        self.state = {}
        self.plugins = {}
        for cls in discover():
            st = saved.get(cls.id) if isinstance(saved.get(cls.id), dict) else {}
            vals = st.get("settings") if isinstance(st.get("settings"), dict) else {}
            p = cls(host, dict(vals))
            self.plugins[cls.id] = p
            self.state[cls.id] = {"enabled": bool(st["enabled"]) if "enabled" in st else cls.default_enabled}
        # keep unknown plugin entries so a removed add-on does not lose its settings
        self._extra = {k: v for k, v in saved.items() if k not in self.plugins and isinstance(v, dict)}

    def get(self, pid):
        return self.plugins.get(pid)

    def enabled(self, pid):
        return bool(self.state.get(pid, {}).get("enabled"))

    def set_enabled(self, pid, on):
        if pid in self.state and bool(on) != self.state[pid]["enabled"]:
            self.state[pid]["enabled"] = bool(on)
            return True
        return False

    def to_state(self):
        out = dict(self._extra)
        for pid, p in self.plugins.items():
            out[pid] = {"enabled": self.state[pid]["enabled"], "settings": dict(p._store)}
        return out

    def owner_of(self, tool_name, only_enabled=True):
        for pid, p in self.plugins.items():
            if only_enabled and not self.enabled(pid):
                continue
            if any(t["function"]["name"] == tool_name for t in p.tools):
                return p
        return None

    def tools_for(self, query, extra=None):
        """Tool specs of the enabled plugins whose hint matches the user message."""
        out = []
        for pid, p in self.plugins.items():
            if not self.enabled(pid) or not p.tools:
                continue
            if p.hint is not None and not p.hint.search(query or ""):
                continue
            if extra and not extra(p):
                continue
            out.extend(p.tools)
        return out

    def tool_names(self):
        return {t["function"]["name"] for pid, p in self.plugins.items() if self.enabled(pid) for t in p.tools}

    def run(self, name, args):
        p = self.owner_of(name)
        if p is None:
            return False, f"the plugin for {name} is turned off"
        try:
            return p.run_tool(name, args if isinstance(args, dict) else {})
        except Exception as e:  # a plugin must never take the app down
            return False, f"{p.name}: {e}"

    def describe(self, icon_url=lambda name: ""):
        rows = []
        for pid, p in self.plugins.items():
            ok, status = p.status()
            fields = []
            for f in p.settings:
                d = dict(f)
                if f.get("key") == "model" and hasattr(p, "model_choices"):
                    d["choices"] = p.model_choices()
                if f.get("choices_from") == "ollama":
                    d["choices"] = ollama_choice_list(getattr(p.host, "_ollama_model_caps", None),
                                                    getattr(p.host, "_models", []) or [],
                                                    p.get(f["key"]), f.get("default") or "")
                d["value"] = p.get(f["key"])
                fields.append(d)
            rows.append({"id": pid, "name": p.name, "description": p.description, "icon": icon_url(p.icon),
                         "enabled": self.enabled(pid), "statusOk": bool(ok), "status": status,
                         "fields": fields, "panel": p.panel,
                         "tools": [t["function"]["name"] for t in p.tools],
                         "download": p.download_info() if hasattr(p, "download_info") else {}})
        return rows


def discover():
    found = []
    for m in pkgutil.iter_modules(__path__):
        if m.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        for obj in vars(mod).values():
            if isinstance(obj, type) and issubclass(obj, Plugin) and obj is not Plugin and obj.id \
                    and obj.__module__ == mod.__name__:
                found.append(obj)
    order = {"translator": 0, "voice": 1, "image": 2, "video": 3, "music": 4}
    return sorted(found, key=lambda c: (order.get(c.id, 99), c.id))


def ollama_choice_list(caps, names, saved, default):
    """Dropdown choices of installed Ollama chat models (embedding models excluded).

    caps: {name: [capabilities]} from /api/tags when known. Models advertising tools are
    marked and listed first. A saved model that is missing stays selectable as '(not installed)'.
    """
    caps = caps or {}
    rows = []
    installed = set()
    for n in names or []:
        c = [str(x).lower() for x in (caps.get(n) or [])]
        if not n or "embed" in n.lower() or "embedding" in c:
            continue
        installed.add(n)
        smart = "tools" in c
        rows.append((not smart, n != default, n, n + ("  ·  JSON/tools" if smart else "")))
    rows.sort()
    out = [{"value": r[2], "label": r[3]} for r in rows]
    if default and default not in installed and saved != default:
        out.insert(0, {"value": default, "label": default + " (not installed)"})
    if saved and saved not in installed and saved != default:
        out.append({"value": saved, "label": saved + " (not installed)"})
    if not out and default:
        out.append({"value": default, "label": default})
    return out
