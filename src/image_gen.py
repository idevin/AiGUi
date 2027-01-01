"""Client for a local ComfyUI server (FLUX.1 schnell GGUF and SDXL)."""
from __future__ import annotations

import hashlib
import json
import os
import random
import socket
import struct
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

LIVE_COMFY_URL = "http://127.0.0.1:8188"
# Where unit tests are pointed instead, so they can never reach (or interrupt) a real ComfyUI.
TEST_COMFY_URL = "http://127.0.0.1:1"


def _running_under_tests():
    """True when this process is a unittest run (python -m unittest, or a tests/test_*.py script)."""
    if "unittest" not in sys.modules and "unittest.case" not in sys.modules:
        return False
    argv0 = sys.argv[0] if sys.argv else ""
    norm = argv0.replace("\\", "/")
    name = os.path.basename(norm)
    if name == "unittest" or (name == "__main__.py" and "/unittest/" in norm):
        return True
    # "python -m unittest ..." reports argv[0] as "<exe> -m unittest".
    if norm.endswith(" -m unittest"):
        return True
    spec = getattr(sys.modules.get("__main__"), "__spec__", None)
    if spec is not None and (getattr(spec, "name", "") or "").split(".")[0] == "unittest":
        return True
    if name.startswith("test_") and name.endswith(".py"):
        return True
    return bool(argv0) and os.path.basename(os.path.dirname(os.path.abspath(argv0))) == "tests"


def _default_comfy_url():
    url = os.environ.get("OLLAMA_KDE_COMFY_URL")
    if url:
        return url.rstrip("/")
    if _running_under_tests():
        # Export it too, so subprocesses started by the tests inherit the isolation.
        os.environ["OLLAMA_KDE_COMFY_URL"] = TEST_COMFY_URL
        return TEST_COMFY_URL
    return LIVE_COMFY_URL


DEFAULT_URL = _default_comfy_url()
OLLAMA_URL = os.environ.get("OLLAMA_CHAT_URL", "http://127.0.0.1:11434").rstrip("/")

FLUX_UNET = "flux1-schnell-Q4_K_S.gguf"
FLUX_T5 = "t5-v1_1-xxl-encoder-Q8_0.gguf"
FLUX_CLIP = "clip_l.safetensors"
FLUX_VAE = "ae.safetensors"
SDXL_CKPT = "RealVisXL_V5.0_fp16.safetensors"

MODELS = {
    "flux-schnell": {
        "id": "flux-schnell",
        "label": "FLUX.1 schnell",
        "default_steps": 4,
        "default_size": 1024,
        "cfg": 1.0,
        "sampler": "euler",
        "scheduler": "simple",
    },
    "sdxl": {
        "id": "sdxl",
        "label": "RealVisXL V5",
        "default_steps": 25,
        "default_size": 1024,
        "cfg": 6.0,
        "sampler": "dpmpp_2m",
        "scheduler": "karras",
    },
}

SIZE_PRESETS = ("512", "768", "1024", "1024x768", "768x1024")


class ComfyError(RuntimeError):
    pass


class ComfyOffline(ComfyError):
    pass


def parse_size(spec, default=1024):
    s = str(spec or default).lower().replace(" ", "")
    if "x" in s:
        a, b = s.split("x", 1)
        return _align(int(a)), _align(int(b))
    v = _align(int(s))
    return v, v


def _align(n):
    n = max(256, min(int(n), 2048))
    return n - (n % 16)


def model_info(model_id):
    return MODELS.get(model_id) or MODELS["flux-schnell"]


def _url(base, path, query=None):
    u = base.rstrip("/") + path
    if query:
        u += "?" + urllib.parse.urlencode(query)
    return u


def _http_json(method, url, body=None, timeout=15):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw.decode()) if raw else {}
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", "replace")
        raise ComfyError(f"ComfyUI HTTP {e.code}: {err[:400]}") from e
    except urllib.error.URLError as e:
        raise ComfyOffline("ComfyUI is not running") from e
    except TimeoutError as e:
        raise ComfyOffline("ComfyUI is not running") from e


def _http_bytes(url, timeout=60):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read()
    except urllib.error.URLError as e:
        raise ComfyError(f"Could not download the image: {e}") from e


def ping(base=DEFAULT_URL, timeout=2.5):
    """Return a short status dict; never raises."""
    info = {"ok": False, "url": base, "version": "", "error": ""}
    try:
        data = _http_json("GET", _url(base, "/system_stats"), timeout=timeout)
        info["ok"] = True
        sysinfo = data.get("system") or {}
        info["version"] = str(sysinfo.get("comfyui_version") or sysinfo.get("python_version") or "ok")
        devices = data.get("devices") or []
        if devices:
            info["vram_free"] = devices[0].get("vram_free")
            info["vram_total"] = devices[0].get("vram_total")
            info["name"] = devices[0].get("name", "")
    except ComfyOffline:
        info["error"] = "offline"
    except Exception as e:
        info["error"] = str(e)[:200]
    return info


def unload_ollama(base=OLLAMA_URL, timeout=8):
    """Ask Ollama to drop loaded models so ComfyUI can use the 8 GB GPU."""
    released = []
    try:
        data = _http_json("GET", base + "/api/ps", timeout=timeout)
    except Exception:
        return released
    for m in data.get("models") or []:
        name = m.get("name") or m.get("model")
        if not name:
            continue
        try:
            _http_json("POST", base + "/api/generate",
                       {"model": name, "keep_alive": 0, "prompt": ""}, timeout=timeout)
            released.append(name)
        except Exception:
            try:
                _http_json("POST", base + "/api/chat",
                           {"model": name, "keep_alive": 0, "messages": []}, timeout=timeout)
                released.append(name)
            except Exception:
                pass
    if released:
        time.sleep(0.8)
    return released


# Optional predicate set by the app: return False to skip a global ComfyUI interrupt,
# e.g. when another chat's image/video/music job is running on the same ComfyUI.
interrupt_guard = None


def interrupt(base=DEFAULT_URL):
    guard = interrupt_guard
    if guard is not None:
        try:
            if not guard():
                return
        except Exception:
            pass
    try:
        _http_json("POST", _url(base, "/interrupt"), {}, timeout=5)
    except Exception:
        pass


def flux_workflow(prompt, width, height, steps, seed):
    empty_neg = ""
    return {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": FLUX_UNET}},
        "2": {"class_type": "DualCLIPLoaderGGUF", "inputs": {
            "clip_name1": FLUX_CLIP, "clip_name2": FLUX_T5, "type": "flux"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": FLUX_VAE}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": empty_neg}},
        "6": {"class_type": "EmptySD3LatentImage", "inputs": {
            "width": width, "height": height, "batch_size": 1}},
        "7": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0],
            "latent_image": ["6", 0], "seed": int(seed), "steps": int(steps),
            "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "aigui"}},
    }


def sdxl_workflow(prompt, width, height, steps, seed, negative=""):
    neg = negative or "blurry, low quality, watermark, text, deformed"
    info = MODELS["sdxl"]
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SDXL_CKPT}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": neg}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {
            "width": width, "height": height, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
            "latent_image": ["4", 0], "seed": int(seed), "steps": int(steps),
            "cfg": info["cfg"], "sampler_name": info["sampler"],
            "scheduler": info["scheduler"], "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "aigui"}},
    }


IMAGE_REFINE_SYSTEM = (
    "You are a prompt engineer for local text-to-image models (FLUX.1 schnell and similar). "
    "Read the user's request in Russian or English and rewrite it as one vivid, detailed ENGLISH image prompt. "
    "If the request asks to invent a scene or scenario, invent a concrete visual scene that fits it. "
    "Describe the main subject and its appearance, action and pose, the setting and background, composition and "
    "camera angle or shot type, lighting, color palette, mood and the visual style (for example photorealistic, "
    "anime, illustration) when the user names or implies one. "
    "Keep every subject, object and detail the user asked for; keep names exactly as they are (transliterate, never rename). "
    "Remove chat instructions such as 'generate an image' or 'сделай картинку'. Do not add text, captions, logos or watermarks. "
    "Keep it within about 30-80 words. Output only the final prompt text, with no quotes, labels or commentary."
)


def refine_prompt(prompt, model, ollama=OLLAMA_URL, timeout=None, context="", reference=None):
    """Rewrite the image request with the local Ollama chat model. Returns (text, used).

    The model does the rewriting (translation to English, visual detail, style). The original
    prompt is returned only when Ollama cannot produce an answer after several attempts.
    """
    prompt = (prompt or "").strip()
    if not prompt or not model:
        return prompt, False
    import prompt_enhancer as pe
    visual_images, visual_note = [], ""
    if reference:
        try:
            import vision
            visual_images, visual_note = vision.reference_context(reference, model, ollama)
        except Exception:
            visual_images, visual_note = [], ""
    context = (context or "").strip()

    def ask(ctx):
        # The current request is always included; prior context is only optional background.
        user = pe.media_user_message(prompt, ctx) if ctx else prompt
        user_msg = {"role": "user", "content": user}
        if visual_note:
            user_msg["content"] += "\n\n" + visual_note
        if visual_images:
            user_msg["images"] = list(visual_images)
        messages = [{"role": "system", "content": IMAGE_REFINE_SYSTEM + pe.MEDIA_FIDELITY_RULES},
                    user_msg]
        return pe.chat_text(messages, model, base=ollama, timeout=pe.MEDIA_TIMEOUT if timeout is None else timeout,
                            kind="prompt", english=True, cleaner=clean, options={"temperature": 0.5},
                            keep_alive=0)

    def clean(raw):
        text = pe.clean_enhanced(raw, "prompt").strip('"\'` \\n')
        return re.sub(r"^(?:final prompt|image prompt|prompt)\s*:\s*", "", text, flags=re.I).strip()

    try:
        text = ask(context)
    except Exception:
        return prompt, False
    if text and len(text) >= 8:
        try:
            text = pe.guard_media_prompt(text, prompt, context, retry=(lambda: ask("")) if context else None)
        except Exception:
            pass
        if text and len(text) >= 8:
            return text, True
    return prompt, False


def generate(prompt, dest, model="flux-schnell", size="1024", steps=None,
             seed=None, base=DEFAULT_URL, on_progress=None, cancel=None,
             unload=True):
    """Run a text-to-image job and save a PNG to dest. Returns a result dict."""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ComfyError("Empty prompt")
    info = model_info(model)
    width, height = parse_size(size, info["default_size"])
    steps = int(steps if steps is not None else info["default_steps"])
    steps = max(1, min(steps, 60))
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    st = ping(base)
    if not st["ok"]:
        raise ComfyOffline("ComfyUI is not running. Start the comfyui service and try again.")

    if on_progress:
        on_progress(0.02, "Freeing the GPU" if unload else "Starting")
    released = unload_ollama() if unload else []
    if cancel is not None and cancel.is_set():
        raise ComfyError("cancelled")

    if info["id"] == "sdxl":
        workflow = sdxl_workflow(prompt, width, height, steps, seed)
    else:
        workflow = flux_workflow(prompt, width, height, steps, seed)

    client_id = uuid.uuid4().hex
    if on_progress:
        on_progress(0.06, "Queued")
    submitted = _http_json("POST", _url(base, "/prompt"),
                           {"prompt": workflow, "client_id": client_id}, timeout=30)
    prompt_id = submitted.get("prompt_id")
    if not prompt_id:
        node_errors = submitted.get("node_errors") or submitted
        raise ComfyError(f"ComfyUI rejected the prompt: {node_errors}")

    t0 = time.time()
    image_meta = _wait_history(base, prompt_id, client_id, steps, on_progress, cancel)
    elapsed = time.time() - t0
    if on_progress:
        on_progress(0.95, "Saving")
    data = _download_output(base, image_meta)
    dest.write_bytes(data)
    if on_progress:
        on_progress(1.0, "Done")
    return {
        "path": str(dest),
        "prompt": prompt,
        "model": info["id"],
        "label": info["label"],
        "width": width,
        "height": height,
        "steps": steps,
        "seed": int(seed),
        "elapsed_s": round(elapsed, 2),
        "released": released,
        "size_bytes": len(data),
    }


def _wait_history(base, prompt_id, client_id, steps, on_progress, cancel):
    host, port = _host_port(base)
    ws = None
    try:
        ws = _ws_connect(host, port, f"/ws?clientId={client_id}", timeout=10)
    except Exception:
        ws = None

    deadline = time.time() + 600
    last_frac = 0.08
    while time.time() < deadline:
        if cancel is not None and cancel.is_set():
            interrupt(base)
            raise ComfyError("cancelled")
        if ws is not None:
            msg = _ws_recv(ws, timeout=0.4)
            if msg:
                kind = msg.get("type")
                if kind == "progress":
                    d = msg.get("data") or {}
                    val, mx = d.get("value") or 0, d.get("max") or steps or 1
                    frac = 0.1 + 0.8 * (float(val) / max(1, float(mx)))
                    last_frac = max(last_frac, frac)
                    if on_progress:
                        on_progress(last_frac, f"Step {int(val)} of {int(mx)}")
                elif kind == "executing":
                    d = msg.get("data") or {}
                    if d.get("node") is None and d.get("prompt_id") == prompt_id:
                        break
                elif kind == "execution_error":
                    d = msg.get("data") or {}
                    raise ComfyError(d.get("exception_message") or "ComfyUI execution error")
        else:
            time.sleep(0.4)
        try:
            hist = _http_json("GET", _url(base, f"/history/{prompt_id}"), timeout=5)
        except ComfyOffline:
            raise
        except Exception:
            hist = {}
        if prompt_id in hist:
            entry = hist[prompt_id]
            status = (entry.get("status") or {})
            if status.get("status_str") == "error" or status.get("completed") is False and status.get("messages"):
                msgs = status.get("messages") or []
                if status_interrupted(msgs) and cancel is not None and cancel.is_set():
                    raise ComfyError("cancelled")
                raise ComfyError(_format_status_error(msgs) or "ComfyUI job failed")
            outputs = entry.get("outputs") or {}
            meta = _first_image(outputs)
            if meta:
                return meta
    raise ComfyError("Timed out waiting for ComfyUI")


def _status_messages(messages):
    """Yield (kind, data) for ComfyUI history status messages (["kind", {...}] or {"type": ...})."""
    for m in messages or []:
        if isinstance(m, (list, tuple)) and m:
            yield m[0], (m[1] if len(m) >= 2 and isinstance(m[1], dict) else {})
        elif isinstance(m, dict):
            d = m.get("data")
            yield m.get("type"), (d if isinstance(d, dict) else {})


def status_interrupted(messages):
    """True when the ComfyUI history says the job was interrupted (Stop / POST /interrupt)."""
    return any(kind == "execution_interrupted" for kind, _ in _status_messages(messages))


def _format_status_error(messages):
    for kind, d in _status_messages(messages):
        if kind == "execution_error":
            return d.get("exception_message") or "ComfyUI execution error"
        if kind == "execution_interrupted":
            node = d.get("node_type") or ""
            node_id = d.get("node_id")
            if node and node_id not in (None, ""):
                return "ComfyUI job was interrupted at node %s (%s)" % (node, node_id)
            if node:
                return "ComfyUI job was interrupted at node %s" % node
            if node_id not in (None, ""):
                return "ComfyUI job was interrupted at node %s" % node_id
            return "ComfyUI job was interrupted"
    return ""


def _first_image(outputs, preferred_nodes=("9", "7")):
    """The generated image from SaveImage; never a loader/preview entry (type "input"/"temp")."""
    if not isinstance(outputs, dict):
        return None
    ids = [str(n) for n in preferred_nodes if str(n) in outputs]
    ids += [nid for nid in outputs if nid not in ids]
    for nid in ids:
        node = outputs.get(nid)
        if not isinstance(node, dict):
            continue
        for im in node.get("images") or []:
            if (isinstance(im, dict) and im.get("filename")
                    and str(im.get("type", "output") or "output") == "output"):
                return im
    return None


def _download_output(base, meta):
    q = {"filename": meta["filename"], "subfolder": meta.get("subfolder") or "",
         "type": meta.get("type") or "output"}
    return _http_bytes(_url(base, "/view", q), timeout=60)


def _host_port(base):
    u = urllib.parse.urlparse(base)
    host = u.hostname or "127.0.0.1"
    port = u.port or (443 if u.scheme == "https" else 80)
    return host, port


def _ws_connect(host, port, path, timeout=10):
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.settimeout(timeout)
    key = __import__("base64").b64encode(os.urandom(16)).decode()
    req = (
        f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise OSError("websocket handshake closed")
        buf += chunk
    head = buf.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1", "replace")
    if "101" not in head.split("\r\n", 1)[0]:
        sock.close()
        raise OSError(f"websocket handshake failed: {head.splitlines()[0]}")
    sock.settimeout(0.4)
    return sock


def _ws_recv(sock, timeout=0.4):
    sock.settimeout(timeout)
    try:
        header = _recv_exact(sock, 2)
        if not header:
            return None
        b1, b2 = header
        opcode = b1 & 0x0F
        length = b2 & 0x7F
        if b2 & 0x80:
            # server shouldn't mask, but be safe
            pass
        if length == 126:
            length = struct.unpack("!H", _recv_exact(sock, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", _recv_exact(sock, 8))[0]
        if b2 & 0x80:
            mask = _recv_exact(sock, 4)
            data = bytearray(_recv_exact(sock, length))
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        else:
            data = _recv_exact(sock, length)
        if opcode == 0x8:
            return None
        if opcode == 0x1:
            return json.loads(data.decode("utf-8", "replace"))
        if opcode == 0x9:  # ping
            _ws_pong(sock, data)
        return None
    except (socket.timeout, TimeoutError):
        return None
    except OSError:
        return None


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise OSError("socket closed")
        buf += chunk
    return buf


def _ws_pong(sock, data):
    # client-to-server frames must be masked
    mask = os.urandom(4)
    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(data or b""))
    header = bytearray()
    header.append(0x8A)
    n = len(payload)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    sock.sendall(bytes(header) + mask + payload)


def file_sha256(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            if limit and h.digest_size and False:
                pass
    return h.hexdigest()


if __name__ == "__main__":
    # Lightweight CLI for smoke tests: python3 image_gen.py --ping
    args = sys.argv[1:]
    if "--ping" in args:
        print(json.dumps(ping(), indent=2))
        sys.exit(0 if ping()["ok"] else 1)
    print("usage: image_gen.py --ping", file=sys.stderr)
    sys.exit(2)
