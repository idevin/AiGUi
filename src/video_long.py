"""Long videos: requested-duration parsing, scene planning, scenario writing and chained scene rendering.

A video model renders only a few seconds per pass (SEGMENT_SECONDS). When the target is longer than
30 s, it is split into scenes; the local chat model (vision when available) writes one evolving
prompt per scene, every pass continues from the last frame of the previous one, and the passes are
joined with short crossfades. The result is trimmed or padded to the exact target.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import shutil
import time
from pathlib import Path

import video_gen as vg

MAX_SECONDS = 600.0          # 10 minutes
SHORT_SECONDS = 3.0          # short clip, GIF or loop without an explicit length
LONG_THRESHOLD = 30.0        # longer than the longest single setting: scenario + scenes
SCENE_SECONDS = 10.0         # one scenario scene; rendered as two 5 s model passes
PASS_SECONDS = vg.SEGMENT_SECONDS
FADE_SECONDS = 0.25

# ------------------------------------------------------------------ duration parsing

_NUM_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10,
    "одну": 1, "одна": 1, "один": 1, "две": 2, "два": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "полторы": 1.5, "полтора": 1.5,
}
_MIN = r"(?:minutes?|mins?|минут(?:а|ы|у|е)?|мин)"
_SEC = r"(?:seconds?|secs?|sec|секунд(?:а|ы|у)?|сек(?:унд\w*)?|s|с)"
_NUM = r"(?:\d+(?:[.,]\d+)?|" + "|".join(sorted(map(re.escape, _NUM_WORDS), key=len, reverse=True)) + r")"
_DUR_RE = re.compile(
    r"(?<![\w.,:])(?P<n1>" + _NUM + r")\s*-?\s*(?P<u1>" + _MIN + r"|" + _SEC + r")\.?(?![\w])"
    r"(?:\s*(?:and|и)?\s*(?P<n2>\d+(?:[.,]\d+)?)\s*(?P<u2>" + _SEC + r")\.?(?![\w]))?",
    re.I)
_HALF_MIN_RE = re.compile(r"\b(?:полминуты|пол\s*минуты|half\s+a\s+minute)\b", re.I)
_CLOCK_RE = re.compile(r"(?<![\d:])(\d{1,2}):([0-5]\d)(?![\d:])")
_KEY_RE = re.compile(r"(длительн\w*|продолжительн\w*|duration|length|длина|длиной)")


def _num(tok):
    tok = tok.lower().replace(",", ".")
    if tok in _NUM_WORDS:
        return float(_NUM_WORDS[tok])
    try:
        return float(tok)
    except ValueError:
        return None


def _is_min(unit):
    u = unit.lower()
    return u.startswith("min") or u.startswith("мин")


def find_durations(text):
    """All durations mentioned in the text as (position, seconds), in order of appearance."""
    t = (text or "").lower().replace("ё", "е")
    found = []
    for m in _HALF_MIN_RE.finditer(t):
        found.append((m.start(), 30.0))
    for m in _DUR_RE.finditer(t):
        n1 = _num(m.group("n1"))
        if n1 is None:
            continue
        # "a"/"an" only count before minutes ("a minute"), not "a s"
        if m.group("n1").lower() in ("a", "an") and not _is_min(m.group("u1")):
            continue
        secs = n1 * 60 if _is_min(m.group("u1")) else n1
        if m.group("n2") and _is_min(m.group("u1")):
            secs += float(m.group("n2").replace(",", "."))
        elif m.group("n2"):
            # "5 s and 10 s": two different lengths, not a compound one
            found.append((m.start("n2"), float(m.group("n2").replace(",", "."))))
        if secs > 0:
            found.append((m.start(), round(secs, 3)))
    for m in _CLOCK_RE.finditer(t):
        ctx = t[max(0, m.start() - 40): m.end() + 20]
        if _KEY_RE.search(ctx) or re.search(r"видео|ролик|video|clip", ctx):
            found.append((m.start(), float(m.group(1)) * 60 + float(m.group(2))))
    found.sort()
    return found


def parse_requested_duration(text):
    """Requested clip length in seconds, or 0.0 when the text names none (or names conflicting ones).

    Understands Russian and English: "5 минут", "2 мин 30 сек", "90 seconds", "1.5 min",
    "полторы минуты", "5-minute", "длительность 1:30".
    """
    found = find_durations(text)
    if not found:
        return 0.0
    vals = [s for _, s in found]
    if len(set(vals)) == 1:
        return vals[0]
    t = (text or "").lower().replace("ё", "е")
    keyed = []
    for m in _KEY_RE.finditer(t):
        tail_start = m.end()
        for pos, s in found:
            if tail_start <= pos <= tail_start + 40:
                keyed.append(s)
                break
    if keyed and len(set(keyed)) == 1:
        return keyed[0]
    return 0.0


def resolve_duration(text, setting, is_edit=False):
    """Pick the clip length: an explicit request wins over the Duration setting.

    Returns (seconds, note). note explains capping, for the card.
    """
    asked = 0.0 if is_edit else parse_requested_duration(text)
    if asked > 0:
        if asked > MAX_SECONDS:
            return MAX_SECONDS, f"Requested {fmt_seconds(asked)}, limited to {fmt_seconds(MAX_SECONDS)}"
        return asked, ""
    s = str(setting if setting is not None else "").strip().lower()
    v = 3.0 if s in ("auto", "match", "") else float(vg.positive(s, vg.DEFAULT_SECONDS))
    v = min(max(v, 0.5), MAX_SECONDS)
    if not is_edit and wants_short_clip(text):
        return min(v, SHORT_SECONDS), ""
    return v, ""


_SHORT_RE = re.compile(
    r"\bgifs?\b|\bloop(?:s|ed|ing)?\b"
    r"|\bshort\s+(?:(?:animated|pixel(?:ated)?|8[- ]bit|retro|2d|3d)\s+)*"
    r"(?:animation|sequence|clip|video|scene|shot|movie|film)s?\b"
    r"|\b(?:make|keep)\s+(?:it|this|the (?:video|clip|animation))\s+(?:very\s+)?short\b"
    r"|\b(?:brief|quick)\s+(?:animation|clip|video|sequence)\b"
    r"|\bгиф\w*"
    r"|\bкоротк\w*\s+(?:анимаци\w*|видео\w*|ролик\w*|клип\w*|гиф\w*)"
    r"|\bзацикл\w*|\bциклич\w*|\bлуп\w*",
    re.I)


def wants_short_clip(text):
    """The user asks for a short animation, a GIF or a looping clip without giving a length."""
    t = (text or "").lower().replace("ё", "е")
    t = re.sub(r"\b(?:not|no|without|don't|do not|не)\s+(?:a\s+)?(?:loop(?:s|ed|ing)?|gif)\b", "", t)
    return bool(_SHORT_RE.search(t))


def fmt_seconds(s):
    s = float(vg.positive(s, vg.DEFAULT_SECONDS))
    if s >= 60:
        m = int(s // 60)
        r = s - m * 60
        return f"{m} min" + (f" {r:.0f} s" if r >= 0.5 else "")
    return f"{s:g} s"


# ------------------------------------------------------------------ scene planning

def plan_scenes(target, scene=SCENE_SECONDS, fade=FADE_SECONDS):
    """Split the target into scenes of about scene seconds.

    Scenes are joined with crossfades, so the rendered material must be target + fade*(n-1).
    Returns a list of rendered scene lengths (seconds).
    """
    target = float(vg.positive(target, vg.DEFAULT_SECONDS))
    scene = float(vg.positive(scene, SCENE_SECONDS))
    fade = float(FADE_SECONDS if fade is None else fade)
    if target <= PASS_SECONDS:
        return [target]
    n = max(2, int(math.ceil((target + fade) / (scene + fade) - 1e-9)))
    # A scene is rendered as whole model passes; add scenes while one would need a third pass.
    while True:
        total = target + fade * (n - 1)
        if total / n <= 2 * PASS_SECONDS + 1.0 / 24 or n > 500:
            break
        n += 1
    total = target + fade * (n - 1)
    each = total / n
    lens = [round(each, 3)] * n
    lens[-1] = round(total - sum(lens[:-1]), 3)
    return lens


def scene_passes(length, pass_s=PASS_SECONDS):
    """Model passes for one scene: list of pass lengths (<= pass_s)."""
    length = float(vg.positive(length, PASS_SECONDS))
    pass_s = float(vg.positive(pass_s, PASS_SECONDS))
    k = max(1, int(math.ceil(length / pass_s - 1e-9)))
    return [pass_s] * k


def xfade_length(lengths, fade=FADE_SECONDS):
    lengths = [float(vg.positive(x, 0)) for x in (lengths or [])]
    fade = float(FADE_SECONDS if fade is None else fade)
    if not lengths:
        return 0.0
    return sum(lengths) - fade * (len(lengths) - 1)


# ------------------------------------------------------------------ scenario

SCENARIO_SYSTEM = (
    "You are a film director writing a shot-by-shot scenario for an AI video model. "
    "The video is built from consecutive scenes; each scene continues from the last frame of the previous one, "
    "so neighbouring scenes must connect smoothly: same subjects, same visual style, same palette and lighting, "
    "gradual change only. Each scene prompt is one English paragraph (40-80 words) describing what is visible and "
    "how it moves during that scene: subjects, motion, transformation, camera movement, light. "
    "The story must evolve across the scenes (beginning, development, climax, ending) and follow the user's idea. "
    "Every scene prompt must start by naming the main subjects of the source (for example 'the cluster of glowing crystals') "
    "and keep them on screen for the whole video: the subjects transform, grow fractal patterns, change light and color, "
    "but they are never replaced by different objects. Use literal visual words, not metaphors that the video model could "
    "draw as new objects (do not write 'bloom', 'petal', 'flower', 'like a city'). Do not fade to black or dissolve the scene "
    "unless the user asks for it; the ending keeps the subjects visible. "
    "Do not mention scene numbers, durations, text, captions or file names inside prompts. "
    'Answer with JSON only: {"scenes": [{"title": "short English title", "prompt": "..."}, ...]}'
)


def parse_scenario_json(raw):
    raw = (raw or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except Exception:
        return []
    if isinstance(data, dict):
        items = data.get("scenes") or []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    out = []
    for s in items:
        if isinstance(s, str):
            p, title = s.strip(), ""
        elif isinstance(s, dict):
            p, title = str(s.get("prompt") or "").strip(), str(s.get("title") or "").strip()
        else:
            continue
        if len(p) >= 8:
            out.append({"title": title, "prompt": p})
    return out


def fit_scene_count(scenes, n):
    """Resample a scene list to exactly n scenes (repeat or drop evenly)."""
    if not scenes or len(scenes) == n:
        return [dict(s) for s in scenes]
    return [dict(scenes[min(len(scenes) - 1, int(k * len(scenes) / n))]) for k in range(n)]


def fallback_scenario(base_prompt, n):
    """Without the chat model: the same prompt with a gentle progression hint per scene."""
    phases = ["opening, the scene begins to move slowly", "the motion develops and new details appear",
              "the transformation builds up", "the most intense, climactic moment",
              "the motion gradually settles", "final calm, the scene comes to rest"]
    out = []
    for k in range(n):
        ph = phases[min(len(phases) - 1, int(k * len(phases) / max(1, n)))]
        if k:
            out.append({"title": f"Scene {k + 1}", "prompt": f"{base_prompt}. Continuation of the previous shot, {ph}."})
        else:
            out.append({"title": "Scene 1", "prompt": f"{base_prompt}. {phases[0]}."})
    return out


def _chat_json(messages, model, base, cancel):
    import urllib.request
    import prompt_enhancer as pe
    body = {"model": model, "messages": messages, "stream": False, "format": "json", "think": False,
            "options": {"temperature": 0.6, "num_ctx": 8192}}
    req = urllib.request.Request(base.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    if cancel is not None and cancel.is_set():
        raise vg.VideoCancelled("cancelled")
    with urllib.request.urlopen(req, timeout=getattr(pe, "MEDIA_TIMEOUT", 300)) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return ((data.get("message") or {}).get("content")) or ""


def write_scenario(user_request, base_prompt, n, model, mode="i2v", image_path="", ollama=None,
                   cancel=None, context=""):
    """Ask the local model for n scene prompts. Returns (scenes, written_by_model)."""
    import image_gen as ig
    if not model or n <= 0:
        return fallback_scenario(base_prompt, n), False
    visual_images, visual_note = [], ""
    if image_path:
        import vision
        try:
            visual_images, visual_note = vision.reference_context(
                [{"type": "image", "path": image_path, "name": Path(image_path).name}],
                model, ollama or ig.OLLAMA_URL, cancel=cancel)
        except vision.Cancelled:
            raise vg.VideoCancelled("cancelled")
        except Exception:
            visual_images, visual_note = [], ""
    user = (f"User request: {user_request}\n\nBase visual prompt: {base_prompt}\n\n"
            f"Mode: {'image-to-video, scene 1 starts from the attached image' if mode == 'i2v' else 'text-to-video'}\n"
            f"Number of scenes: {n}. Write exactly {n} scenes.")
    if context:
        user += "\n\nEarlier context:\n" + context[:2000]
    if visual_note:
        user += "\n\n" + visual_note
    msg = {"role": "user", "content": user}
    if visual_images:
        msg["images"] = list(visual_images)
    messages = [{"role": "system", "content": SCENARIO_SYSTEM}, msg]
    scenes = []
    for attempt in range(2):
        try:
            raw = _chat_json(messages, model, ollama or ig.OLLAMA_URL, cancel)
            scenes = parse_scenario_json(raw)
        except vg.VideoCancelled:
            raise
        except Exception:
            scenes = []
        if scenes:
            break
    if not scenes:
        return fallback_scenario(base_prompt, n), False
    return fit_scene_count(scenes, n), True


def anchored_prompt(base_prompt, scene_prompt):
    """Keep the base look in every scene so later scenes do not drift away from the source."""
    base = (base_prompt or "").strip()
    scene_prompt = (scene_prompt or "").strip()
    if not base or base[:60].lower() in scene_prompt.lower():
        return scene_prompt or base
    return base.rstrip(".") + ". " + scene_prompt


def scenario_text(scenes):
    lines = []
    for k, s in enumerate(scenes):
        head = f"Scene {k + 1}"
        if s.get("title"):
            head += f" · {s['title']}"
        lines.append(head + "\n" + s.get("prompt", ""))
    return "\n\n".join(lines)


# ------------------------------------------------------------------ rendering

def fmt_eta(sec):
    sec = int(max(0, sec or 0))
    if sec >= 3600:
        return f"{sec // 3600} h {(sec % 3600) // 60} min"
    if sec >= 60:
        return f"{sec // 60} min {sec % 60:02d} s"
    return f"{sec} s"


def _atomic_json(path, data):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _valid_clip(path):
    try:
        return Path(path).is_file() and Path(path).stat().st_size > 0 and vg.frame_total(path) > 0
    except Exception:
        return False


def fit_length(src, dest, target, fps, cancel=None):
    """Trim or pad (clone the last frame) so dest lasts exactly target seconds."""
    target = float(vg.positive(target, vg.DEFAULT_SECONDS))
    fps = vg._fps_text(fps)
    frames = int(round(float(target) * fps))
    vg._run_ffmpeg(["-i", str(src), "-vf",
                    f"fps={fps},tpad=stop_mode=clone:stop_duration={float(target) + 2:.3f},"
                    f"trim=end_frame={frames},setpts=PTS-STARTPTS,format=yuv420p",
                    "-an", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-r", str(fps), str(dest)],
                   cancel)
    return Path(dest)


def render_long(prompt, dest, target, model_id, style="default", mode="t2v", image_path="", strength=0.6,
                seed=0, base=vg.COMFY_URL, on_progress=None, cancel=None, scenes=None, work_dir=None,
                on_scenario=None, user_request="", chat_model="", context="", free_for_llm=None):
    """Render a long video as chained scenes. Work files stay in work_dir (resume after a crash)."""
    info = vg.model_info(model_id)
    fps = vg.fps_of(info)
    target = float(vg.positive(target, vg.DEFAULT_SECONDS))
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    dest = Path(dest)
    work = Path(work_dir or dest.parent / (dest.stem + "_scenes"))
    work.mkdir(parents=True, exist_ok=True)
    manifest_path = work / "manifest.json"
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}
    lengths = plan_scenes(target)
    n = len(lengths)
    t0 = time.time()

    def prog(frac, stage):
        if on_progress:
            on_progress(frac, stage)

    if manifest.get("scenes") and len(manifest["scenes"]) == n and abs(float(vg.positive(manifest.get("target"), 0)) - target) < 0.01:
        scenes = manifest["scenes"]
        if on_scenario:
            on_scenario(scenario_text(scenes), bool(manifest.get("written")))
    else:
        manifest = {"target": target, "model": model_id, "mode": mode, "lengths": lengths}
        if scenes is None:
            prog(0.0, f"Writing the scenario · {n} scenes…")
            if free_for_llm:
                try:
                    free_for_llm()
                except vg.VideoCancelled:
                    raise
                except Exception:
                    pass
            scenes, written = write_scenario(user_request or prompt, prompt, n, chat_model, mode=mode,
                                             image_path=image_path if mode == "i2v" else "",
                                             cancel=cancel, context=context)
        else:
            written = True
        manifest.update(scenes=scenes, written=written)
        _atomic_json(manifest_path, manifest)
        if on_scenario:
            on_scenario(scenario_text(scenes), written)
    (work / "scenario.txt").write_text(scenario_text(scenes), encoding="utf-8")
    # The scenario model sits in VRAM; drop it so the video model gets the whole GPU.
    prog(0.0, "Freeing the GPU")
    try:
        import image_gen as ig
        ig.unload_ollama()
    except Exception:
        pass
    if cancel is not None and cancel.is_set():
        raise vg.VideoCancelled("cancelled")

    passes = []
    for k, L in enumerate(lengths):
        for j, ps in enumerate(scene_passes(L)):
            passes.append((k, j, ps))
    total_passes = len(passes)
    done_files = []
    stopped = False
    pass_times = []
    ltx = info["id"] == "ltx-2b"

    def stage_text(idx, pct, eta):
        k = passes[idx][0] if idx < total_passes else n - 1
        s = f"Scene {k + 1}/{n} · {pct}%"
        if eta is not None:
            s += f" · about {fmt_eta(eta)} left"
        return s

    prev_clip = None
    scene_files = {}   # scene index -> its pass files
    finished_scenes = []
    closed = set()

    def close_scene(k):
        """Join a scene's passes and trim it to its planned length."""
        files = scene_files.get(k) or []
        if not files:
            return
        out = work / f"scene{k + 1:02d}.mp4"
        if not _valid_clip(out):
            joined = files[0]
            if len(files) > 1:
                joined = work / f"scene{k + 1:02d}_joined.mp4"
                if ltx:
                    vg.concat_drop_first(files, joined, fps, None)
                else:
                    vg.xfade_segments(files, joined, fps, FADE_SECONDS, None)
            fit_length(joined, out, lengths[k], fps, None)
        finished_scenes.append(out)
        closed.add(k)

    for idx, (k, j, ps) in enumerate(passes):
        seg = work / f"scene{k + 1:02d}_p{j + 1}.mp4"
        if _valid_clip(seg):
            done_files.append(seg)
            scene_files.setdefault(k, []).append(seg)
            prev_clip = seg
            if idx + 1 == total_passes or passes[idx + 1][0] != k:
                close_scene(k)
            continue
        if cancel is not None and cancel.is_set():
            stopped = True
            break
        seg_mode, seg_image = mode, image_path
        if prev_clip is not None and (ltx or mode == "i2v"):
            frame = work / f"last_{idx:03d}.png"
            vg.extract_last_frame(prev_clip, frame, cancel)
            seg_mode, seg_image = "i2v", str(frame)
        elif prev_clip is not None:
            seg_mode, seg_image = "t2v", ""
        scene_prompt = anchored_prompt(prompt, scenes[k]["prompt"])
        base_done = idx / total_passes

        def cb(frac, st, idx=idx):
            f = max(0.0, min(1.0, float(frac or 0)))
            overall = (idx + f) / total_passes * 0.96
            eta = None
            if pass_times:
                avg = sum(pass_times) / len(pass_times)
                eta = avg * (total_passes - idx - f)
            prog(overall, stage_text(idx, int(round((idx + f) / total_passes * 100)), eta))

        eta0 = (sum(pass_times) / len(pass_times) * (total_passes - idx)) if pass_times else None
        prog(base_done * 0.96, stage_text(idx, int(round(base_done * 100)), eta0))
        tp = time.time()
        tmp = seg.with_suffix(".part.mp4")
        try:
            vg._generate_one(scene_prompt, tmp, model_id, style, ps, seg_mode, seg_image, "", strength,
                             int(seed) + idx, base, cb, cancel)
        except vg.VideoCancelled:
            stopped = True
            break
        except Exception:
            if cancel is not None and cancel.is_set():
                stopped = True
                break
            raise
        os.replace(tmp, seg)
        pass_times.append(time.time() - tp)
        done_files.append(seg)
        scene_files.setdefault(k, []).append(seg)
        prev_clip = seg
        if idx + 1 == total_passes or passes[idx + 1][0] != k:
            close_scene(k)

    if stopped and not done_files:
        raise vg.VideoCancelled("cancelled")
    if stopped:
        # keep the unfinished last scene too
        last_k = max(scene_files) if scene_files else None
        if last_k is not None and last_k not in closed:
            files = scene_files[last_k]
            out_k = work / f"scene{last_k + 1:02d}_partial.mp4"
            if len(files) > 1 and ltx:
                vg.concat_drop_first(files, out_k, fps, None)
            elif len(files) > 1:
                vg.xfade_segments(files, out_k, fps, FADE_SECONDS, None)
            else:
                shutil.copy2(files[0], out_k)
            finished_scenes.append(out_k)
    prog(0.965, f"Joining {len(finished_scenes)} scene{'s' if len(finished_scenes) != 1 else ''}…")
    stitched = work / "stitched.mp4"
    vg.xfade_segments(finished_scenes, stitched, fps, FADE_SECONDS, None)
    out = dest if not stopped else dest.with_name(dest.stem + ".partial.mp4")
    if stopped:
        shutil.copy2(stitched, out)
    else:
        fit_length(stitched, out, target, fps, cancel)
    if style == "pixel":
        vg.pixelate(out, out, cancel=None)
    manifest["finished"] = not stopped
    manifest["output"] = str(out)
    _atomic_json(manifest_path, manifest)
    return {"path": str(out), "model": model_id, "label": info["label"], "seed": seed,
            "elapsed_s": round(time.time() - t0, 1), "mode": mode, "scenes": n,
            "segments": len(done_files), "planned_segments": total_passes, "partial": stopped, "stopped": stopped,
            "scenario": scenario_text(scenes), "scenarioWritten": bool(manifest.get("written")),
            "work_dir": str(work), **vg.probe(out)}
