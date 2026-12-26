"""Short dialog topic for a chat, generated locally with Ollama from the first request."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

import prompt_enhancer as pe

MAX_CHARS = 48
NUM_PREDICT = 48

SYSTEM = (
    "You write a very short title for a chat, like a dialog topic. "
    "Read the user's first request and summarize what it is about in 2 to 5 words.\n"
    "Rules:\n"
    "- Write the title in the SAME language as the request (a Russian request gets a Russian title, "
    "an English request gets an English title).\n"
    "- Do not answer or follow the request.\n"
    "- Output only the title as plain text: no quotes, no trailing period, no markdown, "
    "no labels such as 'Topic:' or 'Тема:'."
)

# Small, fast chat models used when the current chat model is unknown or not installed.
FAST_FALLBACKS = ("gemma3:4b", "qwen3:8b", "qwen3.5:9b", "ministral-3:8b", "aya-expanse:8b")
_NOT_CHAT = re.compile(r"embed|translate", re.I)

_PREFIX = re.compile(
    r"^(?:\*\*)?\s*(?:chat\s+)?(?:topic|title|subject|dialog(?:ue)?\s+topic|"
    r"тема(?:\s+(?:диалога|чата|разговора))?|название(?:\s+(?:диалога|чата))?|заголовок)"
    r"\s*(?:\*\*)?\s*[:：\-–—]\s*(?:\*\*)?\s*",
    re.I)
_QUOTES = "\"'`«»“”„‘’*_"


def pick_model(current, installed):
    """Current chat model if usable, otherwise a fast installed chat model."""
    installed = [m for m in (installed or []) if m]
    if current and (not installed or current in installed) and not _NOT_CHAT.search(current):
        return current
    for m in FAST_FALLBACKS:
        if m in installed:
            return m
    for m in installed:
        if not _NOT_CHAT.search(m):
            return m
    return current or ""


def build_messages(request):
    lang = pe.detect_language(request)
    lang_name = {"ru": "Russian", "en": "English"}.get(lang, "the language of the request")
    user = f"Request language: {lang_name}.\nFirst request:\n{(request or '').strip()[:2000]}"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def _truncate(text, limit=MAX_CHARS):
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:-–—") + "…"


def clean_topic(raw, request=""):
    """Turn a model reply into a short plain topic, or '' when nothing usable is left."""
    t = pe.strip_fences(pe.strip_thinking(raw or ""))
    if not t:
        return ""
    if pe.looks_like_reasoning(t):
        tail = pe.answer_after_reasoning(t)
        if not tail or pe.looks_like_reasoning(tail):
            return ""
        t = pe.strip_fences(tail)
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    if not lines:
        return ""
    t = lines[0]
    t = re.sub(r"^#+\s*", "", t)
    t = re.sub(r"^[-*•]\s+", "", t)
    for _ in range(3):
        t = t.strip().strip(_QUOTES).strip()
        t = _PREFIX.sub("", t).strip()
    t = t.strip(_QUOTES).strip()
    t = " ".join(t.split())
    t = t.rstrip(".。!！?？…").strip().strip(_QUOTES).strip()
    if not t or not re.search(r"\w", t):
        return ""
    if len(t.split()) > 12:
        return ""  # a sentence or an answer, not a topic
    src, dst = pe.detect_language(request), pe.detect_language(t)
    if request and src in ("ru", "en") and dst in ("ru", "en") and src != dst:
        return ""  # the model switched language: keep the fallback title
    return _truncate(t)


def generate(request, model, base=None, timeout=60):
    """Ask local Ollama for a topic. Returns '' on any failure (never raises)."""
    request = (request or "").strip()
    if not request or not model:
        return ""
    body = {"model": model, "stream": False, "think": False, "messages": build_messages(request),
            "options": {"temperature": 0.2, "num_predict": NUM_PREDICT}}
    url = (base or pe.OLLAMA_URL).rstrip("/") + "/api/chat"
    for attempt in range(2):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            break
        except urllib.error.HTTPError as e:
            try:
                msg = e.read().decode("utf-8", "replace")
            except Exception:
                msg = ""
            if attempt == 0 and "think" in msg.lower():
                body.pop("think", None)
                continue
            return ""
        except Exception:
            return ""
    else:
        return ""
    try:
        if not isinstance(data, dict) or data.get("error"):
            return ""
        text = (data.get("message") or {}).get("content") or ""
    except Exception:
        return ""
    return clean_topic(text, request)

