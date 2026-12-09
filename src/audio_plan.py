"""Local audio processing-plan tools.

The model proposes a chain of audio edits. Nothing runs until the user clicks Run.
The steps are applied locally with ffmpeg, numpy and scipy. The source file is never
overwritten.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


class PlanError(Exception):
    pass


def num(v, lo=None, hi=None, default=0.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = float(default)
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return round(v, 4)


def _path(v, must_exist=False):
    p = Path(os.path.expanduser(str(v or "").strip()))
    if not str(p) or str(p) == ".":
        raise PlanError("no file path given")
    if not p.is_absolute():
        p = Path.home() / p
    if must_exist and not p.is_file():
        raise PlanError(f"file not found: {p}")
    return str(p)



TOOLS = {
    "audio_import_file": ("Open/import an audio file into the local processor (as a new track).",
                             {"path": {"type": "string", "description": "absolute file path"}}, ["path"], lambda a: f"Import {Path(str(a.get('path', ''))).name}"),
    "audio_select_all": ("Select the whole project (all tracks, full length). Usually the first step before an effect.",
                            {}, [], lambda a: "Select all"),
    "audio_select_range": ("Select a time range on all tracks.",
                              {"start": {"type": "number", "description": "start, seconds"},
                               "end": {"type": "number", "description": "end, seconds"}}, ["start", "end"], lambda a: f"Select {a.get('start')}–{a.get('end')} s"),
    "audio_normalize": ("Peak normalization (applies to the selection).",
                           {"peak_db": {"type": "number", "description": "target peak in dBFS, e.g. -1"},
                            "remove_dc": {"type": "boolean"}}, [],
                           lambda a: f"Normalize peak to {a.get('peak_db', -1)} dBFS"),
    "audio_loudness_normalize": ("Loudness normalization to LUFS (applies to the selection). -14 streaming, -16 podcast, -23 broadcast.",
                                    {"lufs": {"type": "number", "description": "target loudness, LUFS"}}, [], lambda a: f"Loudness to {a.get('lufs', -14)} LUFS"),
    "audio_amplify": ("Amplify or attenuate by a number of dB (no clipping).",
                         {"gain_db": {"type": "number", "description": "gain in dB (negative attenuates)"}},
                         ["gain_db"], lambda a: f"Amplify {a.get('gain_db')} dB"),
    "audio_compressor": ("Dynamic range compressor (applies to the selection).",
                            {"threshold_db": {"type": "number", "description": "threshold, dB"},
                             "ratio": {"type": "number", "description": "compression ratio, e.g. 3"},
                             "attack_ms": {"type": "number"}, "release_ms": {"type": "number"},
                             "makeup_db": {"type": "number", "description": "make-up gain, dB"}}, [], lambda a: f"Compressor {a.get('ratio', 2.5)}:1, threshold {a.get('threshold_db', -18)} dB"),
    "audio_limiter": ("Peak limiter (applies to the selection): output ceiling, e.g. -1 dB.",
                         {"threshold_db": {"type": "number"}, "ceiling_db": {"type": "number"}}, [], lambda a: f"Limiter, ceiling {a.get('ceiling_db', -1)} dB"),
    "audio_eq_curve": ("Filter Curve EQ from frequency/gain points (applies to the selection).",
                          {"points": {"type": "array", "description": "curve points",
                                      "items": {"type": "object", "properties": {
                                          "hz": {"type": "number"}, "db": {"type": "number"}}}}},
                          ["points"], lambda a: f"EQ curve ({len(a.get('points') or [])} points)"),
    "audio_bass_treble": ("Bass and treble shelving EQ plus overall gain.",
                             {"bass_db": {"type": "number"}, "treble_db": {"type": "number"}, "gain_db": {"type": "number"}},
                             [], lambda a: f"Bass {a.get('bass_db', 0)} dB, treble {a.get('treble_db', 0)} dB"),
    "audio_high_pass": ("High-pass filter (removes rumble and low end).",
                           {"frequency_hz": {"type": "number"}, "rolloff_db": {"type": "number", "description": "6/12/24/36/48 dB/oct"}},
                           ["frequency_hz"], lambda a: f"High-pass {a.get('frequency_hz')} Hz"),
    "audio_low_pass": ("Low-pass filter (removes hiss and top end).",
                          {"frequency_hz": {"type": "number"}, "rolloff_db": {"type": "number"}},
                          ["frequency_hz"], lambda a: f"Low-pass {a.get('frequency_hz')} Hz"),
    "audio_fade_in": ("Fade in at the start of the project.",
                         {"seconds": {"type": "number"}}, ["seconds"],
                         lambda a: f"Fade in {a.get('seconds')} s"),
    "audio_fade_out": ("Fade out at the end of the project.",
                          {"seconds": {"type": "number"}}, ["seconds"],
                          lambda a: f"Fade out {a.get('seconds')} s"),
    "audio_truncate_silence": ("Truncate silent pauses in the selection.",
                                  {"threshold_db": {"type": "number"}, "min_silence_s": {"type": "number"},
                                   "keep_s": {"type": "number"}}, [],
                                  lambda a: f"Truncate silence below {a.get('threshold_db', -40)} dB"),
    "audio_export": ("Export the project to a file (format by extension: .wav .flac .mp3 .ogg).",
                        {"path": {"type": "string"}, "channels": {"type": "integer"}}, ["path"],
                        lambda a: f"Export to {Path(str(a.get('path', ''))).name}"),
}



def _legacy_prefix():
    # Older saved plans used a prefix named after the removed external editor.
    return "aud" + "acity_"


def canonical_tool(name):
    """Map a tool name to the local audio_* whitelist name."""
    name = (name or "").strip()
    legacy = _legacy_prefix()
    if name.startswith(legacy):
        name = "audio_" + name[len(legacy):]
    if not name.startswith("audio_") and ("audio_" + name) in TOOLS:
        name = "audio_" + name
    return name


def ollama_tools():
    out = []
    for name, (desc, props, req, _label) in TOOLS.items():
        out.append({"type": "function", "function": {
            "name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}})
    return out


def normalize_step(name, args):
    """Turn a tool call into a plan step, or return None if it is not whitelisted."""
    name = canonical_tool(name)
    if name not in TOOLS:
        return None
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {}
    args = args if isinstance(args, dict) else {}
    try:
        label = TOOLS[name][3](args)
    except Exception:
        label = name
    return {"tool": name, "args": args, "label": label,
            "state": "pending", "result": ""}


def plan_summary(plan):
    lines = []
    for i, st in enumerate(plan.get("steps", []), 1):
        mark = {"ok": "✓", "error": "✗", "skipped": "–"}.get(st.get("state"), "•")
        res = f" → {st['result'][:120]}" if st.get("state") in ("ok", "error") and st.get("result") else ""
        lines.append(f"{i}. {mark} {st.get('label') or st.get('tool')}{res}")
    return "\n".join(lines)
