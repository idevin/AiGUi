"""Mix and remix results that keep their stems and the exact source length.

- render_mix_bundle(): AI Mix / Export mix -> <stems dir>/mix-<n>/mix.wav + one processed
  file per stem (after gain/pan/EQ/compression/reverb and the linear master gain), all with
  exactly the source frame count.
- plan_remix() / render_remix_bundle(): a remix built FROM the separated stems (tempo, pitch,
  filters, drive, delay, width, per-stem processing), delivered with its processed stems.
- enhance_mix_instruction(): local Ollama wand for the AI Mix instruction field.
- plan_layer_segments() / tile_layer(): cover a full-length track with a generator that is
  limited in length (e.g. Stable Audio Open, 47 s) by overlapping segments or looping.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

import numpy as np

import audio_analysis as aa
import dsp_executor as dsp
import stems_gen as sg

try:
    import soundfile as sf
except Exception:  # pragma: no cover
    sf = None

MIX_DIR_RE = re.compile(r"^mix-(\d+)$")


class LengthMismatch(sg.StemsError):
    pass


# ------------------------------------------------------------------ length helpers
def frame_count(path):
    """Exact (frames, sample_rate) of an audio file."""
    if sf is not None:
        try:
            info = sf.info(str(path))
            if info.frames > 0:
                return int(info.frames), int(info.samplerate)
        except Exception:
            pass
    x, sr, _ = dsp._decode(path)
    return int(len(x)), int(sr)


def source_frames(source, stems_map):
    """Frame count the mix must match: the decoded source track, else the stems themselves."""
    sr = None
    if source and Path(source).is_file():
        try:
            n, sr = frame_count(source)
            if n > 0:
                return n, sr
        except Exception:
            pass
    best = 0
    for p in stems_map.values():
        if p and Path(p).is_file():
            n, s = frame_count(p)
            best = max(best, n)
            sr = sr or s
    if best <= 0:
        raise sg.StemsError("Could not determine the source track length.")
    return best, sr or 44100


def fit_length(x, n):
    """Trim or zero-pad a stereo array to exactly n frames."""
    x = dsp._as_2d(np.asarray(x))
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    elif x.shape[1] > 2:
        x = x[:, :2]
    if len(x) > n:
        return x[:n]
    if len(x) < n:
        return np.pad(x, ((0, n - len(x)), (0, 0)))
    return x


def assert_same_length(paths, expected_frames, sr=None):
    """Raise LengthMismatch unless every file has exactly expected_frames frames."""
    bad = []
    for p in paths:
        n, s = frame_count(p)
        if int(n) != int(expected_frames) or (sr and int(s) != int(sr)):
            bad.append(f"{Path(p).name}: {n} frames @ {s} Hz")
    if bad:
        raise LengthMismatch(
            f"Length mismatch: expected {expected_frames} frames"
            + (f" @ {sr} Hz" if sr else "") + "; " + ", ".join(bad))
    return True


def next_mix_dir(stems_dir):
    """Create and return (<root>/mix-<n>, n) where root is the separation folder."""
    root = Path(stems_dir)
    if MIX_DIR_RE.match(root.name):
        root = root.parent
    root.mkdir(parents=True, exist_ok=True)
    n = 1
    while (root / f"mix-{n}").exists():
        n += 1
    d = root / f"mix-{n}"
    d.mkdir()
    return d, n


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise sg.StemsCancelled("cancelled")


def _write_wav(path, x, sr):
    x = np.clip(np.asarray(x, dtype=np.float32), -1.0, 1.0)
    if sf is not None:
        sf.write(str(path), x, int(sr), subtype="FLOAT")
        return str(path)
    return dsp._encode(Path(path), x, sr)


def _load(path, sr_expected=None):
    x, sr, _ = dsp._decode(path)
    x = dsp._as_2d(x).astype(np.float64)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x, sr


def _stem_entry(name, path, preset_label=None):
    peaks, lufs, peak_db, dur = sg.compute_peaks(path)
    meta = sg.STEM_META.get(name, {"label": name.title(), "color": "#C62E3A"})
    return {
        "name": name,
        "label": preset_label or meta["label"],
        "color": meta["color"],
        "path": str(path),
        "peaks": peaks,
        "lufs": lufs,
        "peak_db": peak_db,
        "duration": dur,
        "gain_db": 0.0,
        "pan": 0.0,
        "mute": False,
        "solo": False,
    }


def _master(bus, sr, master, normalize=True):
    """Linear loudness gain + peak ceiling. Returns (mix, linear_gain) so stems can follow."""
    gain = 1.0
    if normalize:
        normed = dsp._loudness_normalize(bus, sr, lufs=master["target_lufs"])
        ref = float(np.sqrt(np.mean(bus ** 2)))
        if ref > 0:
            gain = float(np.sqrt(np.mean(normed ** 2))) / ref
        bus = bus * gain
    ceil = 10.0 ** (float(master["limiter_db"]) / 20.0)
    peak = float(np.abs(bus).max()) if len(bus) else 0.0
    if peak > ceil:
        bus = np.tanh(bus / ceil) * ceil
        new_peak = float(np.abs(bus).max())
        if new_peak > ceil:
            bus = bus * (ceil / new_peak)
    return bus, gain


# ------------------------------------------------------------------ mix bundle
def render_mix_bundle(stems_map, plan, mix_dir, *, target_frames, sr_hint=None, fmt="wav",
                      normalize_master=True, labels=None, cancel=None):
    """Render a mix plus its processed stems into mix_dir, all exactly target_frames long."""
    if not stems_map:
        raise sg.StemsError("No stems available to mix")
    mix_dir = Path(mix_dir)
    mix_dir.mkdir(parents=True, exist_ok=True)
    validated = sg.validate_mix_plan(plan, list(stems_map.keys()))
    cfgs = validated["stems"]
    any_solo = any(c.get("solo") for c in cfgs.values())
    processed = {}
    sr = sr_hint or 44100
    bus = np.zeros((target_frames, 2), dtype=np.float64)
    active = 0
    for name, path in stems_map.items():
        _check_cancel(cancel)
        if not path or not Path(path).is_file():
            continue
        x, s = _load(path)
        sr = s
        y = sg._apply_stem_dsp(x, sr, cfgs.get(name, {}))
        processed[name] = fit_length(y, target_frames)
        cfg = cfgs.get(name, {})
        if cfg.get("mute") or (any_solo and not cfg.get("solo")):
            continue
        bus += processed[name]
        active += 1
    if active == 0:
        raise sg.StemsError("All stems are muted; unmute at least one stem to export a mix.")
    _check_cancel(cancel)
    mix, gain = _master(bus, sr, validated["master"], normalize_master)
    mix = fit_length(mix, target_frames)
    written = []
    stem_files = {}
    for name, y in processed.items():
        p = mix_dir / f"{name}.wav"
        _write_wav(p, y * gain, sr)
        stem_files[name] = str(p)
        written.append(p)
    mix_wav = mix_dir / "mix.wav"
    _write_wav(mix_wav, mix, sr)
    written.append(mix_wav)
    out_path = str(mix_wav)
    fmt = (fmt or "wav").lstrip(".").lower()
    if fmt != "wav":
        out_path = dsp._encode(mix_dir / f"mix.{fmt}", mix, sr)
    assert_same_length(written, target_frames, sr)
    labels = labels or {}
    stems = [_stem_entry(n, stem_files[n], labels.get(n)) for n in
             [s for s in sg.STEM_ORDER if s in stem_files] + [s for s in stem_files if s not in sg.STEM_ORDER]]
    return {
        "path": out_path,
        "mix_wav": str(mix_wav),
        "out_dir": str(mix_dir),
        "stems": stems,
        "stem_files": stem_files,
        "duration": round(target_frames / sr, 3),
        "frames": int(target_frames),
        "sample_rate": int(sr),
        "lufs": aa.r1(aa.integrated_loudness(mix, sr), 1),
        "peak_db": aa.r1(aa.db(float(np.abs(mix).max())), 1),
        "plan": validated,
    }


# ------------------------------------------------------------------ remix from stems
REMIX_STYLES = {
    "gabber":   {"tempo": 1.25, "drive": 0.55, "drum_drive": 0.7, "target_lufs": -8.0},
    "hardcore": {"tempo": 1.2, "drive": 0.45, "drum_drive": 0.6, "target_lufs": -8.5},
    "nightcore": {"tempo": 1.2, "pitch": 2.0, "target_lufs": -10.0},
    "drum and bass": {"tempo": 1.3, "target_lufs": -9.0},
    "dnb": {"tempo": 1.3, "target_lufs": -9.0},
    "lo-fi": {"tempo": 0.92, "lowpass_hz": 6500, "highpass_hz": 60, "delay": 0.12, "target_lufs": -14.0},
    "lofi": {"tempo": 0.92, "lowpass_hz": 6500, "highpass_hz": 60, "delay": 0.12, "target_lufs": -14.0},
    "slowed": {"tempo": 0.85, "pitch": -2.0, "lowpass_hz": 9000, "reverb": 0.25, "target_lufs": -13.0},
    "chill": {"tempo": 0.95, "lowpass_hz": 11000, "reverb": 0.2, "target_lufs": -14.0},
    "ambient": {"tempo": 0.9, "reverb": 0.4, "lowpass_hz": 10000, "target_lufs": -16.0},
    "rock": {"drive": 0.25, "target_lufs": -10.0},
    "club": {"target_lufs": -9.0},
    "house": {"target_lufs": -9.5},
    "techno": {"drive": 0.15, "target_lufs": -9.0},
}

_STYLE_WORDS = (
    ("gabber", r"gabber|габбер|габер"),
    ("hardcore", r"hardcore|хардкор"),
    ("nightcore", r"nightcore|найткор"),
    ("drum and bass", r"drum\s*(?:and|&|n)\s*bass|\bdnb\b|драм|драм-н"),
    ("lo-fi", r"lo[\s-]?fi|лоу[\s-]?фай|лофай|лоу[\s-]?фи"),
    ("slowed", r"slowed|slow(?:er)?\b|замедл|медленн"),
    ("ambient", r"ambient|эмбиент"),
    ("chill", r"chill|чилл|relax|спокойн"),
    ("techno", r"techno|техно"),
    ("house", r"\bhouse\b|хаус"),
    ("club", r"club|клуб|dance|танцевальн"),
    ("rock", r"\brock\b|рок"),
)


def detect_style(text):
    t = (text or "").lower()
    for name, pat in _STYLE_WORDS:
        if re.search(pat, t):
            return name
    return ""


def default_remix_plan(instruction, stem_names):
    style = detect_style(instruction)
    base = dict(REMIX_STYLES.get(style, {}))
    t = (instruction or "").lower()
    stems = {}
    for n in stem_names:
        stems[n] = {"gain_db": 0.0, "pan": 0.0, "mute": False, "solo": False,
                    "eq": {"low_db": 0.0, "mid_db": 0.0, "high_db": 0.0, "hp_hz": 0.0},
                    "comp": {"ratio": 1.0}, "reverb": float(base.get("reverb", 0.0)) * (1.0 if n != "bass" else 0.0),
                    "drive": float(base.get("drum_drive" if n == "drums" else "drive", 0.0)) if n in ("drums", "bass") else 0.0}
    if style in ("gabber", "hardcore"):
        if "bass" in stems:
            stems["bass"]["eq"]["low_db"] = 5.0
            stems["bass"]["gain_db"] = 2.0
        if "drums" in stems:
            stems["drums"]["gain_db"] = 2.0
        if "vocals" in stems:
            stems["vocals"]["comp"] = {"threshold_db": -20.0, "ratio": 4.0, "attack_ms": 5.0, "release_ms": 120.0}
    if re.search(r"instrumental|karaoke|no vocals|without vocals|убери вокал|без вокала|минус", t) and "vocals" in stems:
        stems["vocals"]["mute"] = True
    if re.search(r"acapella|a cappella|acc?apella|only vocals|vocals only|акапелл|только вокал", t):
        for n in stems:
            stems[n]["mute"] = n != "vocals"
    tempo = float(base.get("tempo", 1.0))
    if re.search(r"faster|speed up|sped up|быстр|ускор", t) and tempo == 1.0:
        tempo = 1.12
    if re.search(r"slower|slow down|медленн|замедл", t) and tempo == 1.0:
        tempo = 0.9
    return {
        "style": style,
        "tempo": tempo,
        "pitch": float(base.get("pitch", 0.0)),
        "lowpass_hz": float(base.get("lowpass_hz", 0.0)),
        "highpass_hz": float(base.get("highpass_hz", 0.0)),
        "delay": float(base.get("delay", 0.0)),
        "width": 1.0,
        "stems": stems,
        "master": {"target_lufs": float(base.get("target_lufs", -12.0)), "limiter_db": -1.0},
        "summary": "",
    }


def _num(v, lo, hi, default):
    return sg._clamp(v, lo, hi, default)


def validate_remix_plan(raw, stem_names, instruction=""):
    fallback = default_remix_plan(instruction, stem_names)
    if not isinstance(raw, dict):
        raw = {}
    mix = sg.validate_mix_plan({"stems": raw.get("stems") or fallback["stems"],
                                "master": raw.get("master") or fallback["master"],
                                "summary": raw.get("summary") or ""}, stem_names)
    raw_stems = raw.get("stems") if isinstance(raw.get("stems"), dict) else {}
    for n in stem_names:
        src = raw_stems.get(n) if isinstance(raw_stems.get(n), dict) else fallback["stems"].get(n, {})
        mix["stems"][n]["drive"] = _num(src.get("drive"), 0.0, 1.0, 0.0)
        if not raw_stems:
            fb = fallback["stems"].get(n, {})
            mix["stems"][n]["mute"] = bool(fb.get("mute", False))
    plan = {
        "style": str(raw.get("style") or fallback["style"] or "")[:40],
        "tempo": _num(raw.get("tempo"), 0.6, 1.6, fallback["tempo"]),
        "pitch": _num(raw.get("pitch"), -6.0, 6.0, fallback["pitch"]),
        "lowpass_hz": _num(raw.get("lowpass_hz"), 0.0, 20000.0, fallback["lowpass_hz"]),
        "highpass_hz": _num(raw.get("highpass_hz"), 0.0, 500.0, fallback["highpass_hz"]),
        "delay": _num(raw.get("delay"), 0.0, 0.6, fallback["delay"]),
        "width": _num(raw.get("width"), 0.0, 2.0, 1.0),
        "stems": mix["stems"],
        "master": mix["master"],
        "summary": mix["summary"] if raw.get("summary") else "",
    }
    if 0 < plan["lowpass_hz"] < 1000:
        plan["lowpass_hz"] = fallback["lowpass_hz"]
    return plan


def plan_remix(stems_map, instruction="", *, model=sg.DEFAULT_MIX_MODEL, ollama_url=None, cancel=None):
    """Ask the local model for a remix plan; fall back to a style heuristic plan."""
    names = list(stems_map.keys())
    metrics = {}
    for n, p in stems_map.items():
        _check_cancel(cancel)
        metrics[n] = sg._compact_stem_metrics(p)
    sys_prompt = (
        "You are a music producer making a REMIX from separated stems (vocals, drums, bass, other). "
        "Output ONLY one JSON object:\n"
        "{\n"
        '  "summary": "one English sentence describing the remix and the techniques used",\n'
        '  "style": "genre name",\n'
        '  "tempo": number (0.6..1.6, 1.0 = original tempo),\n'
        '  "pitch": number (semitones, -6..6),\n'
        '  "lowpass_hz": number (0 = off, otherwise 1000..20000),\n'
        '  "highpass_hz": number (0 = off, otherwise 20..500),\n'
        '  "delay": number (0..0.6, echo amount),\n'
        '  "width": number (0..2, 1 = original stereo width),\n'
        '  "stems": {"<stem>": {"gain_db": -24..12, "pan": -1..1, "mute": false,'
        ' "eq": {"low_db": -12..12, "mid_db": -12..12, "high_db": -12..12, "hp_hz": 0..300},'
        ' "comp": {"threshold_db": -36..0, "ratio": 1..8, "attack_ms": 2..80, "release_ms": 30..500},'
        ' "reverb": 0..0.65, "drive": 0..1}},\n'
        '  "master": {"target_lufs": -24..-6, "limiter_db": -3..-0.1}\n'
        "}\n"
        "Follow the user's remix request and make the result clearly different from the original, "
        "while keeping the musical content of the stems. Keep bass and drums centred. "
        "The remix always keeps the full length of the original track."
    )
    payload = {"stems_analysis": metrics, "request": (instruction or "Create a fresh remix").strip(),
               "detected_style": detect_style(instruction)}
    raw = None
    try:
        body = json.dumps({
            "model": model or sg.DEFAULT_MIX_MODEL, "stream": False, "think": False, "format": "json",
            "options": {"temperature": 0.4, "num_predict": 1400},
            "messages": [{"role": "system", "content": sys_prompt},
                         {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        }).encode("utf-8")
        req = urllib.request.Request((ollama_url or sg.OLLAMA_URL).rstrip("/") + "/api/chat", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        _check_cancel(cancel)
        content = ((data.get("message") or {}).get("content")) or ""
        raw = sg.extract_json_object(content)
    except sg.StemsCancelled:
        raise
    except Exception:
        raw = None
    _check_cancel(cancel)
    plan = validate_remix_plan(raw if raw is not None else default_remix_plan(instruction, names), names, instruction)
    if raw is None:
        fb = default_remix_plan(instruction, names)
        plan = validate_remix_plan(fb, names, instruction)
        plan["planner"] = "style rules (model unavailable)"
    else:
        plan["planner"] = model or sg.DEFAULT_MIX_MODEL
    if not plan["summary"]:
        style = plan["style"] or "custom"
        plan["summary"] = (f"{style.capitalize()} remix built from the separated stems: tempo x{plan['tempo']:.2f}, "
                           f"pitch {plan['pitch']:+.1f} st, per-stem EQ, compression and effects.")
    plan["model"] = model or sg.DEFAULT_MIX_MODEL
    plan["instruction"] = instruction or ""
    return plan


def _run_cancelable(cmd, cancel):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    if isinstance(cancel, sg.StemsCancel):
        cancel.attach(proc, group=True)
    try:
        while True:
            try:
                _, err = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    try:
                        os.killpg(os.getpgid(proc.pid), 15)
                    except Exception:
                        proc.kill()
                    proc.wait()
                    raise sg.StemsCancelled("cancelled")
    finally:
        if isinstance(cancel, sg.StemsCancel) and not cancel.is_set():
            cancel.detach(proc)
    if proc.returncode != 0:
        raise sg.StemsError("rubberband failed: " + (err.decode(errors="replace").strip().splitlines() or ["?"])[-1])


def stretch(x, sr, tempo=1.0, pitch=0.0, cancel=None):
    """Change tempo (pitch preserved) and pitch with Rubber Band. tempo > 1 = faster = shorter."""
    if abs(tempo - 1.0) < 0.005 and abs(pitch) < 0.01:
        return x
    if not shutil.which("rubberband"):
        raise sg.StemsError("rubberband is not installed")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="aigui-rb-") as td:
        src = Path(td) / "in.wav"
        dst = Path(td) / "out.wav"
        if sf is not None:
            sf.write(str(src), np.asarray(x, dtype=np.float32), sr, subtype="FLOAT")
        else:
            dsp._encode(src, x, sr)
        cmd = ["rubberband", "-q", "-T", f"{tempo:.5f}"]
        if abs(pitch) >= 0.01:
            cmd += ["-p", f"{pitch:.3f}"]
        if tempo >= 1.0:
            cmd.append("-c6")  # crisp transients for drums when speeding up
        _run_cancelable(cmd + [str(src), str(dst)], cancel)
        y, _ = _load(dst)
        return y


def fit_tempo_length(y, n, sr, crossfade_s=0.04):
    """Make a tempo-changed stem exactly n frames: loop with a short crossfade when shorter
    (faster tempo), or fold the stretched tail back over the end when longer (slower tempo),
    so no musical material is cut off and the length equals the source."""
    y = fit_length(y, len(y))
    L = len(y)
    if L == n:
        return y
    xf = max(1, min(int(crossfade_s * sr), L // 4, n // 4))
    if L > n:
        out = y[:n].copy()
        tail = y[n:]
        k = min(len(tail), n)
        tail = tail[len(tail) - k:]
        fade = np.linspace(0.0, 1.0, k)[:, None]
        # Tail fades in over the end so the song's ending is still heard.
        out[n - k:] = out[n - k:] * (1.0 - 0.5 * fade) + tail * fade
        return out
    out = y.copy()
    while len(out) < n:
        k = min(xf, len(out), L)
        ramp = np.linspace(0.0, 1.0, k)[:, None]
        joined = np.concatenate([
            out[:-k],
            out[-k:] * (1.0 - ramp) + y[:k] * ramp,
            y[k:],
        ])
        out = joined
    return out[:n]


def _drive(y, amount):
    if amount <= 0.01:
        return y
    g = 1.0 + 12.0 * amount
    peak = float(np.abs(y).max()) or 1.0
    z = np.tanh(y / peak * g) / math.tanh(g) * peak
    return z


def _delay(y, sr, amount, time_s=0.27):
    if amount <= 0.01:
        return y
    d = int(time_s * sr)
    out = y.copy()
    fb = min(0.55, amount)
    for k in range(1, 5):
        if d * k >= len(y):
            break
        g = amount * (fb ** (k - 1)) * 0.8
        out[d * k:, 0] += y[:-d * k, 1] * g
        out[d * k:, 1] += y[:-d * k, 0] * g
    return out


def _width(y, w):
    if abs(w - 1.0) < 0.01:
        return y
    mid = (y[:, 0] + y[:, 1]) / 2.0
    side = (y[:, 0] - y[:, 1]) / 2.0 * w
    return np.stack([mid + side, mid - side], axis=1)


def _filters(y, sr, hp, lp):
    from scipy.signal import butter, sosfiltfilt
    if len(y) < 64:
        return y
    if hp and hp >= 20:
        y = sosfiltfilt(butter(2, hp / (sr * 0.5), btype="highpass", output="sos"), y, axis=0)
    if lp and 1000 <= lp < sr * 0.45:
        y = sosfiltfilt(butter(4, lp / (sr * 0.5), btype="lowpass", output="sos"), y, axis=0)
    return y


def render_remix_bundle(stems_map, plan, mix_dir, *, target_frames, fmt="wav", labels=None,
                        cancel=None, on_progress=None):
    """Build a remix from separated stems and save it with its processed stems."""
    if not stems_map:
        raise sg.StemsError("No stems available to remix")
    mix_dir = Path(mix_dir)
    mix_dir.mkdir(parents=True, exist_ok=True)
    names = list(stems_map.keys())
    plan = validate_remix_plan(plan, names, (plan or {}).get("instruction", "") if isinstance(plan, dict) else "")
    tempo, pitch = plan["tempo"], plan["pitch"]
    processed = {}
    sr = 44100
    total = max(1, len(names))
    for i, (name, path) in enumerate(stems_map.items()):
        _check_cancel(cancel)
        if on_progress:
            on_progress(0.45 + 0.4 * i / total, f"Remix: processing {name} stem…")
        if not path or not Path(path).is_file():
            continue
        x, sr = _load(path)
        x = fit_length(x, target_frames)
        y = stretch(x, sr, tempo, pitch, cancel)
        y = fit_tempo_length(y, target_frames, sr)
        y = sg._apply_stem_dsp(y, sr, plan["stems"].get(name, {}))
        y = _drive(y, float(plan["stems"].get(name, {}).get("drive") or 0.0))
        processed[name] = fit_length(y, target_frames)
    cfgs = plan["stems"]
    any_solo = any(c.get("solo") for c in cfgs.values())
    bus = np.zeros((target_frames, 2))
    active = 0
    for name, y in processed.items():
        c = cfgs.get(name, {})
        if c.get("mute") or (any_solo and not c.get("solo")):
            continue
        bus += y
        active += 1
    if active == 0:
        raise sg.StemsError("All stems are muted in the remix plan.")
    _check_cancel(cancel)
    if on_progress:
        on_progress(0.88, "Remix: master bus effects…")
    bus = _filters(bus, sr, plan["highpass_hz"], plan["lowpass_hz"])
    bus = _delay(bus, sr, plan["delay"])
    bus = _width(bus, plan["width"])
    bus = fit_length(bus, target_frames)
    mix, gain = _master(bus, sr, plan["master"], True)
    mix = fit_length(mix, target_frames)
    written, stem_files = [], {}
    for name, y in processed.items():
        p = mix_dir / f"{name}.wav"
        _write_wav(p, fit_length(y, target_frames) * gain, sr)
        stem_files[name] = str(p)
        written.append(p)
    mix_wav = mix_dir / "mix.wav"
    _write_wav(mix_wav, mix, sr)
    written.append(mix_wav)
    out_path = str(mix_wav)
    fmt = (fmt or "wav").lstrip(".").lower()
    if fmt != "wav":
        out_path = dsp._encode(mix_dir / f"mix.{fmt}", mix, sr)
    assert_same_length(written, target_frames, sr)
    labels = labels or {}
    order = [s for s in sg.STEM_ORDER if s in stem_files] + [s for s in stem_files if s not in sg.STEM_ORDER]
    stems = [_stem_entry(n, stem_files[n], labels.get(n)) for n in order]
    return {
        "path": out_path, "mix_wav": str(mix_wav), "out_dir": str(mix_dir), "stems": stems,
        "stem_files": stem_files, "duration": round(target_frames / sr, 3), "frames": int(target_frames),
        "sample_rate": int(sr), "lufs": aa.r1(aa.integrated_loudness(mix, sr), 1),
        "peak_db": aa.r1(aa.db(float(np.abs(mix).max())), 1), "plan": plan,
    }


# ------------------------------------------------------------------ generative layer coverage
def plan_layer_segments(total_s, max_seg_s=47.0, overlap_s=2.0):
    """Segments [(start, end)] covering total_s, each at most max_seg_s long, overlapping by overlap_s."""
    total_s = float(total_s)
    max_seg_s = float(max_seg_s)
    overlap_s = max(0.0, min(float(overlap_s), max_seg_s / 2))
    if total_s <= max_seg_s:
        return [(0.0, round(total_s, 6))]
    segs = []
    start = 0.0
    step = max_seg_s - overlap_s
    while True:
        end = min(total_s, start + max_seg_s)
        segs.append((round(start, 6), round(end, 6)))
        if end >= total_s - 1e-9:
            break
        start += step
    return segs


def tile_layer(layer, target_frames, sr, crossfade_s=1.0):
    """Loop a generated layer with crossfades until it covers target_frames, then cut exactly."""
    layer = fit_length(layer, len(layer))
    if len(layer) >= target_frames:
        return layer[:target_frames]
    return fit_tempo_length(layer, target_frames, sr, crossfade_s=crossfade_s)


def stitch_layer_segments(chunks, target_frames, sr, overlap_s=2.0):
    """Crossfade consecutive generated segments and fit the result to target_frames."""
    if not chunks:
        return np.zeros((target_frames, 2))
    ov = int(overlap_s * sr)
    out = fit_length(chunks[0], len(chunks[0]))
    for c in chunks[1:]:
        c = fit_length(c, len(c))
        k = min(ov, len(out), len(c))
        if k <= 0:
            out = np.concatenate([out, c])
            continue
        ramp = np.linspace(0.0, 1.0, k)[:, None]
        out = np.concatenate([out[:-k], out[-k:] * (1 - ramp) + c[:k] * ramp, c[k:]])
    if len(out) < target_frames:
        out = tile_layer(out, target_frames, sr)
    return fit_length(out, target_frames)


# ------------------------------------------------------------------ AI mix instruction enhancer
MIX_ENHANCE_SYSTEM = (
    "You are a professional mixing engineer. Rewrite the user's short mixing wish (written in any language) "
    "into ONE concise English mixing instruction for an automatic stem mixer that sets per-stem level, pan, "
    "EQ, compression and reverb plus the master loudness.\n"
    "Rules:\n"
    "- Write in English only.\n"
    "- Keep the user's intent, genre and references exactly; do not replace them with a different style.\n"
    "- Be specific and concise: one to three sentences, at most 60 words.\n"
    "- Where it helps, mention stem levels (vocals, drums, bass, other), EQ tone, compression/punch, "
    "space/reverb, stereo placement, and a loudness target or genre reference.\n"
    "- Do not invent requests the user did not imply, and do not describe the task.\n"
    "- Output only the instruction text, without quotes, labels, lists or commentary."
)


def enhance_mix_instruction(draft, model, cancel=None, base=None):
    """Turn a short mixing wish in any language into a concise English mixing instruction."""
    import prompt_enhancer as pe
    draft = (draft or "").strip()
    if not draft:
        raise pe.EnhanceError("Nothing to enhance")
    if cancel is not None and cancel.is_set():
        raise pe.EnhanceCancelled()
    model = (model or "").strip() or pe.fallback_model("", base)
    messages = [{"role": "system", "content": MIX_ENHANCE_SYSTEM},
                {"role": "user", "content": f"Mixing wish:\n{draft}"}]
    text = pe.chat_text(messages, model, base=base, cancel=cancel, cancelled_exc=pe.EnhanceCancelled,
                        english=True, options={"temperature": 0.4})
    if cancel is not None and cancel.is_set():
        raise pe.EnhanceCancelled()
    text = pe.clean_result(text or "")
    text = sg.strip_thinking(text)
    text = re.sub(r"\s+", " ", text).strip().strip("\"'")
    if not text:
        raise pe.EnhanceError("The model returned an empty instruction")
    if pe.detect_language(text) == "ru":
        raise pe.EnhanceError("The model did not answer in English")
    return text


# ------------------------------------------------------------------ Ollama model choices
def ollama_chat_model_choices(base=None, saved="", default="qwen3.5:9b", timeout=3):
    """Dropdown choices of installed Ollama chat models (embedding models excluded)."""
    entries = []
    try:
        with urllib.request.urlopen((base or sg.OLLAMA_URL).rstrip("/") + "/api/tags", timeout=timeout) as resp:
            entries = json.loads(resp.read().decode("utf-8", "replace")).get("models") or []
    except Exception:
        entries = []
    rows = []
    names = set()
    for m in entries:
        if not isinstance(m, dict):
            continue
        name = m.get("name") or m.get("model") or ""
        caps = [str(c).lower() for c in (m.get("capabilities") or [])]
        if not name or "embed" in name.lower() or "embedding" in caps:
            continue
        names.add(name)
        smart = "tools" in caps
        rows.append({"value": name, "label": name + ("  ·  JSON/tools" if smart else ""), "_smart": smart})
    rows.sort(key=lambda r: (not r["_smart"], r["value"] != default, r["value"]))
    out = [{"value": r["value"], "label": r["label"]} for r in rows]
    if default not in names and saved != default:
        out.insert(0, {"value": default, "label": default + " (not installed)"})
    if saved and saved not in names and saved != default:
        out.append({"value": saved, "label": saved + " (not installed)"})
    return out

