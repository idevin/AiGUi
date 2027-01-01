"""Stems: local music source separation with Meta Stem Fission + AI-assisted DSP mixing."""
from __future__ import annotations

import re

import skill_context as sctx
import stems_gen as sg

from . import Plugin

# Typo-tolerant Russian & English separation triggers
_STEM_NOUN = (
    r"(?:stems?|stem\s*fission|vocals?|acapella|a\s*cappella|karaoke|instrumental|drums?|bass|"
    r"стем\w*|вокал\w*|акапелл\w*|караоке|минус\w*|барабан\w*|ударн\w*|бас\b|дорожк\w*|инструментал\w*)"
)
_SPLIT_VERB = (
    r"(?:split|separate|extract|isolate|remove|strip|demix|unmix|de-?mix|fission|dereverb|"
    r"раздел\w*|разбей\w*|разбить|разбива\w*|подели\w*|отдел\w*|выдел\w*|выреж\w*|извлек\w*|извлеч\w*|убер\w*|убрат\w*|очист\w*|разлож\w*|раскид\w*)"
)

STEMS_RE = re.compile(
    r"^\s*/stems\b"
    r"|\b" + _SPLIT_VERB + r"\b[^.!?\n]{0,45}?\b" + _STEM_NOUN + r"\b"
    r"|\b" + _STEM_NOUN + r"\b[^.!?\n]{0,30}?\b" + _SPLIT_VERB + r"\b"
    r"|\b(?:stem\s*fission|split\s+(?:this|the)?\s*(?:song|track|audio|music)|"
    r"separate\s+(?:this|the)?\s*(?:song|track|audio|music)|"
    r"раздел\w*\s+(?:этот\s+)?(?:трек|песн\w*|аудио|музык\w*)|"
    r"сделай\s+(?:минус|караоке|стемы|акапеллу)|"
    r"(?:создай|сделайте|создайте|выдели)\s+(?:мне\s+)?стемы|"
    r"make\s+(?:a\s+)?(?:karaoke|acapella|instrumental|stems)|"
    r"extract\s+(?:the\s+)?(?:vocals?|drums?|bass|stems?)|"
    r"убери\s+вокал|убрать\s+вокал|вытащ\w*\s+(?:вокал|барабан\w*|бас|стемы))\b",
    re.I,
)

# Common typo fixes specific to stems requests
_TYPO_MAP = (
    (r"\bstmes\b", "stems"),
    (r"\bsperat\w*\b", "separate"),
    (r"\bseperat\w*\b", "separate"),
    (r"\bkaroke\b", "karaoke"),
    (r"\bvoclas?\b", "vocals"),
    (r"\bразди?ли\b", "раздели"),
    (r"\bстеми\b", "стемы"),
)

_ANALYSIS_RE = re.compile(
    r"\b(?:analy[sz]\w*|describe|transcri\w*|bpm\?|detect|identify|"
    r"анализ\w*|проанализир\w*|опиши|расшифр\w*|транскриб\w*)\b",
    re.I,
)


def _fix_stems_typos(text):
    t = text or ""
    for pat, repl in _TYPO_MAP:
        t = re.sub(pat, repl, t, flags=re.I)
    return sctx.fix_skill_typos(t)


def is_stems_request(text, has_audio=False, has_video=False):
    t = _fix_stems_typos(text)
    if t.strip().lower().startswith("/stems"):
        return True
    if _ANALYSIS_RE.search(t) and not STEMS_RE.search(t):
        return False
    if STEMS_RE.search(t):
        return True
    if has_audio and re.fullmatch(r"\s*(?:stems?|стемы|раздели|split|separate)?\s*", t, re.I):
        return True
    return False


def detect_preset_override(text, default_preset="all"):
    """If the user explicitly asks for only vocals/karaoke/drums/bass, honor it."""
    t = _fix_stems_typos(text).lower()
    if re.search(r"\b(?:karaoke|instrumental|минус\w*|караоке|убери\s+вокал|убрать\s+вокал|without\s+vocals?)\b", t):
        return "vocals_inst"
    if re.search(r"\b(?:only\s+vocals?|vocals?\s+only|acapella|a\s*cappella|только\s+вокал|акапелл\w*)\b", t):
        return "vocals"
    if re.search(r"\b(?:only\s+drums?|drums?\s+only|только\s+барабан\w*|только\s+ударн\w*)\b", t):
        return "drums"
    if re.search(r"\b(?:only\s+bass|bass\s+only|только\s+бас)\b", t):
        return "bass"
    return default_preset


def wants_ai_mix(text):
    """Whether a separation request also asks for an AI mix of the resulting stems."""
    t = _fix_stems_typos(text or "").lower()
    negative = re.compile(
        r"(?:\b(?:no|without|don't|dont|do not|not)\s+(?:make\s+|create\s+|do\s+|need\s+)?(?:a\s+|any\s+)?(?:ai\s+)?mix(?:es|ing)?\b"
        r"|\b(?:без|не нужно|не надо|не)\s+(?:делать\s+|делай\s+)?(?:миксов|микса|микс|миксы|миксовать|сводить)\b)")
    t = negative.sub(" ", t.replace("’", "'"))
    return bool(re.search(
        r"\b(?:ai[\s-]*)?mix(?:es|ed|ing)?\b"
        r"|\bмикс\w*|\bсвед\w*|\bсвести\b|\bсведени\w*|\bсведи\w*", t, re.I))


def default_ai_mix_plan(stem_names):
    """Local per-stem processing used when the automatic AI mix cannot reach Ollama."""
    presets = {
        "vocals": {"eq": {"low_db": 0.0, "mid_db": 1.0, "high_db": 1.0, "hp_hz": 90},
                   "comp": {"threshold_db": -18, "ratio": 3.0, "attack_ms": 10, "release_ms": 120},
                   "reverb": 0.10},
        "drums": {"eq": {"low_db": 1.0, "mid_db": -0.5, "high_db": 0.5, "hp_hz": 30},
                  "comp": {"threshold_db": -16, "ratio": 3.0, "attack_ms": 20, "release_ms": 100},
                  "reverb": 0.03},
        "bass": {"eq": {"low_db": 0.5, "mid_db": 0.0, "high_db": 0.0, "hp_hz": 30},
                 "comp": {"threshold_db": -18, "ratio": 3.5, "attack_ms": 15, "release_ms": 120},
                 "reverb": 0.0},
        "other": {"gain_db": -1.0, "eq": {"low_db": -1.0, "mid_db": 0.0, "high_db": 0.5, "hp_hz": 80},
                  "comp": {"threshold_db": -18, "ratio": 2.0, "attack_ms": 20, "release_ms": 150},
                  "reverb": 0.12},
    }
    return sg.validate_mix_plan(
        {"stems": {name: presets.get(name, {}) for name in stem_names},
         "summary": "Balanced local DSP mix with EQ and compression tailored to each stem"},
        list(stem_names))


class StemsPlugin(Plugin):
    id = "stems"
    name = "Stems"
    description = (
        "Separate songs or video soundtracks into vocals, drums, bass and other stems locally "
        "with Meta Stem Fission, audition stems in sync with solo/mute/volume/pan, and run "
        "AI-assisted DSP mixing with your local Ollama model."
    )
    icon = "skill-stems.svg"
    panel = "stems"
    default_enabled = False
    settings = (
        {
            "key": "model",
            "label": "Model",
            "type": "choice",
            "default": sg.DEFAULT_MODEL,
            "choices": [{"value": k, "label": v["label"]} for k, v in sg.MODELS.items() if k != "dereverb-v1-Large"],
            "help": "v1-Small uses ~4 GB VRAM and runs ~40x faster. v1-Large uses ~7 GB VRAM for highest quality (auto-unloads Ollama & ComfyUI before running).",
        },
        {
            "key": "quality",
            "label": "Quality",
            "type": "choice",
            "default": sg.DEFAULT_QUALITY,
            "choices": [{"value": k, "label": lab} for k, lab in sg.QUALITIES],
            "help": "Controls chunk overlap and refinement passes. Medium is fastest and recommended for v1-Small.",
        },
        {
            "key": "stems",
            "label": "Stems",
            "type": "choice",
            "default": "all",
            "choices": [{"value": k, "label": lab} for k, lab in sg.STEM_PRESETS],
            "help": "Which stems to extract. On v1-Large, extracting a single stem is ~3x faster.",
        },
        {
            "key": "dereverb",
            "label": "Vocal dereverb",
            "type": "bool",
            "default": False,
            "help": "Run dereverb-v1-Large (~3.6 GB download, ~7 GB VRAM) on the extracted vocals stem to remove room reverb.",
        },
        {
            "key": "mix_model",
            "label": "AI mix model",
            "type": "choice",
            "choices_from": "ollama",
            "default": sg.DEFAULT_MIX_MODEL,
            "choices": [{"value": sg.DEFAULT_MIX_MODEL, "label": sg.DEFAULT_MIX_MODEL}],
            "help": "Local Ollama chat model that analyzes the stems and creates the JSON mix plan, plans remixes from stems and enhances mix instructions. Models marked JSON/tools support structured output and tool calls. Default: qwen3.5:9b.",
        },
        {
            "key": "export_format",
            "label": "Export format",
            "type": "choice",
            "default": "wav",
            "choices": [{"value": k, "label": lab} for k, lab in sg.EXPORT_FORMATS],
            "help": "Audio format used when exporting your manual or AI mix.",
        },
    )

    def status(self):
        ok, msg = sg.runtime_status()
        if not ok:
            return False, msg
        model = self.get("model") or sg.DEFAULT_MODEL
        dereverb = bool(self.get("dereverb"))
        dl = getattr(self.host, "_stems_downloader", None)
        if dl is not None and dl.running and dl.model_id == model:
            snap = dl.snapshot()
            if snap["state"] == "waiting_network":
                return True, f"Waiting for network... {snap['percent']}%"
            return True, f"Downloading {model} {snap['percent']}% ({sg.fmt_mb(snap['done'])} / {sg.fmt_mb(snap['total'])})"
        if sg.model_ready(model, dereverb=dereverb):
            return True, f"Ready ({model})"
        missing = sg.missing_files(model, dereverb=dereverb)
        need = sum(f["size"] for f in missing)
        return True, f"{model} needs download ({sg.fmt_mb(need)})"

    def download_info(self):
        host = self.host
        snap = host.stems_download_snapshot() if hasattr(host, "stems_download_snapshot") else {}
        model = self.get("model") or sg.DEFAULT_MODEL
        dereverb = bool(self.get("dereverb"))
        missing = sg.missing_files(model, dereverb=dereverb)
        if snap.get("running") and snap.get("model") == model and snap.get("state") == "waiting_network":
            state, text = "waiting_network", f"Waiting for network... ({snap.get('percent', 0)}%)"
        elif snap.get("running") and snap.get("model") == model:
            state, text = "downloading", (f"Downloading {snap.get('file', '')} {snap.get('percent', 0)}% "
                                          f"({sg.fmt_mb(snap.get('done'))} / {sg.fmt_mb(snap.get('total'))})...")
        elif snap.get("state") == "error" and snap.get("model") == model:
            state, text = "error", f"Download failed: {snap.get('error', '')}"
        elif not missing:
            state, text = "ready", "Ready"
        else:
            need = sum(f["size"] for f in missing)
            state, text = "missing", f"Not downloaded ({sg.fmt_mb(need)})"
        total_size = sum(f["size"] for f in sg.MODELS.get(model, {}).get("files", []))
        return {
            "state": state, "text": text,
            "percent": int(snap.get("percent") or 0) if state in ("downloading", "waiting_network") else 0,
            "model": model, "size": sg.fmt_mb(total_size),
        }

    def set(self, key, value):
        if key == "mix_model":
            value = str(value or "").strip()
            if not value:
                return False
            self._store[key] = value
            return True
        return super().set(key, value)
