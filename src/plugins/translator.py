"""Translator: translate text with the local Ollama chat model."""
from __future__ import annotations

import http.client
import json
import re
import socket
import threading
import urllib.request

from . import Plugin

import os
OLLAMA = os.environ.get("OLLAMA_CHAT_URL", "http://127.0.0.1:11434").rstrip("/")
import ollama_wait

# Live streaming responses, so Stop can close them from the GUI thread at once.
_active_lock = threading.Lock()
_active_responses = set()


_active_cancel = {}  # id(response) -> cancel event of the job that owns the response


def abort_active_requests(cancel=None):
    """Close running translation requests; the blocked reader then sees the cancel.

    With a cancel event, only requests started with that same event are closed, so stopping
    one chat's translation leaves another chat's translation running.
    """
    with _active_lock:
        resps = [r for r in _active_responses
                 if cancel is None or _active_cancel.get(id(r)) is cancel]
    for r in resps:
        try:
            sock = r.fp.raw._sock
            sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            r.close()
        except Exception:
            pass
# Default translation model: winner of the local translation comparison on the RTX 5060 (8 GB).
DEFAULT_MODEL = "qwen3.5:9b"
CHAT_MODEL = ""   # setting value meaning "use the current chat model"
LANGUAGES = ["English", "Russian", "Spanish", "French", "German", "Italian", "Portuguese", "Ukrainian",
             "Chinese", "Japanese", "Korean", "Vietnamese", "Thai", "Khmer", "Turkish", "Arabic", "Hindi"]


class TranslationCancelled(Exception):
    """Raised when the user stops a translation; carries the text finished so far."""

    def __init__(self, partial="", done=0, total=0):
        super().__init__("cancelled")
        self.partial = partial
        self.done = done
        self.total = total


def _read_response(r, stream, cancel):
    if not stream:
        return json.loads(r.read().decode())
    pieces = []
    finished = False
    try:
        for raw in r:
            if cancel is not None and cancel.is_set():
                raise TranslationCancelled()
            raw = raw.strip()
            if not raw:
                continue
            try:
                part = json.loads(raw.decode())
            except ValueError:
                continue
            if part.get("error"):
                raise RuntimeError(str(part["error"])[:200])
            pieces.append(((part.get("message") or {}).get("content") or ""))
            if part.get("done"):
                finished = True
    except (OSError, ValueError, AttributeError, http.client.HTTPException) as e:
        if cancel is not None and cancel.is_set():
            raise TranslationCancelled()
        raise ollama_wait.TransientError(f"Ollama connection failed ({e})")
    if not finished:
        if cancel is not None and cancel.is_set():
            raise TranslationCancelled()
        raise ollama_wait.TransientError("Ollama connection closed before the answer finished")
    return {"message": {"content": "".join(pieces)}}


def translate(text, language, model, timeout=180, instructions="", cancel=None):
    """Translate text into language with the given local model. Returns the translation or raises.

    instructions: optional extra guidance from the user (style, accuracy, ...), applied to this text.
    cancel: optional threading.Event; when set, the running Ollama request is closed and
    TranslationCancelled is raised.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("nothing to translate")
    if not model:
        raise RuntimeError("no model selected; is Ollama running?")
    system = (f"You are a professional translator. Translate the user's text into {language}. "
              "Keep the meaning, tone, formatting, line breaks, code and proper names. "
              "Reply with the translation only, without notes, quotes or explanations. "
              f"If the text is already in {language}, return it unchanged.")
    instructions = (instructions or "").strip()
    if instructions:
        system += ("\n\nThe user added these instructions for the translation. Follow them as far as they "
                   "concern the translation itself (style, wording, accuracy, names, formatting):\n"
                   + instructions[:2000] +
                   "\nWhatever the instructions say, reply with the translated text only: no comments, "
                   "no notes about checks or corrections, no explanations.")
    stream = cancel is not None
    body = {"model": model, "stream": stream, "think": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
            "options": {"temperature": 0.2}}
    for attempt in range(2):
        req = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if cancel is not None and cancel.is_set():
                    raise TranslationCancelled()
                if stream:
                    with _active_lock:
                        _active_responses.add(r)
                        _active_cancel[id(r)] = cancel
                try:
                    data = _read_response(r, stream, cancel)
                finally:
                    if stream:
                        with _active_lock:
                            _active_responses.discard(r)
                            _active_cancel.pop(id(r), None)
                break
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")
            if attempt == 0 and "think" in msg.lower():
                body.pop("think", None)
                continue
            err = ollama_wait.classify_http(e.code, msg[:200] or str(e))
            raise err
        except ollama_wait.TransientError:
            raise
        except OSError as e:
            if cancel is not None and cancel.is_set():
                raise TranslationCancelled()
            raise ollama_wait.TransientError(f"Ollama is not reachable ({e})")
        except http.client.HTTPException as e:
            if cancel is not None and cancel.is_set():
                raise TranslationCancelled()
            raise ollama_wait.TransientError(f"Ollama connection lost ({e})")
    out = ((data.get("message") or {}).get("content") or "")
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
    if not out:
        raise RuntimeError("the model returned an empty translation")
    return out


class TranslatorPlugin(Plugin):
    id = "translator"
    name = "Translator"
    description = "Translates in the chat with your local model. Ask in chat: 'translate this to Spanish', or attach a text file and ask to translate it."
    icon = "skill-translator.svg"
    panel = "translator"
    hint = re.compile(r"translat|переве[сд]|перевод|traduc|übersetz|翻译|翻訳", re.I)
    settings = ({"key": "target", "label": "Translate into", "type": "choice", "default": "English",
                 "choices": [{"value": l, "label": l} for l in LANGUAGES]},
                # choices are filled at runtime with the installed Ollama models (see model_choices)
                {"key": "model", "label": "Model", "type": "choice", "default": DEFAULT_MODEL,
                 "choices": [{"value": CHAT_MODEL, "label": "Chat model"},
                             {"value": DEFAULT_MODEL, "label": DEFAULT_MODEL}]},)
    tools = ({"type": "function", "function": {
        "name": "translate_text",
        "description": "Translate a piece of text into another language with the local translator.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "The text to translate"},
            "target_language": {"type": "string", "description": "Language name, e.g. English, Russian, Japanese. Optional."}},
            "required": ["text"]}}},)

    # --- model ----------------------------------------------------------------
    def installed_models(self):
        names = list(getattr(self.host, "_models", []) or [])
        return [n for n in names if "embed" not in n.lower()]

    def model_choices(self):
        choices = [{"value": CHAT_MODEL, "label": "Chat model"}]
        names = self.installed_models()
        for n in names:
            choices.append({"value": n, "label": n})
        cur = self._store.get("model", DEFAULT_MODEL)
        if cur and cur not in names:
            choices.append({"value": cur, "label": cur + " (not installed)"})
        return choices

    def set(self, key, value):
        if key == "model":
            self._store[key] = str(value)
            return True
        return super().set(key, value)

    def translation_model(self):
        """Model used for translations: the chosen one, or the chat model if it is
        'Chat model' or no longer installed."""
        chosen = self.get("model")
        chat = getattr(self.host, "_current_model", "") or ""
        if not chosen:
            return chat
        installed = self.installed_models()
        if installed and chosen not in installed:
            return chat
        return chosen

    def status(self):
        h = self.host
        model = self.translation_model()
        if not model:
            return False, "No model selected"
        if getattr(h, "_status", "") not in ("online", ""):
            return False, "Ollama offline"
        return True, "Ollama · " + model

    def summary(self, name, args):
        t = str(args.get("text", "")).strip().replace("\n", " ")
        return "translate " + (t[:48] + "…" if len(t) > 48 else t)

    def run_tool(self, name, args):
        lang = str(args.get("target_language") or self.get("target"))
        try:
            return True, translate(str(args.get("text", "")), lang, self.translation_model())
        except Exception as e:
            return False, str(e)


# ---------------------------------------------------------------- chat intent
# Language names as people write them (English, Russian cases, native names) -> canonical name.
_LANG_WORDS = {
    "English": ["english", r"английск\w*", r"англ\b", "inglés", "ingles", "anglais", "英语", "英語"],
    "Russian": ["russian", r"русск\w*", r"рус\b", "ruso", "russe", "俄语", "ロシア語"],
    "Spanish": ["spanish", r"испанск\w*", "español", "espanol", "スペイン語"],
    "French": ["french", r"французск\w*", "français", "francais", "法语", "フランス語"],
    "German": ["german", r"немецк\w*", "deutsch", "alemán", "德语", "ドイツ語"],
    "Italian": ["italian", r"итальянск\w*", "italiano"],
    "Portuguese": ["portuguese", r"португальск\w*", "português", "portugues"],
    "Ukrainian": ["ukrainian", r"украинск\w*", r"українськ\w*"],
    "Chinese": ["chinese", r"китайск\w*", "中文", "汉语", "漢語", "中国語"],
    "Japanese": ["japanese", r"японск\w*", "日本語", "日本语"],
    "Korean": ["korean", r"корейск\w*", "한국어"],
    "Vietnamese": ["vietnamese", r"вьетнамск\w*"],
    "Thai": ["thai", r"тайск\w*"],
    "Khmer": ["khmer", r"кхмерск\w*", r"камбоджийск\w*"],
    "Turkish": ["turkish", r"турецк\w*", "türkçe"],
    "Arabic": ["arabic", r"арабск\w*"],
    "Hindi": ["hindi", "хинди"],
}
_LANG_RE = [(canon, re.compile(r"(?<!\w)(?:" + "|".join(words) + r")(?!\w)", re.I))
            for canon, words in _LANG_WORDS.items()]
_VERB_RE = re.compile(
    r"(?<!\w)(?:translate|translating|translation|переведи\w*|переведите|перевести|переведи|перевести|"
    r"traduce|traducir|traduire|übersetze\w*|翻译|翻訳)(?!\w)", re.I)
# "how do I translate", "what is the translation of" style questions are normal chat, not a request.
_QUESTION_RE = re.compile(r"^\s*(?:how|what|why|which|when|как|что|почему|зачем|какой|какая)\b", re.I)
_NOT_REQUEST_RE = re.compile(r"\b(?:how (?:do|can|to)|what does|meaning of|как (?:перевести|сказать)|что значит)\b", re.I)


def detect_language(text):
    """Target language named in the request, preferring one introduced by to/into/на/in/a/en/auf."""
    found = []
    for canon, rx in _LANG_RE:
        for m in rx.finditer(text or ""):
            found.append((m.start(), m.end(), canon))
    if not found:
        return ""
    found.sort()
    for start, end, canon in found:
        before = (text[:start]).rstrip().lower()
        if re.search(r"(?:\bto|\binto|\bна|\bin|\ba|\ben|\bauf|\bvers|\binto)$", before):
            return canon
    return found[0][2]


def parse_request(message):
    """If the chat message asks for a translation, return (target_language or '', payload text).
    Otherwise return None. The payload is the text to translate (may be empty when a file is attached
    or when the request refers to the previous message)."""
    msg = (message or "").strip()
    if not msg:
        return None
    try:
        import skill_context as sctx
        fixed = msg if _VERB_RE.search(msg) else sctx.fix_skill_typos(msg, translate=True)
        if fixed != msg and _VERB_RE.search(fixed):
            msg = fixed
    except Exception:
        pass
    verb = _VERB_RE.search(msg)
    if not verb:
        return None
    if _QUESTION_RE.search(msg) or _NOT_REQUEST_RE.search(msg):
        return None
    # the verb should come early: a request, not a mention deep inside a long text
    if verb.start() > 60 and "\n" not in msg[:verb.start()]:
        return None
    lang = detect_language(msg)
    payload = ""
    # explicit separator: colon, dash, or a new line after the instruction
    m = re.search(r"[:：]\s*(\S.*)$", msg, re.S)
    if m and m.start() >= verb.start() - 1:
        payload = m.group(1).strip()
    elif "\n" in msg:
        head, rest = msg.split("\n", 1)
        if _VERB_RE.search(head):
            payload = rest.strip()
    if not payload:
        q = re.search(r'["\u201c\u00ab](.+?)["\u201d\u00bb]\s*$', msg, re.S)
        if q:
            payload = q.group(1).strip()
    if not payload:
        # "translate <text> to Spanish" / "переведи <текст> на английский"
        tail = msg[verb.end():]
        tail = re.sub(r"^\s*(?:this|that|it|the following|following|это(?!\w)|этот текст|следующее|пожалуйста|please)?\s*", "", tail, flags=re.I)
        # remove a language phrase
        for canon, rx in _LANG_RE:
            tail = re.sub(r"(?:\b(?:to|into|in|на|a|en|auf)\s+)?" + rx.pattern, " ", tail, flags=re.I)
        tail = re.sub(r"\b(?:please|пожалуйста|pls)\b", " ", tail, flags=re.I)
        tail = tail.strip(" \t\n,.-—:")
        filler = r"(?:the|a|an|this|that|these|it|my|attached|following|file|files|text|message|document|book|books|novel|content|contents|please|файл|файла|файлы|текст|текста|сообщение|документ|книгу|книга|книги|книжку|это|этот|эту|прикреплённый|прикрепленный|приложенный|пожалуйста)"
        if len(tail) >= 2 and not re.fullmatch(filler + r"(?:\s+" + filler + r")*", tail, re.I):
            payload = tail
        # "переведи эту книгу на английский. <instructions>" : a sentence end right after the command
        # means the following sentences are instructions, not text to translate.
        m2 = re.match(r"[^.!?\n]*[.!?]\s+\S", msg[verb.end():])
        if payload and m2 and not re.search(r"[:：]", msg):
            first = msg[verb.end():m2.end() - 1]
            rest = msg[verb.end() + m2.end() - 1:]
            lang_in_first = bool(detect_language(first))
            target_at_end = bool(re.search(r"\b(?:to|into|на)\s+\S+\s*[.!?]?\s*$", msg, re.I))
            if lang_in_first and not target_at_end and not _VERB_RE.search(rest):
                payload = ""
    return lang, payload


def split_chunks(text, size=3000):
    """Split long text on paragraph, then line, then sentence boundaries."""
    text = text or ""
    if len(text) <= size:
        return [text]
    parts, buf = [], ""
    for para in re.split(r"(\n\s*\n)", text):
        if len(buf) + len(para) <= size:
            buf += para
            continue
        if buf.strip():
            parts.append(buf)
        buf = ""
        while len(para) > size:
            cut = max(para.rfind("\n", 0, size), para.rfind(". ", 0, size), para.rfind(" ", 0, size))
            cut = cut + 1 if cut > size // 3 else size
            parts.append(para[:cut])
            para = para[cut:]
        buf = para
    if buf.strip():
        parts.append(buf)
    return parts or [text]


def translate_long(text, language, model, progress=None, cancelled=lambda: False, instructions="",
                   cancel=None, on_chunk=None, on_wait=None, resume_chunks=None):
    """Translate text of any length chunk by chunk.

    progress(done, total, elapsed_seconds) is called before each chunk.
    on_chunk(index, translated_chunk) is called after each finished chunk.
    resume_chunks: translated chunks saved earlier (a checkpoint); those parts are not
    translated again and translation continues with the next part.
    Raises TranslationCancelled (with the finished part) when cancelled.
    """
    import time
    chunks = split_chunks(text)
    out = []
    started = time.monotonic()
    done = 0
    if resume_chunks:
        out = [str(x) for x in list(resume_chunks)[:len(chunks)]]
        done = len(out)
    for i, c in enumerate(chunks):
        if i < done:
            continue
        if cancelled() or (cancel is not None and cancel.is_set()):
            raise TranslationCancelled("".join(out), done, len(chunks))
        if progress:
            progress(i, len(chunks), time.monotonic() - started)
        lead = c[:len(c) - len(c.lstrip())]
        trail = c[len(c.rstrip()):]
        if c.strip():
            while True:
                try:
                    piece = lead + translate(c, language, model, instructions=instructions, cancel=cancel) + trail
                    break
                except TranslationCancelled:
                    raise TranslationCancelled("".join(out), done, len(chunks))
                except Exception as e:
                    if not ollama_wait.is_transient_exception(e):
                        raise
                    if on_wait:
                        on_wait(i, len(chunks))
                    if not ollama_wait.wait_for_ollama(OLLAMA, cancel):
                        raise TranslationCancelled("".join(out), done, len(chunks))
                    if progress:
                        progress(i, len(chunks), time.monotonic() - started)
        else:
            piece = c
        out.append(piece)
        done += 1
        if on_chunk:
            on_chunk(i, piece)
    if progress:
        progress(len(chunks), len(chunks), time.monotonic() - started)
    return "".join(out)


# ---------------------------------------------------------------- request details: output format, instructions

_FMT_WORDS = r"(pdf|пдф|txt|тхт|md|markdown)"
_SAVE_RE = re.compile(
    r"(?:сохран\w*|запиши\w*|экспорт\w*|выгрузи\w*|save|export|output|сохранить)"
    r"[^.!?\n]{0,60}?(?<!\w)" + _FMT_WORDS + r"(?!\w)"
    r"|(?<!\w)(?:в|как|as|to|into|in)\s+(?:формате\s+|format\s+)?" + _FMT_WORDS + r"(?:\s+(?:файл\w*|file|format))?(?!\w)",
    re.I)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def detect_output_format(message):
    """'pdf', 'txt' or 'md' when the request asks to save the translation in that format, else ''."""
    for m in _SAVE_RE.finditer(message or ""):
        word = (m.group(1) or m.group(2) or "").lower()
        if word in ("pdf", "пдф"):
            return "pdf"
        if word in ("txt", "тхт"):
            return "txt"
        if word in ("md", "markdown"):
            return "md"
    return ""


def _is_save_clause(sentence):
    return bool(_SAVE_RE.search(sentence)) and bool(
        re.search(r"сохран|запиши|экспорт|выгрузи|save|export|output|\b(?:as|to|в)\s+(?:pdf|пдф|txt|md)", sentence, re.I))


def extract_instructions(message, has_files):
    """Extra guidance in a translation request (style, accuracy, ...), without the command,
    the target language, file references or the save-format clause."""
    msg = (message or "").strip()
    if not msg:
        return ""
    sentences = [x.strip() for x in _SENT_SPLIT_RE.split(msg) if x.strip()]
    picked = []
    if has_files:
        # everything after the command sentence, except save clauses
        picked = sentences[1:]
    else:
        # inline text: only sentences before a ':' separator can be instructions
        m = re.search(r"[:：]", msg)
        if m:
            head = msg[:m.start()]
            hs = [x.strip() for x in _SENT_SPLIT_RE.split(head) if x.strip()]
            picked = hs[1:]
    picked = [x for x in picked if not _is_save_clause(x)]
    return " ".join(picked).strip()


LANG_CODES = {"English": "en", "Russian": "ru", "Spanish": "es", "French": "fr", "German": "de", "Italian": "it",
              "Portuguese": "pt", "Ukrainian": "uk", "Chinese": "zh", "Japanese": "ja", "Korean": "ko",
              "Vietnamese": "vi", "Thai": "th", "Khmer": "km", "Turkish": "tr", "Arabic": "ar", "Hindi": "hi"}
