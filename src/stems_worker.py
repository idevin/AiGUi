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
import threading
import time
from pathlib import Path


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def _handle_sigterm(signum, frame):
    _emit({"type": "error", "cancelled": True, "error": "Cancelled by user"})
    sys.exit(143)



def _duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds < 60:
        return f"{seconds} s"
    minutes, sec = divmod(seconds, 60)
    return f"{minutes} min {sec:02d} s" if minutes < 10 else f"{minutes + (1 if sec >= 30 else 0)} min"


def _separate_with_progress(sep, waveform, sr, label: str, low: float, high: float):
    """Keep Stem Fission's algorithm unchanged and report every completed chunk."""
    started = time.monotonic()
    state = {"done": 0, "total": 0}
    lock = threading.RLock()
    finished = threading.Event()

    def report():
        with lock:
            if finished.is_set():
                return
            done, total = state["done"], state["total"]
            elapsed = time.monotonic() - started
            details = []
            frac = low
            if total:
                details.append(f"chunk {done}/{total} ({int(100 * done / total)}%)")
                frac = low + (high - low) * min(1.0, done / total)
            if done and total and done < total:
                details.append(f"about {_duration(elapsed / done * (total - done))} left")
            elif not done:
                details.append(f"{_duration(elapsed)} elapsed")
            stage = label + (" · " + " · ".join(details) if details else "")
            _emit({"type": "progress", "frac": round(frac, 4), "stage": stage})

    original_song = getattr(sep, "_separate_song", None)
    original_chunk = getattr(sep, "_separate_chunk", None)
    if callable(original_song) and callable(original_chunk):
        def song(mixture):
            try:
                module = sys.modules.get(type(sep).__module__)
                chunk_length = int(module.CHUNK_LENGTH)
                samples = int(mixture.shape[-1])
                hop = chunk_length // int(sep.overlap)
                margin = chunk_length - hop
                if sep.extend_edges:
                    padding = margin if samples > 2 * margin else 0
                    total = len(range(0, padding + samples, hop))
                else:
                    last = max(0, samples - chunk_length)
                    total = len(range(0, last, hop)) + 1
                state["total"] = total
            except Exception:
                state["total"] = 0
            report()
            return original_song(mixture)

        def chunk(*a, **kw):
            result = original_chunk(*a, **kw)
            with lock:
                state["done"] += 1
                if state["total"] and state["done"] > state["total"]:
                    state["total"] = state["done"]
            report()
            return result

        sep._separate_song = song
        sep._separate_chunk = chunk

    def heartbeat():
        while not finished.wait(5.0):
            report()

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        return sep.separate(waveform, sr)
    finally:
        with lock:
            finished.set()
        thread.join(timeout=1)
        if callable(original_song) and callable(original_chunk):
            try:
                del sep._separate_song
                del sep._separate_chunk
            except AttributeError:
                pass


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

        label = f"Separating stems ({args.model}, {args.quality})"
        _emit({"type": "progress", "frac": 0.30, "stage": label + "…"})
        with torch.inference_mode():
            stems = _separate_with_progress(sep, waveform, sr, label, 0.30, 0.72)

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
                dstems = _separate_with_progress(dsep, vwav, vsr, "Removing vocal reverb (dereverb-v1-Large)", 0.88, 0.94)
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
        message = str(exc) or exc.__class__.__name__
        lowered = message.lower()
        oom = any(k in lowered for k in ("out of memory", "would exceed allowed memory",
                                         "cublas_status_alloc_failed", "cudnn_status_alloc_failed"))
        _emit({"type": "error", "oom": oom, "error": message})
        return 2 if oom else 1


if __name__ == "__main__":
    sys.exit(main())
