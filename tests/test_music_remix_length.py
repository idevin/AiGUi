
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import music_gen as mg


def test_remix_segments_cover_source():
    segs = mg.plan_remix_segments(183.373, 47.0)
    assert segs[0][0] == 0.0 and abs(segs[-1][1] - 183.373) < 1e-6
    for a, b in segs:
        assert b - a <= 47.0 + 1e-6
    for x, y in zip(segs, segs[1:]):
        assert y[0] < x[1]
    assert mg.plan_remix_segments(40, 47) == [(0.0, 40.0)]
    assert mg.plan_remix_segments(200, 240) == [(0.0, 200.0)]


def test_remix_output_matches_source_frames(tmp_path, monkeypatch):
    import numpy as np
    sr = 44100
    src = tmp_path / "src.wav"
    t = np.arange(int(100.5 * sr)) / sr
    mg._write_pcm(src, np.stack([0.2 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1), sr, "wav")
    target = mg.pcm_frames(src)
    calls = []

    def fake(prompt, dest, **kw):
        calls.append(kw)
        # model returns slightly short audio
        n = int((kw["seconds"] - 0.3) * sr)
        tt = np.arange(n) / sr
        mg._write_pcm(dest, np.stack([0.2 * np.sin(2 * np.pi * 330 * tt)] * 2, axis=1), sr, "wav")
        return {"path": str(dest)}

    monkeypatch.setattr(mg, "_generate_once", fake)
    monkeypatch.setattr(mg, "model_info", lambda m: {"label": "Stable Audio Open 1.0", "max_seconds": 47})
    out = tmp_path / "remix.wav"
    res = mg.generate("remix", out, model_id="sao", mode="remix", audio_path=str(src), fmt="wav")
    assert len(calls) == len(mg.plan_remix_segments(target / sr, 47.0)) > 1
    assert len({c["seed"] for c in calls}) == 1
    assert mg.pcm_frames(out) == target
    assert res["duration"] == round(target / sr, 2)

