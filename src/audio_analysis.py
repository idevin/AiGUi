"""Local audio analysis for AiGUi.

Everything runs on this computer: ffprobe/ffmpeg (decoding), numpy/scipy
(ITU-R BS.1770 loudness, peaks, spectrum), librosa (tempo, key) when
installed, and whisper.cpp (speech recognition) when a model is available.
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

AUDIO_EXTS = (".wav", ".flac", ".mp3", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".aiff", ".aif", ".wma")
MAX_SECONDS = 15 * 60          # longer files: only the first 15 minutes are analysed
TEMPO_SECONDS = 120            # tempo/key are estimated on up to 2 minutes
AIGUI_HOME = Path(os.environ.get("AIGUI_HOME") or (Path.home() / "AIGUI"))
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or (AIGUI_HOME / "cache")) / "ollama-kde"
DATA = Path(os.environ.get("OLLAMA_KDE_DATA") or (AIGUI_HOME / "data"))
WHISPER_DIRS = [DATA / "whisper", Path("/usr/share/whisper.cpp"), Path("/usr/share/ollama-kde/whisper")]
KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


class AnalysisError(Exception):
    pass


def db(x, floor=-120.0):
    return float(max(floor, 20.0 * math.log10(x))) if x > 0 else floor


def r1(x, n=1):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), n)


# ---------------------------------------------------------------- ffprobe/ffmpeg
def probe(path):
    if not shutil.which("ffprobe"):
        raise AnalysisError("ffprobe not found (install the ffmpeg package)")
    p = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format",
                        "-show_streams", "-select_streams", "a:0", str(path)],
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise AnalysisError("ffprobe: " + (p.stderr.strip().splitlines() or ["cannot read the file"])[-1])
    j = json.loads(p.stdout or "{}")
    st = (j.get("streams") or [{}])[0]
    fm = j.get("format") or {}
    if not st:
        raise AnalysisError("the file has no audio stream")
    tags = {k.lower(): v for k, v in {**(fm.get("tags") or {}), **(st.get("tags") or {})}.items()}
    dur = float(st.get("duration") or fm.get("duration") or 0)
    return {
        "file": Path(path).name,
        "path": str(path),
        "container": fm.get("format_long_name") or fm.get("format_name", ""),
        "codec": st.get("codec_long_name") or st.get("codec_name", ""),
        "codec_short": st.get("codec_name", ""),
        "sample_rate": int(st.get("sample_rate") or 0),
        "channels": int(st.get("channels") or 0),
        "channel_layout": st.get("channel_layout", ""),
        "bit_depth": int(st.get("bits_per_raw_sample") or st.get("bits_per_sample") or 0) or None,
        "bitrate_kbps": round(int(fm.get("bit_rate") or st.get("bit_rate") or 0) / 1000) or None,
        "duration_s": round(dur, 2),
        "size_mb": round(int(fm.get("size") or 0) / 1e6, 2),
        "tags": {k: tags[k] for k in ("title", "artist", "album", "date", "genre") if k in tags},
    }


def decode(path, sr, channels, seconds=None):
    """Decode to float32 via ffmpeg -> array of shape (n, channels)."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path)]
    if seconds:
        cmd += ["-t", str(seconds)]
    cmd += ["-vn", "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-"]
    p = subprocess.run(cmd, capture_output=True, timeout=600)
    if p.returncode != 0:
        raise AnalysisError("ffmpeg: " + (p.stderr.decode(errors="replace").strip().splitlines() or ["decoding failed"])[-1])
    x = np.frombuffer(p.stdout, dtype="<f4")
    n = len(x) // channels
    return x[: n * channels].reshape(n, channels).astype(np.float64)


# ---------------------------------------------------------------- BS.1770 loudness
def _k_weighting(sr):
    """K-weighting filter coefficients (shelf + high-pass) for any sample rate (as in pyloudnorm)."""
    # high-shelf
    G, Q, fc = 3.99984385397, 0.7071752369554193, 1681.9744509555319
    A = 10 ** (G / 40.0)
    w0 = 2.0 * math.pi * (fc / sr)
    alpha = math.sin(w0) / (2.0 * Q)
    b0 = A * ((A + 1) + (A - 1) * math.cos(w0) + 2 * math.sqrt(A) * alpha)
    b1 = -2 * A * ((A - 1) + (A + 1) * math.cos(w0))
    b2 = A * ((A + 1) + (A - 1) * math.cos(w0) - 2 * math.sqrt(A) * alpha)
    a0 = (A + 1) - (A - 1) * math.cos(w0) + 2 * math.sqrt(A) * alpha
    a1 = 2 * ((A - 1) - (A + 1) * math.cos(w0))
    a2 = (A + 1) - (A - 1) * math.cos(w0) - 2 * math.sqrt(A) * alpha
    shelf = (np.array([b0, b1, b2]) / a0, np.array([1.0, a1 / a0, a2 / a0]))
    # high-pass
    Q, fc = 0.5003270373253953, 38.13547087613982
    w0 = 2.0 * math.pi * (fc / sr)
    alpha = math.sin(w0) / (2.0 * Q)
    b = np.array([(1 + math.cos(w0)) / 2, -(1 + math.cos(w0)), (1 + math.cos(w0)) / 2])
    a = np.array([1 + alpha, -2 * math.cos(w0), 1 - alpha])
    hp = (b / a[0], a / a[0])
    return shelf, hp


def _block_loudness(x, sr, block, step):
    from scipy.signal import lfilter
    shelf, hp = _k_weighting(sr)
    y = lfilter(*shelf, x, axis=0)
    y = lfilter(*hp, y, axis=0)
    n_block, n_step = int(block * sr), int(step * sr)
    if len(y) < n_block:
        return np.array([])
    # mean square per overlapping block via a cumulative sum
    c = np.cumsum(np.vstack([np.zeros((1, y.shape[1])), y ** 2]), axis=0)
    starts = np.arange(0, len(y) - n_block + 1, n_step)
    ms = (c[starts + n_block] - c[starts]) / n_block            # (blocks, ch)
    G = np.ones(y.shape[1])
    if y.shape[1] == 6:                    # 5.1: L R C LFE Ls Rs
        G = np.array([1.0, 1.0, 1.0, 0.0, 1.41, 1.41])
    z = (ms * G).sum(axis=1)
    with np.errstate(divide="ignore"):
        return -0.691 + 10 * np.log10(np.maximum(z, 1e-20)), z


def integrated_loudness(x, sr):
    res = _block_loudness(x, sr, 0.4, 0.1)
    if not len(res):
        return None
    l, z = res
    keep = l > -70.0
    if not keep.any():
        return -70.0
    rel = -0.691 + 10 * math.log10(z[keep].mean()) - 10.0
    keep2 = keep & (l > rel)
    if not keep2.any():
        return None
    return -0.691 + 10 * math.log10(z[keep2].mean())


def loudness_range(x, sr):
    res = _block_loudness(x, sr, 3.0, 1.0)
    if not len(res):
        return None
    l, z = res
    keep = l > -70.0
    if keep.sum() < 2:
        return None
    rel = -0.691 + 10 * math.log10(z[keep].mean()) - 20.0
    v = l[keep & (l > rel)]
    if len(v) < 2:
        return None
    return float(np.percentile(v, 95) - np.percentile(v, 10))


def short_term_max(x, sr):
    res = _block_loudness(x, sr, 3.0, 1.0)
    return float(res[0].max()) if len(res) else None


def true_peak(x, sr):
    """True peak (4x oversampling, chunked)."""
    from scipy.signal import resample_poly
    peak, chunk = 0.0, sr * 10
    for i in range(0, len(x), chunk):
        seg = x[max(0, i - 64): i + chunk + 64]
        up = resample_poly(seg, 4, 1, axis=0)
        peak = max(peak, float(np.abs(up).max()) if len(up) else 0.0)
    return peak


# ---------------------------------------------------------------- other metrics
def frame_rms_db(mono, sr, win=0.05):
    n = max(1, int(win * sr))
    m = len(mono) // n
    if m == 0:
        return np.array([-120.0]), n
    f = mono[: m * n].reshape(m, n)
    rms = np.sqrt((f ** 2).mean(axis=1))
    with np.errstate(divide="ignore"):
        return np.maximum(20 * np.log10(np.maximum(rms, 1e-12)), -120.0), n


def silence_regions(frames_db, hop_s, thresh_db, min_len=0.5):
    out, start = [], None
    quiet = frames_db < thresh_db
    for i, q in enumerate(np.append(quiet, False)):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if (i - start) * hop_s >= min_len:
                out.append([round(start * hop_s, 2), round(i * hop_s, 2)])
            start = None
    return out


def clipping(x, thresh=0.999):
    """Number of clipping events: runs of >= 3 consecutive samples at ~0 dBFS."""
    total = 0
    for ch in range(x.shape[1]):
        hot = np.abs(x[:, ch]) >= thresh
        if not hot.any():
            continue
        d = np.diff(np.concatenate([[0], hot.astype(np.int8), [0]]))
        runs = np.flatnonzero(d == -1) - np.flatnonzero(d == 1)
        total += int((runs >= 3).sum())
    return total


def spectral(mono, sr):
    from scipy.signal import welch
    f, p = welch(mono, sr, nperseg=min(8192, max(256, len(mono))))
    tot = p[(f >= 20)].sum() or 1e-20
    band = lambda lo, hi: float(p[(f >= lo) & (f < hi)].sum() / tot * 100)
    centroid = float((f * p).sum() / (p.sum() or 1e-20))
    cum = np.cumsum(p) / (p.sum() or 1e-20)
    rolloff = float(f[min(len(f) - 1, np.searchsorted(cum, 0.85))])
    return {
        "low_pct": r1(band(20, 250)), "mid_pct": r1(band(250, 4000)), "high_pct": r1(band(4000, sr / 2 + 1)),
        "sub_pct": r1(band(20, 60)), "presence_pct": r1(band(4000, 8000)), "air_pct": r1(band(8000, sr / 2 + 1)),
        "centroid_hz": round(centroid), "rolloff85_hz": round(rolloff),
    }


def estimate_key(chroma_mean):
    maj = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    mnr = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    best = (-2.0, 0, "major")
    for i in range(12):
        for prof, mode in ((maj, "major"), (mnr, "minor")):
            r = float(np.corrcoef(np.roll(prof, i), chroma_mean)[0, 1])
            if r > best[0]:
                best = (r, i, mode)
    r, i, mode = best
    return {"key": f"{KEYS[i]} {mode}", "confidence": r1(max(0.0, r), 2)}


def _builtin_tempo_key(y, sr):
    """numpy/scipy fallback: spectral-flux onset autocorrelation for tempo, STFT chroma for key."""
    from scipy.signal import stft
    out = {"method": "built-in (spectral flux + STFT chroma)"}
    nper, hop = 2048, 512
    f, _t, Z = stft(y, sr, nperseg=nper, noverlap=nper - hop, boundary=None)
    S = np.abs(Z)
    # tempo
    logS = np.log1p(100 * S)
    flux = np.maximum(0, np.diff(logS, axis=1)).sum(axis=0)
    flux = flux - np.convolve(flux, np.ones(16) / 16, mode="same")
    flux = np.maximum(flux, 0)
    fps = sr / hop
    out["bpm"], out["rhythmic_strength"] = None, None
    if len(flux) > fps * 4 and flux.std() > 0:
        ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
        ac /= ac[0] or 1
        lags = np.arange(len(ac))
        with np.errstate(divide="ignore"):
            bpm = 60 * fps / np.maximum(lags, 1)
        ok = (bpm >= 60) & (bpm <= 200)
        # mild preference for 120 BPM (log-Gaussian), as in common beat trackers
        w = np.exp(-0.5 * (np.log2(np.maximum(bpm, 1) / 120) / 1.0) ** 2)
        score = np.where(ok, ac * w, -1)
        k = int(np.argmax(score))
        if score[k] > 0.05:
            out["bpm"] = r1(bpm[k])
            out["rhythmic_strength"] = r1(float(ac[k]), 2)
    # key
    m = (f >= 55) & (f <= 5000)
    if m.any():
        midi = 69 + 12 * np.log2(f[m] / 440.0)
        pc = np.mod(np.round(midi), 12).astype(int)
        energy = (S[m] ** 2).sum(axis=1)
        chroma = np.bincount(pc, weights=energy, minlength=12)
        if chroma.sum() > 0:
            out.update(estimate_key(chroma / chroma.max()))
    return out


def tempo_and_key(mono, sr):
    y = mono[: int(TEMPO_SECONDS * sr)].astype(np.float32)
    try:
        import librosa
        y2 = librosa.resample(y, orig_sr=sr, target_sr=22050) if sr != 22050 else y
        sr2 = 22050
        onset = librosa.onset.onset_strength(y=y2, sr=sr2)
        tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=sr2)
        t = float(np.atleast_1d(tempo)[0])
        out = {"method": "librosa", "bpm": r1(t) if t > 0 and len(beats) >= 4 else None,
               "beats_found": int(len(beats)),
               "rhythmic_strength": r1(float(onset.std() / (onset.mean() + 1e-9)), 2)}
        chroma = librosa.feature.chroma_cqt(y=y2, sr=sr2)
        out.update(estimate_key(chroma.mean(axis=1)))
        return out
    except Exception:
        # librosa missing or broken (e.g. numba on Python 3.14). Use the built-in
        # estimator; do not put exception text in the report (it would reach the model).
        return _builtin_tempo_key(y.astype(np.float64), sr)


# ---------------------------------------------------------------- visualisation
def waveform_peaks(mono, bins=480):
    n = len(mono)
    if n == 0:
        return []
    idx = np.linspace(0, n, bins + 1).astype(int)
    peaks = [float(np.abs(mono[a:b]).max()) if b > a else 0.0 for a, b in zip(idx[:-1], idx[1:])]
    top = max(peaks) or 1.0
    return [round(p / top, 3) for p in peaks]


def _colormap(v):
    """v in [0,1] -> RGB (dark blue -> purple -> orange -> yellow)."""
    stops = np.array([[0.0, 4, 6, 24], [0.25, 50, 16, 110], [0.5, 160, 40, 120],
                      [0.75, 245, 110, 50], [1.0, 252, 240, 150]])
    out = np.empty(v.shape + (3,))
    for c in range(3):
        out[..., c] = np.interp(v, stops[:, 0], stops[:, c + 1])
    return out.astype(np.uint8)


def spectrogram_png(mono, sr, path, width=900, height=200):
    from scipy.signal import stft
    nper = 2048 if sr > 30000 else 1024
    hop = max(nper // 4, len(mono) // (width * 2) if len(mono) > 0 else 1)
    f, t, Z = stft(mono, sr, nperseg=nper, noverlap=max(0, nper - hop), boundary=None)
    S = np.abs(Z)
    # logarithmic frequency axis, 30 Hz .. Nyquist
    fmax = sr / 2
    edges = np.geomspace(30, fmax, height + 1)
    rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (f >= lo) & (f < hi)
        rows.append(S[m].mean(axis=0) if m.any() else S[np.argmin(np.abs(f - lo))])
    S = np.array(rows)[::-1]                      # low frequencies at the bottom
    with np.errstate(divide="ignore"):
        L = 20 * np.log10(np.maximum(S, 1e-10))
    top = np.percentile(L, 99.5)
    v = np.clip((L - (top - 80)) / 80, 0, 1)
    # resample the time axis to the target width
    xi = np.linspace(0, v.shape[1] - 1, width) if v.shape[1] > 1 else np.zeros(width)
    v = np.array([np.interp(xi, np.arange(v.shape[1]), row) for row in v]) if v.shape[1] > 1 else np.repeat(v, width, axis=1)
    rgb = np.ascontiguousarray(_colormap(v))
    from PySide6.QtGui import QImage
    img = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.shape[1] * 3, QImage.Format.Format_RGB888)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return bool(img.copy().save(str(path)))


# ---------------------------------------------------------------- whisper.cpp (optional)
TRANSCRIBE_MAX_SECONDS = 300  # set by the Voice skill


# whisper.cpp's --suppress-nst is intentionally not used: it removes the brackets
# around annotations, leaving bare words such as 'music' that look like speech.
# Only recognised non-speech annotations are removed. Parenthetical lyrics such as
# "(I love you)" and ordinary words such as "music" remain part of the transcript.
_NONSPEECH_CORE = set("""
music musical soundtrack instrumental instrumentals melody jingle jingles
noise noises noisy sound sounds silence silent
applause applauding applauds clapping claps
laughter laugh laughs laughing laughed chuckle chuckles chuckling giggle giggles giggling
inaudible unintelligible indistinct
static humming hum hums singing sings chatter chattering mumbling mumbles murmuring murmur
cough coughs coughing sigh sighs sighing gasp gasps gasping sneeze sneezes sneezing
sniff sniffs sniffing snore snores snoring breathing exhales exhale exhaling inhales inhale
whistle whistles whistling cheers cheering crosstalk
intro outro interlude
thunder lightning siren sirens chirping barking barks footsteps
beep beeps beeping honking honk ringing
explosion explosions gunshot gunshots
screaming screams yelling shouting crying sobs sobbing groans groaning grunting
typing rustling rustles clicks click clicking
музыка музыкальный инструментал инструментальная шум шумы звук звуки тишина
аплодисменты смех хохот неразборчиво невнятно вздох вздохи кашель
""".split())

_NONSPEECH_MODIFIERS = set("""
soft softly gentle gently loud loudly quiet quietly faint distant background foreground
upbeat dramatic tense sad happy cheerful calm calming peaceful relaxing soothing
slow fast light bright dark intense ominous suspenseful
electronic ambient classical acoustic jazz rock pop dance live
piano guitar drums violin synth synthesizer
play plays playing played continues continue continuing starts start starting
ends end ending ended stops stop stopping fades fade fading faded
out in on off into opening closing
audience crowd people male female bird birds dog dogs cat
the a an of and with is are or effect effects
muffled white audio track theme repeated repeating
фоновая фоновый фоновое тихая тихий громкая громкий играет звучит и эффект эффекты
""".split())

_NONSPEECH_PHRASES = {
    "blank", "blank audio", "empty audio", "no speech", "no audio", "no sound", "no sounds",
    "foreign language", "speaking in foreign language", "speaking foreign language",
    "speaks foreign language", "speaking in a foreign language", "foreign speech",
    "indistinct speech", "indistinct talking", "indistinct voices", "indistinct conversation",
    "inaudible speech", "unintelligible speech", "background conversation", "background talking",
    "clears throat", "clearing throat", "throat clearing", "pause", "long pause", "short pause",
    "wind", "wind blowing", "wind howling", "rain", "rain falling", "raining", "heavy rain",
    "door opens", "door closes", "door opening", "door closing", "door slams", "door creaks",
    "knocking", "knock on door", "bell", "bells", "bell ringing", "phone ringing",
    "telephone ringing", "birds", "birds chirping", "bird chirping", "birds singing",
    "engine", "car engine", "traffic", "car horn", "horn", "waves", "ocean waves",
    "water running", "piano", "guitar", "drums", "violin", "piano playing", "guitar playing",
    "drums playing", "audio logo", "ambient", "нет речи", "иностранная речь",
}

_ANNOTATION = re.compile(
    r"\[([^\[\]]*)\]|\(([^()]*)\)|\{([^{}]*)\}|【([^【】]*)】|（([^（）]*)）|［([^［］]*)］|"
    r"<([^<>]*)>|\*{1,3}([^*\n]+?)\*{1,3}"
)
_MUSIC_SYMBOLS = re.compile(r"[♪♫♬♩🎵🎶]+")
_WHISPER_SPECIAL = re.compile(
    r"<\|(?:startoftranscript|endoftext|startofprev|startoflm|transcribe|translate|"
    r"notimestamps|nospeech|\d+(?:\.\d+)?|[a-z]{2,3})\|>", re.I)


def _is_nonspeech(inner):
    s = _MUSIC_SYMBOLS.sub(" ", inner).strip().lower()
    s = re.sub(r"[_\-–—/,;&+.:!?]+", " ", s)
    s = " ".join(s.split())
    if not s or s in _NONSPEECH_PHRASES:
        return True
    words = s.split()
    return (len(words) <= 10 and any(w in _NONSPEECH_CORE for w in words)
            and all(w in _NONSPEECH_CORE or w in _NONSPEECH_MODIFIERS for w in words))


def clean_transcript(text, truncated=False):
    """Remove Whisper's non-speech annotations and normalize whitespace."""
    original = str(text or "")
    cleaned = _MUSIC_SYMBOLS.sub(" ", _WHISPER_SPECIAL.sub(" ", original))

    def replace(m):
        inner = next((g for g in m.groups() if g is not None), "")
        if _is_nonspeech(inner):
            return " "
        # Also check timestamps emitted by Whisper, e.g. [00:00.000 --> 00:02.000].
        if m.group(1) is not None and re.fullmatch(
                r"\s*\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?\s*-->\s*\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?\s*", inner):
            return " "
        return m.group(0)

    while True:
        nxt = _ANNOTATION.sub(replace, cleaned)
        if nxt == cleaned:
            break
        cleaned = nxt

    # Older versions truncated before filtering and could leave half an annotation.
    if truncated:
        m = re.search(r"\[([^\[\]]*)$|\(([^()]*)$", cleaned)
        if m:
            partial = (m.group(1) if m.group(1) is not None else m.group(2)).strip().lower().replace("_", " ")
            prefixes = ("music", "blank audio", "noise", "sound", "applause", "laughter",
                        "silence", "inaudible", "indistinct", "instrumental")
            if partial and (_is_nonspeech(partial) or
                            (len(partial) >= 2 and any(p.startswith(partial) for p in prefixes))):
                cleaned = cleaned[:m.start()]

    removed = cleaned != original
    cleaned = " ".join(cleaned.split())
    if removed:
        cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
        if re.match(r"^\s*(?:[\[({【（［<*]|[♪♫♬♩🎵🎶])", original):
            cleaned = re.sub(r"^[,.;:!?]+\s*", "", cleaned)
    if not any(ch.isalnum() for ch in cleaned):
        return ""
    return cleaned


def normalize_speech(speech):
    """Return a cleaned copy of a transcription, including one saved by an older version."""
    if not isinstance(speech, dict) or speech.get("error") or "text" not in speech:
        return speech
    sp = dict(speech)
    text = clean_transcript(sp.get("text"), truncated=bool(sp.get("truncated")))
    sp["text"] = text
    sp["speech_detected"] = bool(text)
    if not text:
        sp.pop("language", None)
    return sp


def whisper_model():
    env = os.environ.get("OLLAMA_KDE_WHISPER_MODEL")
    if env and Path(env).is_file():
        return Path(env)
    for d in WHISPER_DIRS:
        if d.is_dir():
            for name in ("ggml-small.bin", "ggml-base-q5_1.bin", "ggml-base.bin", "ggml-tiny.bin"):
                if (d / name).is_file():
                    return d / name
            found = sorted(d.glob("ggml-*.bin"))
            if found:
                return found[0]
    return None


def whisper_status():
    exe = shutil.which("whisper-cli") or shutil.which("whisper-cpp")
    model = whisper_model()
    return {"exe": exe, "model": str(model) if model else None, "ready": bool(exe and model)}


def transcribe(path, max_seconds=300, threads=None):
    st = whisper_status()
    if not st["ready"]:
        why = "whisper-cli is not installed (package whisper.cpp-tools)" if not st["exe"] else \
            f"no ggml-*.bin model in {WHISPER_DIRS[0]}"
        return {"available": False, "note": why}
    with tempfile.TemporaryDirectory(prefix="ollama-kde-asr-") as td:
        wav = Path(td) / "a.wav"
        p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-t", str(max_seconds),
                            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], capture_output=True, timeout=300)
        if p.returncode != 0:
            return {"available": True, "error": "ffmpeg could not prepare a WAV for transcription"}
        base = Path(td) / "out"
        cmd = [st["exe"], "-m", st["model"], "-f", str(wav), "-l", "auto", "-oj", "-of", str(base),
               "-t", str(threads or max(1, min(8, (os.cpu_count() or 4) - 1))), "-np"]
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        js = base.with_suffix(".json")
        if p.returncode != 0 or not js.exists():
            return {"available": True, "error": (p.stderr.strip().splitlines() or ["whisper-cli failed"])[-1][:200]}
        j = json.loads(js.read_text(errors="replace"))
        segs = j.get("transcription") or []
        text = clean_transcript(" ".join((s.get("text") or "").strip() for s in segs))
        lang = (j.get("result") or {}).get("language", "") if text else ""
        return {"available": True, "language": lang, "model": Path(st["model"]).name,
                "max_seconds": max_seconds, "elapsed_s": round(time.time() - t0, 1),
                "segments": len(segs), "text": text[:4000], "truncated": len(text) > 4000,
                "speech_detected": bool(text)}


# ---------------------------------------------------------------- main entry point
def file_key(path):
    st = os.stat(path)
    return hashlib.sha1(f"{Path(path).resolve()}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:16]


def analyze(path, progress=lambda p, s: None, transcribe_speech=False):
    """Full analysis. progress(fraction 0..1, stage). Returns a dict (report + UI fields)."""
    t0 = time.time()
    path = Path(path).expanduser()
    if not path.is_file():
        raise AnalysisError(f"file not found: {path}")
    progress(0.03, "Reading metadata (ffprobe)")
    meta = probe(path)
    sr = meta["sample_rate"] or 44100
    sr = min(sr, 96000)
    ch = max(1, min(meta["channels"] or 1, 8))
    progress(0.10, "Decoding (ffmpeg)")
    x = decode(path, sr, ch, MAX_SECONDS if meta["duration_s"] > MAX_SECONDS else None)
    if len(x) < sr * 0.05:
        raise AnalysisError("the file is empty or too short")
    mono = x.mean(axis=1)
    dur = len(x) / sr

    progress(0.25, "Loudness (ITU-R BS.1770)")
    lufs = integrated_loudness(x, sr)
    lra = loudness_range(x, sr)
    stmax = short_term_max(x, sr)
    progress(0.40, "Peaks and clipping")
    sp = float(np.abs(x).max())
    tp = true_peak(x, sr)
    rms = float(np.sqrt((x ** 2).mean()))
    clips = clipping(x)
    dc = [r1(float(x[:, c].mean()), 4) for c in range(ch)]
    corr = None
    if ch == 2:
        a, b = x[:, 0], x[:, 1]
        den = math.sqrt(float((a * a).sum() * (b * b).sum())) or 1e-20
        corr = r1(float((a * b).sum()) / den, 2)

    progress(0.50, "Silence and noise floor")
    fdb, n = frame_rms_db(mono, sr)
    hop_s = n / sr
    active = fdb[fdb > -90]
    noise_floor = float(np.percentile(active, 10)) if len(active) else -120.0
    loud = float(np.percentile(active, 95)) if len(active) else -120.0
    sil_thresh = max(-60.0, min(-40.0, noise_floor + 6)) if loud - noise_floor > 20 else -60.0
    sil = silence_regions(fdb, hop_s, sil_thresh)
    sil_total = sum(b - a for a, b in sil)

    progress(0.58, "Spectral balance")
    spec = spectral(mono, sr)

    progress(0.66, "Tempo and key (librosa)")
    tk = tempo_and_key(mono, sr)

    progress(0.82, "Waveform and spectrogram")
    key = file_key(path)
    spec_png = CACHE / "spectrograms" / f"{key}.png"
    try:
        spec_ok = spectrogram_png(mono, sr, spec_png)
    except Exception:
        spec_ok = False
    peaks = waveform_peaks(mono)

    asr = {"available": False, "note": "speech recognition was not requested"}
    if transcribe_speech:
        progress(0.88, "Speech recognition (whisper.cpp)")
        try:
            asr = transcribe(path, max_seconds=TRANSCRIBE_MAX_SECONDS)
        except Exception as e:
            asr = {"available": True, "error": str(e)[:200]}

    crest = db(sp) - db(rms)
    psr = (db(tp) - lufs) if lufs is not None else None
    report = {
        "file": meta["file"],
        "format": {k: meta[k] for k in ("container", "codec_short", "sample_rate", "channels", "bit_depth",
                                         "bitrate_kbps", "duration_s", "size_mb") if meta.get(k) is not None},
        "tags": meta["tags"],
        "analyzed_s": round(dur, 2),
        "loudness": {
            "integrated_lufs": r1(lufs), "loudness_range_lu": r1(lra), "short_term_max_lufs": r1(stmax),
            "method": "ITU-R BS.1770-4 (built-in implementation, K-weighting + gating)",
        },
        "peaks": {
            "sample_peak_dbfs": r1(db(sp), 2), "true_peak_dbtp": r1(db(tp), 2),
            "clipping_events": clips, "clipping": clips > 0 or db(tp) > 0.0,
        },
        "level": {"rms_dbfs": r1(db(rms)), "crest_factor_db": r1(crest), "plr_db": r1(psr),
                  "dc_offset": dc, "stereo_correlation": corr},
        "dynamics": {"dynamic_range_db": r1(loud - noise_floor), "loud_p95_dbfs": r1(loud)},
        "noise": {"noise_floor_dbfs": r1(noise_floor), "estimate": "10th percentile of 50 ms frame RMS"},
        "silence": {"threshold_dbfs": r1(sil_thresh), "regions": sil[:40], "count": len(sil),
                    "total_s": r1(sil_total), "leading_s": r1(sil[0][1]) if sil and sil[0][0] == 0 else 0.0,
                    "trailing_s": r1(dur - sil[-1][0]) if sil and abs(sil[-1][1] - dur) < hop_s * 2 else 0.0},
        "spectrum": spec,
        "rhythm_key": tk,
        "speech": asr,
        "elapsed_s": r1(time.time() - t0),
    }
    if meta["duration_s"] > MAX_SECONDS:
        report["note"] = f"only the first {MAX_SECONDS // 60} minutes were analysed"
    progress(1.0, "Done")
    return {"report": report, "path": str(path), "waveform": peaks,
            "spectrogram": str(spec_png) if spec_ok else "", "meta": meta}


def compact_report(report):
    """Compact JSON for the model context (long lists trimmed)."""
    r = json.loads(json.dumps(report))
    (r.get("rhythm_key") or {}).pop("librosa", None)
    sil = r.get("silence", {})
    if len(sil.get("regions", [])) > 12:
        sil["regions"] = sil["regions"][:12]
        sil["regions_truncated"] = True
    sp = r.get("speech", {})
    if isinstance(sp, dict) and not sp.get("error") and "text" in sp:
        sp = normalize_speech(sp)
        r["speech"] = sp
        if not sp["speech_detected"]:
            sp["text"] = "No speech detected"
    if sp.get("text") and len(sp["text"]) > 1500:
        sp["text"] = sp["text"][:1500] + "…"
    return json.dumps(r, ensure_ascii=False, separators=(",", ":"))


def make_test_file(path, seconds=8.0, sr=44100):
    """Test file: 1 s silence, 440 Hz + pink noise, a pause, clicks at 120 BPM, clipping at the end."""
    rng = np.random.default_rng(1)
    t = np.arange(int(seconds * sr)) / sr
    x = np.zeros_like(t)
    tone = (t >= 1.0) & (t < 4.0)
    x[tone] = 0.5 * np.sin(2 * np.pi * 440 * t[tone]) + 0.25 * np.sin(2 * np.pi * 659.25 * t[tone])
    white = rng.standard_normal(len(t))
    pink = np.cumsum(white) ; pink -= np.convolve(pink, np.ones(200) / 200, mode="same")
    pink /= (np.abs(pink).max() or 1)
    x += 0.003 * white                       # noise floor around -50 dBFS
    x[tone] += 0.05 * pink[tone]
    clicks = (t >= 5.0) & (t < 7.5)
    for b in np.arange(5.0, 7.5, 0.5):        # 120 BPM
        i = int(b * sr)
        n = int(0.05 * sr)
        x[i:i + n] += 0.8 * np.sin(2 * np.pi * 1000 * t[:n]) * np.exp(-t[:n] * 60)
    x[int(7.6 * sr):int(7.7 * sr)] = 1.4 * np.sin(2 * np.pi * 220 * t[:int(0.1 * sr)])
    x = np.clip(x, -1.0, 1.0)
    st = np.stack([x, 0.9 * x], axis=1)
    import wave
    pcm = (st * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return str(path)


if __name__ == "__main__":
    import sys
    p = sys.argv[1] if len(sys.argv) > 1 else make_test_file("/tmp/ollama-kde-test.wav")
    res = analyze(p, lambda f, s: print(f"[{f * 100:5.1f}%] {s}", file=sys.stderr),
                  transcribe_speech="--asr" in sys.argv)
    print(json.dumps(res["report"], ensure_ascii=False, indent=1))
