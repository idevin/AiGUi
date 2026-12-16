"""Translator: translate text with the local Ollama chat model."""
from __future__ import annotations

import json
import re
import urllib.request

from . import Plugin

OLLAMA = "http://127.0.0.1:11434"
# Default translation model: winner of the local translation comparison on the RTX 5060 (8 GB).
DEFAULT_MODEL = "qwen3.5:9b"
CHAT_MODEL = ""   # setting value meaning "use the current chat model"
LANGUAGES = ["English", "Russian", "Spanish", "French", "German", "Italian", "Portuguese", "Ukrainian",
             "Chinese", "Japanese", "Korean", "Vietnamese", "Thai", "Khmer", "Turkish", "Arabic", "Hindi"]


def translate(text, language, model, timeout=180):
    """Translate text into language with the given local model. Returns the translation or raises."""
    text = (text or "").strip()
    if not text:
        raise ValueError("nothing to translate")
    if not model:
        raise RuntimeError("no model selected; is Ollama running?")
    system = (f"You are a professional translator. Translate the user's text into {language}. "
              "Keep the meaning, tone, formatting, line breaks, code and proper names. "
              "Reply with the translation only, without notes, quotes or explanations. "
              f"If the text is already in {language}, return it unchanged.")
    body = {"model": model, "stream": False, "think": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
            "options": {"temperature": 0.2}}
    for attempt in range(2):
        req = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode())
            break
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")
            if attempt == 0 and "think" in msg.lower():
                body.pop("think", None)
                continue
            raise RuntimeError(msg[:200] or str(e))
        except OSError as e:
            raise RuntimeError(f"Ollama is not reachable ({e})")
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
        filler = r"(?:the|a|an|this|that|these|it|my|attached|following|file|files|text|message|document|content|contents|please|файл|файла|файлы|текст|текста|сообщение|документ|это|этот|эту|прикреплённый|прикрепленный|приложенный|пожалуйста)"
        if len(tail) >= 2 and not re.fullmatch(filler + r"(?:\s+" + filler + r")*", tail, re.I):
            payload = tail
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


def translate_long(text, language, model, progress=None, cancelled=lambda: False):
    chunks = split_chunks(text)
    out = []
    for i, c in enumerate(chunks):
        if cancelled():
            raise RuntimeError("cancelled")
        if progress:
            progress(i, len(chunks))
        lead = c[:len(c) - len(c.lstrip())]
        trail = c[len(c.rstrip()):]
        out.append(lead + translate(c, language, model) + trail if c.strip() else c)
    return "".join(out)


LANG_CODES = {"English": "en", "Russian": "ru", "Spanish": "es", "French": "fr", "German": "de", "Italian": "it",
              "Portuguese": "pt", "Ukrainian": "uk", "Chinese": "zh", "Japanese": "ja", "Korean": "ko",
              "Vietnamese": "vi", "Thai": "th", "Khmer": "km", "Turkish": "tr", "Arabic": "ar", "Hindi": "hi"}
