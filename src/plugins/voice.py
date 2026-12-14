"""Voice: speech recognition (whisper.cpp) for attached audio. The app has no text-to-speech."""
from __future__ import annotations

import os
import re

import audio_analysis as aa

from . import Plugin


class VoicePlugin(Plugin):
    id = "voice"
    name = "Voice"
    description = "Speech recognition for attached audio with whisper.cpp, fully local. Transcripts appear in the audio card and are given to the model."
    icon = "skill-voice.svg"
    panel = "voice"
    default_enabled = False
    hint = re.compile(r"transcri|speech|what (is|was) said|say in|расшифр|транскриб|что (сказан|говор)", re.I)
    settings = ({"key": "max_seconds", "label": "Max audio length (seconds)", "type": "int",
                 "default": 300, "min": 30, "max": 900},)
    tools = ({"type": "function", "function": {
        "name": "transcribe_audio",
        "description": "Transcribe speech in an audio file that is attached to this chat (whisper.cpp, local).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Path of an attached audio file"}}, "required": ["path"]}}},)

    def status(self):
        st = aa.whisper_status()
        if st["ready"]:
            return True, "whisper.cpp ready"
        if not st["exe"]:
            return False, "No whisper.cpp"
        return False, "No whisper model"

    def summary(self, name, args):
        return "transcribe " + os.path.basename(str(args.get("path", "")))

    def run_tool(self, name, args):
        path = os.path.expanduser(str(args.get("path", "")))
        allowed = {os.path.realpath(p) for p in self.host.attached_audio_paths()}
        if os.path.realpath(path) not in allowed:
            return False, "only audio files attached to this chat can be transcribed"
        res = aa.transcribe(path, max_seconds=int(self.get("max_seconds")))
        if res.get("error") or not res.get("available", True):
            return False, res.get("error") or res.get("note") or "speech recognition is not available"
        return True, res.get("text") or "(no speech detected)"
