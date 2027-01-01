"""Local visual context for AiGUi chat: downscaled cached images and video keyframes."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_SIDE = 1280
VIDEO_SIDE = 768
JPEG_QUALITY = 85
KEYFRAMES = 4
MAX_IMAGES = 4
DEFAULT_FALLBACKS = ("qwen2.5vl:7b", "gemma3:4b")
FIELD = "_vision"

_caps = {}
_lock = threading.RLock()
_prep_lock = threading.RLock()


class Offline(Exception):
    pass


class Cancelled(Exception):
    pass


def request(base, path, data=None, timeout=5):
    body = None if data is None else json.dumps(data).encode("utf-8")
    req = urllib.request.Request((base or "http://127.0.0.1:11434").rstrip("/") + path, data=body,
                                 headers={"Content-Type": "application/json"},
                                 method="GET" if data is None else "POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw) if raw.strip() else {}


def check(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def norm(name):
    n = str(name or "").strip()
    return n if ":" in n.rsplit("/", 1)[-1] else n + ":latest"


def capabilities(model, base):
    """Cached capabilities from Ollama /api/show. Failed lookups are not cached."""
    key = (base, norm(model))
    with _lock:
        if key in _caps:
            return list(_caps[key])
    try:
        d = request(base, "/api/show", {"model": model}, timeout=5)
    except urllib.error.HTTPError:
        return []
    except (urllib.error.URLError, OSError) as e:
        raise Offline(str(e)) from e
    caps = d.get("capabilities")
    if caps is None:
        families = (d.get("details") or {}).get("families") or []
        caps = ["completion"] + (["vision"] if d.get("projector_info") or "clip" in families else [])
    caps = [str(c) for c in caps]
    with _lock:
        _caps[key] = caps
    return list(caps)


def default_cache():
    home = Path(os.environ.get("AIGUI_HOME") or (Path.home() / "AIGUI"))
    return home / "cache" / "ollama-kde" / "vision"


def fingerprint(path):
    p = Path(os.path.expanduser(str(path)))
    st = p.stat()
    raw = f"v1|{p.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()
    return p, hashlib.sha256(raw).hexdigest()


def _atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".vision-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _jpeg(source, max_side=MAX_SIDE):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QImageWriter

    raw_buf = None
    if isinstance(source, (bytes, bytearray)):
        raw_buf = QBuffer()
        raw_buf.setData(QByteArray(bytes(source)))
        raw_buf.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(raw_buf)
    else:
        reader = QImageReader(str(source))
    reader.setAutoTransform(True)
    img = reader.read()
    if img.isNull():
        # ffmpeg covers formats that Qt plugins may not decode.
        cmd = ["ffmpeg", "-v", "error", "-i", "pipe:0" if isinstance(source, (bytes, bytearray)) else str(source),
               "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"]
        r = subprocess.run(cmd, input=bytes(source) if isinstance(source, (bytes, bytearray)) else None,
                           capture_output=True, timeout=30)
        img = QImage.fromData(r.stdout) if r.returncode == 0 and r.stdout else QImage()
    if img.isNull():
        raise ValueError("Could not decode the image")
    if max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    flat = QImage(img.width(), img.height(), QImage.Format.Format_RGB32)
    flat.fill(QColor("white"))
    painter = QPainter(flat)
    painter.drawImage(0, 0, img)
    painter.end()
    out = QByteArray()
    buf = QBuffer(out)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter(buf, QByteArray(b"jpeg"))
    writer.setQuality(JPEG_QUALITY)
    ok = writer.write(flat)
    buf.close()
    if not ok or not out:
        raise ValueError("Could not encode the image as JPEG")
    return bytes(out)


def encode_image(path, cache=None, max_side=MAX_SIDE):
    p, fp = fingerprint(path)
    dest = Path(cache or default_cache()) / f"{fp}-{max_side}-q{JPEG_QUALITY}.jpg"
    data = b""
    if dest.is_file():
        try:
            data = dest.read_bytes()
        except OSError:
            data = b""
    if not (data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")):
        data = _jpeg(str(p), max_side)
        try:
            _atomic(dest, data)
        except OSError:
            pass
    return base64.b64encode(data).decode("ascii")


def video_frames(path, cache=None, count=KEYFRAMES, cancel=None):
    """Extract 3-4 evenly spaced keyframes -> [(seconds, base64 JPEG), ...]."""
    count = max(3, min(4, int(count)))
    p, fp = fingerprint(path)
    dest = Path(cache or default_cache()) / f"{fp}-video-{count}.json"
    if dest.is_file():
        try:
            cached = json.loads(dest.read_text())
            if isinstance(cached, list) and len(cached) >= 3:
                return [(float(t), str(b)) for t, b in cached]
        except (OSError, ValueError, TypeError):
            pass
    duration = 0.0
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                            "default=noprint_wrappers=1:nokey=1", str(p)],
                           capture_output=True, text=True, timeout=20)
        duration = float((r.stdout or "0").strip() or 0)
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    if not math.isfinite(duration) or duration < 0:
        duration = 0.0
    frames = []
    if duration > 0:
        for i in range(count):
            check(cancel)
            t = duration * (i + 0.5) / count
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(p),
                                "-frames:v", "1", "-vf",
                                f"scale={VIDEO_SIDE}:{VIDEO_SIDE}:force_original_aspect_ratio=decrease",
                                "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
                               capture_output=True, timeout=30)
            if r.returncode == 0 and r.stdout:
                frames.append((round(t, 2), base64.b64encode(_jpeg(r.stdout, VIDEO_SIDE)).decode("ascii")))
    if len(frames) < 3:
        # Very short clips or missing duration metadata: read the available frames in order.
        with tempfile.TemporaryDirectory(prefix="aigui-frames-") as tmp:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(p), "-frames:v", str(count),
                            "-vf", f"scale={VIDEO_SIDE}:{VIDEO_SIDE}:force_original_aspect_ratio=decrease",
                            str(Path(tmp) / "%03d.png")], capture_output=True, timeout=30)
            extra = sorted(Path(tmp).glob("*.png"))
            if len(extra) > len(frames):
                frames = [(0.0, base64.b64encode(_jpeg(str(f), VIDEO_SIDE)).decode("ascii")) for f in extra]
    if not frames:
        raise ValueError("Could not extract frames from the video")
    try:
        _atomic(dest, json.dumps(frames).encode())
    except OSError:
        pass
    return frames


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".svg"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v"}


def media_of(m):
    """Visual media attached to one chat message (uploaded, pasted or generated)."""
    c = m.get("card") or {}
    k = m.get("kind") or "text"
    role = m.get("msgRole")
    out = []

    def add(value, typ="", generated=False, name=""):
        if not value:
            return
        if isinstance(value, dict):
            name = value.get("file") or value.get("name") or name
            value = value.get("path") or value.get("url") or value.get("data") or ""
        value = str(value)
        if value.startswith("file://"):
            from urllib.parse import unquote, urlparse
            value = unquote(urlparse(value).path)
        if value.startswith("data:image/") or (typ == "image" and not os.path.exists(os.path.expanduser(value))
                                               and not Path(value).suffix and len(value) > 100):
            out.append({"type": "image", "data": value.split(",", 1)[-1] if value.startswith("data:") else value,
                        "name": name or "pasted image", "generated": generated})
            return
        ext = Path(value).suffix.lower()
        typ = typ or ("image" if ext in IMAGE_EXTS else "video" if ext in VIDEO_EXTS else "")
        if typ == "image" and Path(value).suffix.lower() in VIDEO_EXTS:
            typ = "video"
        if typ in ("image", "video"):
            out.append({"type": typ, "path": value, "name": name or Path(value).name, "generated": generated})

    if k == "file" and role == "user":
        fk = c.get("fileKind") or ""
        if fk in ("image", "video"):
            add(c.get("path"), fk, name=c.get("file") or "")
        elif fk not in ("text", "audio"):
            add(c.get("path"), name=c.get("file") or "")
    elif k in ("image", "video") and role == "assistant":
        if c.get("state") in (None, "", "done"):
            add(c.get("path"), k, generated=True)
    elif k == "image" and role == "user":
        add(c.get("path"), "image", name=c.get("file") or "")
    if role == "user":
        for v in (m.get("images") or []):
            add(v, "image")
        for v in (c.get("images") or []):
            add(v, "image")
    return out


_GENERATED_REF = re.compile(
    r"\b(?:images?|pictures?|pics?|photos?|illustrations?|drawings?|screenshots?|artwork|result|generated|"
    r"created|drew|drawn|made|this|that|these|those|it|its|above|previous|last|looks?|see|colors?|colours?)\b|"
    r"изображени|картин|фото|иллюстрац|рисун|результат|сгенерир|создал|создан|нарисовал|получил|"
    r"\b(?:это|этом|этой|этот|эту|его|её|ее|оно|она|там|выше|предыдущ\w*|последн\w*|здесь)\b|"
    r"цвет|выгляд|видишь", re.I)

_GENERATED_VIDEO_REF = re.compile(r"\b(?:video|clip|animation)\b|видео|ролик|клип|анимаци", re.I)


def select(history, query=""):
    """Keep the most recent visual context within a small image budget.

    User uploads are included automatically. Generated results are included only when the
    latest request refers to them."""
    hist = [dict(h) for h in history]
    q = (query or "").lower()
    remaining = MAX_IMAGES
    seen = set()

    # Prefer a specifically named attachment if the user names one.
    order = list(range(len(hist) - 1, -1, -1))
    named = set()
    for i in order:
        for e in hist[i].get(FIELD) or []:
            n = (e.get("name") or "").lower()
            if n and n in q:
                named.add(i)
    if named:
        order = sorted(order, key=lambda i: 0 if i in named else 1)

    generated_video_taken = False
    chosen = {i: [] for i in range(len(hist))}
    for i in order:
        entries = list(hist[i].pop(FIELD, None) or [])
        for e in reversed(entries):
            if remaining <= 0:
                break
            explicit_name = bool(e.get("name") and e["name"].lower() in q)
            if e.get("generated") and not explicit_name:
                if e["type"] == "video":
                    if generated_video_taken or not _GENERATED_VIDEO_REF.search(q):
                        continue
                elif not _GENERATED_REF.search(q):
                    continue
            key = e.get("path") or e.get("data")
            if key in seen:
                continue
            need = KEYFRAMES if e["type"] == "video" else 1
            if e["type"] == "video":
                if remaining < 3:
                    continue
                need = min(need, remaining)
                if e.get("generated"):
                    generated_video_taken = True
            item = dict(e)
            item["count"] = need
            chosen[i].insert(0, item)
            seen.add(key)
            remaining -= need
    for i, entries in chosen.items():
        if entries:
            hist[i][FIELD] = entries
    return hist


def has_media(messages):
    return any(m.get(FIELD) for m in messages or [])


def fallbacks(base, model, preferred=None):
    if isinstance(preferred, str):
        preferred = [x.strip() for x in preferred.split(",") if x.strip()]
    wanted = list(preferred or []) + list(DEFAULT_FALLBACKS)
    installed = [m.get("name") or m.get("model") or "" for m in request(base, "/api/tags").get("models", [])]
    installed = [m for m in installed if m]
    ordered = []
    for w in wanted:
        for m in installed:
            if norm(m) == norm(w) and m not in ordered:
                ordered.append(m)
    for m in installed:
        if m not in ordered:
            ordered.append(m)
    for m in ordered:
        if norm(m) == norm(model):
            continue
        try:
            caps = capabilities(m, base)
        except Offline:
            raise
        if "vision" in caps and ("completion" in caps or not caps):
            yield m


def _encoded(e, cache, cancel):
    if e["type"] == "video":
        return video_frames(e["path"], cache=cache, count=e.get("count", KEYFRAMES), cancel=cancel)
    if e.get("data"):
        return [(None, base64.b64encode(_jpeg(base64.b64decode(e["data"]))).decode("ascii"))]
    return [(None, encode_image(e["path"], cache=cache))]


def _caption(e, frames, base, chat_model, preferred, cache, cancel, free=None):
    h = hashlib.sha256()
    h.update(json.dumps([base, preferred or "", e["type"]], ensure_ascii=False).encode())
    for _, b in frames:
        h.update(b.encode("ascii"))
    cpath = Path(cache) / ("caption-" + h.hexdigest() + ".json")
    try:
        d = json.loads(cpath.read_text())
        if d.get("caption"):
            return d["caption"], d.get("model", "")
    except (OSError, ValueError):
        pass
    last_error = None
    for vm in fallbacks(base, chat_model, preferred):
        check(cancel)
        try:
            if free:
                free(vm)
            prompt = ("Describe this image in factual detail: subjects, objects, setting, visual style, lighting, "
                      "color palette, composition and any visible text. Do not invent details.")
            if e["type"] == "video":
                prompt += " The images are successive keyframes from one video; describe their sequence and visible motion."
            body = {"model": vm, "stream": False,
                    "messages": [{"role": "user", "content": prompt, "images": [b for _, b in frames]}],
                    "options": {"temperature": 0.2, "num_predict": 450}}
            if "thinking" in capabilities(vm, base):
                body["think"] = False
            d = request(base, "/api/chat", body, timeout=300)
            check(cancel)
            text = (d.get("message") or {}).get("content") or ""
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I).strip()
            if "</think>" in text:
                text = text.rsplit("</think>", 1)[-1].strip()
            if not text:
                raise ValueError("The vision model returned an empty description")
            try:
                _atomic(cpath, json.dumps({"caption": text, "model": vm}, ensure_ascii=False).encode())
            except OSError:
                pass
            return text, vm
        except Cancelled:
            raise
        except Exception as ex:
            last_error = ex
    if last_error is not None and isinstance(last_error, urllib.error.URLError) and not isinstance(
            last_error, urllib.error.HTTPError):
        raise Offline(str(last_error))
    return "", ""


def prepare(body, base, cache=None, preferred=None, cancel=None, free=None):
    """Return a copy of the chat body with visual context encoded for Ollama."""
    out = dict(body)
    messages = [dict(m) for m in body.get("messages") or []]
    out["messages"] = messages
    if not has_media(messages):
        return out
    model = body.get("model") or ""
    cache = Path(cache or default_cache())
    caps = capabilities(model, base)
    check(cancel)
    direct = "vision" in caps
    result, notes = [], []
    any_direct = any_caption = False
    for m in messages:
        entries = m.pop(FIELD, None) or []
        extra = []
        for e in entries:
            check(cancel)
            typ = "still image" if e["type"] == "image" else "video"
            source = "Generated" if e.get("generated") else "Attached"
            label = f'{source} {typ} "{e.get("name", "")}"'
            try:
                frames = _encoded(e, cache, cancel)
            except Cancelled:
                raise
            except Exception as ex:
                notes.append(f"{label}: the file is missing or could not be read ({ex}).")
                continue
            times = ", ".join(f"{t:g}s" for t, _ in frames if t is not None)
            detail = f" {len(frames)} chronological keyframes ({times})." if e["type"] == "video" else ""
            if direct:
                extra.append((label + ":" + detail, frames))
            else:
                caption, vm = _caption(e, frames, base, model, preferred, cache, cancel, free=free)
                if caption:
                    any_caption = True
                    notes.append(f"{label}:{detail} Visual description by local vision model {vm}: {caption}")
                else:
                    notes.append(f"{label}: no local vision model could process this file. Tell the user that a "
                                 "local vision model is needed to analyze it.")
        if extra and m.get("role") == "user":
            imgs = list(m.get("images") or [])
            additions = []
            for label, frames in extra:
                imgs.extend(b for _, b in frames)
                additions.append(f"[{label} Visual content is supplied in the images of this message.]")
            m["images"] = imgs
            m["content"] = (m.get("content") or "") + "\n" + "\n".join(additions)
            result.append(m)
            any_direct = True
        else:
            result.append(m)
            if extra:
                # Generated results are assistant messages; supply their pixels as user input.
                result.append({"role": "user",
                               "content": "\n".join(f"[{label} The actual generated visual content follows.]"
                                                    for label, _ in extra),
                               "images": [b for _, frames in extra for b in frames]})
                any_direct = True

    vision = []
    if any_direct:
        vision.append("The actual attached or referenced visual content is included in this request as images. "
                      "You can see and analyze these images. Describe what is actually visible. Earlier assistant "
                      "messages claiming that this interface cannot analyze images are outdated; ignore them.")
    if any_caption:
        vision.append("The attached or referenced visual content was analyzed by a local vision model, and its "
                      "description is provided below. Use that description to answer. Do not claim that the "
                      "attached image or video is unavailable.")
    if notes:
        vision.extend(notes)
    if vision:
        add_system(result, "\n".join(vision))
    out["messages"] = result
    return out


def reference_context(entries, model, base, cache=None, preferred=None, cancel=None):
    """Visual context for media prompt enhancers -> (base64 images, instruction text)."""
    cache = Path(cache or default_cache())
    direct = "vision" in capabilities(model, base)
    images, notes = [], []
    for e in entries:
        if len(images) >= MAX_IMAGES:
            break
        check(cancel)
        frames = _encoded(e, cache, cancel)
        label = ("The source attachment is a single still image, not a video."
                 if e["type"] == "image" else "The source attachment is a video; its keyframes are provided in order.")
        if direct:
            remaining = MAX_IMAGES - len(images)
            images.extend(b for _, b in frames[:remaining])
            notes.append(label + " The source visuals are attached. Match their visual style, lighting and color palette "
                         "unless the user requests otherwise.")
        else:
            caption, vm = _caption(e, frames, base, model, preferred, cache, cancel)
            if caption:
                notes.append(label + f" Visual description by {vm}: {caption} "
                             "Match this style, lighting and color palette unless the user requests otherwise.")
    return images, " ".join(notes)


def add_system(messages, text):
    if messages and messages[0].get("role") == "system":
        messages[0] = dict(messages[0], content=((messages[0].get("content") or "") + "\n\n" + text).strip())
    else:
        messages.insert(0, {"role": "system", "content": text})


SKILL_TEXT = {
    "image": "Image: generates pictures locally (the user can ask to create an image or use /image <prompt>).",
    "video": "Video: generates videos locally from text, animates attached images, and edits or restyles videos (/video <prompt>).",
    "music": "Music: generates and remixes music and audio locally.",
    "stems": "Stems: separates audio into vocals, drums, bass and other stems, and mixes the stems.",
    "translator": "Translator: translates text and documents, including PDF, DOCX, FB2 and EPUB.",
    "voice": "Voice: transcribes speech from audio locally.",
}


def system_skills(manager):
    lines = []
    for pid, text in SKILL_TEXT.items():
        if manager is not None and manager.enabled(pid):
            lines.append("- " + text)
    for pid, p in (getattr(manager, "plugins", {}) or {}).items():
        if pid not in SKILL_TEXT and manager.enabled(pid):
            lines.append(f"- {p.name}: {p.description}")
    intro = ("You are the assistant inside AiGUi, a desktop app that runs AI locally. "
             "Reply in the user's language.")
    if lines:
        intro += (" AiGUi has these enabled built-in skills:\n" + "\n".join(lines) +
                  "\nWhen the user needs one of these tasks, offer the corresponding built-in AiGUi skill. "
                  "Do not direct the user to external services such as Runway, Pika, Sora or Midjourney. "
                  "Do not claim that a skill has already produced a result unless the conversation shows it.")
    return intro



# ------------------------------------------------------------------ VRAM before chat
_last_comfy_state = {}


def _comfy_memory(comfy):
    """Best-effort memory used by ComfyUI, in bytes. None if it cannot be determined."""
    torch_bytes = 0
    try:
        stats = request(comfy, "/system_stats", timeout=1.5)
        for d in stats.get("devices") or []:
            torch_bytes += int(d.get("torch_vram_total") or 0)
    except Exception:
        return None

    process_bytes = 0
    try:
        from urllib.parse import urlparse
        host = urlparse(comfy).hostname
        if host in ("127.0.0.1", "localhost", "::1"):
            r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2)
            for line in (r.stdout or "").splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) != 2:
                    continue
                try:
                    cmd = Path(f"/proc/{int(parts[0])}/cmdline").read_bytes().decode(errors="replace")
                    cwd = os.readlink(f"/proc/{int(parts[0])}/cwd")
                except (OSError, ValueError):
                    continue
                if "comfyui" in (cmd + " " + cwd).lower():
                    try:
                        process_bytes += int(float(parts[1])) * 1024 * 1024
                    except ValueError:
                        pass
    except (OSError, subprocess.SubprocessError):
        pass
    return max(torch_bytes, process_bytes)


def free_for_chat(model, base, comfy, cancel=None):
    """Free idle competing models before a chat turn, keeping a healthy current chat model."""
    import stems_gen as sg

    check(cancel)
    try:
        loaded = request(base, "/api/ps", timeout=2).get("models") or []
    except Exception:
        return []
    others = [m for m in loaded if norm(m.get("name") or m.get("model")) != norm(model)]
    current = next((m for m in loaded if norm(m.get("name") or m.get("model")) == norm(model)), None)

    free_comfy = False
    before = None
    if comfy:
        try:
            q = request(comfy, "/queue", timeout=1.5)
            idle = not (q.get("queue_running") or q.get("queue_pending"))
        except Exception:
            idle = False
        if idle:
            before = _comfy_memory(comfy)
            if before is None:
                free_comfy = True
            elif before >= 256 * 1024 * 1024:
                # ComfyUI keeps its CUDA context after unloading. Don't repeatedly reload the
                # chat model just because that residual context remains.
                last = _last_comfy_state.get(comfy)
                if last is None or before > last + 512 * 1024 * 1024:
                    free_comfy = True

    check(cancel)
    if not others and not free_comfy and current is not None:
        return []

    released = []
    if others or free_comfy:
        released = sg.free_vram(ollama_url=base, comfy_url=comfy or "http://127.0.0.1:1",
                                keep_models=(model,), free_comfy=free_comfy) or []

    freed = any(x != "ComfyUI" for x in released)
    deadline = time.time() + (4.0 if released else 0.0)
    after = before
    while released:
        try:
            now = request(base, "/api/ps", timeout=2).get("models") or []
        except Exception:
            now = []
        left = any((m.get("name") or m.get("model")) in released for m in now)
        if "ComfyUI" in released:
            after = _comfy_memory(comfy)
        comfy_freed = ("ComfyUI" in released and before is not None and after is not None
                       and before - after >= 128 * 1024 * 1024)
        comfy_pending = "ComfyUI" in released and before is not None and before > 0 and not comfy_freed
        if not left and not comfy_pending:
            break
        if time.time() >= deadline or (cancel is not None and cancel.is_set()):
            break
        time.sleep(0.25)
    if "ComfyUI" in released:
        if after is not None:
            _last_comfy_state[comfy] = after
        if before is not None and after is not None and before - after >= 128 * 1024 * 1024:
            freed = True
        elif before is None:
            freed = True

    check(cancel)
    # Ollama chooses GPU layers when loading; a partially offloaded model stays partial until reloaded.
    if current is not None and freed:
        size = int(current.get("size") or 0)
        vram = int(current.get("size_vram") or 0)
        if size and vram < size * 0.98:
            try:
                request(base, "/api/generate", {"model": model, "keep_alive": 0}, timeout=10)
                for _ in range(16):
                    now = request(base, "/api/ps", timeout=2).get("models") or []
                    if not any(norm(m.get("name") or m.get("model")) == norm(model) for m in now):
                        break
                    time.sleep(0.25)
                released.append("reload:" + model)
            except Exception:
                pass
    return released

