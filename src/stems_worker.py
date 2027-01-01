#!/usr/bin/env python3
"""Subprocess worker for Meta Stem Fission separation.

Runs inside /home/id/AIGUI/venvs/stem-fission (Python 3.12 + CUDA PyTorch)
so the main Qt6/PySide6 app stays decoupled from PyTorch/CUDA dependencies.
Emits JSON lines on stdout for progress, completion, or structured errors.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import signal
import sys
import time
from pathlib import Path


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def _handle_sigterm(signum, frame):
    _emit({"type": "error", "cancelled": True, "error": "Cancelled by user"})
    sys.exit(143)


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_sigterm)
    signal.signal(signal.SIGINT, _handle_sigterm)

    ap = argparse.ArgumentParser(description="Stem Fission worker")
    ap.add_argument("--input", required=True, help="Input WAV path")
    ap.add_argument("--output-dir", required=True, help="Output directory for stem WAVs")
    ap.add_argument("--model", default="v1-Small", choices=["v1-Small", "v1-Large"])
    ap.add_argument("--quality", default="medium", choices=["medium", "high", "highest"])
    ap.add_argument("--stems", default="vocals,drums,bass,other")
    ap.add_argument("--weights-dir", required=True)
    ap.add_argument("--dereverb", action="store_true")
    ap.add_argument("--device", default="")
    args = ap.parse_args()

    t0 = time.monotonic()
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    req_stems = [s.strip() for s in args.stems.split(",") if s.strip()]

    try:
        import torch
        from stem_fission import StemSeparator, load_audio, save_wav
    except Exception as exc:
        _emit({"type": "error", "error": f"Stem Fission runtime import failed: {exc}"})
        return 1

    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32

    if device.startswith("cuda"):
        try:
            torch.cuda.reset_peak_memory_stats()
        except Exception:
            pass

    try:
        _emit({"type": "progress", "frac": 0.08, "stage": f"Loading {args.model} weights…"})
        sep = StemSeparator.from_pretrained(
            args.model,
            stems=req_stems,
            quality=args.quality,
            device=device,
            dtype=dtype,
            weights_dir=args.weights_dir,
        )

        _emit({"type": "progress", "frac": 0.22, "stage": "Decoding audio…"})
        waveform, sr = load_audio(args.input)

        _emit({"type": "progress", "frac": 0.30, "stage": f"Separating stems ({args.model}, {args.quality})…"})
        with torch.inference_mode():
            stems = sep.separate(waveform, sr)

        saved = {}
        total = max(1, len(stems))
        for idx, (name, tensor) in enumerate(stems.items(), 1):
            frac = 0.72 + (0.14 if args.dereverb else 0.25) * (idx / total)
            _emit({"type": "progress", "frac": round(frac, 3), "stage": f"Saving {name}.wav…"})
            dest = out_dir / f"{name}.wav"
            save_wav(dest, tensor.cpu().float(), sr)
            saved[name] = str(dest)

        # Free main model before optional dereverb pass
        del sep, stems
        gc.collect()
        if device.startswith("cuda"):
            torch.cuda.empty_cache()

        if args.dereverb and "vocals" in saved:
            _emit({"type": "progress", "frac": 0.88, "stage": "Removing vocal reverb (dereverb-v1-Large)…"})
            dsep = StemSeparator.from_pretrained(
                "dereverb-v1-Large",
                stems=["vocals", "reverb"],
                quality="medium",
                device=device,
                dtype=dtype,
                weights_dir=args.weights_dir,
            )
            vwav, vsr = load_audio(saved["vocals"])
            with torch.inference_mode():
                dstems = dsep.separate(vwav, vsr)
            dry_path = out_dir / "vocals.wav"
            rev_path = out_dir / "vocals_reverb.wav"
            save_wav(dry_path, dstems["vocals"].cpu().float(), vsr)
            save_wav(rev_path, dstems["reverb"].cpu().float(), vsr)
            saved["vocals"] = str(dry_path)
            del dsep, dstems
            gc.collect()
            if device.startswith("cuda"):
                torch.cuda.empty_cache()

        vram_peak_mb = 0.0
        if device.startswith("cuda"):
            try:
                vram_peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
            except Exception:
                pass

        elapsed = round(time.monotonic() - t0, 2)
        _emit({
            "type": "done",
            "stems": saved,
            "sample_rate": int(sr),
            "elapsed_s": elapsed,
            "vram_peak_mb": vram_peak_mb,
            "device": device,
        })
        return 0
    except torch.cuda.OutOfMemoryError as exc:
        _emit({
            "type": "error",
            "oom": True,
            "error": (f"GPU ran out of VRAM during {args.model} separation. "
                      f"Switch to v1-Small or close GPU apps and retry. ({exc})"),
        })
        return 2
    except Exception as exc:
        _emit({"type": "error", "error": str(exc)})
        return 1


if __name__ == "__main__":
    sys.exit(main())
