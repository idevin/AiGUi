"""Stems mix/remix bundles: processed stems, exact source length, remix from stems, enhancer, model dropdown."""
import json
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import soundfile as sf  # noqa: E402
import stems_gen as sg  # noqa: E402
import stems_mix as sm  # noqa: E402
import prompt_enhancer as pe  # noqa: E402

SR = 44100


def _tone(seconds, freq, sr=SR, amp=0.2):
    t = np.arange(int(round(seconds * sr))) / sr
    x = amp * np.sin(2 * np.pi * freq * t)
    return np.stack([x, x * 0.9], axis=1).astype(np.float32)


@pytest.fixture
def stems(tmp_path):
    d = tmp_path / "uid1"
    d.mkdir()
    src = tmp_path / "song.wav"
    parts = {"vocals": _tone(6.0, 440), "drums": _tone(6.0, 90), "bass": _tone(6.0, 60), "other": _tone(6.0, 700)}
    mix = sum(parts.values())
    sf.write(str(src), mix, SR, subtype="FLOAT")
    out = {}
    for k, v in parts.items():
        p = d / f"{k}.wav"
        sf.write(str(p), v, SR, subtype="FLOAT")
        out[k] = str(p)
    return {"dir": d, "src": str(src), "stems": out, "frames": len(mix)}


PLAN = {"stems": {
    "vocals": {"gain_db": 2.0, "pan": 0.0, "eq": {"high_db": 3.0, "hp_hz": 90}, "comp": {"ratio": 3.0}, "reverb": 0.1},
    "drums": {"gain_db": 1.0, "eq": {"low_db": 3.0}, "comp": {"ratio": 2.0}},
    "bass": {"gain_db": -2.0, "pan": 0.0},
    "other": {"gain_db": -1.0, "pan": 0.3, "reverb": 0.2},
}, "master": {"target_lufs": -14.0, "limiter_db": -1.0}, "summary": "test"}


def _frames(p):
    return sf.info(str(p)).frames


def test_mix_bundle_has_mix_and_processed_stems_same_length(stems):
    target, sr = sm.source_frames(stems["src"], stems["stems"])
    assert target == stems["frames"]
    d, n = sm.next_mix_dir(stems["dir"])
    assert n == 1 and d.name == "mix-1"
    res = sm.render_mix_bundle(stems["stems"], PLAN, d, target_frames=target)
    assert len(res["stems"]) == 4
    files = [d / "mix.wav"] + [d / f"{k}.wav" for k in stems["stems"]]
    for f in files:
        assert _frames(f) == stems["frames"], f
    assert res["frames"] == stems["frames"]
    # processed stems differ from the originals (processing applied) and stay aligned
    a, _ = sf.read(stems["stems"]["vocals"])
    b, _ = sf.read(str(d / "vocals.wav"))
    assert not np.allclose(a, b)
    d2, n2 = sm.next_mix_dir(d)  # re-mix from a mix folder goes to a sibling mix-2
    assert n2 == 2 and d2.parent == stems["dir"]


def test_export_mp3_bundle_keeps_wav_lengths(stems):
    d, _ = sm.next_mix_dir(stems["dir"])
    res = sm.render_mix_bundle(stems["stems"], PLAN, d, target_frames=stems["frames"], fmt="mp3")
    assert res["path"].endswith(".mp3")
    assert _frames(d / "mix.wav") == stems["frames"]
    for k in stems["stems"]:
        assert _frames(d / f"{k}.wav") == stems["frames"]


def test_length_assertion_detects_short_output(stems, tmp_path):
    short = tmp_path / "short.wav"
    sf.write(str(short), _tone(2.0, 300), SR)
    with pytest.raises(sm.LengthMismatch):
        sm.assert_same_length([short], stems["frames"], SR)


def test_muted_stem_is_still_delivered(stems):
    plan = json.loads(json.dumps(PLAN))
    plan["stems"]["vocals"]["mute"] = True
    d, _ = sm.next_mix_dir(stems["dir"])
    res = sm.render_mix_bundle(stems["stems"], plan, d, target_frames=stems["frames"])
    assert len(res["stems"]) == 4
    assert _frames(d / "vocals.wav") == stems["frames"]


@pytest.mark.parametrize("instruction", ["gabber remix", "сделай slowed ремикс", "lo-fi remix"])
def test_remix_from_stems_same_length(stems, instruction):
    plan = sm.validate_remix_plan(sm.default_remix_plan(instruction, list(stems["stems"])), list(stems["stems"]), instruction)
    d, _ = sm.next_mix_dir(stems["dir"])
    res = sm.render_remix_bundle(stems["stems"], plan, d, target_frames=stems["frames"])
    assert len(res["stems"]) == 4
    for f in [d / "mix.wav"] + [d / f"{k}.wav" for k in stems["stems"]]:
        assert _frames(f) == stems["frames"], (instruction, f)
    assert plan["tempo"] != 1.0


def test_fit_tempo_length_loops_and_folds():
    x = _tone(3.0, 200)
    longer = sm.fit_tempo_length(x, SR * 7, SR)
    assert len(longer) == SR * 7
    assert np.abs(longer[-SR:]).max() > 0.05  # loop covered the tail, no silence padding
    folded = sm.fit_tempo_length(_tone(8.0, 200), SR * 7, SR)
    assert len(folded) == SR * 7


def test_segments_cover_full_length():
    segs = sm.plan_layer_segments(325.28, 47.0, 2.0)
    assert segs[0][0] == 0.0
    assert abs(segs[-1][1] - 325.28) < 1e-6
    for (s, e) in segs:
        assert e - s <= 47.0 + 1e-6
    for a, b in zip(segs, segs[1:]):
        assert b[0] < a[1]  # overlap
    assert sm.plan_layer_segments(30, 47) == [(0.0, 30.0)]
    chunks = [_tone(47.0, 300 + 10 * i) for i in range(len(segs))]
    out = sm.stitch_layer_segments(chunks, int(round(325.28 * SR)), SR)
    assert len(out) == int(round(325.28 * SR))
    looped = sm.tile_layer(_tone(47.0, 220), int(round(120.0 * SR)), SR)
    assert len(looped) == int(round(120.0 * SR))


def test_enhancer_rules_and_thinking_strip(monkeypatch):
    seen = {}

    def fake(messages, model, **kw):
        seen["messages"] = messages
        seen["model"] = model
        seen["english"] = kw.get("english")
        return "<think>hmm</think>Upfront vocals +2 dB, warm low-mids, gentle bus compression, short plate reverb, -12 LUFS, warm lo-fi reference."

    monkeypatch.setattr(pe, "chat_text", fake)
    out = sm.enhance_mix_instruction("тёплый lo-fi, вокал вперёд", "qwen3.5:9b")
    sys_prompt = seen["messages"][0]["content"]
    for word in ("level", "EQ", "compression", "reverb", "stereo", "loudness", "genre", "English", "intent"):
        assert word.lower() in sys_prompt.lower(), word
    assert seen["english"] is True
    assert "<think>" not in out and out.startswith("Upfront vocals")
    assert "тёплый" in seen["messages"][1]["content"]


def test_enhancer_cancel(monkeypatch):
    ev = threading.Event()
    ev.set()
    with pytest.raises(pe.EnhanceCancelled):
        sm.enhance_mix_instruction("punchy", "qwen3.5:9b", cancel=ev)


def test_model_dropdown_choices():
    from plugins import ollama_choice_list
    caps = {"qwen3.5:9b": ["completion", "tools"], "gemma3:4b": ["completion"],
            "qwen3-embedding:0.6b": ["embedding"], "aya-expanse:8b": ["completion", "tools"]}
    names = sorted(caps)
    ch = ollama_choice_list(caps, names, "qwen3.5:9b", "qwen3.5:9b")
    vals = [c["value"] for c in ch]
    assert "qwen3-embedding:0.6b" not in vals
    assert vals[0] == "qwen3.5:9b"
    assert "JSON/tools" in ch[0]["label"]
    assert "gemma3:4b" in vals
    ch2 = ollama_choice_list(caps, names, "old-model:7b", "qwen3.5:9b")
    assert {"value": "old-model:7b", "label": "old-model:7b (not installed)"} in ch2


def test_stems_mix_model_setting_is_choice():
    from plugins.stems import StemsPlugin
    f = next(f for f in StemsPlugin.settings if f["key"] == "mix_model")
    assert f["type"] == "choice" and f.get("choices_from") == "ollama" and f.get("help")

