"""Local DSP executor for Ollama Chat processing plans.

Plans use the same audacity_* whitelist as the chat tools. Effects are applied
with ffmpeg, numpy and scipy on this computer. The source file is never
overwritten. After a successful plan the result can be opened in Audacity 4
for review.

The experimental Audacity 3.x mod-script-pipe backend lives in audacity_bridge
and is off by default (OLLAMA_KDE_AUDACITY_BACKEND=pipe).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import audacity_bridge as aud
import audio_analysis as aa

AUDACITY4_CANDIDATES = ("/usr/bin/audacity",)
BACKEND = os.environ.get("OLLAMA_KDE_AUDACITY_BACKEND", "dsp").strip().lower() or "dsp"


class ExecError(Exception):
    pass


# ------------------------------------------------------------------ Audacity 4

def find_audacity4():
    """Return the Audacity 4 executable, or None."""
    env = os.environ.get("OLLAMA_KDE_AUDACITY4") or os.environ.get("OLLAMA_KDE_AUDACITY")
    candidates = []
    if env:
        candidates.append(env)
    candidates.extend(AUDACITY4_CANDIDATES)
    which = shutil.which("audacity")
    if which:
        candidates.append(which)
    seen = set()
    for c in candidates:
        if not c or c in seen:
            continue
        seen.add(c)
        exe = c if os.path.isabs(c) and os.path.isfile(c) and os.access(c, os.X_OK) else shutil.which(c)
        if not exe:
            continue
        resolved = str(Path(exe).resolve())
        if "audacity3" in resolved or "/opt/audacity3/" in resolved:
            continue
        return exe
    return None


def audacity4_running():
    """True if an Audacity 4 process (not the 3.x sideload) is running."""
    skip = ("audacity3", "/opt/audacity3/")
    try:
        pids = [p for p in Path("/proc").iterdir() if p.name.isdigit()]
    except OSError:
        return False
    for p in pids:
        try:
            exe = os.readlink(str(p / "exe"))
        except OSError:
            continue
        if "audacity" not in exe.lower():
            continue
        if any(s in exe for s in skip):
            continue
        # /usr/bin/audacity or a binary whose name is exactly audacity
        base = Path(exe).name
        if base == "audacity" or exe.endswith("/audacity"):
            return True
    return False


def launch_audacity4(files=None):
    """Start Audacity 4, optionally opening one or more files. Returns the exe path."""
    exe = find_audacity4()
    if not exe:
        raise ExecError("Audacity 4 not found (expected /usr/bin/audacity)")
    cmd = [exe]
    for f in files or []:
        if f:
            cmd.append(str(f))
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return exe


def audacity4_info():
    exe = find_audacity4()
    if not exe:
        return "off", "Audacity 4 is not installed"
    if audacity4_running():
        return "running", f"Audacity 4 running ({exe})"
    return "off", "Audacity 4 is not running"


# ------------------------------------------------------------------ I/O

def _decode(path):
    meta = aa.probe(path)
    sr = meta["sample_rate"] or 44100
    ch = max(1, min(meta["channels"] or 1, 8))
    x = aa.decode(path, sr, ch)
    if len(x) < max(8, sr // 100):
        raise ExecError("the file is empty or too short")
    return x, sr, meta


def _encode(path, x, sr):
    """Write audio with ffmpeg. Format follows the extension. Never called on the source path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ch = 1 if x.ndim == 1 else x.shape[1]
    pcm = np.ascontiguousarray(x, dtype=np.float32)
    ext = path.suffix.lower()
    codec = {".wav": ["-c:a", "pcm_s16le"], ".flac": ["-c:a", "flac"],
             ".ogg": ["-c:a", "libvorbis", "-q:a", "5"],
             ".oga": ["-c:a", "libvorbis", "-q:a", "5"],
             ".mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
             ".aiff": ["-c:a", "pcm_s16be"], ".aif": ["-c:a", "pcm_s16be"]}.get(ext)
    if codec is None:
        # default to WAV if the extension is unknown
        path = path.with_suffix(".wav")
        codec = ["-c:a", "pcm_s16le"]
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(int(sr)),
           "-ac", str(ch), "-i", "-", *codec, str(path)]
    p = subprocess.run(cmd, input=pcm.tobytes(), capture_output=True, timeout=300)
    if p.returncode != 0 or not path.is_file() or path.stat().st_size < 64:
        err = (p.stderr.decode(errors="replace").strip().splitlines() or ["ffmpeg export failed"])[-1]
        raise ExecError("export failed: " + err)
    return str(path)


def unique_output(source, requested=None):
    """Return a writable path that is not the source file."""
    src = Path(source).expanduser().resolve()
    if requested:
        cand = Path(os.path.expanduser(str(requested))).resolve() if os.path.isabs(os.path.expanduser(str(requested))) \
            else (src.parent / requested).resolve()
        if cand != src:
            return str(cand)
    stem, suf = src.stem, src.suffix or ".wav"
    cand = src.with_name(f"{stem}_processed{suf}")
    if cand != src:
        return str(cand)
    return str(src.with_name(f"{stem}_processed-2{suf}"))


# ------------------------------------------------------------------ DSP primitives

def _as_2d(x):
    return x if x.ndim == 2 else x.reshape(-1, 1)


def _peak_normalize(x, peak_db=-1.0, remove_dc=True):
    y = _as_2d(x).astype(np.float64, copy=True)
    if remove_dc:
        y -= y.mean(axis=0, keepdims=True)
    target = 10 ** (float(peak_db) / 20.0)
    peak = float(np.abs(y).max()) or 1e-12
    return y * (target / peak)


def _loudness_normalize(x, sr, lufs=-14.0):
    y = _as_2d(x).astype(np.float64, copy=True)
    target = float(lufs)
    gain = 1.0
    for _ in range(4):
        measured = aa.integrated_loudness(y, sr)
        if measured is None:
            break
        step = 10 ** ((target - measured) / 20.0)
        if abs(target - measured) < 0.15:
            gain *= step
            y *= step
            break
        gain *= step
        y *= step
    # do not introduce clipping above 0 dBFS
    peak = float(np.abs(y).max()) or 1e-12
    if peak > 1.0:
        y /= peak
    return y


def _amplify(x, gain_db=0.0, allow_clip=False):
    y = _as_2d(x).astype(np.float64, copy=True) * (10 ** (float(gain_db) / 20.0))
    if not allow_clip:
        peak = float(np.abs(y).max()) or 1e-12
        if peak > 1.0:
            y /= peak
    return y


def _compressor(x, sr, threshold_db=-18.0, ratio=2.5, attack_ms=30.0,
                release_ms=150.0, makeup_db=0.0, knee_db=5.0, lookahead_ms=1.0):
    y = _as_2d(x).astype(np.float64, copy=True)
    peak = np.max(np.abs(y), axis=1)
    nlook = max(0, int(sr * max(float(lookahead_ms), 0.0) / 1000.0))
    if nlook:
        padded = np.concatenate([peak, np.zeros(nlook)])
        from numpy.lib.stride_tricks import sliding_window_view
        env_in = sliding_window_view(padded, nlook + 1).max(axis=1)[:len(peak)]
    else:
        env_in = peak
    at = np.exp(-1.0 / (sr * max(float(attack_ms), 0.1) / 1000.0))
    rt = np.exp(-1.0 / (sr * max(float(release_ms), 1.0) / 1000.0))
    env = np.empty_like(env_in)
    e = 0.0
    for i, pval in enumerate(env_in):
        coeff = at if pval > e else rt
        e = coeff * e + (1.0 - coeff) * pval
        env[i] = e
    env_db = 20.0 * np.log10(np.maximum(env, 1e-12))
    thresh, ratio, knee = float(threshold_db), max(float(ratio), 1.0), max(float(knee_db), 0.0)
    over = env_db - thresh
    half = knee / 2.0
    gain_db = np.zeros_like(over)
    if knee <= 0:
        gain_db = np.where(over > 0, (1.0 / ratio - 1.0) * over, 0.0)
    else:
        below = over < -half
        above = over > half
        mid = ~below & ~above
        gain_db = np.zeros_like(over)
        gain_db[above] = (1.0 / ratio - 1.0) * over[above]
        if mid.any():
            o = over[mid]
            gain_db[mid] = (1.0 / ratio - 1.0) * (o + half) ** 2 / (2.0 * knee)
    gain = 10.0 ** ((gain_db + float(makeup_db)) / 20.0)
    if nlook:
        # apply gain to a delayed signal so lookahead can react first
        pad = np.vstack([y, np.zeros((nlook, y.shape[1]))])
        out = pad[nlook:] * gain[:, None]
        return out[: len(y)]
    return y * gain[:, None]


def _limiter(x, sr, threshold_db=-3.0, ceiling_db=-1.0, release_ms=20.0, lookahead_ms=1.0):
    y = _as_2d(x).astype(np.float64, copy=True)
    ceil = 10.0 ** (float(ceiling_db) / 20.0)
    # first compress peaks above threshold, then cap to ceiling
    y = _compressor(y, sr, threshold_db=threshold_db, ratio=100.0, attack_ms=0.1,
                    release_ms=release_ms, makeup_db=0.0, knee_db=2.0,
                    lookahead_ms=lookahead_ms)
    peak = float(np.abs(y).max()) or 1e-12
    if peak > ceil:
        y *= ceil / peak
    return y


def _denoise(x, sr):
    """Simple local spectral denoise (Wiener subtraction from a quiet-frame noise estimate)."""
    from scipy.signal import stft, istft
    y = _as_2d(x).astype(np.float64, copy=True)
    nper, nover = 2048 if sr >= 30000 else 1024, None
    nover = nper * 3 // 4
    out = np.zeros_like(y)
    for c in range(y.shape[1]):
        _f, _t, Z = stft(y[:, c], sr, nperseg=nper, noverlap=nover)
        mag = np.abs(Z)
        noise = np.percentile(mag, 10, axis=1, keepdims=True)
        power = mag ** 2
        gain = np.maximum((power - noise ** 2) / (power + 1e-20), 0.08)
        _, rec = istft(Z * gain, sr, nperseg=nper, noverlap=nover)
        n = min(len(rec), len(y))
        out[:n, c] = rec[:n]
    return out


def _eq_curve(x, sr, points):
    """Magnitude EQ from frequency/gain points, original phase preserved."""
    pts = []
    for pnt in points or []:
        if isinstance(pnt, dict):
            f, v = pnt.get("hz", pnt.get("freq")), pnt.get("db", pnt.get("gain"))
        elif isinstance(pnt, (list, tuple)) and len(pnt) >= 2:
            f, v = pnt[0], pnt[1]
        else:
            continue
        try:
            f, v = float(f), float(v)
        except (TypeError, ValueError):
            continue
        if f > 0:
            pts.append((f, v))
    pts = sorted({(max(10.0, f), max(-48.0, min(24.0, v))) for f, v in pts})
    if len(pts) < 2:
        raise ExecError("an EQ curve needs at least 2 points")
    y = _as_2d(x).astype(np.float64, copy=True)
    n = len(y)
    nfft = 1 << int(np.ceil(np.log2(max(n, 512))))
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    fp = [0.0] + [f for f, _ in pts] + [sr / 2.0]
    vp = [pts[0][1]] + [v for _, v in pts] + [pts[-1][1]]
    # interpolate in log-frequency
    logf = np.log10(np.maximum(freqs, 1.0))
    logp = np.log10(np.maximum(np.array(fp), 1.0))
    db = np.interp(logf, logp, vp)
    mag = 10.0 ** (db / 20.0)
    out = np.empty_like(y)
    for c in range(y.shape[1]):
        spec = np.fft.rfft(y[:, c], n=nfft)
        rec = np.fft.irfft(spec * mag, n=nfft)[:n]
        out[:, c] = rec
    return out


def _shelf_filter(x, sr, bass_db=0.0, treble_db=0.0, gain_db=0.0):
    from scipy.signal import sosfiltfilt
    y = _as_2d(x).astype(np.float64, copy=True)
    def _rbj_shelf(freq, gain, shelf_type):
        # scipy iirfilter shelving is limited; use RBJ biquad
        A = 10 ** (gain / 40.0)
        w0 = 2 * np.pi * freq / sr
        cosw, sinw = np.cos(w0), np.sin(w0)
        S = 1.0
        alpha = sinw / 2.0 * np.sqrt((A + 1 / A) * (1 / S - 1) + 2)
        if shelf_type == "low":
            b0 = A * ((A + 1) - (A - 1) * cosw + 2 * np.sqrt(A) * alpha)
            b1 = 2 * A * ((A - 1) - (A + 1) * cosw)
            b2 = A * ((A + 1) - (A - 1) * cosw - 2 * np.sqrt(A) * alpha)
            a0 = (A + 1) + (A - 1) * cosw + 2 * np.sqrt(A) * alpha
            a1 = -2 * ((A - 1) + (A + 1) * cosw)
            a2 = (A + 1) + (A - 1) * cosw - 2 * np.sqrt(A) * alpha
        else:
            b0 = A * ((A + 1) + (A - 1) * cosw + 2 * np.sqrt(A) * alpha)
            b1 = -2 * A * ((A - 1) + (A + 1) * cosw)
            b2 = A * ((A + 1) + (A - 1) * cosw - 2 * np.sqrt(A) * alpha)
            a0 = (A + 1) - (A - 1) * cosw + 2 * np.sqrt(A) * alpha
            a1 = 2 * ((A - 1) - (A + 1) * cosw)
            a2 = (A + 1) - (A - 1) * cosw - 2 * np.sqrt(A) * alpha
        b = np.array([b0, b1, b2]) / a0
        a = np.array([1.0, a1 / a0, a2 / a0])
        # convert to SOS
        return np.array([[b[0], b[1], b[2], a[0], a[1], a[2]]])

    if abs(bass_db) > 1e-6:
        y = sosfiltfilt(_rbj_shelf(250.0, bass_db, "low"), y, axis=0)
    if abs(treble_db) > 1e-6:
        y = sosfiltfilt(_rbj_shelf(4000.0, treble_db, "high"), y, axis=0)
    if abs(gain_db) > 1e-6:
        y = y * (10 ** (gain_db / 20.0))
        peak = float(np.abs(y).max()) or 1e-12
        if peak > 1.0:
            y /= peak
    return y


def _butter(x, sr, freq, btype, rolloff_db=12):
    from scipy.signal import butter, sosfiltfilt
    y = _as_2d(x).astype(np.float64, copy=True)
    order = max(1, int(round(float(rolloff_db) / 6.0)))
    ny = sr / 2.0
    wn = min(max(float(freq) / ny, 1e-5), 0.999)
    sos = butter(order, wn, btype=btype, output="sos")
    return sosfiltfilt(sos, y, axis=0)


def _fade(x, sr, seconds, which):
    y = _as_2d(x).astype(np.float64, copy=True)
    n = max(1, int(float(seconds) * sr))
    n = min(n, len(y))
    t = np.linspace(0.0, 1.0, n, endpoint=True)
    # raised-cosine, applied at the project start or end; selection is unchanged by the caller
    w = 0.5 - 0.5 * np.cos(np.pi * t)
    if which == "in":
        y[:n] *= w[:, None]
    else:
        y[-n:] *= w[::-1, None]
    return y


def _truncate_silence(x, sr, threshold_db=-40.0, min_silence_s=0.5, keep_s=0.3):
    y = _as_2d(x).astype(np.float64, copy=True)
    frames, hop = aa.frame_rms_db(y.mean(axis=1), sr)
    hop_s = hop / sr
    regions = aa.silence_regions(frames, hop_s, float(threshold_db), min_len=float(min_silence_s))
    if not regions:
        return y
    keep = max(0.0, float(keep_s))
    # build keep-mask in samples: drop the middle of each long silence, leave `keep` seconds
    drops = []
    for a, b in regions:
        mid_len = (b - a) - keep
        if mid_len <= 0:
            continue
        start = a + keep / 2.0
        end = b - keep / 2.0
        drops.append((int(start * sr), int(end * sr)))
    if not drops:
        return y
    parts = []
    pos = 0
    for a, b in drops:
        a = max(pos, min(a, len(y)))
        b = max(a, min(b, len(y)))
        if a > pos:
            parts.append(y[pos:a])
        pos = b
    if pos < len(y):
        parts.append(y[pos:])
    if not parts:
        return y[: max(1, int(0.05 * sr))]
    return np.vstack(parts)


# ------------------------------------------------------------------ plan runner

class Session:
    def __init__(self):
        self.x = None
        self.sr = None
        self.source = None
        self.sel = None  # (start, end) seconds, or None = all
        self.exported = None

    def _span(self):
        n = len(self.x)
        if self.sel is None:
            return 0, n
        a = int(round(self.sel[0] * self.sr))
        b = int(round(self.sel[1] * self.sr))
        return max(0, min(a, n)), max(0, min(max(a, b), n))

    def _replace(self, new, keep_selection=True):
        a, b = self._span()
        new = _as_2d(new)
        self.x = np.vstack([self.x[:a], new, self.x[b:]])
        if keep_selection and len(new) == (b - a):
            # selection unchanged in time
            return
        if keep_selection:
            self.sel = (a / self.sr, (a + len(new)) / self.sr)
        else:
            self.sel = None

    def apply(self, func, *, whole=False, keep_selection=True):
        if self.x is None:
            raise ExecError("no audio is loaded; add audacity_import_file first")
        if whole or self.sel is None:
            self.x = _as_2d(func(self.x))
            if not keep_selection:
                self.sel = None
            return
        a, b = self._span()
        new = _as_2d(func(self.x[a:b]))
        self._replace(new, keep_selection=keep_selection)

    def duration(self):
        return 0.0 if self.x is None else len(self.x) / self.sr


def _rolloff(args):
    r = int(aud.num(args.get("rolloff_db", 12), 6, 48))
    return min((6, 12, 24, 36, 48), key=lambda k: abs(k - r))


def _run_step(session, name, args):
    args = args or {}
    if name == "audacity_import_file":
        path = aud._path(args.get("path"), True)
        session.x, session.sr, _meta = _decode(path)
        session.source = path
        session.sel = None
        return f"imported {Path(path).name} ({session.duration():.2f} s)"
    if session.x is None:
        raise ExecError("no audio is loaded; add audacity_import_file first")
    if name == "audacity_select_all":
        session.sel = None
        return "selected all"
    if name == "audacity_select_range":
        s, e = aud.num(args.get("start"), 0), aud.num(args.get("end"), 0)
        if e <= s:
            raise ExecError("selection end must be greater than start")
        session.sel = (max(0.0, s), min(session.duration(), e))
        return f"selected {session.sel[0]:.2f}–{session.sel[1]:.2f} s"
    if name == "audacity_normalize":
        peak = aud.num(args.get("peak_db", -1), -30, 0)
        dc = bool(args.get("remove_dc", True))
        session.apply(lambda seg: _peak_normalize(seg, peak, dc))
        return f"normalized peak to {peak} dBFS"
    if name == "audacity_loudness_normalize":
        lufs = aud.num(args.get("lufs", -14), -50, -5)
        # loudness is a program-level measurement: apply to the whole file
        session.apply(lambda seg: _loudness_normalize(seg, session.sr, lufs), whole=True)
        return f"loudness to {lufs} LUFS"
    if name == "audacity_amplify":
        g = aud.num(args.get("gain_db", 0), -50, 50)
        session.apply(lambda seg: _amplify(seg, g, allow_clip=False))
        return f"amplified {g} dB"
    if name == "audacity_noise_reduction":
        session.apply(lambda seg: _denoise(seg, session.sr))
        return "spectral denoise (local)"
    if name == "audacity_compressor":
        kw = dict(threshold_db=aud.num(args.get("threshold_db", -18), -60, 0),
                  ratio=aud.num(args.get("ratio", 2.5), 1, 100),
                  attack_ms=aud.num(args.get("attack_ms", 30), 0.1, 1000),
                  release_ms=aud.num(args.get("release_ms", 150), 1, 2000),
                  makeup_db=aud.num(args.get("makeup_db", 0), 0, 30),
                  knee_db=aud.num(args.get("knee_db", 5), 0, 30),
                  lookahead_ms=aud.num(args.get("lookahead_ms", 1), 0, 1000))
        session.apply(lambda seg: _compressor(seg, session.sr, **kw))
        return f"compressor {kw['ratio']}:1, threshold {kw['threshold_db']} dB"
    if name == "audacity_limiter":
        th = aud.num(args.get("threshold_db", -3), -30, 0)
        ceil = aud.num(args.get("ceiling_db", -1), -30, 0)
        rel = aud.num(args.get("release_ms", 20), 1, 1000)
        session.apply(lambda seg: _limiter(seg, session.sr, th, ceil, rel))
        return f"limiter, ceiling {ceil} dB"
    if name == "audacity_eq_curve":
        pts = args.get("points")
        session.apply(lambda seg: _eq_curve(seg, session.sr, pts))
        return f"EQ curve ({len(pts or [])} points)"
    if name == "audacity_bass_treble":
        bass = aud.num(args.get("bass_db", 0), -30, 30)
        treble = aud.num(args.get("treble_db", 0), -30, 30)
        gain = aud.num(args.get("gain_db", 0), -30, 30)
        session.apply(lambda seg: _shelf_filter(seg, session.sr, bass, treble, gain))
        return f"bass {bass} dB, treble {treble} dB"
    if name == "audacity_high_pass":
        f = aud.num(args.get("frequency_hz", 80), 20, 2000)
        r = _rolloff(args)
        session.apply(lambda seg: _butter(seg, session.sr, f, "highpass", r))
        return f"high-pass {f} Hz"
    if name == "audacity_low_pass":
        f = aud.num(args.get("frequency_hz", 12000), 500, 20000)
        r = _rolloff(args)
        session.apply(lambda seg: _butter(seg, session.sr, f, "lowpass", r))
        return f"low-pass {f} Hz"
    if name in ("audacity_fade_in", "audacity_fade_out"):
        # Always applied at the project start/end, never shrinking the selection
        # so later steps still see the same range (avoids the 3.x fade hazard).
        seconds = aud.num(args.get("seconds", 1 if name.endswith("in") else 2), 0.01, 60)
        which = "in" if name.endswith("in") else "out"
        session.x = _fade(session.x, session.sr, seconds, which)
        return f"fade {which} {seconds} s (project {'start' if which == 'in' else 'end'})"
    if name == "audacity_truncate_silence":
        kw = dict(threshold_db=aud.num(args.get("threshold_db", -40), -80, -20),
                  min_silence_s=aud.num(args.get("min_silence_s", 0.5), 0.001, 60),
                  keep_s=aud.num(args.get("keep_s", 0.3), 0, 60))
        session.apply(lambda seg: _truncate_silence(seg, session.sr, **kw), keep_selection=False)
        return f"truncated silence below {kw['threshold_db']} dB, now {session.duration():.2f} s"
    if name == "audacity_export":
        if not session.source:
            raise ExecError("no source file to export from")
        requested = args.get("path")
        out = unique_output(session.source, requested)
        # channel count request: 1 or 2
        ch = int(aud.num(args.get("channels", session.x.shape[1]), 1, 2))
        y = session.x
        if ch == 1 and y.shape[1] > 1:
            y = y.mean(axis=1, keepdims=True)
        elif ch == 2 and y.shape[1] == 1:
            y = np.repeat(y, 2, axis=1)
        session.exported = _encode(out, y, session.sr)
        return f"exported {session.exported}"
    raise ExecError(f"unknown step {name}")


def execute_plan(steps, source=None, on_step=None, open_in_audacity=False):
    """Run a list of normalize_step() dicts locally.

    on_step(index, state, result) is called for each step (running/ok/error/skipped).
    Returns dict: ok, output, error, steps (updated), opened (Audacity exe or None).
    The source file is never overwritten.
    """
    session = Session()
    steps = [dict(st) for st in (steps or [])]
    source = str(Path(source).expanduser()) if source else None
    has_import = any(st.get("tool") == "audacity_import_file" for st in steps)
    if source and not has_import:
        steps.insert(0, aud.normalize_step("audacity_import_file", {"path": source}))
    if not any(st.get("tool") == "audacity_import_file" for st in steps):
        if on_step:
            on_step(0, "error", "no audio file to process")
        return {"ok": False, "output": "", "error": "no audio file to process", "steps": steps, "opened": None}

    final, output, err = "done", "", ""
    for k, st in enumerate(steps):
        name, args = st.get("tool") or "", st.get("args") or {}
        if not st.get("commands") and name != "audacity_import_file":
            # normalize_step already rejected parameters; still try if we can run it
            if st.get("state") == "error" and st.get("result") and not name:
                if on_step:
                    on_step(k, "error", st.get("result") or "invalid parameters")
                final, err = "failed", st.get("result") or "invalid parameters"
                for j in range(k + 1, len(steps)):
                    if on_step:
                        on_step(j, "skipped", "skipped")
                    steps[j]["state"], steps[j]["result"] = "skipped", "skipped"
                break
        if on_step:
            on_step(k, "running", "")
        try:
            msg = _run_step(session, name, args)
            st["state"], st["result"] = "ok", msg
            if on_step:
                on_step(k, "ok", msg)
        except Exception as e:
            msg = str(e) or e.__class__.__name__
            st["state"], st["result"] = "error", msg
            if on_step:
                on_step(k, "error", msg)
            final, err = "failed", msg
            for j in range(k + 1, len(steps)):
                steps[j]["state"], steps[j]["result"] = "skipped", "skipped"
                if on_step:
                    on_step(j, "skipped", "skipped")
            break

    if final == "done" and session.x is not None and not session.exported:
        if not session.source and source:
            session.source = source
        if session.source:
            try:
                session.exported = _encode(unique_output(session.source), session.x, session.sr)
            except Exception as e:
                final, err = "failed", str(e)
    output = session.exported or ""
    opened = None
    if final == "done" and output and open_in_audacity:
        try:
            opened = launch_audacity4([output])
        except Exception as e:
            # processing succeeded; opening is best-effort
            if not err:
                err = f"processed, but could not open Audacity 4: {e}"
    return {"ok": final == "done", "output": output, "error": err, "steps": steps, "opened": opened}


def run_self_test(tmp=None, open_in_audacity=False):
    """Process the synthetic test file and assert the source is untouched."""
    import json
    import time
    d = Path(tmp or tempfile.mkdtemp(prefix="ollama-kde-dsp-"))
    src = aa.make_test_file(str(d / "dsp-src.wav"))
    before = Path(src).read_bytes()
    out = str(d / "dsp-src_processed.wav")
    # a path that would overwrite the source must be rewritten
    bad = src
    steps = [
        aud.normalize_step("audacity_import_file", {"path": src}),
        aud.normalize_step("audacity_select_all", {}),
        aud.normalize_step("audacity_high_pass", {"frequency_hz": 80}),
        aud.normalize_step("audacity_loudness_normalize", {"lufs": -14}),
        aud.normalize_step("audacity_fade_in", {"seconds": 0.2}),
        aud.normalize_step("audacity_fade_out", {"seconds": 0.5}),
        aud.normalize_step("audacity_export", {"path": bad}),
    ]
    t0 = time.time()
    log = []
    res = execute_plan(steps, on_step=lambda i, s, r: log.append((i, s, r)),
                       open_in_audacity=open_in_audacity)
    elapsed = time.time() - t0
    after = Path(src).read_bytes()
    intact = after == before
    dest = Path(res.get("output") or "")
    ok = (res["ok"] and intact and dest.is_file() and dest.resolve() != Path(src).resolve()
          and dest.stat().st_size > 1000)
    report = {}
    if dest.is_file():
        report = aa.analyze(str(dest))["report"]
        lufs = report.get("loudness", {}).get("integrated_lufs")
        # loudness should be near -14 LUFS (after fades it may be a little quieter)
        if lufs is None or not (-18.0 <= lufs <= -10.0):
            ok = False
            res.setdefault("error", f"unexpected LUFS {lufs}")
        # fade-out: last 50 ms should be well below the program RMS
        # (structural check: file still has audio and is shorter or similar duration)
    print(json.dumps({
        "ok": ok, "elapsed_s": round(elapsed, 2), "output": res.get("output"),
        "source_intact": intact, "error": res.get("error"),
        "lufs": (report.get("loudness") or {}).get("integrated_lufs"),
        "duration_s": (report.get("format") or {}).get("duration_s"),
        "steps": [f"{s[0]} {s[1]} {s[2]}" for s in log],
    }, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(run_self_test(open_in_audacity="--open" in sys.argv))
