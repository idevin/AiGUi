"""Local music generation and remixing for the Music skill.

- Model registry (ACE-Step 1.5 Turbo, ACE-Step v1 3.5B, Stable Audio Open 1.0) with the files each model needs.
- Resumable background downloader (HTTP Range, .part files, atomic rename, cancel), same pattern as video_gen.
- ComfyUI workflows: text-to-music and audio-to-audio remix (attached mp3 / wav / flac / ogg + prompt).
- Music-model prompt enhancer: turns a Russian or English request into English ACE-Step / Stable Audio tags.
- Fast ffmpeg / sox effects: slowed + reverb, nightcore, tempo, pitch, lo-fi / vinyl / radio, trim, fades, normalize.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import image_gen as ig
import model_download as md
import prompt_enhancer as pe

COMFY_URL = ig.DEFAULT_URL
COMFY_DIR = Path(os.environ.get("AIGUI_COMFY_DIR") or (Path.home() / "AIGUI" / "ComfyUI"))
MODELS_DIR = Path(os.environ.get("AIGUI_COMFY_MODELS") or (COMFY_DIR / "models"))
INPUT_DIR = Path(os.environ.get("AIGUI_COMFY_INPUT") or (COMFY_DIR / "input"))

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".aiff", ".aif", ".wma"}

HF = "https://huggingface.co"
ACE15 = f"{HF}/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/split_files"
ACE15_UNET = "acestep_v1.5_turbo.safetensors"
ACE15_TE = "qwen_0.6b_ace15.safetensors"
ACE15_VAE = "ace_1.5_vae.safetensors"
ACE1_CKPT = "ace_step_v1_3.5b.safetensors"
SAO_CKPT = "stable-audio-open-1.0.safetensors"
SAO_T5 = "t5-base.safetensors"

MODELS = {
    "ace15": {
        "id": "ace15",
        "label": "ACE-Step 1.5 Turbo (fast)",
        "family": "ace15",
        "modes": ("t2m", "remix"),
        "steps": 8,
        "max_seconds": 240,
        "files": [
            {"name": ACE15_UNET, "dir": "diffusion_models",
             "url": f"{ACE15}/diffusion_models/{ACE15_UNET}", "size": 4787825604},
            {"name": ACE15_TE, "dir": "text_encoders",
             "url": f"{ACE15}/text_encoders/{ACE15_TE}", "size": 1191588248},
            {"name": ACE15_VAE, "dir": "vae",
             "url": f"{ACE15}/vae/{ACE15_VAE}", "size": 337431732},
        ],
    },
    "ace1": {
        "id": "ace1",
        "label": "ACE-Step v1 3.5B (songs with vocals)",
        "family": "ace1",
        "modes": ("t2m", "remix"),
        "steps": 50,
        "max_seconds": 240,
        "files": [
            {"name": ACE1_CKPT, "dir": "checkpoints",
             "url": f"{HF}/Comfy-Org/ACE-Step_ComfyUI_repackaged/resolve/main/all_in_one/{ACE1_CKPT}",
             "size": 7699743341},
        ],
    },
    "sao": {
        "id": "sao",
        "label": "Stable Audio Open 1.0 (instrumental, up to 47 s)",
        "family": "sao",
        "modes": ("t2m", "remix"),
        "steps": 50,
        "max_seconds": 47,
        "files": [
            {"name": SAO_CKPT, "dir": "checkpoints",
             "url": f"{HF}/Comfy-Org/stable-audio-open-1.0_repackaged/resolve/main/{SAO_CKPT}", "size": 4853889016},
            {"name": SAO_T5, "dir": "text_encoders",
             "url": f"{HF}/ComfyUI-Wiki/t5-base/resolve/main/{SAO_T5}", "size": 891646390},
        ],
    },
}
DEFAULT_MODEL = "ace15"

STYLES = {
    "default": {"label": "Default", "prompt": ""},
    "synthwave": {"label": "Synthwave",
                  "prompt": "synthwave, retrowave, 80s analog synthesizers, gated reverb drums, pulsing synth bass, neon nostalgia"},
    "dnb": {"label": "Drum & Bass",
            "prompt": "drum and bass, fast breakbeats, 174 bpm, deep reese bass, energetic"},
    "lofi": {"label": "Lo-Fi",
             "prompt": "lo-fi hip hop, mellow jazzy chords, dusty vinyl crackle, relaxed boom bap drums, warm"},
    "chiptune": {"label": "8-Bit Chiptune",
                 "prompt": "8-bit chiptune, retro video game music, square wave lead, triangle bass, noise channel drums"},
    "rock": {"label": "Rock",
             "prompt": "rock, distorted electric guitars, live drum kit, punchy bass guitar, energetic"},
    "acoustic": {"label": "Acoustic",
                 "prompt": "acoustic, fingerpicked acoustic guitar, warm natural sound, soft percussion, intimate"},
    "cinematic": {"label": "Cinematic",
                  "prompt": "cinematic orchestral, epic strings, brass swells, big percussion, dramatic atmosphere"},
}

STRENGTHS = (("0.35", "Subtle (0.35)"), ("0.55", "Medium (0.55)"), ("0.75", "Strong (0.75)"), ("0.90", "Full (0.90)"))
DURATIONS = ("15", "30", "45")
FORMATS = ("mp3", "wav")


class MusicError(RuntimeError):
    pass


class MusicCancelled(MusicError):
    pass


def model_info(model_id):
    return MODELS.get(model_id) or MODELS[DEFAULT_MODEL]


def model_size(model_id):
    return sum(f["size"] for f in model_info(model_id)["files"])


# ------------------------------------------------------------------ files / downloads

def file_path(f):
    return MODELS_DIR / f["dir"] / f["name"]


def file_present(f):
    p = file_path(f)
    try:
        return p.is_file() and p.stat().st_size > 0
    except OSError:
        return False


def missing_files(model_id):
    return [f for f in model_info(model_id)["files"] if not file_present(f)]


def model_ready(model_id):
    return not missing_files(model_id)


def fmt_mb(n):
    n = float(n or 0)
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.2f} GB"
    return f"{n / 1024 ** 2:.0f} MB"


class Downloader:
    """Downloads the files of one model in a background thread, resuming .part files."""

    def __init__(self, on_change=None, chunk=1024 * 1024):
        self.on_change = on_change
        self.chunk = chunk
        self._lock = threading.Lock()
        self._thread = None
        self._cancel = threading.Event()
        self.model_id = ""
        self.state = "idle"      # idle | downloading | waiting_network | done | cancelled | error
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
            return {"model": model_id or self.model_id, "state": state or self.state, "file": self.file,
                    "done": self.done_bytes, "total": self.total_bytes, "percent": pct,
                    "error": self.error, "running": self.running}

    def _emit(self, force=False, model_id=None, state=None):
        now = time.monotonic()
        if self.on_change and (force or now - self._last_emit > 0.25):
            self._last_emit = now
            try:
                self.on_change(self.snapshot(model_id, state))
            except Exception:
                pass

    def start(self, model_id):
        if self.running:
            if self.model_id == model_id and not self._cancel.is_set():
                return False
            self.cancel()
            self._thread.join(timeout=10)
        missing = missing_files(model_id)
        with self._lock:
            self.model_id = model_id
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
        self._thread = threading.Thread(target=self._run, args=(model_id, missing, self._cancel),
                                        daemon=True, name=f"music-download-{model_id}")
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
                    raise MusicCancelled()
                with self._lock:
                    self.file = f["name"]
                finished += self._download_one(f, finished, cancel)
            with self._lock:
                self.state = "done"
                self.done_bytes = self.total_bytes
        except MusicCancelled:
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
            self._emit(True, model_id, "error")
            return
        self._emit(True, model_id, "done")

    def _download_one(self, f, finished_before, cancel):
        """Download one file, resuming its .part. Network drops keep the .part and wait/retry forever."""
        dest = file_path(f)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        attempt = 0
        while True:
            if cancel.is_set():
                raise MusicCancelled()
            have = part.stat().st_size if part.exists() else 0
            progressed = False
            try:
                got, _progressed = self._fetch_once(f, part, have, finished_before, cancel)
            except MusicCancelled:
                raise
            except urllib.error.HTTPError as e:
                if e.code == 416 and have:  # already complete?
                    part.replace(dest)
                    return have
                if not md.is_transient_http(e.code):
                    raise MusicError(f"Download failed for {f['name']}: HTTP {e.code}") from e
                progressed = False
            except Exception as e:
                if md.is_disk_error(e) or not md.is_network_error(e):
                    raise
                progressed = False
            else:
                part.replace(dest)
                self._set_state("downloading")
                return got
            # Transient problem: keep the .part file, show "Waiting for network…" and retry.
            now_have = part.stat().st_size if part.exists() else 0
            progressed = now_have > have
            if progressed:
                attempt = 0  # bytes flowed since the last wait: start the backoff over
            with self._lock:
                self.state = md.WAITING_STATE
            self._emit(True)
            delay = md.backoff_delay(attempt)
            attempt += 1
            if md.wait_cancelable(cancel, delay):
                raise MusicCancelled()

    def _set_state(self, state):
        with self._lock:
            if self.state != state and self.state not in ("cancelled", "error", "done"):
                self.state = state

    def _fetch_once(self, f, part, have, finished_before, cancel):
        """One HTTP attempt. Returns (bytes of this file, progressed). Raises on errors."""
        headers = {"User-Agent": "AiGUi-music-skill"}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(f["url"], headers=headers)
        resp = urllib.request.urlopen(req, timeout=md.READ_TIMEOUT)
        progressed = False
        with resp:
            status = getattr(resp, "status", 200)
            if have and status != 206:
                have = 0  # server ignored Range: start over
            mode = "ab" if have else "wb"
            length = resp.headers.get("Content-Length")
            total_file = (have + int(length)) if length and length.isdigit() else int(f["size"])
            with self._lock:
                if total_file and self.total_bytes:
                    self.total_bytes += total_file - int(f["size"])
                if self.state == md.WAITING_STATE:
                    self.state = "downloading"
            got = have
            with open(part, mode) as out:
                while True:
                    if cancel.is_set():
                        out.flush()
                        raise MusicCancelled()
                    # read1: return bytes that already arrived, so a timeout keeps them in the .part
                    buf = resp.read1(self.chunk) if hasattr(resp, "read1") else resp.read(self.chunk)
                    if not buf:
                        break
                    out.write(buf)
                    got += len(buf)
                    progressed = True
                    with self._lock:
                        self.done_bytes = finished_before + got
                        if self.state == md.WAITING_STATE:
                            self.state = "downloading"
                    self._emit()
                out.flush()
        if total_file and got < total_file:
            raise md.TransientDownloadError(
                f"Download of {f['name']} ended early ({fmt_mb(got)} of {fmt_mb(total_file)})")
        return got, progressed


# ------------------------------------------------------------------ prompts

def style_tags(style):
    return (STYLES.get(style) or STYLES["default"])["prompt"]


def style_prompt(prompt, style):
    prompt = (prompt or "").strip().rstrip(",. ")
    s = style_tags(style)
    if not s:
        return prompt
    return f"{prompt}, {s}" if prompt else s


# ------------------------------------------------------------------ workflows

def _save_node(audio_node, fmt, prefix):
    if fmt == "mp3":
        return {"class_type": "SaveAudioMP3",
                "inputs": {"audio": [audio_node, 0], "filename_prefix": prefix, "quality": "320k"}}
    # SaveAudio writes FLAC; the result is converted to WAV afterwards.
    return {"class_type": "SaveAudio", "inputs": {"audio": [audio_node, 0], "filename_prefix": prefix}}


def ace15_workflow(tags, lyrics, seconds, seed, fmt="mp3", audio_name="", denoise=0.55, language="en",
                   bpm=120, prefix="aigui_music/ace15"):
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": ACE15_UNET, "weight_dtype": "default"}},
        # ComfyUI loads a single qwen_0.6b file as the Anima encoder, which returns no ACE-Step
        # lyric embeddings, and KSampler then fails with "'NoneType' object has no attribute 'shape'".
        # The dual loader with type "ace" builds the ACE-Step 1.5 encoder (0.6b alone is supported).
        "2": {"class_type": "DualCLIPLoader",
              "inputs": {"clip_name1": ACE15_TE, "clip_name2": ACE15_TE, "type": "ace", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": ACE15_VAE}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
        "5": {"class_type": "TextEncodeAceStepAudio1.5",
              "inputs": {"clip": ["2", 0], "tags": tags, "lyrics": lyrics or "", "seed": int(seed),
                         "bpm": int(bpm), "duration": float(seconds), "timesignature": "4",
                         "language": language or "en", "keyscale": "C major",
                         # Audio codes need the separate ACE-Step 1.5 LM (qwen 1.7b/4b), which is
                         # not installed; without it the encoder fails with
                         # "'NoneType' object has no attribute 'device'".
                         "generate_audio_codes": False,
                         # Required by ComfyUI 0.46.0 (TextEncodeAceStepAudio1.5); node defaults.
                         "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9, "top_k": 0, "min_p": 0.0}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
    }
    if audio_name:
        wf["7"] = {"class_type": "LoadAudio", "inputs": {"audio": audio_name}}
        wf["8"] = {"class_type": "VAEEncodeAudio", "inputs": {"audio": ["7", 0], "vae": ["3", 0]}}
    else:
        wf["8"] = {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": float(seconds), "batch_size": 1}}
    wf["9"] = {"class_type": "KSampler",
               "inputs": {"model": ["4", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["8", 0],
                          "seed": int(seed), "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
                          "denoise": float(denoise) if audio_name else 1.0}}
    wf["10"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}}
    wf["11"] = _save_node("10", fmt, prefix)
    return wf


def ace1_workflow(tags, lyrics, seconds, seed, fmt="mp3", audio_name="", denoise=0.55,
                  prefix="aigui_music/ace1"):
    wf = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ACE1_CKPT}},
        "2": {"class_type": "TextEncodeAceStepAudio",
              "inputs": {"clip": ["1", 1], "tags": tags, "lyrics": lyrics or "", "lyrics_strength": 1.0}},
        "3": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}},
        "4": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 5.0}},
        "5": {"class_type": "LatentOperationTonemapReinhard", "inputs": {"multiplier": 1.0}},
        "6": {"class_type": "LatentApplyOperationCFG", "inputs": {"model": ["4", 0], "operation": ["5", 0]}},
    }
    if audio_name:
        wf["7"] = {"class_type": "LoadAudio", "inputs": {"audio": audio_name}}
        wf["8"] = {"class_type": "VAEEncodeAudio", "inputs": {"audio": ["7", 0], "vae": ["1", 2]}}
    else:
        wf["8"] = {"class_type": "EmptyAceStepLatentAudio", "inputs": {"seconds": float(seconds), "batch_size": 1}}
    wf["9"] = {"class_type": "KSampler",
               "inputs": {"model": ["6", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["8", 0],
                          "seed": int(seed), "steps": 50, "cfg": 5.0, "sampler_name": "euler", "scheduler": "simple",
                          "denoise": float(denoise) if audio_name else 1.0}}
    wf["10"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["9", 0], "vae": ["1", 2]}}
    wf["11"] = _save_node("10", fmt, prefix)
    return wf


def sao_workflow(tags, seconds, seed, fmt="mp3", audio_name="", denoise=0.55, prefix="aigui_music/sao"):
    seconds = min(float(seconds), 47.0)
    wf = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SAO_CKPT}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": SAO_T5, "type": "stable_audio", "device": "default"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": tags}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": ""}},
        "5": {"class_type": "ConditioningStableAudio",
              "inputs": {"positive": ["3", 0], "negative": ["4", 0], "seconds_start": 0.0, "seconds_total": seconds}},
    }
    if audio_name:
        wf["7"] = {"class_type": "LoadAudio", "inputs": {"audio": audio_name}}
        wf["8"] = {"class_type": "VAEEncodeAudio", "inputs": {"audio": ["7", 0], "vae": ["1", 2]}}
    else:
        wf["8"] = {"class_type": "EmptyLatentAudio", "inputs": {"seconds": seconds, "batch_size": 1}}
    wf["9"] = {"class_type": "KSampler",
               "inputs": {"model": ["1", 0], "positive": ["5", 0], "negative": ["5", 1], "latent_image": ["8", 0],
                          "seed": int(seed), "steps": 50, "cfg": 4.98, "sampler_name": "dpmpp_3m_sde_gpu",
                          "scheduler": "exponential", "denoise": float(denoise) if audio_name else 1.0}}
    wf["10"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["9", 0], "vae": ["1", 2]}}
    wf["11"] = _save_node("10", fmt, prefix)
    return wf


def build_workflow(model_id, tags, lyrics="", seconds=30, seed=0, fmt="mp3", audio_name="", denoise=0.55,
                   language="en", bpm=120):
    fam = model_info(model_id)["family"]
    if fam == "ace15":
        return ace15_workflow(tags, lyrics, seconds, seed, fmt, audio_name, denoise, language, bpm)
    if fam == "ace1":
        return ace1_workflow(tags, lyrics, seconds, seed, fmt, audio_name, denoise)
    return sao_workflow(tags, seconds, seed, fmt, audio_name, denoise)


def workflow_classes(wf):
    return sorted({n["class_type"] for n in wf.values()})


# ------------------------------------------------------------------ audio helpers

def probe_audio(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=sample_rate,channels",
                              "-select_streams", "a:0", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=30)
        d = json.loads(out.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        return {"duration": round(float((d.get("format") or {}).get("duration") or 0), 2),
                "sample_rate": int(st.get("sample_rate") or 0), "channels": int(st.get("channels") or 0)}
    except Exception:
        return {"duration": 0.0, "sample_rate": 0, "channels": 0}


def _run(args, cancel=None, timeout=1800):
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    t0 = time.time()
    while True:
        try:
            _, err = p.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                p.kill()
                p.communicate()
                raise MusicCancelled("cancelled")
            if time.time() - t0 > timeout:
                p.kill()
                p.communicate()
                raise MusicError(f"{args[0]} timed out")
    if p.returncode != 0:
        raise MusicError(f"{Path(args[0]).name} failed: {(err or '').strip()[-300:]}")
    return err


def stage_audio(path, max_seconds=240, cancel=None):
    """Convert the attached track to a stereo WAV in ComfyUI's input folder (LoadAudio reads it)."""
    src = Path(path)
    if not src.is_file():
        raise MusicError(f"Audio file not found: {src}")
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    name = f"aigui_music_{uuid.uuid4().hex[:8]}.wav"
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-t", f"{float(max_seconds):.2f}",
            "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(INPUT_DIR / name)]
    try:
        _run(args, cancel)
    except MusicError as e:
        if isinstance(e, MusicCancelled):
            raise
        raise MusicError(f"Could not read the attached audio: {e}") from e
    return name


def convert_audio(src, dest, cancel=None):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if Path(src).resolve() == dest.resolve():
        return dest
    codec = ["-c:a", "libmp3lame", "-b:a", "320k"] if dest.suffix.lower() == ".mp3" else ["-c:a", "pcm_s16le"]
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", *codec, str(dest)], cancel)
    return dest


# ------------------------------------------------------------------ music prompt enhancement

ENHANCE_SYSTEM = (
    "You are a prompt engineer for local music generation models (ACE-Step and Stable Audio Open). "
    "The user writes in Russian or English and may ask to remix an attached track or to create new music. "
    "Analyze the request and turn it into an optimal ENGLISH prompt for the music model.\n"
    "Rules:\n"
    "- Remove chat filler and instructions such as \"make a remix of this track\", \"сделай ремикс этого трека\", "
    "\"generate\", \"please\". Describe only the music itself.\n"
    "- Output comma-separated musical tags followed by one short arrangement sentence. Cover, when relevant: "
    "genre and subgenre, BPM or tempo feel, mood and energy, key or atmosphere, specific instruments, synths, "
    "drums and bass, a vocal cue (for example \"female vocals\", \"male rap vocals\", \"instrumental, no vocals\") "
    "and production / mix texture (for example \"warm analog mix\", \"lo-fi tape saturation\", \"wide stereo\").\n"
    "- Keep the user's exact musical intent. If the user names a genre, instrument, tempo, mood, language of the "
    "vocals or a lyric style, keep it. Do not replace it with something else.\n"
    "- Do not invent lyrics. If the user gave lyrics, do not repeat them in the tags.\n"
    "- Vocals: only mention vocals the user asked for (or asked to keep). If the user asked for no vocals or an "
    "instrumental, write \"instrumental, no vocals\". Otherwise do not add singers or vocal styles.\n"
    "- Do not repeat the same tag or phrase twice. Keep the whole prompt under 50 words.\n"
    "- If a style preset is given and the user did not ask for a different style, weave the preset in.\n"
    "- Keep it under 80 words. Output only the final prompt, without quotes, labels or commentary."
) + pe.MEDIA_FIDELITY_RULES


def dedupe_tags(text, max_words=60):
    """Drop repeated comma-separated tags (case-insensitive) and cap the length."""
    parts = [p.strip() for p in re.split(r"[,\n]+", text or "") if p.strip()]
    seen, out, words = set(), [], 0
    for p in parts:
        key = re.sub(r"\s+", " ", p.lower()).strip(" .")
        if key in seen:
            continue
        seen.add(key)
        n = len(p.split())
        if out and words + n > max_words:
            break
        out.append(p.rstrip(" ."))
        words += n
    return ", ".join(out)


def enhance_prompt(prompt, style="default", model="", mode="t2m", ollama=None, timeout=None, cancel=None,
                   context=""):
    """Ask the local chat model for an English music-model prompt. Returns (prompt, enhanced).

    The model rewrites the request into English musical tags (genre, tempo, mood, instruments,
    vocals, production). Falls back to the original prompt only when Ollama cannot produce an
    answer after several attempts. Raises MusicCancelled if Stop was pressed.
    """
    prompt = (prompt or "").strip()
    if not prompt or not model:
        return prompt, False
    if cancel is not None and cancel.is_set():
        raise MusicCancelled("cancelled")
    style_label = (STYLES.get(style) or STYLES["default"])["label"]
    mode_label = "audio-to-audio remix of an attached track" if mode == "remix" else "text-to-music (new track)"
    header = "Mode: " + mode_label + "\nStyle preset: " + style_label
    context = (context or "").strip()

    def ask(ctx):
        messages = [{"role": "system", "content": ENHANCE_SYSTEM},
                    {"role": "user", "content": pe.media_user_message(prompt, ctx, header)}]
        return pe.chat_text(messages, model, base=ollama or ig.OLLAMA_URL,
                            timeout=pe.MEDIA_TIMEOUT if timeout is None else timeout,
                            cancel=cancel, cancelled_exc=MusicCancelled, kind="tags", english=True,
                            cleaner=clean, options={"temperature": 0.4})

    def clean(raw):
        text = pe.clean_enhanced(raw, "tags").strip('"\'` \\n')
        text = re.sub(r"^(?:final prompt|music prompt|prompt|tags)\s*:\s*", "", text, flags=re.I).strip()
        text = dedupe_tags(text.strip('"\'` \\n'))
        return text

    text = ask(context)
    if text and len(text) >= 8:
        # Post-check: strip file names / pipeline phrases / unrequested durations; if prior-context
        # artifacts leaked in, enhance again WITHOUT the prior context.
        text = pe.guard_media_prompt(text, prompt, context, retry=(lambda: ask("")) if context else None)
        if text and len(text) >= 8:
            return text, True
    return prompt, False


# ------------------------------------------------------------------ generation

def _first_audio(outputs, preferred_node="11"):
    """The generated audio from SaveAudio/SaveAudioMP3 (node 11); never a LoadAudio entry (type "input")."""
    if not isinstance(outputs, dict):
        return None
    ids = list(outputs)
    if str(preferred_node) in outputs:
        ids.remove(str(preferred_node))
        ids.insert(0, str(preferred_node))
    for nid in ids:
        node = outputs.get(nid)
        if not isinstance(node, dict):
            continue
        for key in ("audio", "audios"):
            for a in node.get(key) or []:
                if (isinstance(a, dict) and a.get("filename")
                        and str(a.get("type", "output") or "output") == "output"):
                    return a
    return None


def _wait_audio(base, prompt_id, client_id, steps, on_progress, cancel, timeout=1800):
    host, port = ig._host_port(base)
    try:
        ws = ig._ws_connect(host, port, f"/ws?clientId={client_id}", timeout=10)
    except Exception:
        ws = None
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cancel is not None and cancel.is_set():
            ig.interrupt(base)
            raise MusicCancelled("cancelled")
        if ws is not None:
            msg = ig._ws_recv(ws, timeout=0.4)
            if msg:
                kind = msg.get("type")
                if kind == "progress":
                    d = msg.get("data") or {}
                    val, mx = d.get("value") or 0, d.get("max") or steps or 1
                    if on_progress:
                        on_progress(0.1 + 0.8 * float(val) / max(1.0, float(mx)), f"Step {int(val)} of {int(mx)}")
                elif kind == "executing":
                    d = msg.get("data") or {}
                    if d.get("node") is None and d.get("prompt_id") == prompt_id:
                        break
                elif kind == "execution_error":
                    d = msg.get("data") or {}
                    raise MusicError(d.get("exception_message") or "ComfyUI execution error")
        else:
            time.sleep(0.4)
        try:
            hist = ig._http_json("GET", ig._url(base, f"/history/{prompt_id}"), timeout=5)
        except ig.ComfyOffline:
            raise MusicError("ComfyUI stopped while generating the music")
        except Exception:
            hist = {}
        if prompt_id in hist:
            entry = hist[prompt_id]
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                msgs = status.get("messages") or []
                if ig.status_interrupted(msgs) and cancel is not None and cancel.is_set():
                    raise MusicCancelled("cancelled")
                raise MusicError(ig._format_status_error(msgs) or "ComfyUI job failed")
            meta = _first_audio(entry.get("outputs") or {})
            if meta:
                return meta
            if status.get("completed"):
                raise MusicError("ComfyUI finished without audio")
    raise MusicError("Timed out waiting for ComfyUI")


def _generate_once(prompt, dest, model_id=DEFAULT_MODEL, style="default", seconds=30, mode="t2m", audio_path="",
             strength=0.55, lyrics="", language="en", bpm=120, fmt="mp3", seed=None, base=COMFY_URL,
             on_progress=None, cancel=None):
    info = model_info(model_id)
    missing = missing_files(model_id)
    if missing:
        raise MusicError("Music model is not downloaded yet: " + ", ".join(f["name"] for f in missing))
    st = ig.ping(base)
    if not st.get("ok"):
        raise MusicError("ComfyUI is not running. Start the comfyui service and try again.")
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    fmt = fmt if fmt in FORMATS else "mp3"
    dest = Path(dest).with_suffix("." + fmt)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if on_progress:
        on_progress(0.02, "Freeing the GPU")
    ig.unload_ollama()
    if cancel is not None and cancel.is_set():
        raise MusicCancelled("cancelled")
    audio_name = ""
    if mode == "remix" and audio_path:
        audio_name = stage_audio(audio_path, info["max_seconds"], cancel)
        seconds = probe_audio(INPUT_DIR / audio_name)["duration"] or seconds
    seconds = max(5.0, min(float(seconds), float(info["max_seconds"])))
    tags = style_prompt(prompt, style)
    wf = build_workflow(model_id, tags, lyrics, seconds, seed, fmt, audio_name, strength, language, bpm)
    client_id = uuid.uuid4().hex
    if on_progress:
        on_progress(0.06, "Queued")
    try:
        submitted = ig._http_json("POST", ig._url(base, "/prompt"), {"prompt": wf, "client_id": client_id}, timeout=30)
    except ig.ComfyOffline as e:
        raise MusicError("ComfyUI is not running. Start the comfyui service and try again.") from e
    except ig.ComfyError as e:
        raise MusicError(str(e)) from e
    prompt_id = submitted.get("prompt_id")
    if not prompt_id:
        raise MusicError(f"ComfyUI rejected the workflow: {submitted.get('node_errors') or submitted}")
    t0 = time.time()
    try:
        meta = _wait_audio(base, prompt_id, client_id, info["steps"], on_progress, cancel)
    finally:
        if audio_name:
            try:
                (INPUT_DIR / audio_name).unlink()
            except OSError:
                pass
    if on_progress:
        on_progress(0.93, "Saving")
    data = ig._download_output(base, meta)
    name = str(meta.get("filename", ""))
    if fmt == "wav" and not name.lower().endswith(".wav"):
        tmp = dest.with_suffix(".src" + (Path(name).suffix or ".flac"))
        tmp.write_bytes(data)
        try:
            convert_audio(tmp, dest, cancel)
        finally:
            tmp.unlink(missing_ok=True)
    else:
        dest.write_bytes(data)
    return {"path": str(dest), "model": model_id, "label": info["label"], "seed": seed, "format": fmt,
            "elapsed_s": round(time.time() - t0, 1), "mode": mode, "tags": tags, **probe_audio(dest)}


# ------------------------------------------------------------------ ffmpeg / sox effects

_NUM = r"(\d+(?:[.,]\d+)?)"
_TIME = r"(\d+(?::\d{1,2}){0,2}(?:[.,]\d+)?)"


def _f(s):
    return float(str(s).replace(",", "."))


def _secs(s):
    parts = [float(p.replace(",", ".")) for p in str(s).split(":")]
    v = 0.0
    for p in parts:
        v = v * 60 + p
    return v


def parse_effects(text):
    """Parse direct DSP edits from an English or Russian request.

    Returns a list of ops, e.g. [{"op": "slowed_reverb"}, {"op": "tempo", "factor": 1.25}], or [].
    """
    t = (text or "").lower()
    ops = []
    slowed = re.search(r"slowed|slow(?:ed)?\s*\+?\s*reverb|слоу(?:д|ед)?|слоумо|замедл\w*\s*(?:\+|и|с)\s*ревер", t)
    night = re.search(r"nightcore|найткор", t)
    if slowed:
        ops.append({"op": "slowed_reverb"})
    elif night:
        ops.append({"op": "nightcore"})
    else:
        m = re.search(r"(?:speed\s*up|faster|ускор\w*)\s*(?:by\s*|в\s*|на\s*)?(?:x|×)?\s*" + _NUM + r"\s*(?:x|×|раз\w*)?", t) \
            or re.search(r"(?:speed|tempo|скорост\w*|темп)\s*(?:x|×)?\s*" + _NUM + r"\s*(?:x|×)", t) \
            or re.search(_NUM + r"\s*(?:x|×)\s*(?:speed|faster|быстрее)", t)
        if m:
            ops.append({"op": "tempo", "factor": _f(m.group(1))})
        elif re.search(r"speed\s*up|faster|ускор", t):
            ops.append({"op": "tempo", "factor": 1.25})
        m = re.search(r"(?:slow\s*down|slower|замедл\w*)\s*(?:by\s*|в\s*|на\s*)?(?:x|×)?\s*" + _NUM + r"\s*(?:x|×|раз\w*)?", t)
        if m and not any(o["op"] == "tempo" for o in ops):
            f = _f(m.group(1))
            ops.append({"op": "tempo", "factor": 1.0 / f if f > 1 else f})
        elif re.search(r"slow\s*down|slower|замедл", t) and not any(o["op"] == "tempo" for o in ops):
            ops.append({"op": "tempo", "factor": 0.8})
    if not slowed and not night:
        m = re.search(r"(?:pitch|тон\w*|высот\w*\s+тона|тональност\w*)\s*(?:up|down|выше|ниже|на)?\s*([+-]?\s*\d+)\s*(?:semitone|полутон|st\b)", t) \
            or re.search(r"([+-]?\s*\d+)\s*(?:semitones?|полутон\w*)", t)
        if m:
            n = int(m.group(1).replace(" ", ""))
            if n > 0 and re.search(r"pitch\s*down|lower|ниже|вниз|понизь|понизить", t):
                n = -n
            ops.append({"op": "pitch", "semitones": n})
        elif re.search(r"pitch\s*up|повысь\s*тон|выше\s*тон", t):
            ops.append({"op": "pitch", "semitones": 2})
        elif re.search(r"pitch\s*down|понизь\s*тон|ниже\s*тон", t):
            ops.append({"op": "pitch", "semitones": -2})
    if re.search(r"vinyl|винил|пластинк", t):
        ops.append({"op": "vinyl"})
    elif re.search(r"lo-?fi|лоу-?фай|ло-?фай|лоуфай", t):
        ops.append({"op": "lofi"})
    if re.search(r"\bradio\b|telephone|phone\s*effect|радио|телефон", t):
        ops.append({"op": "radio"})
    if re.search(r"\breverb\b|ревер\w*|эхо", t) and not slowed:
        ops.append({"op": "reverb"})
    m = re.search(r"(?:trim|cut|keep|обрежь|обрезать|вырежи|вырезать|оставь)\D{0,20}?(?:from|с|от)?\s*" + _TIME +
                  r"\s*(?:s|sec\w*|с|сек\w*)?\s*(?:to|until|до|-|–|—)\s*" + _TIME, t)
    if m:
        a, b = _secs(m.group(1)), _secs(m.group(2))
        if b > a:
            ops.append({"op": "trim", "start": a, "end": b})
    else:
        m = re.search(r"(?:first|первые)\s*" + _NUM + r"\s*(?:s\b|sec\w*|с\b|сек\w*)", t)
        if m and re.search(r"trim|cut|keep|обрежь|оставь|вырежи", t):
            ops.append({"op": "trim", "start": 0.0, "end": _f(m.group(1))})
    m = re.search(r"fade[\s-]*in\D{0,12}?" + _NUM, t) or re.search(r"(?:плавн\w*\s+)?появлен\w*\D{0,12}?" + _NUM, t)
    if m:
        ops.append({"op": "fade_in", "seconds": _f(m.group(1))})
    elif re.search(r"fade[\s-]*in|плавное появление", t):
        ops.append({"op": "fade_in", "seconds": 2.0})
    m = re.search(r"fade[\s-]*out\D{0,12}?" + _NUM, t) or re.search(r"затухан\w*\D{0,12}?" + _NUM, t)
    if m:
        ops.append({"op": "fade_out", "seconds": _f(m.group(1))})
    elif re.search(r"fade[\s-]*out|затухание|плавно затих", t):
        ops.append({"op": "fade_out", "seconds": 3.0})
    if re.search(r"normali[sz]|loudness|громкост\w*\s+(?:выровн|нормализ)|нормализ\w*|выровняй громкость", t):
        ops.append({"op": "normalize"})
    return ops


EFFECT_LABELS = {"slowed_reverb": "Slowed + reverb", "nightcore": "Nightcore", "tempo": "Tempo",
                 "pitch": "Pitch shift", "vinyl": "Vinyl", "lofi": "Lo-fi", "radio": "Radio filter",
                 "reverb": "Reverb", "trim": "Trim", "fade_in": "Fade in", "fade_out": "Fade out",
                 "normalize": "Loudness normalize"}


def effects_label(ops):
    out = []
    for o in ops or []:
        lab = EFFECT_LABELS.get(o["op"], o["op"])
        if o["op"] == "tempo":
            lab += f" ×{o['factor']:g}"
        elif o["op"] == "pitch":
            lab += f" {o['semitones']:+d} st"
        elif o["op"] == "trim":
            lab += f" {o['start']:g}–{o['end']:g} s"
        out.append(lab)
    return ", ".join(out)


def _atempo(factor):
    parts = []
    f = float(factor)
    while f > 2.0:
        parts.append("atempo=2.0")
        f /= 2.0
    while f < 0.5:
        parts.append("atempo=0.5")
        f /= 0.5
    parts.append(f"atempo={f:.4f}")
    return parts


def apply_effects(src, dest, ops, fmt=None, cancel=None, on_progress=None):
    """Apply parsed DSP ops with ffmpeg (sox for the vinyl crackle texture). Writes dest."""
    src, dest = Path(src), Path(dest)
    fmt = fmt or dest.suffix.lower().lstrip(".") or "mp3"
    dest = dest.with_suffix("." + fmt)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dur = probe_audio(src)["duration"]
    filters, tempo_chain = [], 1.0
    trim = next((o for o in ops if o["op"] == "trim"), None)
    pre = []
    if trim:
        pre = ["-ss", f"{trim['start']:.3f}", "-to", f"{trim['end']:.3f}"]
        dur = max(0.1, trim["end"] - trim["start"])
    crackle = any(o["op"] == "vinyl" for o in ops)
    for o in ops:
        op = o["op"]
        if op == "slowed_reverb":
            filters += ["asetrate=44100*0.85", "aresample=44100", "aecho=0.8:0.88:60|120:0.35|0.2", "lowpass=f=9000"]
            tempo_chain *= 0.85
        elif op == "nightcore":
            filters += ["asetrate=44100*1.25", "aresample=44100"]
            tempo_chain *= 1.25
        elif op == "tempo":
            filters += _atempo(o["factor"])
            tempo_chain *= o["factor"]
        elif op == "pitch":
            r = 2 ** (o["semitones"] / 12.0)
            filters += [f"asetrate=44100*{r:.5f}", "aresample=44100"] + _atempo(1.0 / r)
        elif op == "lofi":
            filters += ["lowpass=f=4500", "highpass=f=120", "acrusher=bits=10:mode=log:mix=0.3"]
        elif op == "vinyl":
            filters += ["lowpass=f=7000", "highpass=f=90", "vibrato=f=0.6:d=0.15"]
        elif op == "radio":
            filters += ["highpass=f=400", "lowpass=f=3200", "acompressor=threshold=-18dB:ratio=4"]
        elif op == "reverb":
            filters += ["aecho=0.8:0.9:80|160:0.4|0.25"]
        elif op == "fade_in":
            filters.append(f"afade=t=in:st=0:d={o['seconds']:g}")
        elif op == "normalize":
            filters.append("loudnorm=I=-14:TP=-1.5:LRA=11")
    out_dur = dur / tempo_chain if tempo_chain else dur
    for o in ops:
        if o["op"] == "fade_out":
            d = min(o["seconds"], out_dur)
            filters.append(f"afade=t=out:st={max(0.0, out_dur - d):.3f}:d={d:g}")
    if on_progress:
        on_progress(0.2, "Applying effects…")
    codec = ["-c:a", "libmp3lame", "-b:a", "320k"] if fmt == "mp3" else ["-c:a", "pcm_s16le"]
    tmp_out = dest.with_name(dest.stem + ".fx.wav") if crackle else dest
    args = ["ffmpeg", "-y", "-v", "error", *pre, "-i", str(src), "-vn"]
    if filters:
        args += ["-af", ",".join(filters)]
    args += ["-ar", "44100", *(["-c:a", "pcm_s16le"] if crackle else codec), str(tmp_out)]
    _run(args, cancel)
    if crackle:
        if on_progress:
            on_progress(0.7, "Adding vinyl crackle…")
        noise = dest.with_name(dest.stem + ".crackle.wav")
        try:
            if shutil.which("sox"):
                _run(["sox", "-n", "-r", "44100", "-c", "2", str(noise), "synth", f"{max(out_dur, 0.5):.2f}",
                      "pinknoise", "vol", "0.035"], cancel)
            else:
                _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                      f"anoisesrc=color=pink:amplitude=0.03:duration={max(out_dur, 0.5):.2f}", "-ac", "2", str(noise)], cancel)
            _run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp_out), "-i", str(noise), "-filter_complex",
                  "[0:a][1:a]amix=inputs=2:duration=first:normalize=0[a]", "-map", "[a]", *codec, str(dest)], cancel)
        finally:
            noise.unlink(missing_ok=True)
            tmp_out.unlink(missing_ok=True)
    if on_progress:
        on_progress(0.95, "Saving")
    return {"path": str(dest), "format": fmt, "effects": effects_label(ops), **probe_audio(dest)}


# ------------------------------------------------------------------ remix length = source length
MATCH_OVERLAP_S = 2.0


def _pcm(path, sr=44100):
    import numpy as np
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
                       capture_output=True, timeout=600)
    if p.returncode != 0:
        raise MusicError(f"Could not decode {Path(path).name}")
    return np.frombuffer(p.stdout, dtype=np.float32).reshape(-1, 2).astype(np.float64)


def pcm_frames(path, sr=44100):
    return int(len(_pcm(path, sr)))


def _write_pcm(path, x, sr, fmt):
    import numpy as np
    path = Path(path)
    codec = {"wav": ["-c:a", "pcm_s16le"], "mp3": ["-c:a", "libmp3lame", "-q:a", "2"]}.get(fmt, ["-c:a", "pcm_s16le"])
    pcm = np.ascontiguousarray(np.clip(x, -1.0, 1.0), dtype=np.float32)
    p = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "-", *codec, str(path)],
                       input=pcm.tobytes(), capture_output=True, timeout=600)
    if p.returncode != 0:
        raise MusicError("Could not write the remix output")


def _fit(x, n):
    import numpy as np
    if len(x) > n:
        return x[:n]
    if len(x) < n:
        return np.pad(x, ((0, n - len(x)), (0, 0)))
    return x


def plan_remix_segments(total_s, max_seg_s, overlap_s=MATCH_OVERLAP_S):
    """[(start, end)] covering total_s with segments <= max_seg_s that overlap by overlap_s."""
    total_s = float(total_s)
    max_seg_s = float(max_seg_s)
    overlap_s = max(0.0, min(float(overlap_s), max_seg_s / 2))
    if total_s <= max_seg_s + 1e-6:
        return [(0.0, total_s)]
    segs, start = [], 0.0
    step = max_seg_s - overlap_s
    while True:
        end = min(total_s, start + max_seg_s)
        segs.append((round(start, 6), round(end, 6)))
        if end >= total_s - 1e-9:
            return segs
        start += step
        if 0 < total_s - start < overlap_s + 1.0:
            start = max(0.0, total_s - max_seg_s)


def _stitch(chunks, offsets, target, sr, overlap_s=MATCH_OVERLAP_S):
    """Place chunks at their source offsets (samples) with linear crossfades in the overlaps."""
    import numpy as np
    out = np.zeros((target, 2))
    filled = 0
    for x, off in zip(chunks, offsets):
        end = min(target, off + len(x))
        if end <= off:
            continue
        x = x[:end - off]
        if off >= filled:
            out[off:end] = x
        else:
            k = min(filled - off, len(x))
            ramp = np.linspace(0.0, 1.0, k)[:, None]
            out[off:off + k] = out[off:off + k] * (1 - ramp) + x[:k] * ramp
            if len(x) > k:
                out[off + k:end] = x[k:]
        filled = max(filled, end)
    return out


def _cut_segment(src, start_s, dur_s, dest, cancel=None):
    _run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start_s:.6f}", "-t", f"{dur_s:.6f}", "-i", str(src),
          "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(dest)], cancel)


def generate(prompt, dest, model_id=DEFAULT_MODEL, style="default", seconds=30, mode="t2m", audio_path="",
             strength=0.55, lyrics="", language="en", bpm=120, fmt="mp3", seed=None, base=COMFY_URL,
             on_progress=None, cancel=None):
    """Generate music. A remix of an attached track always gets exactly the source track length:
    ACE-Step renders the full length directly (up to its limit); longer sources, and Stable Audio
    Open (47 s max), are remixed in overlapping segments conditioned on the matching source
    segment with one shared seed, then crossfaded and fitted to the exact source frame count."""
    if mode != "remix" or not audio_path:
        return _generate_once(prompt, dest, model_id=model_id, style=style, seconds=seconds, mode=mode,
                              audio_path=audio_path, strength=strength, lyrics=lyrics, language=language,
                              bpm=bpm, fmt=fmt, seed=seed, base=base, on_progress=on_progress, cancel=cancel)
    import tempfile
    info = model_info(model_id)
    sr = 44100
    fmt = fmt if fmt in FORMATS else "mp3"
    dest = Path(dest).with_suffix("." + fmt)
    target = pcm_frames(audio_path, sr)
    if target <= 0:
        raise MusicError("The attached track is empty")
    total_s = target / sr
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    limit = float(info["max_seconds"])
    segs = plan_remix_segments(total_s, limit)
    t0 = time.time()
    chunks, offsets = [], []
    with tempfile.TemporaryDirectory(prefix="aigui-remix-") as td:
        for i, (a, b) in enumerate(segs):
            if cancel is not None and cancel.is_set():
                raise MusicCancelled("cancelled")
            seg_src = str(audio_path)
            if len(segs) > 1:
                seg_src = str(Path(td) / f"src_{i:02d}.wav")
                _cut_segment(audio_path, a, b - a, seg_src, cancel)
            part = Path(td) / f"part_{i:02d}.wav"

            def prog(f, stage, i=i):
                if on_progress:
                    if len(segs) > 1:
                        on_progress((i + float(f)) / len(segs) * 0.92,
                                    f"Remix segment {i + 1}/{len(segs)} · {stage}")
                    else:
                        on_progress(float(f) * 0.92, stage)
            res = _generate_once(prompt, part, model_id=model_id, style=style, seconds=max(5.0, b - a),
                                 mode="remix", audio_path=seg_src, strength=strength, lyrics=lyrics,
                                 language=language, bpm=bpm, fmt="wav", seed=seed, base=base,
                                 on_progress=prog, cancel=cancel)
            x = _pcm(res["path"], sr)
            seg_frames = int(round(b * sr)) - int(round(a * sr))
            if len(segs) > 1 and len(x) > seg_frames + sr // 2:
                x = x[:seg_frames]
            chunks.append(x)
            offsets.append(int(round(a * sr)))
    if on_progress:
        on_progress(0.95, "Matching the source length…")
    out = chunks[0] if len(chunks) == 1 else _stitch(chunks, offsets, target, sr)
    out = _fit(out, target)
    dest.parent.mkdir(parents=True, exist_ok=True)
    _write_pcm(dest, out, sr, fmt)
    if fmt == "wav":
        got = pcm_frames(dest, sr)
        if got != target:
            raise MusicError(f"Remix length mismatch: {got} frames, source {target}")
    note = (f"Remixed in {len(segs)} overlapping segments and crossfaded to match the source length"
            if len(segs) > 1 else "")
    return {"path": str(dest), "model": model_id, "label": info["label"], "seed": seed, "format": fmt,
            "elapsed_s": round(time.time() - t0, 1), "mode": mode, "tags": style_prompt(prompt, style),
            "duration": round(total_s, 2), "source_frames": target, "segments": len(segs),
            "length_note": note, "sample_rate": sr, "channels": 2}
