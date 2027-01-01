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
# Enhancement may wait while the single local Ollama slot is busy with a long chat answer.
MEDIA_TIMEOUT = 600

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


# Reasoning models (qwen3, qwen3.5) sometimes write their reasoning into message.content even when
# "think": false was requested, and close it with "</think>" without an opening "<think>".
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.S | re.I)
_THINK_CLOSE = re.compile(r"</think>", re.I)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.S | re.I)

_REASONING_START = re.compile(
    r"^(?:hmm+|okay|ok|alright|well|so|let me|let's|i need|i should|i will|i'll|i think|first,? (?:i|we)|"
    r"the user|user (?:request|wants|asks)|we are given|we need|the request|analy[sz]ing|analysis)\b",
    re.I)
_REASONING_ANY = re.compile(
    r"\b(?:the user (?:is asking|wants|asked|wrote|says|did not|didn't)|user request|let me (?:break|think|check|count)|"
    r"i need to (?:follow|remember|make sure)|follow (?:all )?the rules|the rules say|word count|rules:)\b",
    re.I)
_ANSWER_LABEL = re.compile(
    r"(?:^|\n)\s*(?:\*\*)?(?:final (?:output|prompt|answer|tags)|here (?:is|are) the (?:final )?(?:prompt|tags)|"
    r"output|enhanced prompt|improved prompt|music prompt|tags|prompt)\s*(?:\*\*)?\s*:\s*(?:\*\*)?\s*",
    re.I)


def strip_thinking(text):
    """Remove model reasoning: <think>...</think>, orphan </think> (keep what follows), unclosed <think>."""
    text = _THINK_BLOCK.sub("", text or "")
    if _THINK_CLOSE.search(text):
        text = _THINK_CLOSE.split(text)[-1]
    text = _THINK_OPEN.sub("", text)
    return text.strip()


def looks_like_reasoning(text):
    """True when text reads like a model talking about the task instead of the answer."""
    t = (text or "").strip().strip("\"'`*_ ")
    if not t:
        return False
    if _REASONING_START.search(t):
        return True
    return bool(_REASONING_ANY.search(t))


def strip_fences(text):
    t = (text or "").strip()
    m = re.fullmatch(r"```[\w-]*\s*\n?(.*?)\n?```", t, flags=re.S)
    if m:
        t = m.group(1).strip()
    return t


def answer_after_reasoning(text):
    """If text is reasoning followed by a labelled answer, return the answer; otherwise ''."""
    last = None
    for m in _ANSWER_LABEL.finditer(text or ""):
        last = m
    if last is None:
        return ""
    tail = text[last.end():].strip()
    # Stop at a blank line followed by more commentary.
    tail = re.split(r"\n\s*\n", tail, maxsplit=1)[0].strip()
    return tail


def clean_enhanced(text, kind="prompt"):
    """Return the clean answer from an enhancer reply, or '' when only reasoning is left.

    kind: "tags" for comma-separated music tags, "prompt" for free-form prompts.
    Never returns reasoning text; callers fall back to the user's original prompt on ''.
    """
    t = strip_fences(strip_thinking(text))
    if looks_like_reasoning(t):
        tail = answer_after_reasoning(t)
        if not tail and kind == "tags":
            # Last non-empty line that is a comma-separated tag list.
            for line in reversed([ln.strip() for ln in t.splitlines() if ln.strip()]):
                cand = line.strip("\"'`*_ ")
                if cand.count(",") >= 2 and not looks_like_reasoning(cand) and len(cand.split()) <= 60:
                    tail = cand
                    break
        if not tail or looks_like_reasoning(tail):
            return ""
        t = strip_fences(tail)
    return t.strip()


def clean_result(text):
    text = clean_enhanced(text, "prompt")
    if len(text) >= 2 and text[0] in "\"'«“" and text[-1] in "\"'»”":
        text = text[1:-1].strip()
    text = re.sub(r"^(?:improved|enhanced|rewritten)?\s*(?:prompt|промпт|улучшенный промпт)\s*:\s*", "", text, flags=re.I)
    if len(text) >= 2 and text[0] in "\"'«“" and text[-1] in "\"'»”":
        text = text[1:-1].strip()
    return text.strip()


def abort_active(cancel=None):
    """Close open enhancer responses so a blocked read returns at once.

    With a cancel event, only the request started with that event is closed, so cancelling
    one chat's enhancement leaves other chats' enhancements running.
    """
    with _active_lock:
        rs = [resp for resp, c in _active if cancel is None or c is cancel]
    for r in rs:
        try:
            r.close()
        except Exception:
            pass


def enhance(draft, model, cancel=None, base=None, timeout=MEDIA_TIMEOUT, attachments=None):
    """Return the enhanced prompt. Raises EnhanceCancelled or EnhanceError."""
    draft = (draft or "").strip()
    if not draft:
        raise EnhanceError("Nothing to enhance")
    if not model:
        raise EnhanceError("No model selected")
    if cancel is not None and cancel.is_set():
        raise EnhanceCancelled()
    messages = build_messages(draft)
    if attachments:
        import vision
        notes, encoded = [], []
        url_base = (base or OLLAMA_URL).rstrip("/")
        try:
            direct = "vision" in vision.capabilities(model, url_base)
        except Exception:
            direct = False
        for a in attachments[:4]:
            typ = a.get("type")
            if typ not in ("image", "video"):
                continue
            name = a.get("name") or ""
            label = "a single still image, not a video" if typ == "image" else "a video"
            notes.append(f'The source attachment "{name}" is {label}.')
            try:
                frames = vision._encoded(a, vision.default_cache(), cancel)
                if direct and len(encoded) + len(frames) <= vision.MAX_IMAGES:
                    encoded.extend(b for _, b in frames)
                elif not direct:
                    caption, _vm = vision._caption(a, frames, url_base, model, None, vision.default_cache(), cancel)
                    if caption:
                        notes.append("Visual description of this source: " + caption)
            except vision.Cancelled:
                raise EnhanceCancelled()
            except Exception:
                pass
        if notes:
            messages[0] = dict(messages[0])
            messages[0]["content"] += (
                "\n- Describe attached source files according to their actual types. "
                "A still image is an image even if its file name or folder mentions a video or a frame. "
                "The user may still request a new video as the output. Preserve the user's original action request.")
            messages[1] = dict(messages[1])
            messages[1]["content"] += "\n\nSource attachments:\n" + "\n".join(notes)
            if encoded:
                messages[1]["images"] = encoded
    body = {"model": model, "stream": True, "think": False, "messages": messages,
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
        _active.append((resp, cancel))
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
            if (resp, cancel) in _active:
                _active.remove((resp, cancel))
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


# ------------------------------------------------------------------ shared media enhancement call

# Enhancement of video / music / image prompts may have to wait: the single local Ollama slot can be
# busy with a long chat answer (a book translation, a long reasoning reply). A short socket timeout
# then aborted the request and the raw prompt went to the generator. Waiting is bounded by this limit.
MEDIA_ATTEMPTS = 3


class _Retry(Exception):
    pass


def list_models(base=None, timeout=5):
    """Installed Ollama model names, or [] when Ollama cannot be reached."""
    url = (base or OLLAMA_URL).rstrip("/") + "/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return []
    return [m.get("name") or m.get("model") or "" for m in data.get("models") or [] if isinstance(m, dict)]


_FALLBACK_MODELS = ("qwen3.5:9b", "qwen3:8b", "gemma3:4b", "ministral-3:8b", "aya-expanse:8b")
_NOT_CHAT = re.compile(r"embed|translate", re.I)


def fallback_model(exclude="", base=None):
    """A fast installed chat model other than *exclude*, or ''."""
    installed = [m for m in list_models(base) if m and m != exclude and not _NOT_CHAT.search(m)]
    for m in _FALLBACK_MODELS:
        if m in installed:
            return m
    return installed[0] if installed else ""


def _chat_once(messages, model, base, timeout, cancel, cancelled_exc, options=None, keep_alive=None):
    """One streaming /api/chat call with think disabled. Returns the raw content.

    Raises cancelled_exc when cancelled, _Retry for transient failures (timeout, lost connection,
    server error, empty answer), EnhanceError for permanent ones (model missing).
    """
    body = {"model": model, "stream": True, "think": False, "messages": messages}
    if options:
        body["options"] = options
    if keep_alive is not None:
        body["keep_alive"] = keep_alive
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
            if attempt == 0 and "think" in msg.lower() and "think" in body:
                body.pop("think", None)  # older Ollama/model without the think option
                continue
            if e.code == 404:
                raise EnhanceError(f"model not found: {msg[:120]}")
            raise _Retry(f"Ollama error {e.code}: {msg[:120]}")
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            if cancel is not None and cancel.is_set():
                raise cancelled_exc("cancelled")
            raise _Retry(f"Ollama not reachable or timed out: {e}")
    if resp is None:
        raise _Retry("Ollama did not answer")
    pieces = []
    with _active_lock:
        _active.append((resp, cancel))
    try:
        with resp:
            for raw in resp:
                if cancel is not None and cancel.is_set():
                    raise cancelled_exc("cancelled")
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    part = json.loads(raw.decode())
                except ValueError:
                    continue
                if part.get("error"):
                    raise _Retry(str(part["error"])[:160])
                msg = part.get("message") or {}
                pieces.append(msg.get("content") or "")
    except _Retry:
        raise
    except Exception as e:
        if cancelled_exc is not None and isinstance(e, cancelled_exc):
            raise
        if cancel is not None and cancel.is_set():
            raise cancelled_exc("cancelled")
        raise _Retry(f"Connection to Ollama was lost: {e}")
    finally:
        with _active_lock:
            if (resp, cancel) in _active:
                _active.remove((resp, cancel))
    if cancel is not None and cancel.is_set():
        raise cancelled_exc("cancelled")
    # Never use message.thinking: it is reasoning, not the prompt.
    return "".join(pieces)


def chat_text(messages, model, base=None, timeout=MEDIA_TIMEOUT, cancel=None, cancelled_exc=None,
              kind="prompt", english=False, attempts=MEDIA_ATTEMPTS, cleaner=None, options=None,
              keep_alive=None):
    """Ask the local Ollama model and return the cleaned answer, or '' when every attempt failed.

    Retries transient failures (timeout while Ollama is busy, dropped connection, 5xx, an answer
    that is only reasoning). When the chosen model is missing, retries with an installed chat model.
    For English media prompts (english=True) an answer that is still mostly Cyrillic is retried once
    with an explicit reminder to write English.
    """
    cancelled_exc = cancelled_exc or EnhanceCancelled
    model = (model or "").strip()
    if not model:
        model = fallback_model("", base)
        if not model:
            return ""
    last_cyrillic = ""
    msgs = messages
    tries = 0
    english_retries = 0
    while tries < attempts:
        if cancel is not None and cancel.is_set():
            raise cancelled_exc("cancelled")
        tries += 1
        try:
            raw = _chat_once(msgs, model, base, timeout, cancel, cancelled_exc, options, keep_alive)
        except EnhanceError as e:
            if "model not found" in str(e):
                alt = fallback_model(model, base)
                if alt:
                    model = alt
                    continue
            return ""
        except _Retry:
            continue
        text = cleaner(raw) if cleaner else clean_enhanced(raw, kind)
        text = (text or "").strip()
        if len(text) < 8:
            continue
        if english and detect_language(text) == "ru":
            last_cyrillic = text
            if english_retries < 1:
                english_retries += 1
                tries -= 1  # the language retry does not use up a failure attempt
                msgs = list(messages) + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": "Translate and write the final prompt in English only. Output only the prompt."}]
            continue
        return text
    return last_cyrillic


# ------------------------------------------------------------------ media prompt fidelity
# The current request is always the primary source of truth for a media prompt. Prior chat context
# is optional background that may only resolve references in the current request.

def media_user_message(prompt, context="", header=""):
    """Enhancer input that ALWAYS contains the current request, with prior context only as background."""
    prompt = (prompt or "").strip()
    context = (context or "").strip()
    head = (header.rstrip() + "\n") if header else ""
    if not context:
        return head + "User request: " + prompt
    return (head + context
            + "\n\nCurrent request (PRIMARY source of truth, rewrite THIS request): " + prompt
            + "\n\nThe prior context above is optional background. Use it ONLY to resolve a reference in the "
              "current request (pronouns like it / him / her / его, \"same character\", \"that style\", "
              "\"as above\", \"the previous video\"). Never copy scenes, subjects, actions, places, durations, "
              "styles or file names from the prior context unless the current request asks for them. "
              "Never write file names, workflow names or chat notes (such as \"video-to-video restyling of x.mp4\" "
              "or \"derived from previously uploaded photos\") into the prompt.")


MEDIA_FIDELITY_RULES = (
    " The CURRENT request is the primary source of truth: describe what it asks for. "
    "Never mention file names (for example clip.mp4 or photo.png), workflow or mode names "
    "(for example \"video-to-video restyling\", \"image-to-video workflow\") or chat notes such as "
    "\"previously uploaded photos\". Mention a duration only if the current request states one."
)

_MEDIA_FILE_RE = re.compile(
    r"[\"'«“]?(?<![\w/])[\w\-]+(?:\.[\w\-]+)*\.(?:mp4|webm|mkv|mov|avi|m4v|png|jpe?g|webp|gif|bmp|tiff?|"
    r"mp3|wav|flac|ogg|m4a|aac|opus)[\"'»”]?",
    re.I)

# Meta phrases that describe the pipeline or the chat instead of the picture / music.
_META_PHRASES = [
    re.compile(r"\b(?:generated|created|made|produced)\s+(?:from|with|by|using)\s+(?:an?\s+)?"
               r"(?:image|video|text|audio)[- ]to[- ](?:video|image|audio)\s+(?:workflow|pipeline|process|model)", re.I),
    re.compile(r"\b(?:image|video|text|audio)[- ]to[- ](?:video|image|audio)\s+(?:workflow|pipeline)", re.I),
    re.compile(r"\b(?:video[- ]to[- ]video|image[- ]to[- ]video)\s+restyl(?:ing|e)\s+(?:of\s+)?(?:the\s+attached\s+video)?", re.I),
    re.compile(r"\b(?:audio[- ]to[- ]audio)\s+remix\s+(?:of\s+)?(?:the\s+attached\s+track)?", re.I),
    re.compile(r",?\s*(?:whose|which|that)?\s*(?:face\s+and\s+body\s+|face\s+|body\s+|identity\s+|appearance\s+)?"
               r"(?:is|are|was|were)?\s*(?:derived|taken|sourced|drawn)\s+from\s+(?:the\s+)?(?:previously\s+|earlier\s+)?"
               r"(?:uploaded|attached)\s+(?:photos|pictures|images|files|references)", re.I),
    re.compile(r"\bfrom\s+(?:the\s+)?previously\s+(?:uploaded|attached)\s+(?:photos|pictures|images|files)", re.I),
    re.compile(r"\b(?:uploaded|attached)\s+(?:earlier\s+)?in\s+(?:this|the)\s+chat\b", re.I),
]

_DURATION_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*[- ]?\s*(?:seconds?|secs?|sec|minutes?|mins?|секунд\w*|сек|минут\w*)\b[- ]?",
    re.I)


def _numbers(text):
    return {n.replace(",", ".").rstrip("0").rstrip(".") if "." in n or "," in n else n
            for n in re.findall(r"\d+(?:[.,]\d+)?", text or "")}


def _tidy(text):
    t = re.sub(r"\s{2,}", " ", text or "")
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r"\b(subject|person|character)\s*,\s+(?=(?:is|are|was|were|maintains|moves|stands|walks|runs)\b)", r"\1 ", t, flags=re.I)
    t = re.sub(r"\s+([,.;:])", r"\1", t)
    t = re.sub(r"(,\s*){2,}", ", ", t)
    t = re.sub(r"\b(of|from|in)\s*([,.;])", r"\2", t, flags=re.I)
    t = re.sub(r"^(?:of|from)\s+", "", t.strip(), flags=re.I)
    t = t.strip(" ,;:")
    src = (text or "").strip()
    if t and t[0].islower() and src[:1].isupper():
        t = t[0].upper() + t[1:]
    return t


def sanitize_media_prompt(text, prompt=""):
    """Strip file names, pipeline / chat meta phrases and durations the current request never stated."""
    t = text or ""
    keep_files = {m.group(0).strip("\"'«»“”").lower() for m in _MEDIA_FILE_RE.finditer(prompt or "")}
    t = _MEDIA_FILE_RE.sub(lambda m: m.group(0) if m.group(0).strip("\"'«»“”").lower() in keep_files else "", t)
    for rx in _META_PHRASES:
        t = rx.sub("", t)
    asked = _numbers(prompt)
    t = _DURATION_RE.sub(lambda m: m.group(0) if m.group(1).replace(",", ".") in asked else "", t)
    return _tidy(t)


_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def context_leaks(text, prompt="", context=""):
    """Prior-context artifacts that ended up in the enhanced prompt but are not in the current request.

    Looks at file names, durations and names (capitalised Latin words such as "Angkor") that the
    prior context mentions and the current request does not.
    """
    if not context or not text:
        return []
    low = text.lower()
    preq = (prompt or "").lower()
    leaks = []
    for m in _MEDIA_FILE_RE.finditer(context):
        name = m.group(0).strip("\"'«»“”").lower()
        if name in low and name not in preq:
            leaks.append(name)
    asked = _numbers(prompt)
    for m in _DURATION_RE.finditer(context):
        n = m.group(1).replace(",", ".")
        if n in asked:
            continue
        if any(d.group(1).replace(",", ".") == n for d in _DURATION_RE.finditer(text)):
            leaks.append(m.group(0).strip())
    ctx_names = {w for w in _LATIN_WORD.findall(context) if w[0].isupper() and len(w) >= 3}
    out_names = {w.lower() for w in _LATIN_WORD.findall(text)}
    skip = {"user", "assistant", "prior", "context", "the", "new", "current", "reference", "media", "mode",
            "style", "preset", "default", "generated", "video", "image", "music", "audio", "done", "failed",
            "only", "never", "use", "attached", "several", "keep", "english", "russian"}
    for w in sorted(ctx_names):
        wl = w.lower()
        if wl in skip or wl in preq:
            continue
        if wl in out_names:
            leaks.append(w)
    return leaks


def guard_media_prompt(text, prompt, context, retry=None):
    """Post-check of an enhanced media prompt.

    Sanitises meta leaks; if the result carries prior-context artifacts absent from the current
    request, retries once WITHOUT prior context (retry() -> str) and sanitises that. Returns the
    guarded prompt, or '' when nothing usable is left (caller falls back to the original request).
    """
    clean = sanitize_media_prompt(text, prompt)
    if context and context_leaks(clean, prompt, context):
        alt = ""
        if retry is not None:
            try:
                alt = retry() or ""
            except Exception:
                alt = ""
        alt = sanitize_media_prompt(alt, prompt)
        if len(alt) >= 8 and not context_leaks(alt, prompt, context):
            return alt
        # Still drifting: drop the leaked names rather than send a foreign scene.
        for leak in context_leaks(clean, prompt, context):
            clean = re.sub(r"\b" + re.escape(leak) + r"\b", "", clean, flags=re.I)
        clean = _tidy(clean)
        if len(alt) >= 8:
            return alt
    return clean if len(clean) >= 8 else ""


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
