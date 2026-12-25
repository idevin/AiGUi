"""Video: local video generation (text / image / video to video) and ffmpeg editing through ComfyUI."""
from __future__ import annotations

import re

import video_gen as vg

from . import Plugin

_VIDEO_WORD = r"(?:video|videos|clip|clips|movie|animation|видео|ролик\w*|клип\w*|анимаци\w*|мультик\w*)"
_MAKE = (r"(?:generate|make|create|render|produce|animate|сгенерируй|сгенери|сгенерить|сгенерь|сделай|создай|"
         r"создать|оживи|оживить|анимируй)")

GEN_RE = re.compile(
    r"^\s*/video\b"
    r"|\b" + _MAKE + r"\b[^.!?\n]{0,40}?\b" + _VIDEO_WORD + r"\b"
    r"|\b(?:text|image)[- ]to[- ]video\b"
    r"|\b(?:restyle|re-style|restyling)\b"
    r"|\b(?:переделай|переделать|перерисуй|стилизуй)\b[^.!?\n]{0,30}\b(?:видео|ролик\w*|клип\w*)\b"
    r"|\b(?:animate|оживи|оживить|анимируй)\b",
    re.I)

EDIT_RE = re.compile(
    r"\b(?:trim|cut|speed\s*up|slow\s*down|faster|slower|watermark|overlay|logo|mute|retro|pixel\w*|filter|"
    r"обрежь|обрезать|вырежи|вырезать|ускор\w*|замедл\w*|надпись|водяной знак|наложи|логотип|пиксель\w*|пиксел\w*|"
    r"ретро|убери звук|без звука|добавь текст|add text|add title)\b",
    re.I)

_LEAD_RE = re.compile(
    r"^\s*(?:/video\s*|" + _MAKE + r"\s+(?:мне\s+|please\s+)?(?:a\s+|an\s+|the\s+)?(?:test\s+|тестов\w+\s+)?"
    r"(?:коротк\w+\s+)?" + _VIDEO_WORD + r"?\s*(?:ролик\w*\s*)?(?:of|with|где|в котором|:|,)?\s*)",
    re.I)


def is_edit_request(text, has_video):
    return bool(has_video and EDIT_RE.search(text or "") and vg.parse_edit(text))


def is_video_request(text, has_video=False, has_image=False):
    t = text or ""
    if is_edit_request(t, has_video):
        return True
    if GEN_RE.search(t):
        return True
    if has_video and re.search(r"\b(?:restyle|style|стил\w*|переделай|перерисуй|anime|аниме|pixel|пиксель)\b", t, re.I):
        return True
    return False


def clean_prompt(text):
    t = (text or "").strip()
    t = re.sub(r"^\s*/video\s*", "", t, flags=re.I)
    t2 = _LEAD_RE.sub("", t, count=1).strip(" ,:.-")
    t2 = re.sub(r"^(?:макс\w*\.?\s+)?(?:продолжительност\w*|длительност\w*|duration|length)\s*[:\-—]?\s*", "", t2, flags=re.I)
    t2 = t2.strip(" ,:.-")
    return t2 or t


def parse_duration(text):
    """Explicit clip length from the chat text ("10 секунд", "15s", "30 sec"), or 0 if none is given."""
    t = (text or "").lower()
    found = re.findall(r"(?<![\d.,:])(\d+)\s*(?:s\b|sec\b|secs\b|seconds?\b|сек\w*|с\b)", t)
    vals = [int(v) for v in found if 1 <= int(v) <= 30]
    if len(set(vals)) != 1:
        return 0.0
    return float(vals[0])


def detect_style(text):
    t = (text or "").lower()
    if re.search(r"pixel|пиксель|пиксел", t):
        return "pixel"
    if re.search(r"anime|аниме", t):
        return "anime"
    if re.search(r"\b2d\b|cartoon|мульт|2д|рисован", t):
        return "2d"
    if re.search(r"cinematic|кинематограф|киношн", t):
        return "cinematic"
    return ""


class VideoPlugin(Plugin):
    id = "video"
    name = "Video"
    description = ("Generate short videos locally with ComfyUI: text-to-video, image-to-video (attach an image) "
                   "and video restyling (attach a video). With a video attached you can also edit it: trim, "
                   "change speed, add text or a logo, pixel-art or retro filters. Turning the skill on downloads "
                   "the selected model.")
    icon = "skill-video.svg"
    panel = "video"
    default_enabled = False
    settings = (
        {"key": "model", "label": "Model", "type": "choice", "default": vg.DEFAULT_MODEL,
         "choices": [{"value": k, "label": v["label"]} for k, v in vg.MODELS.items()]},
        {"key": "style", "label": "Style", "type": "choice", "default": "default",
         "choices": [{"value": k, "label": v["label"]} for k, v in vg.STYLES.items()]},
        {"key": "duration", "label": "Duration", "type": "choice", "default": "3",
         "choices": [{"value": d, "label": f"{d} s"} for d in vg.DURATIONS]},
        {"key": "strength", "label": "Restyle strength", "type": "choice", "default": "0.6",
         "choices": [{"value": "0.4", "label": "Light (0.4)"}, {"value": "0.6", "label": "Medium (0.6)"},
                     {"value": "0.8", "label": "Strong (0.8)"}]},
        {"key": "enhance", "label": "Enhance prompt", "type": "bool", "default": True,
         "help": "Let the chat model turn your request into a detailed English video prompt before generating"},
    )

    def status(self):
        host = self.host
        snap = host.video_download_snapshot() if hasattr(host, "video_download_snapshot") else {}
        model = self.get("model")
        label = vg.model_info(model)["label"]
        if snap.get("running") and snap.get("model") == model:
            if snap.get("state") == "waiting_network":
                return True, f"Waiting for network… ({snap.get('percent', 0)}%)"
            return True, (f"Downloading {snap.get('file', '')} {snap.get('percent', 0)}% "
                          f"({vg.fmt_mb(snap.get('done'))} / {vg.fmt_mb(snap.get('total'))})…")
        if snap.get("state") == "error" and snap.get("model") == model:
            return False, f"Download failed: {snap.get('error', '')}"[:120]
        if not vg.model_ready(model):
            return False, f"{label}: not downloaded"
        if hasattr(host, "_comfy_online") and not host._comfy_online:
            return False, f"{label}: ready · ComfyUI offline"
        return True, f"{label}: ready"

    def download_info(self):
        host = self.host
        snap = host.video_download_snapshot() if hasattr(host, "video_download_snapshot") else {}
        model = self.get("model")
        missing = vg.missing_files(model)
        if snap.get("running") and snap.get("model") == model and snap.get("state") == "waiting_network":
            state, text = "waiting_network", f"Waiting for network… ({snap.get('percent', 0)}%)"
        elif snap.get("running") and snap.get("model") == model:
            state, text = "downloading", (f"Downloading {snap.get('file', '')} {snap.get('percent', 0)}% "
                                          f"({vg.fmt_mb(snap.get('done'))} / {vg.fmt_mb(snap.get('total'))})…")
        elif snap.get("state") == "error" and snap.get("model") == model:
            state, text = "error", f"Download failed: {snap.get('error', '')}"
        elif not missing:
            state, text = "ready", "Ready"
        else:
            need = sum(f["size"] for f in missing)
            state, text = "missing", f"Not downloaded ({vg.fmt_mb(need)})"
        return {"state": state, "text": text, "percent": int(snap.get("percent") or 0) if state in ("downloading", "waiting_network") else 0,
                "model": model, "size": vg.fmt_mb(vg.model_size(model))}
