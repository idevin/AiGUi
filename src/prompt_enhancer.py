"""Enhance a draft chat prompt with the local Ollama chat model, keeping its language."""
from __future__ import annotations

import http.client
import json
import os
import re
import threading
import urllib.error
import urllib.request

OLLAMA_URL = os.environ.get("OLLAMA_CHAT_URL", "http://127.0.0.1:11434").rstrip("/")

SYSTEM = (
    "You are a prompt engineer. You turn a user's draft into a clear, actionable, well-structured prompt "
    "that the user will send to an AI assistant. "
    "Analyze the draft first: what is the goal, what is vague or missing, what structure would help. "
    "Then rewrite it. A short or vague draft must be expanded, not just reworded or capitalized: "
    "state the goal clearly, ask the assistant to cover the key aspects that naturally belong to this task, "
    "and suggest a useful structure or output format (for example sections, a list, a table or steps). "
    "A draft that is already detailed must be kept detailed and only clarified and organized.\n"
    "Rules:\n"
    "- Write the result in the SAME language as the draft (a Russian draft stays Russian, an English draft stays English).\n"
    "- Keep the user's exact intent. Keep names, file paths, numbers, code and constraints exactly as written.\n"
    "- Do not invent facts: no made-up dates, places, names, budgets, numbers or personal details. "
    "Where a detail is unknown, ask the assistant to consider typical options or to state its assumptions, "
    "instead of choosing a specific value.\n"
    "- Do not answer the prompt and do not add explanations.\n"
    "- Output only the rewritten prompt text, without quotes, labels or commentary."
)

_active_lock = threading.Lock()
_active = []


class EnhanceCancelled(Exception):
    pass


class EnhanceError(Exception):
    pass


def detect_language(text):
    """Rough script check: 'ru' if Cyrillic letters dominate, else 'en' (or 'other')."""
    # Paths, file names and code identifiers are language-neutral: ignore them.
    t = re.sub(r"\S*[/\\]\S*|\S+\.\w{1,5}\b|`[^`]*`", " ", text or "")
    cyr = len(re.findall(r"[А-Яа-яЁё]", t))
    lat = len(re.findall(r"[A-Za-z]", t))
    if cyr == 0 and lat == 0:
        return "other"
    return "ru" if cyr > lat else "en"


def build_messages(draft):
    lang = detect_language(draft)
    lang_name = {"ru": "Russian", "en": "English"}.get(lang, "the language of the draft")
    user = f"Draft language: {lang_name}.\nDraft prompt:\n{(draft or '').strip()}"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def clean_result(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if len(text) >= 2 and text[0] in "\"'«“" and text[-1] in "\"'»”":
        text = text[1:-1].strip()
    text = re.sub(r"^(?:improved|enhanced|rewritten)?\s*(?:prompt|промпт|улучшенный промпт)\s*:\s*", "", text, flags=re.I)
    if len(text) >= 2 and text[0] in "\"'«“" and text[-1] in "\"'»”":
        text = text[1:-1].strip()
    return text.strip()


def abort_active():
    with _active_lock:
        rs = list(_active)
    for r in rs:
        try:
            r.close()
        except Exception:
            pass


def enhance(draft, model, cancel=None, base=None, timeout=120):
    """Return the enhanced prompt. Raises EnhanceCancelled or EnhanceError."""
    draft = (draft or "").strip()
    if not draft:
        raise EnhanceError("Nothing to enhance")
    if not model:
        raise EnhanceError("No model selected")
    if cancel is not None and cancel.is_set():
        raise EnhanceCancelled()
    body = {"model": model, "stream": True, "think": False, "messages": build_messages(draft),
            "options": {"temperature": 0.4}}
    url = (base or OLLAMA_URL).rstrip("/") + "/api/chat"
    resp = None
    for attempt in range(2):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
            break
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")
            if attempt == 0 and "think" in msg.lower():
                body.pop("think", None)
                continue
            raise EnhanceError(f"Ollama error: {msg[:160] or e.code}") from e
        except (urllib.error.URLError, OSError) as e:
            if cancel is not None and cancel.is_set():
                raise EnhanceCancelled() from e
            raise EnhanceError("Ollama is not reachable") from e
    pieces = []
    with _active_lock:
        _active.append(resp)
    try:
        with resp:
            for raw in resp:
                if cancel is not None and cancel.is_set():
                    raise EnhanceCancelled()
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    part = json.loads(raw.decode())
                except ValueError:
                    continue
                if part.get("error"):
                    raise EnhanceError(str(part["error"])[:160])
                pieces.append((part.get("message") or {}).get("content") or "")
    except EnhanceCancelled:
        raise
    except EnhanceError:
        raise
    except (OSError, ValueError, http.client.HTTPException) as e:
        if cancel is not None and cancel.is_set():
            raise EnhanceCancelled() from e
        raise EnhanceError("Connection to Ollama was lost") from e
    finally:
        with _active_lock:
            if resp in _active:
                _active.remove(resp)
    if cancel is not None and cancel.is_set():
        raise EnhanceCancelled()
    text = clean_result("".join(pieces))
    if not text:
        raise EnhanceError("The model returned an empty prompt")
    # Keep the draft's language: if the model switched language, keep the original.
    src, dst = detect_language(draft), detect_language(text)
    if src in ("ru", "en") and dst in ("ru", "en") and src != dst:
        raise EnhanceError("The model changed the language of the prompt")
    return text


class RevertState:
    """Tracks the original draft so the composer can offer Revert after enhancing."""

    def __init__(self):
        self.original = ""
        self.enhanced = ""
        self.available = False

    def set(self, original, enhanced):
        self.original = original
        self.enhanced = enhanced
        self.available = bool(original) and original != enhanced

    def text_changed(self, current):
        if self.available and current != self.enhanced:
            self.clear()

    def revert(self):
        if not self.available:
            return None
        text = self.original
        self.clear()
        return text

    def clear(self):
        self.original = ""
        self.enhanced = ""
        self.available = False
