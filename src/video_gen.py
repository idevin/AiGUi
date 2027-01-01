"""Local video generation and editing for the Video skill.

- Model registry (LTX-Video 2B distilled, Wan 2.1 T2V 1.3B, Wan 2.1 VACE 1.3B) with the files each model needs.
- Resumable background downloader (HTTP Range, .part files, atomic rename, cancel).
- ComfyUI workflows for text-to-video, image-to-video and video-to-video restyling.
- ffmpeg editing / compositing: trim, speed, text overlay, image/logo overlay, pixel-art and retro filters.
"""
from __future__ import annotations

import json
import math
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

VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v"}

HF = "https://huggingface.co"
LTX_CKPT = "ltxv-2b-0.9.8-distilled-fp8.safetensors"
LTX_T5 = "t5xxl_fp8_e4m3fn_scaled.safetensors"
WAN_UNET = "wan2.1_t2v_1.3B_fp16.safetensors"
WAN_T5 = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan_2.1_vae.safetensors"
WAN_VACE_UNET = "wan2.1_vace_1.3B_fp16.safetensors"

MODELS = {
    "ltx-2b": {
        "id": "ltx-2b",
        "label": "LTX-Video 2B (fast)",
        "modes": ("t2v", "i2v", "v2v"),
        "fps": 24,
        "width": 768, "height": 512,
        "steps": 8,
        "files": [
            {"name": LTX_CKPT, "dir": "checkpoints",
             "url": f"{HF}/Lightricks/LTX-Video/resolve/main/{LTX_CKPT}", "size": 4461695684},
            {"name": LTX_T5, "dir": "text_encoders",
             "url": f"{HF}/comfyanonymous/flux_text_encoders/resolve/main/{LTX_T5}", "size": 5157348688},
        ],
    },
    "wan-1.3b": {
        "id": "wan-1.3b",
        "label": "Wan 2.1 1.3B (quality, stylized)",
        "modes": ("t2v", "v2v"),
        "fps": 16,
        "width": 832, "height": 480,
        "steps": 25,
        "files": [
            {"name": WAN_UNET, "dir": "diffusion_models",
             "url": f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/diffusion_models/{WAN_UNET}",
             "size": 2838303560},
            {"name": WAN_T5, "dir": "text_encoders",
             "url": f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/{WAN_T5}",
             "size": 6735906897},
            {"name": WAN_VAE, "dir": "vae",
             "url": f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/vae/{WAN_VAE}",
             "size": 253815318},
        ],
    },
    "wan-vace-1.3b": {
        "id": "wan-vace-1.3b",
        "label": "Wan 2.1 VACE 1.3B (edit, quality)",
        "modes": ("t2v", "v2v"),
        "fps": 16,
        "width": 832, "height": 480,
        "steps": 20,
        "files": [
            {"name": WAN_VACE_UNET, "dir": "diffusion_models",
             "url": f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/diffusion_models/{WAN_VACE_UNET}",
             "size": 4309519800},
            {"name": WAN_T5, "dir": "text_encoders",
             "url": f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/{WAN_T5}",
             "size": 6735906897},
            {"name": WAN_VAE, "dir": "vae",
             "url": f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/vae/{WAN_VAE}",
             "size": 253815318},
        ],
    },
}
DEFAULT_MODEL = "ltx-2b"

STYLES = {
    "default": {"label": "Default", "prompt": "", "negative": ""},
    "2d": {"label": "2D Animation",
           "prompt": "2D animation, hand-drawn cartoon style, clean outlines, flat colors, smooth animation",
           "negative": "photorealistic, 3d render"},
    "pixel": {"label": "Pixel Art",
              "prompt": "pixel art, 16-bit retro video game style, crisp pixels, limited color palette",
              "negative": "photorealistic, blurry, smooth gradients"},
    "anime": {"label": "Anime",
              "prompt": "anime style, cel shaded, detailed anime background, vibrant colors",
              "negative": "photorealistic, 3d render"},
    "cinematic": {"label": "Cinematic",
                  "prompt": "cinematic shot, film lighting, shallow depth of field, detailed, high quality",
                  "negative": ""},
}
DURATIONS = ("2", "3", "5", "10", "15", "30")
SEGMENT_SECONDS = 5.0
XFADE_SECONDS = 0.3
BASE_NEGATIVE = "low quality, worst quality, blurry, distorted, watermark, text, jpeg artifacts"


class VideoError(RuntimeError):
    pass


class VideoCancelled(VideoError):
    pass


DEFAULT_SECONDS = 3.0


def positive(value, default):
    """A finite positive number, or default when the value is missing or invalid."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v) or v <= 0:
        return default
    if isinstance(default, int) and v.is_integer():
        return int(v)
    return v


def fps_of(info):
    default = 24 if (info or {}).get("id", "ltx-2b") == "ltx-2b" else 16
    return _fps_text((info or {}).get("fps"), default)


def _fps_text(fps, default=24):
    v = float(positive(fps, default))
    return int(v) if v.is_integer() else v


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

    # -- state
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

    # -- control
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
                                        daemon=True, name=f"video-download-{model_id}")
        self._thread.start()
        self._emit(True)
        return True

    def cancel(self):
        self._cancel.set()

    def wait(self, timeout=None):
        t = self._thread
        if t:
            t.join(timeout)

    # -- worker
    def _run(self, model_id, files, cancel):
        finished = 0
        try:
            for f in files:
                if cancel.is_set():
                    raise VideoCancelled()
                with self._lock:
                    self.file = f["name"]
                finished += self._download_one(f, finished, cancel)
            with self._lock:
                self.state = "done"
                self.done_bytes = self.total_bytes
        except VideoCancelled:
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
                raise VideoCancelled()
            have = part.stat().st_size if part.exists() else 0
            progressed = False
            try:
                got, _progressed = self._fetch_once(f, part, have, finished_before, cancel)
            except VideoCancelled:
                raise
            except urllib.error.HTTPError as e:
                if e.code == 416 and have:  # already complete?
                    part.replace(dest)
                    return have
                if not md.is_transient_http(e.code):
                    raise VideoError(f"Download failed for {f['name']}: HTTP {e.code}") from e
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
                raise VideoCancelled()

    def _set_state(self, state):
        with self._lock:
            if self.state != state and self.state not in ("cancelled", "error", "done"):
                self.state = state

    def _fetch_once(self, f, part, have, finished_before, cancel):
        """One HTTP attempt. Returns (bytes of this file, progressed). Raises on errors."""
        headers = {"User-Agent": "AiGUi-video-skill"}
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
                        raise VideoCancelled()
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


# ------------------------------------------------------------------ prompts / frames

def style_prompt(prompt, style):
    s = STYLES.get(style) or STYLES["default"]
    prompt = (prompt or "").strip().rstrip(".")
    return f"{prompt}. {s['prompt']}" if s["prompt"] else prompt


def negative_prompt(style):
    s = STYLES.get(style) or STYLES["default"]
    return ", ".join(x for x in (BASE_NEGATIVE, s["negative"]) if x)


def frame_count(model_id, seconds):
    info = model_info(model_id)
    seconds = float(positive(seconds, DEFAULT_SECONDS))
    raw = int(round(seconds * fps_of(info)))
    step = 8 if info["id"] == "ltx-2b" else 4
    n = max(1, -(-(raw - 1) // step))  # round up to step*n + 1
    return n * step + 1



def target_size(model_id, src_width=0, src_height=0):
    """Output size for a model, following the orientation of the source clip / image.

    Landscape (or unknown) sources keep the model's default landscape size (LTX 768x512, Wan 832x480);
    portrait sources (height > width) swap it (LTX 512x768, Wan / VACE 480x832) so a vertical video is
    not centre-cropped down to a horizontal strip. Both sizes stay divisible by 32 (LTX) and 16 (Wan).
    """
    info = model_info(model_id)
    w, h = int(positive(info.get("width"), 768)), int(positive(info.get("height"), 512))
    try:
        sw, sh = int(src_width or 0), int(src_height or 0)
    except (TypeError, ValueError):
        sw, sh = 0, 0
    if sw > 0 and sh > sw and w > h:
        w, h = h, w
    return w, h


def source_size(path):
    """(width, height) of a video or image as displayed (rotation metadata applied); (0, 0) if unknown."""
    if not path:
        return 0, 0
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height:stream_side_data=rotation:stream_tags=rotate", "-of", "json",
                              str(path)], capture_output=True, text=True, timeout=30)
        st = (json.loads(out.stdout or "{}").get("streams") or [{}])[0]
        w, h = int(st.get("width") or 0), int(st.get("height") or 0)
        rot = 0
        for sd in st.get("side_data_list") or []:
            if "rotation" in sd:
                rot = int(float(sd.get("rotation") or 0))
        if not rot:
            rot = int(float((st.get("tags") or {}).get("rotate") or 0))
        if abs(rot) % 180 == 90:
            w, h = h, w
        return w, h
    except Exception:
        return 0, 0


# V2V restyle strength: how much of the source clip is redrawn.
DEFAULT_V2V_STRENGTH = 0.45
LTX_V2V_COMPRESSION = 15   # LTXVPreprocess img_compression for V2V (was 35: heavy JPEG-like loss of detail)


def vace_control_strength(strength):
    """Map the UI restyle strength (higher = change more) to WanVaceToVideo's control strength.

    WanVaceToVideo multiplies the VACE control features by `strength` (default 1.0), so a HIGHER value
    means STRONGER adherence to the control video. Keep full adherence up to a restyle strength of
    0.55 and loosen it gently above that, never below 0.7, so the original scene stays intact.
    """
    try:
        s = float(strength)
    except (TypeError, ValueError):
        s = DEFAULT_V2V_STRENGTH
    if s <= 0.55:
        return 1.0
    return round(max(0.7, 1.0 - (s - 0.55)), 3)


# ------------------------------------------------------------------ workflows

def _save_tail(wf, images_node, fps, prefix):
    wf["90"] = {"class_type": "CreateVideo", "inputs": {"images": [images_node, 0], "fps": float(positive(fps, 24))}}
    wf["91"] = {"class_type": "SaveVideo", "inputs": {"video": ["90", 0], "filename_prefix": prefix,
                                                     "format": "mp4", "codec": "h264"}}
    return wf


def ltx_workflow(prompt, style, seconds, seed, mode="t2v", image_name="", video_name="", denoise=0.6,
                 prefix="aigui_video/ltx", width=None, height=None):
    info = MODELS["ltx-2b"]
    w = int(positive(width, positive(info.get("width"), 768)))
    h = int(positive(height, positive(info.get("height"), 512)))
    fps = fps_of(info)
    if seed is None:
        seed = 0
    length = frame_count("ltx-2b", seconds)
    wf = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": LTX_CKPT}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": LTX_T5, "type": "ltxv", "device": "default"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": style_prompt(prompt, style)}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative_prompt(style)}},
        "7": {"class_type": "ModelSamplingLTXV", "inputs": {"model": ["1", 0], "max_shift": 2.05, "base_shift": 0.95}},
        "9": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    }
    if mode == "i2v":
        wf["20"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
        wf["21"] = {"class_type": "LTXVPreprocess", "inputs": {"image": ["20", 0], "img_compression": 35}}
        wf["5"] = {"class_type": "LTXVImgToVideo", "inputs": {
            "positive": ["3", 0], "negative": ["4", 0], "vae": ["1", 2], "image": ["21", 0],
            "width": w, "height": h, "length": length, "batch_size": 1, "strength": 1.0}}
        pos, neg, latent = ["5", 0], ["5", 1], ["5", 2]
    elif mode == "v2v":
        wf["20"] = {"class_type": "LoadVideo", "inputs": {"file": video_name}}
        wf["21"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["20", 0]}}
        wf["22"] = {"class_type": "ImageScale", "inputs": {"image": ["21", 0], "upscale_method": "lanczos",
                                                          "width": w, "height": h, "crop": "center"}}
        wf["23"] = {"class_type": "LTXVPreprocess", "inputs": {"image": ["22", 0],
                                                              "img_compression": LTX_V2V_COMPRESSION}}
        wf["6"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["23", 0], "vae": ["1", 2]}}
        wf["5"] = {"class_type": "LTXVConditioning", "inputs": {"positive": ["3", 0], "negative": ["4", 0],
                                                               "frame_rate": float(fps)}}
        pos, neg, latent = ["5", 0], ["5", 1], ["6", 0]
        denoise = float(denoise) if denoise is not None else DEFAULT_V2V_STRENGTH
    else:
        wf["5"] = {"class_type": "LTXVConditioning", "inputs": {"positive": ["3", 0], "negative": ["4", 0],
                                                               "frame_rate": float(fps)}}
        wf["6"] = {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": w, "height": h, "length": length,
                                                                   "batch_size": 1}}
        pos, neg, latent = ["5", 0], ["5", 1], ["6", 0]
    wf["7"]["inputs"]["latent"] = latent
    wf["8"] = {"class_type": "LTXVScheduler", "inputs": {"steps": info["steps"], "max_shift": 2.05,
                                                        "base_shift": 0.95, "stretch": True,
                                                        "terminal": 0.1, "latent": latent}}
    sigmas = ["8", 0]
    if mode == "v2v" and denoise < 1.0:
        # SamplerCustom has no denoise: keep only the last part of the schedule (img2img style).
        wf["13"] = {"class_type": "SplitSigmasDenoise", "inputs": {"sigmas": ["8", 0], "denoise": denoise}}
        sigmas = ["13", 1]
    wf["10"] = {"class_type": "SamplerCustom", "inputs": {
        "model": ["7", 0], "add_noise": True, "noise_seed": int(seed), "cfg": 1.0,
        "positive": pos, "negative": neg, "sampler": ["9", 0], "sigmas": sigmas, "latent_image": latent}}
    wf["11"] = {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["1", 2]}}
    return _save_tail(wf, "11", fps, prefix)


def wan_workflow(prompt, style, seconds, seed, mode="t2v", video_name="", denoise=0.65,
                 prefix="aigui_video/wan", width=None, height=None):
    info = MODELS["wan-1.3b"]
    w = int(positive(width, positive(info.get("width"), 768)))
    h = int(positive(height, positive(info.get("height"), 512)))
    fps = fps_of(info)
    if seed is None:
        seed = 0
    length = frame_count("wan-1.3b", seconds)
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": WAN_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": WAN_T5, "type": "wan", "device": "default"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": WAN_VAE}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": style_prompt(prompt, style)}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative_prompt(style)}},
        "8": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8.0}},
    }
    if mode == "v2v":
        wf["20"] = {"class_type": "LoadVideo", "inputs": {"file": video_name}}
        wf["21"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["20", 0]}}
        wf["22"] = {"class_type": "ImageScale", "inputs": {"image": ["21", 0], "upscale_method": "lanczos",
                                                          "width": w, "height": h, "crop": "center"}}
        wf["6"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["22", 0], "vae": ["12", 0]}}
        latent = ["6", 0]
        denoise = float(denoise) if denoise is not None else 0.65
    else:
        # Wan 2.1 T2V: the official ComfyUI template uses an empty Hunyuan/Wan latent and feeds the
        # plain text conditioning straight into KSampler (WanImageToVideo is the I2V conditioning node).
        wf["5"] = {"class_type": "EmptyHunyuanLatentVideo", "inputs": {
            "width": w, "height": h, "length": length, "batch_size": 1}}
        latent = ["5", 0]
        denoise = 1.0  # text-to-video starts from an empty latent: denoise must be full
    wf["10"] = {"class_type": "KSampler", "inputs": {
        "model": ["8", 0], "seed": int(seed), "steps": info["steps"], "cfg": 6.0,
        "sampler_name": "uni_pc", "scheduler": "simple", "positive": ["3", 0], "negative": ["4", 0],
        "latent_image": latent, "denoise": denoise}}
    wf["11"] = {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["12", 0]}}
    return _save_tail(wf, "11", fps, prefix)


def wan_vace_workflow(prompt, style, seconds, seed, mode="t2v", video_name="", strength=DEFAULT_V2V_STRENGTH,
                      prefix="aigui_video/vace", width=None, height=None):
    """Wan 2.1 VACE 1.3B graph (official ComfyUI VACE template wiring).

    V2V: the source frames are scaled to the output size and fed as `control_video`, so VACE keeps the
    original composition, subjects and motion while applying the prompt. T2V: no control_video, the node
    builds a neutral gray control itself. Sampling always starts from the empty latent (denoise 1.0);
    `strength` is the UI restyle strength and is mapped to the VACE control strength.
    """
    info = MODELS["wan-vace-1.3b"]
    w = int(positive(width, positive(info.get("width"), 768)))
    h = int(positive(height, positive(info.get("height"), 512)))
    fps = fps_of(info)
    if seed is None:
        seed = 0
    length = frame_count("wan-vace-1.3b", seconds)
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": WAN_VACE_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": WAN_T5, "type": "wan", "device": "default"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": WAN_VAE}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": style_prompt(prompt, style)}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative_prompt(style)}},
        "8": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8.0}},
    }
    vace = {"positive": ["3", 0], "negative": ["4", 0], "vae": ["12", 0], "width": w, "height": h,
            "length": length, "batch_size": 1, "strength": 1.0}
    if mode == "v2v" and video_name:
        wf["20"] = {"class_type": "LoadVideo", "inputs": {"file": video_name}}
        wf["21"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["20", 0]}}
        wf["22"] = {"class_type": "ImageScale", "inputs": {"image": ["21", 0], "upscale_method": "lanczos",
                                                          "width": w, "height": h, "crop": "center"}}
        vace["control_video"] = ["22", 0]
        vace["strength"] = vace_control_strength(strength)
    wf["5"] = {"class_type": "WanVaceToVideo", "inputs": vace}
    wf["10"] = {"class_type": "KSampler", "inputs": {
        "model": ["8", 0], "seed": int(seed), "steps": info["steps"], "cfg": 6.0,
        "sampler_name": "uni_pc", "scheduler": "simple", "positive": ["5", 0], "negative": ["5", 1],
        "latent_image": ["5", 2], "denoise": 1.0}}
    wf["13"] = {"class_type": "TrimVideoLatent", "inputs": {"samples": ["10", 0], "trim_amount": ["5", 3]}}
    wf["11"] = {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["12", 0]}}
    return _save_tail(wf, "11", fps, prefix)


def build_workflow(model_id, prompt, style="default", seconds=3, seed=0, mode="t2v",
                   image_name="", video_name="", strength=0.6, width=None, height=None):
    if model_id == "wan-vace-1.3b":
        return wan_vace_workflow(prompt, style, seconds, seed, mode="v2v" if mode == "v2v" else "t2v",
                                 video_name=video_name, strength=strength, width=width, height=height)
    if model_id == "wan-1.3b":
        return wan_workflow(prompt, style, seconds, seed, mode="v2v" if mode == "v2v" else "t2v",
                            video_name=video_name, denoise=strength, width=width, height=height)
    return ltx_workflow(prompt, style, seconds, seed, mode=mode, image_name=image_name,
                        video_name=video_name, denoise=strength, width=width, height=height)


def workflow_classes(wf):
    return sorted({n["class_type"] for n in wf.values()})


# ------------------------------------------------------------------ inputs for ComfyUI

def stage_input(path, prefix="aigui"):
    """Copy an image/video into ComfyUI's input folder; returns the file name LoadImage/LoadVideo expects."""
    src = Path(path)
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{prefix}_{uuid.uuid4().hex[:8]}{src.suffix.lower()}"
    shutil.copy2(src, INPUT_DIR / name)
    return name


def probe(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=30)
        d = json.loads(out.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        num, _, den = (st.get("r_frame_rate") or "0/1").partition("/")
        fps = float(num) / float(den or 1) if float(den or 1) else 0.0
        return {"width": int(st.get("width") or 0), "height": int(st.get("height") or 0), "fps": round(fps, 3),
                "duration": round(float((d.get("format") or {}).get("duration") or 0), 2)}
    except Exception:
        return {"width": 0, "height": 0, "fps": 0.0, "duration": 0.0}


def prepare_source_video(path, model_id, seconds):
    """Cut the attached video to the clip length and resample it to the model's fps."""
    info = model_info(model_id)
    fps = fps_of(info)
    frames = frame_count(model_id, seconds)
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    name = f"aigui_src_{uuid.uuid4().hex[:8]}.mp4"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(path), "-t", f"{frames / fps:.3f}",
           "-vf", f"fps={fps}", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
           str(INPUT_DIR / name)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise VideoError(f"Could not read the attached video: {r.stderr.strip()[:200]}")
    return name


# ------------------------------------------------------------------ prompt enhancement

ENHANCE_SYSTEM = (
    "You prepare prompts for local video generation models (LTX-Video and Wan 2.1). "
    "Read the user's request in Russian or English. Keep every character, object, prop and action exactly as described; "
    "do not drop or replace anything. Keep character and place names exactly as they are (transliterate them, never translate or rename them). Translate it into English and expand it into one concise, detailed video prompt "
    "(about 40-90 words) that describes the scene, the motion of the subjects, camera movement, lighting and atmosphere. "
    "If a visual style is given, weave it in naturally. Do not add text, subtitles, logos or watermarks. "
    "Output only the final prompt text, with no quotes, labels or commentary."
) + pe.MEDIA_FIDELITY_RULES

# V2V: the enhancer cannot see the attached clip, so it must not invent a new scene or camera.
V2V_ENHANCE_RULES = (
    " VIDEO-TO-VIDEO EDIT: the result is an edited version of an existing video that you cannot see. "
    "Preserve the original video's composition, background, setting, camera angle, camera motion and subjects. "
    "Describe ONLY the modification or effect the user requested, applied to the existing scene and subjects "
    "(for example: which objects change and how). Do not invent a new scene, new subjects, new locations, "
    "scene transitions, dramatic lighting shifts, or camera moves such as rapid or shaky camera, zooms, pans "
    "or orbits, unless the user explicitly asked for them. Keep it concise (about 25-60 words)."
)


def enhance_prompt(prompt, style="default", model="", mode="t2v", ollama=None, timeout=None, cancel=None,
                   context="", reference=None):
    """Ask the local chat model to expand the request into an English video prompt.

    Returns (prompt, enhanced). The model does the rewriting: the request is translated into
    English and expanded into a cinematic scene description (subjects, motion, camera, lighting,
    atmosphere, style). Falls back to the original prompt only when Ollama cannot produce an
    answer after several attempts. Raises VideoCancelled if Stop was pressed while waiting.
    """
    prompt = (prompt or "").strip()
    if not prompt or not model:
        return prompt, False
    if cancel is not None and cancel.is_set():
        raise VideoCancelled("cancelled")
    style_label = (STYLES.get(style) or STYLES["default"])["label"]
    mode_label = {"t2v": "text-to-video", "i2v": "image-to-video (animate the attached image)",
                  "v2v": "video-to-video restyling of the attached video"}.get(mode, "text-to-video")
    header = "Mode: " + mode_label + "\nStyle preset: " + style_label
    context = (context or "").strip()

    system = ENHANCE_SYSTEM + (V2V_ENHANCE_RULES if mode == "v2v" else "")
    visual_images, visual_note = [], ""
    if reference:
        import vision
        try:
            visual_images, visual_note = vision.reference_context(
                reference, model, ollama or ig.OLLAMA_URL, cancel=cancel)
        except vision.Cancelled:
            raise VideoCancelled("cancelled")
        except Exception:
            visual_images, visual_note = [], ""

    def ask(ctx):
        user = {"role": "user", "content": pe.media_user_message(prompt, ctx, header)}
        if visual_note:
            user["content"] += "\n\n" + visual_note
        if visual_images:
            user["images"] = list(visual_images)
        messages = [{"role": "system", "content": system}, user]
        return pe.chat_text(messages, model, base=ollama or ig.OLLAMA_URL,
                            timeout=pe.MEDIA_TIMEOUT if timeout is None else timeout,
                            cancel=cancel, cancelled_exc=VideoCancelled, kind="prompt", english=True,
                            cleaner=clean, options={"temperature": 0.4})

    def clean(raw):
        text = pe.clean_enhanced(raw, "prompt").strip('"\'` \\n')
        text = re.sub(r"^(?:final prompt|prompt)\s*:\s*", "", text, flags=re.I).strip()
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

def _saved_outputs(outputs, preferred_node=None):
    """Yield ComfyUI history output entries that were written by a save node.

    ComfyUI 0.46 also reports loader nodes (LoadVideo, ...) in history outputs with
    type "input", and previews use type "temp". Only type "output" is a generated result.
    The preferred save node (if given) is yielded first, whatever the dict order.
    """
    if not isinstance(outputs, dict):
        return
    ids = list(outputs)
    if preferred_node is not None and str(preferred_node) in outputs:
        ids.remove(str(preferred_node))
        ids.insert(0, str(preferred_node))
    for nid in ids:
        node = outputs.get(nid)
        if isinstance(node, dict):
            yield nid, node


def _is_saved(item):
    return isinstance(item, dict) and str(item.get("type", "output") or "output") == "output"


def _first_video(outputs, preferred_node="91"):
    """The generated video from SaveVideo (node 91); never the LoadVideo source (type "input")."""
    for _nid, node in _saved_outputs(outputs, preferred_node):
        for key in ("images", "video", "gifs", "videos"):
            for im in node.get(key) or []:
                if (_is_saved(im)
                        and str(im.get("filename", "")).lower().endswith((".mp4", ".webm", ".mkv", ".mov"))):
                    return im
    return None


def _wait_video(base, prompt_id, client_id, steps, on_progress, cancel, timeout=1800):
    host, port = ig._host_port(base)
    try:
        ws = ig._ws_connect(host, port, f"/ws?clientId={client_id}", timeout=10)
    except Exception:
        ws = None
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cancel is not None and cancel.is_set():
            ig.interrupt(base)
            raise VideoCancelled("cancelled")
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
                    raise VideoError(d.get("exception_message") or "ComfyUI execution error")
        else:
            time.sleep(0.4)
        try:
            hist = ig._http_json("GET", ig._url(base, f"/history/{prompt_id}"), timeout=5)
        except ig.ComfyOffline:
            raise VideoError("ComfyUI stopped while generating the video")
        except Exception:
            hist = {}
        if prompt_id in hist:
            entry = hist[prompt_id]
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                msgs = status.get("messages") or []
                if ig.status_interrupted(msgs) and cancel is not None and cancel.is_set():
                    raise VideoCancelled("cancelled")
                raise VideoError(ig._format_status_error(msgs) or "ComfyUI job failed")
            meta = _first_video(entry.get("outputs") or {})
            if meta:
                return meta
            if status.get("completed"):
                raise VideoError("ComfyUI finished without a video")
    raise VideoError("Timed out waiting for ComfyUI")


def _generate_one(prompt, dest, model_id, style, seconds, mode, image_path, video_path, strength, seed, base,
                  on_progress, cancel):
    """One ComfyUI pass (at most 5 s). Writes dest without style post-processing."""
    info = model_info(model_id)
    image_name = stage_input(image_path) if mode == "i2v" and image_path else ""
    video_name = prepare_source_video(video_path, model_id, seconds) if mode == "v2v" and video_path else ""
    src_w, src_h = 0, 0
    if mode == "v2v" and video_path:
        src_w, src_h = source_size(video_path)
    elif mode == "i2v" and image_path:
        src_w, src_h = source_size(image_path)
    width, height = target_size(model_id, src_w, src_h)
    wf = build_workflow(model_id, prompt, style, seconds, seed, mode, image_name, video_name, strength,
                        width=width, height=height)
    client_id = uuid.uuid4().hex
    if on_progress:
        on_progress(0.06, "Queued")
    try:
        submitted = ig._http_json("POST", ig._url(base, "/prompt"), {"prompt": wf, "client_id": client_id}, timeout=30)
    except ig.ComfyOffline as e:
        raise VideoError("ComfyUI is not running. Start the comfyui service and try again.") from e
    except ig.ComfyError as e:
        raise VideoError(str(e)) from e
    prompt_id = submitted.get("prompt_id")
    if not prompt_id:
        raise VideoError(f"ComfyUI rejected the workflow: {submitted.get('node_errors') or submitted}")
    meta = _wait_video(base, prompt_id, client_id, info["steps"], on_progress, cancel)
    if on_progress:
        on_progress(0.93, "Saving")
    data = ig._download_output(base, meta)
    Path(dest).write_bytes(data)
    for n in (image_name, video_name):
        if n:
            try:
                (INPUT_DIR / n).unlink()
            except OSError:
                pass
    return Path(dest)


def generate(prompt, dest, model_id=DEFAULT_MODEL, style="default", seconds=3, mode="t2v",
             image_path="", video_path="", strength=0.6, seed=None, base=COMFY_URL,
             on_progress=None, cancel=None):
    info = model_info(model_id)
    if mode not in info["modes"]:
        raise VideoError(f"{info['label']} does not support this mode")
    missing = missing_files(model_id)
    if missing:
        raise VideoError("Video model is not downloaded yet: " + ", ".join(f["name"] for f in missing))
    st = ig.ping(base)
    if not st.get("ok"):
        raise VideoError("ComfyUI is not running. Start the comfyui service and try again.")
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if on_progress:
        on_progress(0.02, "Freeing the GPU")
    ig.unload_ollama()
    if cancel is not None and cancel.is_set():
        raise VideoCancelled("cancelled")
    seconds = float(positive(seconds, DEFAULT_SECONDS))
    if strength is None:
        strength = DEFAULT_V2V_STRENGTH if mode == "v2v" else 0.6
    if seconds > SEGMENT_SECONDS and mode != "v2v":
        return generate_chained(prompt, dest, model_id, style, seconds, mode, image_path, strength, seed, base,
                                on_progress, cancel)
    if mode == "v2v":
        seconds = min(seconds, SEGMENT_SECONDS)  # restyling an attached clip stays within one 5 s pass
    t0 = time.time()
    _generate_one(prompt, dest, model_id, style, seconds, mode, image_path, video_path, strength, seed, base,
                  on_progress, cancel)
    if style == "pixel":
        if on_progress:
            on_progress(0.96, "Sharpening pixel art")
        pixelate(dest, dest)
    return {"path": str(dest), "model": model_id, "label": info["label"], "seed": seed,
            "elapsed_s": round(time.time() - t0, 1), "mode": mode, **probe(dest)}


# ------------------------------------------------------------------ multi-segment chaining

def plan_segments(seconds, segment=SEGMENT_SECONDS):
    """Split a duration into segments of at most `segment` seconds; the last one takes the remainder."""
    seconds = float(positive(seconds, DEFAULT_SECONDS))
    segment = float(positive(segment, SEGMENT_SECONDS))
    if seconds <= segment:
        return [seconds]
    n = int(-(-seconds // segment))
    parts = [float(segment)] * (n - 1)
    last = round(seconds - segment * (n - 1), 3)
    parts.append(last if last > 0.05 else float(segment))
    return parts


def frame_total(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                              "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=60)
        return int((out.stdout or "0").strip().split(",")[0] or 0)
    except Exception:
        return 0


def extract_last_frame(video, dest, cancel=None):
    """Save the exact last frame of a clip as PNG."""
    n = frame_total(video)
    dest = Path(dest)
    if n > 0:
        _run_ffmpeg(["-i", str(video), "-vf", f"select=eq(n\\,{n - 1})", "-frames:v", "1",
                     str(dest)], cancel)
    if n <= 0 or not dest.exists():
        _run_ffmpeg(["-sseof", "-0.2", "-i", str(video), "-update", "1", str(dest)], cancel)
    if not dest.exists():
        raise VideoError("Could not extract the last frame of the segment")
    return dest


def concat_drop_first(segments, dest, fps, cancel=None):
    """Concatenate LTX segments, dropping the duplicated first frame of segments 2..N."""
    fps = _fps_text(fps)
    args, parts = [], []
    for i, seg in enumerate(segments):
        args += ["-i", str(seg)]
        if i == 0:
            parts.append(f"[{i}:v]fps={fps},setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
        else:
            parts.append(f"[{i}:v]fps={fps},trim=start_frame=1,setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
    chain = "".join(f"[v{i}]" for i in range(len(segments)))
    fc = ";".join(parts) + f";{chain}concat=n={len(segments)}:v=1:a=0[out]"
    _run_ffmpeg([*args, "-filter_complex", fc, "-map", "[out]", "-c:v", "libx264", "-crf", "16",
                 "-pix_fmt", "yuv420p", "-r", str(fps), str(dest)], cancel)
    return Path(dest)


def xfade_segments(segments, dest, fps, fade=XFADE_SECONDS, cancel=None):
    """Stitch Wan segments with a smooth fade of `fade` seconds between neighbours."""
    fps = _fps_text(fps)
    fade = positive(fade, XFADE_SECONDS)
    if len(segments) == 1:
        shutil.copy2(segments[0], dest)
        return Path(dest)
    args, parts = [], []
    durs = []
    for i, seg in enumerate(segments):
        args += ["-i", str(seg)]
        parts.append(f"[{i}:v]fps={fps},setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
        durs.append(probe(seg)["duration"] or SEGMENT_SECONDS)
    prev = "v0"
    total = durs[0]
    for i in range(1, len(segments)):
        f = min(fade, max(0.05, durs[i] / 2), max(0.05, total / 2))
        offset = max(0.0, total - f)
        label = f"x{i}"
        parts.append(f"[{prev}][v{i}]xfade=transition=fade:duration={f:.3f}:offset={offset:.3f}[{label}]")
        prev = label
        total = total + durs[i] - f
    fc = ";".join(parts)
    _run_ffmpeg([*args, "-filter_complex", fc, "-map", f"[{prev}]", "-c:v", "libx264", "-crf", "16",
                 "-pix_fmt", "yuv420p", "-r", str(fps), str(dest)], cancel)
    return Path(dest)


def stitch_segments(model_id, segments, dest, cancel=None):
    fps = fps_of(model_info(model_id))
    if len(segments) == 1:
        shutil.copy2(segments[0], dest)
        return Path(dest)
    if model_info(model_id)["id"] == "ltx-2b":
        return concat_drop_first(segments, dest, fps, cancel)
    return xfade_segments(segments, dest, fps, XFADE_SECONDS, cancel)


def generate_chained(prompt, dest, model_id, style, seconds, mode, image_path, strength, seed, base,
                     on_progress, cancel):
    """Generate a video longer than 5 s as 5 s segments and stitch them.

    LTX-Video: every next segment is image-to-video from the previous segment's last frame.
    Wan 2.1 (text-to-video only): independent segments joined with a 0.3 s crossfade.
    On Stop after at least one finished segment, the finished part is stitched to <stem>.partial.mp4.
    """
    info = model_info(model_id)
    dest = Path(dest)
    parts = plan_segments(seconds)
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    n = len(parts)
    work = dest.parent / f"{dest.stem}_segments_{uuid.uuid4().hex[:6]}"
    work.mkdir(parents=True, exist_ok=True)
    segments, frames = [], []
    t0 = time.time()
    stopped = False

    def seg_progress(k):
        def cb(frac, stage):
            if on_progress:
                pct = int(round(max(0.0, min(1.0, float(frac))) * 100))
                on_progress(min(0.95, (k + max(0.0, min(1.0, float(frac)))) / n), f"Segment {k + 1}/{n} · {pct}%")
        return cb

    try:
        for k, secs in enumerate(parts):
            if cancel is not None and cancel.is_set():
                stopped = True
                break
            seg = work / f"seg{k + 1}.mp4"
            seg_mode, seg_image = mode, image_path
            if k > 0 and info["id"] == "ltx-2b":
                frame = work / f"last{k}.png"
                extract_last_frame(segments[-1], frame, cancel)
                frames.append(frame)
                seg_mode, seg_image = "i2v", str(frame)
            if on_progress:
                on_progress(k / n, f"Segment {k + 1}/{n} · 0%")
            try:
                _generate_one(prompt, seg, model_id, style, secs, seg_mode, seg_image, "", strength,
                              int(seed) + k, base, seg_progress(k), cancel)
            except VideoCancelled:
                stopped = True
                break
            except Exception:
                if cancel is not None and cancel.is_set():
                    stopped = True
                    break
                raise
            segments.append(seg)
        if stopped and not segments:
            raise VideoCancelled("cancelled")
        if on_progress:
            on_progress(0.96, f"Stitching {len(segments)} segment{'s' if len(segments) != 1 else ''}…")
        out = dest if not stopped else dest.with_name(dest.stem + ".partial.mp4")
        try:
            stitch_segments(model_id, segments, out, None if stopped else cancel)
        except VideoCancelled:
            stopped = True
            out = dest.with_name(dest.stem + ".partial.mp4")
            stitch_segments(model_id, segments, out, None)
        if style == "pixel":
            if on_progress:
                on_progress(0.98, "Sharpening pixel art")
            pixelate(out, out, cancel=None)
        return {"path": str(out), "model": model_id, "label": info["label"], "seed": seed,
                "elapsed_s": round(time.time() - t0, 1), "mode": mode, "segments": len(segments),
                "planned_segments": n, "partial": stopped, "stopped": stopped, **probe(out)}
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ ffmpeg editing

FONT_CANDIDATES = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                   "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def _font():
    for f in FONT_CANDIDATES:
        if os.path.isfile(f):
            return f
    return ""


def _run_ffmpeg(args, cancel=None):
    p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    while True:
        try:
            _, err = p.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                p.kill()
                p.communicate()
                raise VideoCancelled("cancelled")
    if p.returncode != 0:
        raise VideoError("ffmpeg failed: " + (err or b"").decode("utf-8", "replace").strip()[:300])


def pixelate(src, dest, block=6, colors=32, cancel=None):
    """Crisp pixel-art look: downscale with nearest neighbour, limit the palette, upscale back with nearest."""
    src, dest = Path(src), Path(dest)
    info = probe(src)
    w, h = int(positive(info.get("width"), 768)), int(positive(info.get("height"), 512))
    block = max(1, int(positive(block, 6)))
    colors = max(2, min(256, int(positive(colors, 32))))
    sw, sh = max(16, w // block), max(16, h // block)
    tmp = dest.with_name(dest.stem + ".pixel.tmp.mp4")
    vf = (f"scale={sw}:{sh}:flags=neighbor,split[a][b];[b]palettegen=max_colors={colors}[p];"
          f"[a][p]paletteuse=dither=none,scale={sw * block}:{sh * block}:flags=neighbor")
    _run_ffmpeg(["-i", str(src), "-filter_complex", vf, "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
                 "-c:a", "copy", str(tmp)], cancel)
    tmp.replace(dest)
    return dest


def _esc_text(s):
    return (s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")
             .replace("\n", " "))


POSITIONS = {
    "center": ("(w-text_w)/2", "(h-text_h)/2"),
    "top": ("(w-text_w)/2", "h*0.08"),
    "bottom": ("(w-text_w)/2", "h-text_h-h*0.08"),
    "top-left": ("w*0.04", "h*0.06"),
    "top-right": ("w-text_w-w*0.04", "h*0.06"),
    "bottom-left": ("w*0.04", "h-text_h-h*0.06"),
    "bottom-right": ("w-text_w-w*0.04", "h-text_h-h*0.06"),
}
OVERLAY_POS = {
    "top-left": ("W*0.03", "H*0.03"), "top-right": ("W-w-W*0.03", "H*0.03"),
    "bottom-left": ("W*0.03", "H-h-H*0.03"), "bottom-right": ("W-w-W*0.03", "H-h-H*0.03"),
    "center": ("(W-w)/2", "(H-h)/2"),
}


def parse_edit(text):
    """Detect ffmpeg edit requests. Returns a list of operations or []."""
    t = (text or "").lower()
    ops = []
    m = re.search(r"(?:trim|cut|обрежь|обрезать|вырежи|вырезать|оставь)\D{0,30}?(\d+(?:[.,]\d+)?)\s*(?:s|sec|seconds?|с|сек\w*)?\s*(?:-|–|—|to|до)\s*(\d+(?:[.,]\d+)?)", t)
    if m:
        ops.append({"op": "trim", "start": float(m.group(1).replace(",", ".")), "end": float(m.group(2).replace(",", "."))})
    else:
        m = re.search(r"(?:first|первые|первых)\s*(\d+(?:[.,]\d+)?)\s*(?:s|sec|seconds?|с|сек)", t)
        if m and re.search(r"trim|cut|обреж|выреж|остав|keep", t):
            ops.append({"op": "trim", "start": 0.0, "end": float(m.group(1).replace(",", "."))})
    m = re.search(r"(?:speed\s*up|faster|ускор\w*)(?:\D{0,12}?(\d+(?:[.,]\d+)?)\s*(?:x|х|раз\w*)?)?", t)
    if m:
        ops.append({"op": "speed", "factor": float(m.group(1).replace(",", ".")) if m.group(1) else 2.0})
    else:
        m = re.search(r"(?:slow\s*down|slow[- ]?mo(?:tion)?|slower|замедл\w*)(?:\D{0,12}?(\d+(?:[.,]\d+)?)\s*(?:x|х|раз\w*)?)?", t)
        if m:
            ops.append({"op": "speed", "factor": 1.0 / (float(m.group(1).replace(",", ".")) if m.group(1) else 2.0)})
        else:
            m = re.search(r"(?:speed|скорост\w*)\D{0,8}?(\d+(?:[.,]\d+)?)\s*(?:x|х)", t)
            if m:
                ops.append({"op": "speed", "factor": float(m.group(1).replace(",", "."))})
    m = re.search(r"(?:text|title|caption|watermark|надпись|надписью|текст|заголовок|титр\w*|водяной знак)\s*[:\-—]?\s*[\"“«']([^\"”»']+)[\"”»']", text or "", re.I)
    if not m:
        m = re.search(r"(?:add|put|write|overlay|добавь|напиши|наложи)\s+(?:a\s+|the\s+)?(?:text|title|caption|watermark|надпись|текст|заголовок)\s+(.+)$", text or "", re.I)
    if m:
        label = m.group(1).strip().strip(".!")
        pos = "bottom-right" if re.search(r"watermark|водяной", t) else "bottom"
        if re.search(r"\btop\b|сверху|вверху", t):
            pos = "top"
        elif re.search(r"\bcenter|middle|центр|посередине", t):
            pos = "center"
        if label:
            ops.append({"op": "text", "text": label, "position": pos})
    if re.search(r"logo|логотип|watermark image|наложи (картинк|изображ|логотип)|overlay (the )?(image|logo|picture)|добавь (картинк|логотип)", t):
        pos = "bottom-right"
        if re.search(r"top[- ]left|слева сверху|верхн\w* лев", t):
            pos = "top-left"
        elif re.search(r"top|сверху", t):
            pos = "top-right"
        elif re.search(r"bottom[- ]left|слева снизу", t):
            pos = "bottom-left"
        elif re.search(r"center|центр", t):
            pos = "center"
        ops.append({"op": "overlay", "position": pos})
    if re.search(r"pixel|пиксель|пиксел", t):
        ops.append({"op": "pixel"})
    elif re.search(r"retro|ретро|vhs|vintage|винтаж|black and white|ч/б|черно-бел|чёрно-бел|grayscale", t):
        ops.append({"op": "retro", "mono": bool(re.search(r"black and white|ч/б|черно-бел|чёрно-бел|grayscale", t))})
    if re.search(r"mute|без звука|убери звук|убрать звук|выключи звук|отключи звук|заглуши|remove (?:the )?(?:audio|sound)|no sound", t):
        ops.append({"op": "mute"})
    if re.search(r"\breverse\b|backwards|в обратн\w* (?:порядке|направлении)|задом напер[её]д|реверс|отмотай назад", t):
        ops.append({"op": "reverse"})
    if re.search(r"rotate|поверн\w*|поворот", t):
        if re.search(r"180", t):
            ops.append({"op": "rotate", "degrees": 180})
        elif re.search(r"counter-?clockwise|anticlockwise|против часов|влево|left|налево", t):
            ops.append({"op": "rotate", "degrees": 270})
        else:
            ops.append({"op": "rotate", "degrees": 90})
    elif re.search(r"\bflip\b|mirror|отзеркал\w*|зеркал\w*|отраз\w*|переверн\w*", t):
        vertical = bool(re.search(r"vertical|вверх ногами|по вертикали|переверн\w*|upside", t))
        ops.append({"op": "flip", "axis": "v" if vertical else "h"})
    if re.search(r"\bcrop\b|кроп\w*|кадрируй\w*|обрежь края|обрезать края", t):
        m = re.search(r"(\d+)\s*[:xх/]\s*(\d+)", t)
        aspect = (int(m.group(1)), int(m.group(2))) if m else (1, 1)
        ops.append({"op": "crop", "aspect": list(aspect)})
    m = re.search(r"(?:resize|scale|измени размер|поменяй размер|уменьши|увеличь|разрешени\w*)\D{0,20}?(\d{3,4})\s*(?:p\b|px|пикс)?", t)
    if m and re.search(r"resize|scale|размер|уменьши|увеличь|разрешени|\d+p\b", t):
        ops.append({"op": "resize", "height": int(m.group(1))})
    elif re.search(r"\b(?:resize|downscale)\b|уменьши (?:видео|ролик)|измени размер", t):
        ops.append({"op": "resize", "height": 480})
    if re.search(r"stabili[sz]e|стабилизир\w*|убери тряск\w*|deshake", t):
        ops.append({"op": "stabilize"})
    if re.search(r"\bblur\b|размой|размыть|размыти\w*|блюр", t) and not re.search(r"убери размыт|remove blur|deblur", t):
        ops.append({"op": "blur"})
    if re.search(r"fade[ -]?in|fade[ -]?out|\bfade\b|плавн\w* (?:появлен\w*|исчезан\w*)|затемнени\w*|фейд", t):
        ops.append({"op": "fade", "in": not re.search(r"fade[ -]?out", t) or bool(re.search(r"fade[ -]?in", t)),
                    "out": not re.search(r"fade[ -]?in", t) or bool(re.search(r"fade[ -]?out", t))})
    if re.search(r"loop|зацикл\w*|повтор\w* (?:видео|ролик)|repeat", t) and not re.search(r"reverse", t):
        m = re.search(r"(\d+)\s*(?:times|раз)", t)
        ops.append({"op": "loop", "count": max(2, min(6, int(m.group(1)))) if m else 2})
    if re.search(r"\b(?:concat\w*|merge|join|stitch|combine)\b.*\b(?:videos?|clips?)\b|\b(?:videos?|clips?)\b.*\b(?:concat\w*|merge|join|stitch)\b|"
                 r"склей\w*|склеи\w*|объедини\w* (?:видео|ролик\w*|клип\w*)|соедини\w* (?:видео|ролик\w*)", t):
        ops.append({"op": "concat"})
    if re.search(r"add (?:audio|music|sound|a song|track)|добавь (?:звук|музык\w*|аудио|песн\w*|трек)|наложи (?:музык\w*|звук|аудио)|поставь музык\w*", t):
        ops.append({"op": "audio"})
    if re.search(r"sepia|сепия", t) and not any(o["op"] == "retro" for o in ops):
        ops.append({"op": "sepia"})
    return ops



def _concat_videos(paths, dest, cancel=None):
    """Join videos end to end, scaling each to the first video's size."""
    info = probe(paths[0])
    w, h = info["width"] or 768, info["height"] or 512
    w -= w % 2
    h -= h % 2
    args = []
    for p in paths:
        args += ["-i", str(p)]
    parts = []
    for i in range(len(paths)):
        parts.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24[v{i}]")
    chain = "".join(f"[v{i}]" for i in range(len(paths)))
    fc = ";".join(parts) + f";{chain}concat=n={len(paths)}:v=1:a=0[out]"
    _run_ffmpeg([*args, "-filter_complex", fc, "-map", "[out]", "-c:v", "libx264", "-crf", "18",
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(dest)], cancel)


def edit_video(src, dest, ops, overlay_image="", cancel=None, on_progress=None, extra_videos=None, audio_path=""):
    """Apply ffmpeg operations in order. Returns the output path."""
    src, dest = Path(src), Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cur = src
    temps = []
    try:
        for i, op in enumerate(ops):
            if cancel is not None and cancel.is_set():
                raise VideoCancelled("cancelled")
            if on_progress:
                on_progress(0.1 + 0.8 * i / max(1, len(ops)), f"Editing: {op['op']}")
            out = dest if i == len(ops) - 1 else dest.with_name(f"{dest.stem}.step{i}.mp4")
            if out != dest:
                temps.append(out)
            kind = op["op"]
            common_out = ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
            if kind == "trim":
                _run_ffmpeg(["-ss", str(op["start"]), "-to", str(op["end"]), "-i", str(cur), *common_out,
                             "-c:a", "aac", str(out)], cancel)
            elif kind == "speed":
                f = max(0.25, min(8.0, float(op["factor"])))
                has_audio = _has_audio(cur)
                args = ["-i", str(cur), "-vf", f"setpts=PTS/{f}"]
                if has_audio:
                    tempo, chain = f, []
                    while tempo > 2.0:
                        chain.append("atempo=2.0"); tempo /= 2.0
                    while tempo < 0.5:
                        chain.append("atempo=0.5"); tempo /= 0.5
                    chain.append(f"atempo={tempo:.4f}")
                    args += ["-af", ",".join(chain), "-c:a", "aac"]
                else:
                    args += ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "text":
                x, y = POSITIONS.get(op.get("position") or "bottom", POSITIONS["bottom"])
                font = _font()
                draw = (f"drawtext=text='{_esc_text(op['text'])}':x={x}:y={y}:fontsize=h/12:"
                        f"fontcolor=white:borderw=3:bordercolor=black@0.8:box=1:boxcolor=black@0.35:boxborderw=10")
                if font:
                    draw += f":fontfile='{font}'"
                _run_ffmpeg(["-i", str(cur), "-vf", draw, *common_out, "-c:a", "copy", str(out)], cancel)
            elif kind == "overlay":
                if not overlay_image:
                    raise VideoError("Attach an image (logo) together with the video to overlay it.")
                x, y = OVERLAY_POS.get(op.get("position") or "bottom-right", OVERLAY_POS["bottom-right"])
                vw = probe(cur)["width"] or 768
                fc = f"[1:v]scale={max(32, vw // 5)}:-1[lg];[0:v][lg]overlay={x}:{y}"
                _run_ffmpeg(["-i", str(cur), "-i", str(overlay_image), "-filter_complex", fc, *common_out,
                             "-c:a", "copy", str(out)], cancel)
            elif kind == "pixel":
                pixelate(cur, out, cancel=cancel)
            elif kind == "retro":
                vf = "hue=s=0,curves=preset=vintage" if op.get("mono") else \
                    "curves=preset=vintage,noise=alls=8:allf=t,vignette=PI/5"
                _run_ffmpeg(["-i", str(cur), "-vf", vf, *common_out, "-c:a", "copy", str(out)], cancel)
            elif kind == "mute":
                _run_ffmpeg(["-i", str(cur), "-c:v", "copy", "-an", str(out)], cancel)
            elif kind == "reverse":
                args = ["-i", str(cur), "-vf", "reverse"]
                args += ["-af", "areverse", "-c:a", "aac"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "rotate":
                deg = int(op.get("degrees") or 90) % 360
                vf = {90: "transpose=1", 180: "transpose=1,transpose=1", 270: "transpose=2"}.get(deg, "transpose=1")
                args = ["-i", str(cur), "-vf", vf]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "flip":
                args = ["-i", str(cur), "-vf", "vflip" if op.get("axis") == "v" else "hflip"]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "crop":
                aw, ah = (op.get("aspect") or [1, 1])[:2]
                aw, ah = max(1, int(aw)), max(1, int(ah))
                vf = (f"crop='if(gt(iw/ih,{aw}/{ah}),ih*{aw}/{ah},iw)':'if(gt(iw/ih,{aw}/{ah}),ih,iw*{ah}/{aw})'")
                args = ["-i", str(cur), "-vf", vf]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "resize":
                h = max(64, min(2160, int(op.get("height") or 480)))
                h -= h % 2
                args = ["-i", str(cur), "-vf", f"scale=-2:{h}"]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "stabilize":
                args = ["-i", str(cur), "-vf", "deshake"]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "blur":
                args = ["-i", str(cur), "-vf", "gblur=sigma=8"]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "sepia":
                args = ["-i", str(cur), "-vf", "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131"]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "fade":
                dur = float(probe(cur).get("duration") or 0) or 3.0
                parts = []
                if op.get("in", True):
                    parts.append("fade=t=in:st=0:d=0.6")
                if op.get("out", True):
                    parts.append(f"fade=t=out:st={max(0.0, dur - 0.6):.3f}:d=0.6")
                args = ["-i", str(cur), "-vf", ",".join(parts) or "null"]
                args += ["-c:a", "copy"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "loop":
                n = max(2, min(6, int(op.get("count") or 2)))
                args = ["-stream_loop", str(n - 1), "-i", str(cur)]
                args += ["-c:a", "aac"] if _has_audio(cur) else ["-an"]
                _run_ffmpeg([*args, *common_out, str(out)], cancel)
            elif kind == "concat":
                extra = [Path(v) for v in (extra_videos or []) if v and Path(v) != Path(src)]
                if not extra:
                    raise VideoError("Attach a second video to join them.")
                _concat_videos([Path(cur), *extra], out, cancel)
            elif kind == "audio":
                if not audio_path:
                    raise VideoError("Attach an audio file together with the video to add it.")
                _run_ffmpeg(["-i", str(cur), "-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0",
                             "-c:v", "copy", "-c:a", "aac", "-shortest", str(out)], cancel)
            else:
                raise VideoError(f"Unknown edit: {kind}")
            cur = out
        if cur != dest:
            shutil.copy2(cur, dest)
    finally:
        for t in temps:
            try:
                t.unlink()
            except OSError:
                pass
    return dest


def _has_audio(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                              "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=30)
        return bool(out.stdout.strip())
    except Exception:
        return False


def poster(video, dest, at=0.2):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=640:-2", str(dest)], capture_output=True, timeout=60)
    if r.returncode != 0 or not dest.exists():
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-frames:v", "1", "-vf", "scale=640:-2",
                        str(dest)], capture_output=True, timeout=60)
    return dest if dest.exists() else None
