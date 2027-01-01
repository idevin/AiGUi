"""Local music source separation (Meta Stem Fission) and AI-assisted DSP stem mixing.

- Model registry (v1-Small, v1-Large, dereverb-v1-Large) with HF URLs, sizes, and SHA-256 hashes.
- Resumable background downloader (HTTP Range, .part files, offline wait & auto-resume, cancel).
- Subprocess separation worker using /home/id/AIGUI/venvs/stem-fission (reusing CUDA PyTorch on RTX 5060).
- VRAM cleanup before v1-Large / dereverb-v1-Large (unloads Ollama models & frees ComfyUI VRAM).
- AI Mix planner: analyzes each stem with audio_analysis, asks local Ollama (default qwen3.5:9b)
  for a structured JSON mix plan, strips thinking/reasoning, validates & clamps parameters.
- Local DSP mixer: renders per-stem gain, pan, mute/solo, EQ, compression, reverb send, and master
  LUFS loudness + peak limiting using numpy/scipy/dsp_executor/ffmpeg.
"""
from __future__ import annotations

import collections
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

import audio_analysis as aa
import dsp_executor as dsp
import model_download as md

AIGUI_HOME = Path(os.environ.get("AIGUI_HOME") or (Path.home() / "AIGUI"))
MODELS_DIR = Path(os.environ.get("AIGUI_STEMS_MODELS") or (AIGUI_HOME / "models" / "stem_fission"))
VENV_PYTHON = Path(os.environ.get("AIGUI_STEMS_PYTHON") or (AIGUI_HOME / "venvs" / "stem-fission" / "bin" / "python"))
WORKER_SCRIPT = Path(__file__).resolve().parent / "stems_worker.py"
_POPEN_TYPE = subprocess.Popen

OLLAMA_URL = os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
COMFY_URL = os.environ.get("AIGUI_COMFY_URL") or "http://127.0.0.1:8188"

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".aiff", ".aif", ".wma"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".mpeg", ".mpg"}

HF_BASE = "https://huggingface.co/facebook/stem-fission/resolve/main"

STEM_ORDER = ("vocals", "drums", "bass", "other")
STEM_META = {
    "vocals": {"label": "Vocals", "color": "#ff6b8b"},
    "drums":  {"label": "Drums",  "color": "#f5a623"},
    "bass":   {"label": "Bass",   "color": "#a78bfa"},
    "other":  {"label": "Other",  "color": "#38bdf8"},
}

STEM_PRESETS = (
    ("all",         "All 4 stems (vocals, drums, bass, other)"),
    ("vocals_inst", "Vocals + Instrumental"),
    ("vocals",      "Vocals only"),
    ("drums",       "Drums only"),
    ("bass",        "Bass only"),
)

QUALITIES = (
    ("medium",  "Medium (fastest, default for Small)"),
    ("high",    "High (3 passes on Large)"),
    ("highest", "Highest (maximum quality, slowest)"),
)

EXPORT_FORMATS = (
    ("wav",  "WAV (lossless 16-bit)"),
    ("flac", "FLAC (lossless compressed)"),
    ("mp3",  "MP3 (high quality)"),
)

MODELS = {
    "v1-Small": {
        "id": "v1-Small",
        "label": "Stem Fission v1-Small (fast, ~4 GB VRAM)",
        "vram_gb": 4,
        "needs_free_vram": False,
        "files": [
            {
                "name": "stem-fission-v1-Small-encoder-da2aaa09.pt",
                "url": f"{HF_BASE}/stem-fission-v1-Small-encoder-da2aaa09.pt",
                "size": 1612655987,
                "sha256": "da2aaa09c546e89a4cb7329797e0dc8c7430befb42652e62fe184f6b71b3ceee",
            },
            {
                "name": "stem-fission-v1-Small-separator-967e9642.pt",
                "url": f"{HF_BASE}/stem-fission-v1-Small-separator-967e9642.pt",
                "size": 161745483,
                "sha256": "967e9642af28005e741453542be00846cccb0dbd58bff67c0164514f60ebcef3",
            },
        ],
    },
    "v1-Large": {
        "id": "v1-Large",
        "label": "Stem Fission v1-Large (best quality, ~7 GB VRAM)",
        "vram_gb": 7,
        "needs_free_vram": True,
        "files": [
            {
                "name": "stem-fission-v1-Large-encoder-8045edcd.pt",
                "url": f"{HF_BASE}/stem-fission-v1-Large-encoder-8045edcd.pt",
                "size": 3358700595,
                "sha256": "8045edcdb23bb2c459b9a8ffc6d4654a3938d0bc255d7e64f1b551ba56318269",
            },
            {
                "name": "stem-fission-v1-Large-vocals-9b7b98a7.pt",
                "url": f"{HF_BASE}/stem-fission-v1-Large-vocals-9b7b98a7.pt",
                "size": 259305076,
                "sha256": "9b7b98a72ad7f755ece33f4487fbeaedb1675a5706ea5548097a0d4332ce6331",
            },
            {
                "name": "stem-fission-v1-Large-drums-d6cba0a7.pt",
                "url": f"{HF_BASE}/stem-fission-v1-Large-drums-d6cba0a7.pt",
                "size": 259293975,
                "sha256": "d6cba0a7d0a549e09a0ade99a0e9678b76b4d3e05b6840b868324fe23a35fac2",
            },
            {
                "name": "stem-fission-v1-Large-bass-ebeedc44.pt",
                "url": f"{HF_BASE}/stem-fission-v1-Large-bass-ebeedc44.pt",
                "size": 259293690,
                "sha256": "ebeedc44bbda1b64a4640c20b218326ae4bb34ce2ac99e070b604f1d72b54f5d",
            },
        ],
    },
    "dereverb-v1-Large": {
        "id": "dereverb-v1-Large",
        "label": "Stem Fission Dereverb v1-Large (~7 GB VRAM)",
        "vram_gb": 7,
        "needs_free_vram": True,
        "files": [
            {
                "name": "stem-fission-dereverb-v1-Large-encoder-1b0c2502.pt",
                "url": f"{HF_BASE}/stem-fission-dereverb-v1-Large-encoder-1b0c2502.pt",
                "size": 3358700595,
                "sha256": "1b0c2502a00881cf2d9448030fd36070159c257a52eabc74890b93ddbfa0e8eb",
            },
            {
                "name": "stem-fission-dereverb-v1-Large-separator-c089cc9b.pt",
                "url": f"{HF_BASE}/stem-fission-dereverb-v1-Large-separator-c089cc9b.pt",
                "size": 275979659,
                "sha256": "c089cc9b9369fda43719edb570abfd07ae90e8e97d4683e08dae66e0d6cf6528",
            },
        ],
    },
}

DEFAULT_MODEL = "v1-Small"
DEFAULT_QUALITY = "medium"
DEFAULT_MIX_MODEL = "qwen3.5:9b"


class StemsError(Exception):
    pass


class StemsCancelled(StemsError):
    pass


class StemsOOM(StemsError):
    pass


def fmt_mb(n):
    n = float(n or 0)
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.2f} GB"
    return f"{n / 1024 ** 2:.0f} MB"


def file_path(spec):
    return MODELS_DIR / spec["name"]


def file_ready(spec):
    p = file_path(spec)
    try:
        return p.is_file() and p.stat().st_size == int(spec["size"])
    except OSError:
        return False


def missing_files(model_id, dereverb=False):
    m = MODELS.get(model_id)
    if not m:
        return []
    files = list(m["files"])
    if dereverb:
        files.extend(MODELS["dereverb-v1-Large"]["files"])
    return [f for f in files if not file_ready(f)]


def model_ready(model_id, dereverb=False):
    return model_id in MODELS and not missing_files(model_id, dereverb=dereverb)


def find_worker_python():
    """Return path to Python executable that has stem_fission installed, or None."""
    env_py = os.environ.get("AIGUI_STEMS_PYTHON")
    candidates = []
    if env_py:
        candidates.append(Path(env_py))
    candidates.append(VENV_PYTHON)
    for p in candidates:
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    try:
        import stem_fission  # noqa: F401
        return sys.executable
    except Exception:
        return None


def runtime_status():
    """Check whether the Stem Fission worker runtime is available."""
    py = find_worker_python()
    if not py:
        return False, (f"Stem Fission runtime not installed (expected {VENV_PYTHON}). "
                       f"Install stem-fission into {VENV_PYTHON.parent.parent}.")
    if not WORKER_SCRIPT.is_file():
        return False, f"Worker script missing: {WORKER_SCRIPT}"
    return True, "Ready"


def preset_to_stems(preset):
    """Map UI stem preset to the stem names requested from StemSeparator."""
    if preset == "vocals":
        return ["vocals"]
    if preset == "drums":
        return ["drums"]
    if preset == "bass":
        return ["bass"]
    # both "all" and "vocals_inst" separate all 4 so we can sum drums+bass+other cleanly
    return ["vocals", "drums", "bass", "other"]


# ------------------------------------------------------------------ Downloader
class Downloader:
    """Downloads Stem Fission weights in a background thread, resuming .part files."""

    def __init__(self, on_change=None, chunk=1024 * 1024):
        self.on_change = on_change
        self.chunk = chunk
        self._lock = threading.Lock()
        self._thread = None
        self._cancel = threading.Event()
        self.model_id = ""
        self.dereverb = False
        self.state = "idle"
        self.file = ""
        self.done_bytes = 0
        self.total_bytes = 0
        self.error = ""
        self._last_emit = 0.0

    @property
    def running(self):
        t = self._thread
        return bool(t and t.is_alive())

    def snapshot(self, model_id=None, state=None):
        with self._lock:
            pct = int(100 * self.done_bytes / self.total_bytes) if self.total_bytes else 0
            return {
                "model": model_id or self.model_id,
                "state": state or self.state,
                "file": self.file,
                "done": self.done_bytes,
                "total": self.total_bytes,
                "percent": pct,
                "error": self.error,
                "running": self.running,
            }

    def _emit(self, force=False, model_id=None, state=None):
        now = time.monotonic()
        if self.on_change and (force or now - self._last_emit > 0.25):
            self._last_emit = now
            try:
                self.on_change(self.snapshot(model_id, state))
            except Exception:
                pass

    def start(self, model_id, dereverb=False):
        if self.running:
            if self.model_id == model_id and self.dereverb == dereverb and not self._cancel.is_set():
                return False
            self.cancel()
            self._thread.join(timeout=10)
        missing = missing_files(model_id, dereverb=dereverb)
        with self._lock:
            self.model_id = model_id
            self.dereverb = bool(dereverb)
            self.error = ""
            self.file = missing[0]["name"] if missing else ""
            self.done_bytes = 0
            self.total_bytes = sum(f["size"] for f in missing)
        if not missing:
            with self._lock:
                self.state = "done"
            self._emit(True)
            return False
        self._cancel = threading.Event()
        with self._lock:
            self.state = "downloading"
        self._thread = threading.Thread(
            target=self._run, args=(model_id, missing, self._cancel),
            daemon=True, name=f"stems-download-{model_id}",
        )
        self._thread.start()
        self._emit(True)
        return True

    def cancel(self):
        self._cancel.set()

    def wait(self, timeout=None):
        t = self._thread
        if t:
            t.join(timeout)

    def _run(self, model_id, files, cancel):
        finished = 0
        try:
            for f in files:
                if cancel.is_set():
                    raise StemsCancelled()
                with self._lock:
                    self.file = f["name"]
                finished += self._download_one(f, finished, cancel)
            with self._lock:
                self.state = "done"
                self.done_bytes = self.total_bytes
        except StemsCancelled:
            with self._lock:
                if self.model_id == model_id:
                    self.state = "cancelled"
            self._emit(True, model_id, "cancelled")
            return
        except Exception as e:
            with self._lock:
                if self.model_id == model_id:
                    self.state = "error"
                    self.error = str(e) or e.__class__.__name__
        self._emit(True, model_id)

    def _download_one(self, spec, base_done, cancel):
        dest = file_path(spec)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if file_ready(spec):
            with self._lock:
                self.done_bytes = base_done + spec["size"]
            self._emit(True)
            return spec["size"]

        def on_progress(got, _total):
            with self._lock:
                self.state = "downloading"
                self.done_bytes = base_done + got
            self._emit()

        def on_wait(_attempt, _err):
            with self._lock:
                self.state = "waiting_network"
            self._emit(True)

        try:
            got = md.download_file(
                spec["url"], dest, cancel=cancel,
                expected_size=spec["size"], sha256=spec.get("sha256"), chunk=self.chunk,
                on_progress=on_progress, on_wait=on_wait,
                user_agent="AiGUi-Stems/1.0",
            )
            return got
        except md.DownloadCancelled:
            raise StemsCancelled()


class StemsCancel(threading.Event):
    """Cancellation event that immediately terminates every subprocess of a Stems job."""

    def __init__(self):
        super().__init__()
        self._process_lock = threading.RLock()
        self._processes = []

    def attach(self, proc, group=False):
        with self._process_lock:
            self._processes.append((proc, group))
            if self.is_set():
                self._terminate(proc, group)

    def detach(self, proc):
        with self._process_lock:
            self._processes = [(p, g) for p, g in self._processes if p is not proc]

    def _terminate(self, proc, group):
        def send(sig):
            try:
                if group:
                    os.killpg(proc.pid, sig)
                elif proc.poll() is None:
                    proc.send_signal(sig)
            except ProcessLookupError:
                pass
            except Exception:
                try:
                    if proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass

        send(signal.SIGTERM)

        def force():
            # The worker is the leader of its own process group. Kill remaining children too.
            send(signal.SIGKILL)

        timer = threading.Timer(2.0, force)
        timer.daemon = True
        timer.start()

    def cancel(self):
        with self._process_lock:
            if self.is_set():
                return
            self.set()
            for proc, group in list(self._processes):
                self._terminate(proc, group)


# ------------------------------------------------------------------ VRAM Management
def free_vram(ollama_url=None, comfy_url=None, keep_models=(), free_comfy=True):
    """Unload Ollama models and free ComfyUI VRAM before running 7 GB Large models."""
    ollama = (ollama_url or OLLAMA_URL).rstrip("/")
    comfy = (comfy_url or COMFY_URL).rstrip("/")

    def normal(name):
        name = str(name or "")
        return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"
    keep = {normal(n) for n in keep_models if n}
    released = []

    # 1. Ask Ollama for loaded models and unload each with keep_alive: 0
    try:
        req = urllib.request.Request(f"{ollama}/api/ps", method="GET")
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for m in data.get("models") or []:
            name = m.get("name") or m.get("model")
            if not name or normal(name) in keep:
                continue
            body = json.dumps({"model": name, "keep_alive": 0}).encode("utf-8")
            ureq = urllib.request.Request(
                f"{ollama}/api/generate", data=body,
                headers={"Content-Type": "application/json"}, method="POST",
            )
            try:
                urllib.request.urlopen(ureq, timeout=5).read()
                released.append(name)
            except Exception:
                pass
    except Exception:
        pass

    # 2. Ask ComfyUI to unload models and free CUDA cache
    if not free_comfy:
        return released
    try:
        body = json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8")
        creq = urllib.request.Request(
            f"{comfy}/free", data=body,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        urllib.request.urlopen(creq, timeout=5).read()
    except Exception:
        pass
    else:
        released.append("ComfyUI")
    return released


# ------------------------------------------------------------------ Waveform / Metrics
SILENCE_LUFS = -70.0   # absolute gate of ITU-R BS.1770


def _decode_stem(path):
    meta = aa.probe(path)
    # Keep the native sample rate so bass and high frequencies are measured as recorded.
    sr = min(int(meta.get("sample_rate") or 44100), 96000)
    ch = max(1, min(int(meta.get("channels") or 2), 2))
    seconds = aa.MAX_SECONDS if float(meta.get("duration_s") or 0) > aa.MAX_SECONDS else None
    x = aa.decode(path, sr, ch, seconds)
    if x.ndim == 1:
        x = x.reshape(-1, 1)
    return meta, sr, x


def stem_loudness(x, sr):
    """Integrated loudness of a mono or stereo stem; None for a genuinely silent stem."""
    if len(x) == 0:
        return None
    x = np.nan_to_num(np.asarray(x, dtype=np.float64), copy=False, nan=0.0, posinf=0.0, neginf=0.0)
    if x.ndim == 1:
        x = x[:, None]
    if len(x) < int(0.4 * sr):
        # BS.1770 blocks are 400 ms; measure shorter clips without diluting them with silence.
        y = x
        from scipy.signal import lfilter
        for coef in aa._k_weighting(sr):
            y = lfilter(*coef, y, axis=0)
        energy = float(np.mean(y ** 2, axis=0).sum())
        value = -0.691 + 10 * math.log10(energy) if energy > 0 else None
    else:
        value = aa.integrated_loudness(x, sr)
    if value is None or not math.isfinite(float(value)) or value <= SILENCE_LUFS:
        return None
    return float(value)


def compute_peaks(path, bars=64):
    """Return normalized waveform peak bars [0..1] and basic loudness/peak info for UI cards."""
    try:
        meta, sr, x = _decode_stem(path)
        if len(x) == 0:
            return [0.0] * bars, None, None, float(meta.get("duration_s") or 0)
        # Use every channel: averaging would cancel opposite-phase stereo.
        level = np.abs(x).max(axis=1)
        n = len(level)
        edges = np.linspace(0, n, bars + 1, dtype=int)
        peaks = []
        for i in range(bars):
            seg = level[edges[i]: max(edges[i + 1], min(n, edges[i] + 1))]
            peaks.append(float(seg.max()) if len(seg) else 0.0)
        lufs = stem_loudness(x, sr)
        m = max(peaks) or 1.0
        # Do not magnify residual noise of a silent stem into a full-size waveform.
        peaks = [round(v / m, 3) for v in peaks] if lufs is not None else [0.0] * bars
        peak_db = aa.db(float(level.max()))
        dur = float(meta.get("duration_s") or (n / sr))
        return peaks, aa.r1(lufs, 1), aa.r1(peak_db, 1), round(dur, 2)
    except Exception:
        return [0.0] * bars, None, None, 0.0


def _prepare_wav(input_path, temp_wav, cancel=None):
    """Convert any audio or video file to a clean stereo 32-bit float WAV for Stem Fission."""
    if not shutil.which("ffmpeg"):
        raise StemsError("ffmpeg is not installed")
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(input_path),
        "-vn", "-ac", "2", "-c:a", "pcm_f32le",
        str(temp_wav),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    if isinstance(cancel, StemsCancel):
        cancel.attach(proc, group=True)
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise StemsCancelled("Separation cancelled")
            time.sleep(0.1)
        if proc.returncode != 0:
            err = (proc.stderr.read().decode("utf-8", errors="replace").strip().splitlines() or ["ffmpeg failed"])[-1]
            raise StemsError(f"Could not decode input audio: {err}")
    finally:
        if isinstance(cancel, StemsCancel) and not cancel.is_set():
            cancel.detach(proc)
        if proc.poll() is None:
            proc.kill()


def _sum_instrumental(stems_map, dest_path):
    """Create instrumental.wav by summing drums + bass + other."""
    parts = [stems_map[k] for k in ("drums", "bass", "other") if k in stems_map and Path(stems_map[k]).is_file()]
    if not parts:
        return None
    acc = None
    sr = 44100
    for p in parts:
        x, s, _ = dsp._decode(p)
        sr = s
        x = dsp._as_2d(x).astype(np.float64)
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        if acc is None:
            acc = x
        else:
            n = max(len(acc), len(x))
            if len(acc) < n:
                acc = np.pad(acc, ((0, n - len(acc)), (0, 0)))
            if len(x) < n:
                x = np.pad(x, ((0, n - len(x)), (0, 0)))
            acc = acc + x
    if acc is None:
        return None
    peak = float(np.abs(acc).max())
    if peak > 0.99:
        acc = acc * (0.99 / peak)
    return dsp._encode(dest_path, acc, sr)


def _separate_audio_once(
    input_path,
    out_dir,
    *,
    model=DEFAULT_MODEL,
    quality=DEFAULT_QUALITY,
    preset="all",
    dereverb=False,
    cancel=None,
    on_progress=None,
    ollama_url=None,
    comfy_url=None,
    device="",
):
    """Run Stem Fission separation in a subprocess worker and return rich stem metadata."""
    ok, msg = runtime_status()
    if not ok:
        raise StemsError(msg)
    if model not in MODELS:
        model = DEFAULT_MODEL
    if quality not in dict(QUALITIES):
        quality = DEFAULT_QUALITY
    if not model_ready(model, dereverb=dereverb):
        raise StemsError(f"Model {model} weights are not downloaded yet.")

    if cancel is not None and cancel.is_set():
        raise StemsCancelled("Separation cancelled")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    temp_wav = out_dir / ".input_tmp.wav"

    def prog(frac, stage):
        if on_progress:
            try:
                on_progress(float(frac), str(stage))
            except Exception:
                pass

    try:
        prog(0.03, "Extracting audio track…")
        _prepare_wav(input_path, temp_wav, cancel=cancel)

        need_gb = 7.0 if (MODELS[model].get("needs_free_vram") or dereverb) else 4.5
        free_gb = None
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                text=True, timeout=3,
            ).strip().splitlines()
            if out:
                free_gb = float(out[0].strip()) / 1024.0
        except Exception:
            pass
        if device != "cpu" and (MODELS[model].get("needs_free_vram") or dereverb or (free_gb is not None and free_gb < need_gb)):
            prog(0.06, "Freeing GPU VRAM (Ollama & ComfyUI)...")
            free_vram(ollama_url=ollama_url, comfy_url=comfy_url)
            # Unloading is asynchronous, especially in ComfyUI. Wait briefly for VRAM to return.
            # A laptop GPU may never report 7 GB free; only wait when memory is clearly insufficient.
            wait_gb = 5.8 if model != "v1-Small" or dereverb else 3.5
            if free_gb is not None and free_gb < wait_gb:
                _wait_for_vram(wait_gb, cancel)

        req_stems = preset_to_stems(preset)
        py = find_worker_python()
        cmd = [
            py, str(WORKER_SCRIPT),
            "--input", str(temp_wav),
            "--output-dir", str(out_dir),
            "--model", model,
            "--quality", quality,
            "--stems", ",".join(req_stems),
            "--weights-dir", str(MODELS_DIR),
        ]
        if dereverb and "vocals" in req_stems:
            cmd.append("--dereverb")
        if device:
            cmd.extend(["--device", device])

        if cancel is not None and cancel.is_set():
            raise StemsCancelled("Separation cancelled")
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1, start_new_session=True,
            )
        except Exception as exc:
            raise StemsError(f"Could not start Stem Fission worker: {exc or exc.__class__.__name__}") from exc
        if isinstance(cancel, StemsCancel):
            cancel.attach(proc, group=True)

        done_payload = None
        err_payload = None
        stderr_chunks = collections.deque(maxlen=200)
        stderr_reader = None
        if isinstance(proc, _POPEN_TYPE):
            def _drain_stderr():
                try:
                    for chunk in iter(lambda: proc.stderr.readline(), ""):
                        stderr_chunks.append(chunk[-4000:])
                except Exception:
                    pass
            stderr_reader = threading.Thread(target=_drain_stderr, daemon=True)
            stderr_reader.start()

        def _kill_proc():
            if proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except Exception:
                        proc.kill()

        # Monitor cancellation in a small watcher thread so blocking readline unblocks immediately
        stop_watch = threading.Event()
        def _watch_cancel():
            while not stop_watch.is_set():
                if cancel is not None and cancel.is_set():
                    _kill_proc()
                    return
                stop_watch.wait(0.1)

        watcher = threading.Thread(target=_watch_cancel, daemon=True)
        watcher.start()

        try:
            for line in proc.stdout:
                if cancel is not None and cancel.is_set():
                    _kill_proc()
                    raise StemsCancelled("Separation cancelled")
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(ev, dict):
                    continue
                typ = ev.get("type")
                if typ == "progress":
                    prog(ev.get("frac", 0.5), ev.get("stage", "Separating…"))
                elif typ == "done":
                    done_payload = ev
                elif typ == "error":
                    err_payload = ev
            proc.wait()
        except Exception:
            if proc.poll() is None:
                _kill_proc()
            raise
        finally:
            stop_watch.set()
            watcher.join(timeout=1)
            if stderr_reader is not None:
                stderr_reader.join(timeout=1)
            if isinstance(cancel, StemsCancel) and not cancel.is_set():
                cancel.detach(proc)

        if cancel is not None and cancel.is_set():
            raise StemsCancelled("Separation cancelled")

        stderr_text = "".join(stderr_chunks)
        if err_payload:
            message = str(err_payload.get("error") or "Separation failed")
            if err_payload.get("oom") or _is_oom(message):
                raise StemsOOM(f"GPU ran out of memory during {model} separation. Close other GPU apps and retry.")
            if err_payload.get("cancelled"):
                # The user did not cancel this job: the worker received an external termination signal.
                raise StemsError("The Stem Fission worker was terminated unexpectedly. Please retry.")
            raise StemsError(message)
        if proc.returncode != 0 or not done_payload:
            stderr_text = "".join(stderr_chunks) if stderr_reader is not None else (proc.stderr.read() or "")
            stderr_tail = stderr_text.strip().splitlines()
            tail = stderr_tail[-1] if stderr_tail else f"worker exited with code {proc.returncode}"
            if _is_oom(stderr_text):
                raise StemsOOM(f"GPU ran out of memory during {model} separation. Close other GPU apps and retry.")
            if isinstance(proc.returncode, int) and proc.returncode < 0:
                sig = -proc.returncode
                try:
                    name = signal.Signals(sig).name
                except ValueError:
                    name = f"signal {sig}"
                if sig == signal.SIGKILL:
                    raise StemsError("The Stem Fission worker was killed (SIGKILL), possibly because the system "
                                     "ran out of memory. Close other applications and retry.")
                raise StemsError(f"The Stem Fission worker crashed or was terminated unexpectedly ({name}). "
                                 f"Please retry." + (f" Details: {stderr_tail[-1]}" if stderr_tail else ""))
            raise StemsError(f"Stem separation failed: {tail}")

        raw_stems = done_payload.get("stems") or {}
        if not isinstance(raw_stems, dict) or not raw_stems:
            raise StemsError("Stem Fission worker finished without producing any stems.")
        for name, path in raw_stems.items():
            if not path or not Path(path).is_file() or Path(path).stat().st_size == 0:
                raise StemsError(f"Stem Fission worker did not produce a usable file for {name}.")
        if preset == "vocals_inst":
            inst_path = _sum_instrumental(raw_stems, out_dir / "instrumental.wav")
            for k in ("drums", "bass", "other"):
                p = raw_stems.pop(k, None)
                if p and Path(p).is_file():
                    try:
                        Path(p).unlink()
                    except OSError:
                        pass
            if inst_path:
                raw_stems["other"] = inst_path

        if cancel is not None and cancel.is_set():
            raise StemsCancelled("Separation cancelled")
        prog(0.95, "Analyzing separated stems…")
        stems_list = []
        order = [s for s in STEM_ORDER if s in raw_stems] + [s for s in raw_stems if s not in STEM_ORDER]
        for name in order:
            p = raw_stems[name]
            peaks, lufs, peak_db, dur = compute_peaks(p)
            meta = STEM_META.get(name, {"label": name.title(), "color": "#C62E3A"})
            label = "Instrumental" if (preset == "vocals_inst" and name == "other") else meta["label"]
            stems_list.append({
                "name": name,
                "label": label,
                "color": meta["color"],
                "path": str(p),
                "peaks": peaks,
                "lufs": lufs,
                "peak_db": peak_db,
                "duration": dur,
                "gain_db": 0.0,
                "pan": 0.0,
                "mute": False,
                "solo": False,
            })

        if cancel is not None and cancel.is_set():
            raise StemsCancelled("Separation cancelled")
        return {
            "out_dir": str(out_dir),
            "model": model,
            "quality": quality,
            "dereverb": bool(dereverb),
            "elapsed_s": done_payload.get("elapsed_s", 0.0),
            "vram_peak_mb": done_payload.get("vram_peak_mb", 0.0),
            "device": done_payload.get("device", ""),
            "stems": stems_list,
        }
    except StemsCancelled:
        # Clean up partial output directory on cancel so no leftovers remain
        try:
            shutil.rmtree(out_dir, ignore_errors=True)
        except Exception:
            pass
        raise
    finally:
        if temp_wav.exists():
            try:
                temp_wav.unlink()
            except OSError:
                pass


def _is_oom(message):
    lowered = str(message or "").lower()
    return any(k in lowered for k in ("out of memory", "out of vram", "would exceed allowed memory",
                                      "cublas_status_alloc_failed", "cudnn_status_alloc_failed"))


def _wait_for_vram(need_gb, cancel=None, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cancel is not None and cancel.is_set():
            raise StemsCancelled("Separation cancelled")
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                text=True, timeout=3,
            ).strip().splitlines()
            if not out or float(out[0].strip()) / 1024.0 >= need_gb:
                return
        except Exception:
            return
        if cancel is not None:
            if cancel.wait(0.5):
                raise StemsCancelled("Separation cancelled")
        else:
            time.sleep(0.5)


def separate_audio(
    input_path,
    out_dir,
    *,
    model=DEFAULT_MODEL,
    quality=DEFAULT_QUALITY,
    preset="all",
    dereverb=False,
    cancel=None,
    on_progress=None,
    ollama_url=None,
    comfy_url=None,
):
    """Separate audio, recovering from GPU memory errors without losing the selected model unnecessarily."""
    started = time.monotonic()
    selected = model if model in MODELS else DEFAULT_MODEL
    attempts = [(selected, quality, "")]
    oom_count = 0
    common = dict(preset=preset, dereverb=dereverb, cancel=cancel,
                  ollama_url=ollama_url, comfy_url=comfy_url)
    notice = ""

    while attempts:
        current, current_quality, device = attempts.pop(0)

        def progress(frac, stage, _notice=notice):
            if on_progress:
                on_progress(frac, f"{stage} — {_notice}" if _notice else stage)

        try:
            args = dict(common)
            if device:
                args["device"] = device
            res = _separate_audio_once(
                input_path, out_dir, model=current, quality=current_quality,
                on_progress=progress if on_progress else None, **args)
        except StemsOOM as exc:
            if cancel is not None and cancel.is_set():
                shutil.rmtree(out_dir, ignore_errors=True)
                raise StemsCancelled("Separation cancelled") from exc
            oom_count += 1
            # Remove only files written by this separation attempt.
            for name in ("vocals", "drums", "bass", "other", "instrumental", "vocals_reverb"):
                try:
                    (Path(out_dir) / f"{name}.wav").unlink(missing_ok=True)
                except OSError:
                    pass
            if device == "cpu":
                raise StemsError(f"{exc} CPU fallback also failed.") from exc
            if oom_count == 1:
                notice = f"GPU memory was exhausted; retrying {selected} after freeing GPU memory."
                attempts = [(selected, quality, "")]
            elif current != "v1-Small" and model_ready("v1-Small", dereverb=dereverb):
                notice = f"{selected} ran out of GPU memory; using v1-Small instead."
                attempts = [("v1-Small", "medium", "")]
            elif current != "v1-Small" or model_ready("v1-Small"):
                cpu_model = "v1-Small" if model_ready("v1-Small") else current
                cpu_dereverb = bool(dereverb and model_ready(cpu_model, dereverb=True))
                if dereverb and not cpu_dereverb:
                    common["dereverb"] = False
                notice = (f"{selected} ran out of GPU memory; continuing on the CPU with {cpu_model}. "
                          "This is slower.")
                if dereverb and not cpu_dereverb:
                    notice += " Vocal reverb removal was skipped because its fallback model is unavailable."
                attempts = [(cpu_model, "medium", "cpu")]
            else:
                notice = f"{selected} ran out of GPU memory; continuing on the CPU. This is slower."
                attempts = [(current, "medium", "cpu")]
            if on_progress:
                try:
                    on_progress(0.03, notice)
                except Exception:
                    pass
            continue

        if notice:
            res = dict(res)
            if device:
                final_notice = notice
            elif current != selected:
                final_notice = f"{selected} ran out of GPU memory, so these stems were created with {current}."
            else:
                final_notice = f"GPU memory ran out during the first attempt. Retrying {selected} completed successfully."
            res["notice"] = final_notice
            res["elapsed_s"] = round(time.monotonic() - started, 2)
        return res
    raise StemsError("Stem separation failed.")


# ------------------------------------------------------------------ AI Mix Plan
def strip_thinking(text):
    """Strip <think>...</think> or reasoning blocks from LLM responses."""
    if not text:
        return ""
    s = re.sub(r"<think>.*?</think>", "", str(text), flags=re.S | re.I)
    s = re.sub(r"<thought>.*?</thought>", "", s, flags=re.S | re.I)
    return s.strip()


def extract_json_object(text):
    """Extract the first valid JSON object from an LLM response."""
    s = strip_thinking(text)
    # Strip markdown fences if present
    m = re.search(r"```(?:json)?s*({.*?})s*```", s, flags=re.S | re.I)
    if m:
        s = m.group(1)
    else:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end > start:
            s = s[start:end + 1]
    return json.loads(s)


def _clamp(val, lo, hi, default):
    try:
        v = float(val)
        if not math.isfinite(v):
            return default
        return round(max(lo, min(hi, v)), 3)
    except (TypeError, ValueError):
        return default


def validate_mix_plan(raw_plan, stem_names):
    """Validate and clamp a mix plan dict to safe DSP bounds."""
    if not isinstance(raw_plan, dict):
        raw_plan = {}
    raw_stems = raw_plan.get("stems") if isinstance(raw_plan.get("stems"), dict) else {}
    raw_master = raw_plan.get("master") if isinstance(raw_plan.get("master"), dict) else {}

    validated_stems = {}
    for name in stem_names:
        s = raw_stems.get(name) if isinstance(raw_stems.get(name), dict) else {}
        eq_raw = s.get("eq") if isinstance(s.get("eq"), dict) else {}
        comp_raw = s.get("comp") if isinstance(s.get("comp"), dict) else {}
        validated_stems[name] = {
            "gain_db": _clamp(s.get("gain_db"), -24.0, 12.0, 0.0),
            "pan": _clamp(s.get("pan"), -1.0, 1.0, 0.0),
            "mute": bool(s.get("mute", False)),
            "solo": bool(s.get("solo", False)),
            "eq": {
                "low_db": _clamp(eq_raw.get("low_db"), -12.0, 12.0, 0.0),
                "mid_db": _clamp(eq_raw.get("mid_db"), -12.0, 12.0, 0.0),
                "high_db": _clamp(eq_raw.get("high_db"), -12.0, 12.0, 0.0),
                "hp_hz": _clamp(eq_raw.get("hp_hz"), 0.0, 300.0, 0.0),
            },
            "comp": {
                "threshold_db": _clamp(comp_raw.get("threshold_db"), -36.0, 0.0, -16.0),
                "ratio": _clamp(comp_raw.get("ratio"), 1.0, 8.0, 1.0),
                "attack_ms": _clamp(comp_raw.get("attack_ms"), 2.0, 80.0, 15.0),
                "release_ms": _clamp(comp_raw.get("release_ms"), 30.0, 500.0, 150.0),
            },
            "reverb": _clamp(s.get("reverb"), 0.0, 0.65, 0.0),
        }

    master = {
        "target_lufs": _clamp(raw_master.get("target_lufs", raw_plan.get("target_lufs")), -24.0, -6.0, -14.0),
        "limiter_db": _clamp(raw_master.get("limiter_db", raw_plan.get("limiter_db")), -3.0, -0.1, -1.0),
    }
    summary = str(raw_plan.get("summary") or "Balanced local DSP mix").strip()[:240]
    return {"stems": validated_stems, "master": master, "summary": summary}


def _compact_stem_metrics(path):
    """Analyze one stem with audio_analysis and return compact dict for the LLM prompt."""
    try:
        _, sr, x = _decode_stem(path)
        if len(x) == 0:
            raise StemsError("empty audio")
        mono = x.mean(axis=1)
        rms = float(np.sqrt(np.mean(x ** 2)))
        peak = float(np.abs(x).max())
        return {
            "lufs": aa.r1(stem_loudness(x, sr), 1),
            "silent": stem_loudness(x, sr) is None,
            "peak_db": aa.r1(aa.db(peak), 1),
            "rms_db": aa.r1(aa.db(rms), 1),
            "crest_db": aa.r1(aa.db(peak) - aa.db(rms), 1) if rms > 0 else None,
            "loudness_range_lu": aa.r1(aa.loudness_range(x, sr), 1),
            "spectrum": aa.spectral(mono, sr),
        }
    except Exception:
        peaks, lufs, peak_db, dur = compute_peaks(path)
        return {"lufs": lufs, "peak_db": peak_db, "duration_s": dur}


def generate_ai_mix_plan(
    stems_map,
    *,
    model=DEFAULT_MIX_MODEL,
    ollama_url=None,
    instruction="",
    reference_path=None,
    cancel=None,
):
    """Analyze stems and ask local Ollama for a validated JSON mix plan."""
    metrics = {}
    for name, path in stems_map.items():
        if cancel is not None and cancel.is_set():
            raise StemsCancelled("AI mix cancelled")
        metrics[name] = _compact_stem_metrics(path)

    ref_metrics = _compact_stem_metrics(reference_path) if reference_path and Path(reference_path).is_file() else None

    sys_prompt = """You are a professional audio mixing engineer. Given per-stem audio measurements and an optional mixing instruction, output ONLY a single valid JSON object (no markdown, no explanation outside JSON) with this exact schema:
{
  "summary": "short 1-sentence description of the mix",
  "stems": {
    "<stem_name>": {
      "gain_db": number (-24 to +12),
      "pan": number (-1.0 left to +1.0 right; keep bass & kick/drums near 0.0),
      "mute": false,
      "eq": {"low_db": -12..12, "mid_db": -12..12, "high_db": -12..12, "hp_hz": 0..300},
      "comp": {"threshold_db": -36..0, "ratio": 1.0..8.0, "attack_ms": 2..80, "release_ms": 30..500},
      "reverb": number (0.0 to 0.65)
    }
  },
  "master": {"target_lufs": -24..-6, "limiter_db": -3.0..-0.1}
}
Make musical, tasteful decisions (e.g. high-pass vocals around 80-100 Hz, keep bass centered, give vocals clarity and gentle compression, avoid extreme boosts unless requested)."""

    user_payload = {
        "stems_analysis": metrics,
        "instruction": (instruction or "Clean, balanced modern stereo mix with clear vocals and tight low end").strip(),
    }
    if ref_metrics:
        user_payload["reference_track_analysis"] = ref_metrics

    ollama = (ollama_url or OLLAMA_URL).rstrip("/")
    body = json.dumps({
        "model": model or DEFAULT_MIX_MODEL,
        "stream": False,
        "think": False,
        "format": "json",
        "options": {"temperature": 0.3, "num_predict": 1200},
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{ollama}/api/chat", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        raise StemsError(f"Ollama AI mix request failed ({model}): {exc}")

    content = ((data.get("message") or {}).get("content")) or data.get("response") or ""
    try:
        raw = extract_json_object(content)
    except Exception as exc:
        raise StemsError(f"AI mix model returned invalid JSON: {exc}")

    plan = validate_mix_plan(raw, list(stems_map.keys()))
    plan["model"] = model or DEFAULT_MIX_MODEL
    plan["instruction"] = instruction or ""
    return plan


# ------------------------------------------------------------------ Local DSP Mixer
def _rbj_peaking(freq, sr, gain_db, q=1.0):
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * np.pi * freq / sr
    cosw, sinw = np.cos(w0), np.sin(w0)
    alpha = sinw / (2.0 * max(0.1, q))
    b0 = 1.0 + alpha * A
    b1 = -2.0 * cosw
    b2 = 1.0 - alpha * A
    a0 = 1.0 + alpha / A
    a1 = -2.0 * cosw
    a2 = 1.0 - alpha / A
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]])


def _apply_stem_dsp(x, sr, cfg):
    """Apply EQ, gentle compression, reverb send, gain and constant-power pan to one stereo stem."""
    from scipy.signal import butter, sosfiltfilt

    y = dsp._as_2d(x).astype(np.float64, copy=True)
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    elif y.shape[1] > 2:
        y = y[:, :2]

    # 1. EQ (HPF + low/high shelves via dsp_executor + mid peaking)
    eq = cfg.get("eq") or {}
    hp_hz = float(eq.get("hp_hz") or 0.0)
    if hp_hz >= 20.0 and hp_hz < sr * 0.45 and len(y) > 32:
        sos = butter(2, hp_hz / (sr * 0.5), btype="highpass", output="sos")
        y = sosfiltfilt(sos, y, axis=0)

    low_db = float(eq.get("low_db") or 0.0)
    high_db = float(eq.get("high_db") or 0.0)
    if (abs(low_db) > 0.05 or abs(high_db) > 0.05) and len(y) > 32:
        y = dsp._shelf_filter(y, sr, bass_db=low_db, treble_db=high_db, gain_db=0.0)

    mid_db = float(eq.get("mid_db") or 0.0)
    if abs(mid_db) > 0.05 and len(y) > 32:
        y = sosfiltfilt(_rbj_peaking(1000.0, sr, mid_db, q=0.9), y, axis=0)

    # 2. Gentle RMS envelope compressor
    comp = cfg.get("comp") or {}
    ratio = float(comp.get("ratio") or 1.0)
    if ratio > 1.05 and len(y) > 64:
        thresh_db = float(comp.get("threshold_db", -16.0))
        att_ms = float(comp.get("attack_ms", 15.0))
        rel_ms = float(comp.get("release_ms", 150.0))
        # Block-based envelope (4 ms hop) for fast pure-numpy execution
        hop = max(16, int(sr * 0.004))
        n_blocks = (len(y) + hop - 1) // hop
        pad_n = n_blocks * hop - len(y)
        mono = np.mean(np.abs(y), axis=1)
        if pad_n:
            mono = np.pad(mono, (0, pad_n))
        blk = mono.reshape(n_blocks, hop).max(axis=1)
        a_att = math.exp(-hop / max(1.0, sr * att_ms / 1000.0))
        a_rel = math.exp(-hop / max(1.0, sr * rel_ms / 1000.0))
        env = np.empty(n_blocks, dtype=np.float64)
        cur = 0.0
        for i, v in enumerate(blk):
            a = a_att if v > cur else a_rel
            cur = a * cur + (1.0 - a) * v
            env[i] = cur
        env_db = 20.0 * np.log10(np.maximum(env, 1e-9))
        over = np.maximum(0.0, env_db - thresh_db)
        gr_db = -over * (1.0 - 1.0 / ratio)
        gr_lin = 10.0 ** (gr_db / 20.0)
        gr_full = np.repeat(gr_lin, hop)[:len(y)]
        y *= gr_full[:, None]

    # 3. Lightweight stereo feedback-free algorithmic reverb send
    reverb = float(cfg.get("reverb") or 0.0)
    if reverb > 0.01 and len(y) > 256:
        wet = np.zeros_like(y)
        # Multi-tap early + diffuse stereo reflections
        taps_l = ((0.023, 0.35), (0.041, 0.28), (0.067, 0.22), (0.103, 0.16), (0.151, 0.11), (0.211, 0.07))
        taps_r = ((0.029, 0.35), (0.047, 0.28), (0.073, 0.22), (0.113, 0.16), (0.163, 0.11), (0.227, 0.07))
        for d_s, g in taps_l:
            d = int(d_s * sr)
            if 0 < d < len(y):
                wet[d:, 0] += y[:-d, 0] * g
        for d_s, g in taps_r:
            d = int(d_s * sr)
            if 0 < d < len(y):
                wet[d:, 1] += y[:-d, 1] * g
        y = y + wet * (reverb * 0.65)

    # 4. Gain (dB) + constant-power stereo pan
    gain_lin = 10.0 ** (float(cfg.get("gain_db") or 0.0) / 20.0)
    pan = max(-1.0, min(1.0, float(cfg.get("pan") or 0.0)))
    angle = (pan + 1.0) * (math.pi / 4.0)  # 0..pi/2
    l_gain = math.cos(angle) * math.sqrt(2.0) * gain_lin
    r_gain = math.sin(angle) * math.sqrt(2.0) * gain_lin
    y[:, 0] *= l_gain
    y[:, 1] *= r_gain
    return y


def render_mix(stems_map, plan, output_path, fmt="wav", normalize_master=True):
    """Mix stems according to a validated plan and encode to WAV/FLAC/MP3."""
    if not stems_map:
        raise StemsError("No stems available to mix")
    validated = validate_mix_plan(plan, list(stems_map.keys()))
    stems_cfg = validated["stems"]
    any_solo = any(cfg.get("solo") for cfg in stems_cfg.values())

    bus = None
    sr = 44100
    active_count = 0

    for name, path in stems_map.items():
        cfg = stems_cfg.get(name, {})
        if cfg.get("mute"):
            continue
        if any_solo and not cfg.get("solo"):
            continue
        if not path or not Path(path).is_file():
            continue
        x, s, _ = dsp._decode(path)
        sr = s
        proc = _apply_stem_dsp(x, sr, cfg)
        active_count += 1
        if bus is None:
            bus = proc
        else:
            n = max(len(bus), len(proc))
            if len(bus) < n:
                bus = np.pad(bus, ((0, n - len(bus)), (0, 0)))
            if len(proc) < n:
                proc = np.pad(proc, ((0, n - len(proc)), (0, 0)))
            bus = bus + proc

    if bus is None or active_count == 0:
        raise StemsError("All stems are muted; unmute at least one stem to export a mix.")

    master = validated["master"]
    if normalize_master:
        bus = dsp._loudness_normalize(bus, sr, lufs=master["target_lufs"])

    # Soft-clip / true-peak limiter at limiter_db
    ceil = 10.0 ** (float(master["limiter_db"]) / 20.0)
    peak = float(np.abs(bus).max())
    if peak > ceil:
        # Soft saturation above ceiling, then strict peak clamp
        bus = np.tanh(bus / ceil) * ceil
        new_peak = float(np.abs(bus).max())
        if new_peak > ceil:
            bus *= ceil / new_peak

    out = Path(output_path)
    ext = f".{fmt.lstrip('.').lower()}" if fmt else (out.suffix or ".wav")
    if out.suffix.lower() != ext:
        out = out.with_suffix(ext)
    saved = dsp._encode(out, bus, sr)
    lufs = aa.r1(aa.integrated_loudness(bus, sr), 1)
    peak_db = aa.r1(aa.db(float(np.abs(bus).max())), 1)
    return {
        "path": saved,
        "duration": round(len(bus) / sr, 2),
        "sample_rate": sr,
        "lufs": lufs,
        "peak_db": peak_db,
        "plan": validated,
    }


# ------------------------------------------------------------------ Local Preview Player
class StemPlayer:
    """Plays a single stem or a synced rough mix via ffplay, with clean stop/toggle."""

    def __init__(self, on_change=None):
        self._lock = threading.Lock()
        self._proc = None
        self._temp = None
        self._playing_key = ""   # e.g. "<uid>:<stem>" or "<uid>:__all__"
        self.on_change = on_change

    @property
    def playing_key(self):
        with self._lock:
            return self._playing_key

    def _emit(self):
        if self.on_change:
            try:
                self.on_change(self.playing_key)
            except Exception:
                pass

    def stop(self):
        with self._lock:
            proc = self._proc
            tmp = self._temp
            self._proc = None
            self._temp = None
            was = self._playing_key
            self._playing_key = ""
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if tmp and Path(tmp).is_file():
            try:
                Path(tmp).unlink()
            except OSError:
                pass
        if was:
            self._emit()

    def play(self, key, audio_path, cleanup_path=None):
        """Toggle playback for key: if already playing key, stop; else start audio_path."""
        if self.playing_key == key:
            self.stop()
            return False
        self.stop()
        if not shutil.which("ffplay"):
            raise StemsError("ffplay is not installed (install ffmpeg)")
        proc = subprocess.Popen(
            ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", str(audio_path)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        with self._lock:
            self._proc = proc
            self._temp = cleanup_path
            self._playing_key = key
        self._emit()

        def _wait():
            proc.wait()
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                    tmp = self._temp
                    self._temp = None
                    self._playing_key = ""
                else:
                    tmp = None
            if tmp and Path(tmp).is_file():
                try:
                    Path(tmp).unlink()
                except OSError:
                    pass
            self._emit()

        threading.Thread(target=_wait, daemon=True, name="stem-player-wait").start()
        return True
