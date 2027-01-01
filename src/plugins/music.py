"""Music: prompt-driven remix of attached mp3 / wav tracks, text-to-music, and fast ffmpeg / sox effects."""
from __future__ import annotations

import re

import music_gen as mg
import skill_context as sctx

from . import Plugin

_MUSIC_WORD = (r"(?:music|song|songs|track|tracks|remix|beat|melody|tune|instrumental|lofi|lo-fi|soundtrack|"
               r"музык\w*|песн\w*|трек\w*|ремикс\w*|бит\b|биты|мелоди\w*|минус\w*|саундтрек\w*|инструментал\w*)")
_MAKE = (r"(?:generate|make|create|compose|produce|write|remix|сгенерируй|сгенери|сгенерь|сделай|создай|создать|сочини|"
         r"напиши|сводить|сведи|переделай|переделать|заремиксуй)")

GEN_RE = re.compile(
    r"^\s*/music\b"
    r"|\b" + _MAKE + r"\b[^.!?\n]{0,40}?\b" + _MUSIC_WORD + r"\b"
    r"|\b(?:text[- ]to[- ]music|remix|ремикс\w*|заремиксуй|кавер|cover version)\b",
    re.I)

REMIX_RE = re.compile(
    r"\b(?:remix\w*|restyle|re-?arrange|cover|genre|style|ремикс\w*|заремиксуй|переделай|переделать|переаранжир\w*|"
    r"аранжир\w*|кавер|в стиле|стил\w*|жанр\w*|преврати|превратить|сделай из)\b",
    re.I)

# Requests that belong to the existing audio analysis / audio plan flow, never to Music.
ANALYSIS_RE = re.compile(
    r"\b(?:analy[sz]\w*|describe|what(?:'s| is) (?:this|in)|transcri\w*|bpm\?|detect|identify|info|information|"
    r"анализ\w*|проанализир\w*|опиши|описать|что (?:это|тут|здесь)|расшифр\w*|транскриб\w*|определи|распознай|"
    r"расскажи)\b",
    re.I)

_LEAD_RE = re.compile(
    r"^\s*(?:/music\s*|" + _MAKE + r"\s+(?:мне\s+|please\s+)?(?:a\s+|an\s+|the\s+)?(?:remix\s+(?:of\s+)?(?:this\s+|the\s+)?"
    r"(?:track|song)?\s*)?(?:коротк\w+\s+)?" + _MUSIC_WORD + r"?\s*(?:of|about|with|про|о|об|:|,)?\s*)",
    re.I)


def is_effect_request(text, has_audio):
    return bool(has_audio and mg.parse_effects(text))


def is_music_request(text, has_audio=False):
    t = sctx.fix_skill_typos(text or "")
    if ANALYSIS_RE.search(t) and not re.search(r"remix|ремикс", t, re.I):
        return False
    if t.strip().lower().startswith("/music"):
        return True
    if has_audio:
        if is_effect_request(t, True):
            return True
        if REMIX_RE.search(t) or GEN_RE.search(t):
            return True
        return False
    return bool(GEN_RE.search(t))


def clean_prompt(text):
    t = (text or "").strip()
    t = re.sub(r"^\s*/music\s*", "", t, flags=re.I)
    t2 = _LEAD_RE.sub("", t, count=1).strip(" ,:.-")
    t2 = re.sub(r"^(?:about|про|о|об)\s+", "", t2, flags=re.I)
    return t2 or t


def detect_style(text):
    t = (text or "").lower()
    if re.search(r"synthwave|retrowave|синтвейв|синтвэйв|ретровейв|ретровейв", t):
        return "synthwave"
    if re.search(r"drum\s*(?:&|and|n|н)?\s*bass|\bdnb\b|драм[- ]?н[- ]?бейс|драм[- ]?энд[- ]?бейс|драм[- ]?бейс", t):
        return "dnb"
    if re.search(r"lo-?fi|лоу-?фай|ло-?фай|лоуфай", t):
        return "lofi"
    if re.search(r"8-?bit|chiptune|чиптюн|восьмибит|8[- ]?бит", t):
        return "chiptune"
    if re.search(r"\brock\b|рок\b|метал", t):
        return "rock"
    if re.search(r"acoustic|акустик", t):
        return "acoustic"
    if re.search(r"cinematic|orchestral|кинематограф|оркестр|эпич", t):
        return "cinematic"
    return ""


def detect_language(text):
    """Lyrics language requested by the user, for ACE-Step 1.5."""
    t = (text or "").lower()
    if re.search(r"russian (?:vocals|lyrics|language)|на русском|русск\w* (?:вокал|текст|язык)|по-русски", t):
        return "ru"
    if re.search(r"english (?:vocals|lyrics)|на английском|английск\w* (?:вокал|текст)", t):
        return "en"
    return ""


def extract_lyrics(text):
    m = re.search(r"(?:lyrics|текст(?:\s+песни)?|слова)\s*[:\-—]\s*(.+)$", text or "", re.I | re.S)
    return m.group(1).strip() if m else ""


class MusicPlugin(Plugin):
    id = "music"
    name = "Music"
    description = ("Remix attached MP3 / WAV tracks with a prompt, or create new music from text, locally with "
                   "ComfyUI (ACE-Step, Stable Audio Open). With a track attached you can also apply quick effects: "
                   "slowed + reverb, nightcore, tempo, pitch, lo-fi / vinyl / radio, trim, fades and loudness "
                   "normalization. Turning the skill on downloads the selected model.")
    icon = "skill-music.svg"
    panel = "music"
    default_enabled = False
    settings = (
        {"key": "model", "label": "Model", "type": "choice", "default": mg.DEFAULT_MODEL,
         "choices": [{"value": k, "label": v["label"]} for k, v in mg.MODELS.items()]},
        {"key": "strength", "label": "Remix strength", "type": "choice", "default": "0.55",
         "choices": [{"value": v, "label": lab} for v, lab in mg.STRENGTHS]},
        {"key": "duration", "label": "Duration", "type": "choice", "default": "match",
         "choices": [{"value": "match", "label": "Match source (remix) / 30 s"}]
                    + [{"value": d, "label": f"{d} s"} for d in mg.DURATIONS],
         "help": "Length of generated music. A remix of an attached track always keeps exactly the source track length: ACE-Step renders it directly, Stable Audio Open (47 s max) is generated in overlapping crossfaded segments."},
        {"key": "format", "label": "Format", "type": "choice", "default": "mp3",
         "choices": [{"value": "mp3", "label": "MP3"}, {"value": "wav", "label": "WAV"}]},
        {"key": "enhance", "label": "Enhance prompt", "type": "bool", "default": True,
         "help": "Let the chat model turn your request into English music tags for the selected music model"},
    )

    def status(self):
        host = self.host
        snap = host.music_download_snapshot() if hasattr(host, "music_download_snapshot") else {}
        model = self.get("model")
        label = mg.model_info(model)["label"]
        if snap.get("running") and snap.get("model") == model:
            if snap.get("state") == "waiting_network":
                return True, f"Waiting for network… ({snap.get('percent', 0)}%)"
            return True, (f"Downloading {snap.get('file', '')} {snap.get('percent', 0)}% "
                          f"({mg.fmt_mb(snap.get('done'))} / {mg.fmt_mb(snap.get('total'))})…")
        if snap.get("state") == "error" and snap.get("model") == model:
            return False, f"Download failed: {snap.get('error', '')}"[:120]
        if not mg.model_ready(model):
            return False, f"{label}: not downloaded"
        if hasattr(host, "_comfy_online") and not host._comfy_online:
            return False, f"{label}: ready · ComfyUI offline"
        return True, f"{label}: ready"

    def download_info(self):
        host = self.host
        snap = host.music_download_snapshot() if hasattr(host, "music_download_snapshot") else {}
        model = self.get("model")
        missing = mg.missing_files(model)
        if snap.get("running") and snap.get("model") == model and snap.get("state") == "waiting_network":
            state, text = "waiting_network", f"Waiting for network… ({snap.get('percent', 0)}%)"
        elif snap.get("running") and snap.get("model") == model:
            state, text = "downloading", (f"Downloading {snap.get('file', '')} {snap.get('percent', 0)}% "
                                          f"({mg.fmt_mb(snap.get('done'))} / {mg.fmt_mb(snap.get('total'))})…")
        elif snap.get("state") == "error" and snap.get("model") == model:
            state, text = "error", f"Download failed: {snap.get('error', '')}"
        elif not missing:
            state, text = "ready", "Ready"
        else:
            need = sum(f["size"] for f in missing)
            state, text = "missing", f"Not downloaded ({mg.fmt_mb(need)})"
        return {"state": state, "text": text, "percent": int(snap.get("percent") or 0) if state in ("downloading", "waiting_network") else 0,
                "model": model, "size": mg.fmt_mb(mg.model_size(model))}
