"""Translator: translate text with the local Ollama chat model."""
from __future__ import annotations

import json
import re
import urllib.request

from . import Plugin

OLLAMA = "http://127.0.0.1:11434"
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
    description = "Translate text with your local model: from the input box, a chat message, or on request in chat."
    icon = "skill-translator.svg"
    panel = "translator"
    hint = re.compile(r"translat|переве[сд]|перевод|traduc|übersetz|翻译|翻訳", re.I)
    settings = ({"key": "target", "label": "Translate into", "type": "choice", "default": "English",
                 "choices": [{"value": l, "label": l} for l in LANGUAGES]},)
    tools = ({"type": "function", "function": {
        "name": "translate_text",
        "description": "Translate a piece of text into another language with the local translator.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "The text to translate"},
            "target_language": {"type": "string", "description": "Language name, e.g. English, Russian, Japanese. Optional."}},
            "required": ["text"]}}},)

    def status(self):
        h = self.host
        if not getattr(h, "_current_model", ""):
            return False, "No model selected"
        if getattr(h, "_status", "") not in ("online", ""):
            return False, "Ollama offline"
        return True, "Ollama · " + h._current_model

    def summary(self, name, args):
        t = str(args.get("text", "")).strip().replace("\n", " ")
        return "translate " + (t[:48] + "…" if len(t) > 48 else t)

    def run_tool(self, name, args):
        lang = str(args.get("target_language") or self.get("target"))
        try:
            return True, translate(str(args.get("text", "")), lang, self.host._current_model)
        except Exception as e:
            return False, str(e)
