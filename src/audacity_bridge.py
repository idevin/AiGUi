"""Audacity 3.x tool whitelist and mod-script-pipe client.

The default 0.2.0 executor talks to Audacity 3.7.x (the last series with a
scripting API) over named pipes. If Audacity is not connected, dsp_executor
applies the same plan locally and never overwrites the source file.

Pipes: /tmp/audacity_script_pipe.to.<uid> and .from.<uid>.
The model only gets a whitelist of commands, and nothing runs until the user
clicks "Run".
"""
import errno
import json
import os
import select
import shutil
import subprocess
import threading
import time
from pathlib import Path

UID = os.getuid()
TO_PIPE = os.environ.get("AUDACITY_PIPE_TO", f"/tmp/audacity_script_pipe.to.{UID}")
FROM_PIPE = os.environ.get("AUDACITY_PIPE_FROM", f"/tmp/audacity_script_pipe.from.{UID}")
CFG = Path.home() / ".config/audacity/audacity.cfg"


class BridgeError(Exception):
    pass


def q(s):
    """Quote a string parameter for an Audacity command."""
    return '"' + str(s).replace('"', "'") + '"'


def num(v, lo=None, hi=None, default=0.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = float(default)
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return round(v, 4)


def _path(v, must_exist=False):
    p = Path(os.path.expanduser(str(v or "").strip()))
    if not str(p) or str(p) == ".":
        raise BridgeError("no file path given")
    if not p.is_absolute():
        p = Path.home() / p
    if must_exist and not p.is_file():
        raise BridgeError(f"file not found: {p}")
    return str(p)


# ------------------------------------------------------------------ whitelist
# name -> (description, json-schema properties, required, builder(args)->[commands], label(args)->str)
def _b_import(a):
    return [f"Import2: Filename={q(_path(a.get('path'), True))}"]


def _select_all_cmds():
    """Select every track for the full project length (Audacity 3.7 SelectAll)."""
    return ["SelectAll:"]


def _b_select_all(a):
    return _select_all_cmds()


def _b_select(a):
    s, e = num(a.get("start"), 0), num(a.get("end"), 0)
    if e <= s:
        raise BridgeError("selection end must be greater than start")
    return ["SelectTracks: Track=0 TrackCount=1000 Mode=Set",
            f"SelectTime: Start={s} End={e} RelativeTo=ProjectStart"]


def _b_normalize(a):
    return [f"Normalize: PeakLevel={num(a.get('peak_db', -1), -30, 0)} ApplyVolume=1 "
            f"RemoveDcOffset={1 if a.get('remove_dc', True) else 0} StereoIndependent=0"]


def _b_loudnorm(a):
    return [f"LoudnessNormalization: LUFSLevel={num(a.get('lufs', -14), -50, -5)} "
            "NormalizeTo=0 StereoIndependent=0 DualMono=1"]


def _b_amplify(a):
    g = num(a.get("gain_db", 0), -50, 50)
    return [f"Amplify: Ratio={round(10 ** (g / 20), 6)} AllowClipping=0"]


def _b_compressor(a):
    # Audacity 3.6+: new compressor (thresholdDb, compressionRatio, attackMs, ...)
    return [f"Compressor: thresholdDb={num(a.get('threshold_db', -18), -60, 0)} "
            f"makeupGainDb={num(a.get('makeup_db', 0), 0, 30)} kneeWidthDb={num(a.get('knee_db', 5), 0, 30)} "
            f"compressionRatio={num(a.get('ratio', 2.5), 1, 100)} lookaheadMs={num(a.get('lookahead_ms', 1), 0, 1000)} "
            f"attackMs={num(a.get('attack_ms', 30), 0.1, 1000)} releaseMs={num(a.get('release_ms', 150), 1, 2000)}"]


def _b_limiter(a):
    return [f"Limiter: thresholdDb={num(a.get('threshold_db', -3), -30, 0)} "
            f"makeupTargetDb={num(a.get('ceiling_db', -1), -30, 0)} kneeWidthDb=2 lookaheadMs=1 "
            f"releaseMs={num(a.get('release_ms', 20), 1, 1000)}"]


def _curve_cmd(points):
    pts = []
    for pnt in points or []:
        if isinstance(pnt, dict):
            f, v = pnt.get("hz", pnt.get("freq")), pnt.get("db", pnt.get("gain"))
        elif isinstance(pnt, (list, tuple)) and len(pnt) >= 2:
            f, v = pnt[0], pnt[1]
        else:
            continue
        pts.append((num(f, 20, 24000), num(v, -48, 24)))
    pts = sorted(set(pts))
    if len(pts) < 2:
        raise BridgeError("an EQ curve needs at least 2 points")
    fs = " ".join(f"f{i}={f}" for i, (f, _v) in enumerate(pts))
    vs = " ".join(f"v{i}={v}" for i, (_f, v) in enumerate(pts))
    return [f"FilterCurve: FilterLength=8191 InterpolateLin=0 InterpolationMethod=B-spline {fs} {vs}"]


def _b_eq(a):
    return _curve_cmd(a.get("points"))


def _b_bass_treble(a):
    return [f"BassAndTreble: Bass={num(a.get('bass_db', 0), -30, 30)} Treble={num(a.get('treble_db', 0), -30, 30)} "
            f"Gain={num(a.get('gain_db', 0), -30, 30)}"]


ROLLOFFS = {6: "dB6", 12: "dB12", 24: "dB24", 36: "dB36", 48: "dB48"}


def _rolloff(a):
    r = int(num(a.get("rolloff_db", 12), 6, 48))
    return ROLLOFFS[min(ROLLOFFS, key=lambda k: abs(k - r))]


def _b_highpass(a):
    # high-pass as a Filter Curve EQ: ~rolloff dB/octave below the cutoff
    f, r = num(a.get("frequency_hz", 80), 20, 2000), int(_rolloff(a)[2:])
    return _curve_cmd([(f / 4, -2 * r), (f / 2, -r), (f, -3), (f * 1.4, 0), (20000, 0)])


def _b_lowpass(a):
    f, r = num(a.get("frequency_hz", 12000), 500, 20000), int(_rolloff(a)[2:])
    return _curve_cmd([(20, 0), (f / 1.4, 0), (f, -3), (min(24000, f * 2), -r), (min(24000, f * 4), -2 * r)])


def _b_fade_in(a):
    d = num(a.get("seconds", 1), 0.01, 60)
    # Reselect the whole project afterwards so later effects are not limited to the fade.
    return _select_all_cmds() + [
        f"SelectTime: Start=0 End={d} RelativeTo=ProjectStart", "FadeIn:",
    ] + _select_all_cmds()


def _b_fade_out(a):
    d = num(a.get("seconds", 2), 0.01, 60)
    return _select_all_cmds() + [
        f"SelectTime: Start={-d} End=0 RelativeTo=ProjectEnd", "FadeOut:",
    ] + _select_all_cmds()


def _b_truncate(a):
    return [f"TruncateSilence: Threshold={num(a.get('threshold_db', -40), -80, -20)} "
            f"Action=\"Truncate Detected Silence\" Minimum={num(a.get('min_silence_s', 0.5), 0.001, 60)} "
            f"Truncate={num(a.get('keep_s', 0.3), 0, 60)} Compress=50 Independent=0"]


def _b_export(a):
    p = _path(a.get("path"))
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    ch = int(num(a.get("channels", 2), 1, 2))
    return [f"Export2: Filename={q(p)} NumChannels={ch}"]


TOOLS = {
    "audacity_import_file": ("Open/import an audio file into Audacity (as a new track).",
                             {"path": {"type": "string", "description": "absolute file path"}}, ["path"],
                             _b_import, lambda a: f"Import {Path(str(a.get('path', ''))).name}"),
    "audacity_select_all": ("Select the whole project (all tracks, full length). Usually the first step before an effect.",
                            {}, [], _b_select_all, lambda a: "Select all"),
    "audacity_select_range": ("Select a time range on all tracks.",
                              {"start": {"type": "number", "description": "start, seconds"},
                               "end": {"type": "number", "description": "end, seconds"}}, ["start", "end"],
                              _b_select, lambda a: f"Select {a.get('start')}–{a.get('end')} s"),
    "audacity_normalize": ("Peak normalization (applies to the selection).",
                           {"peak_db": {"type": "number", "description": "target peak in dBFS, e.g. -1"},
                            "remove_dc": {"type": "boolean"}}, [], _b_normalize,
                           lambda a: f"Normalize peak to {a.get('peak_db', -1)} dBFS"),
    "audacity_loudness_normalize": ("Loudness normalization to LUFS (applies to the selection). -14 streaming, -16 podcast, -23 broadcast.",
                                    {"lufs": {"type": "number", "description": "target loudness, LUFS"}}, [],
                                    _b_loudnorm, lambda a: f"Loudness to {a.get('lufs', -14)} LUFS"),
    "audacity_amplify": ("Amplify or attenuate by a number of dB (no clipping).",
                         {"gain_db": {"type": "number", "description": "gain in dB (negative attenuates)"}},
                         ["gain_db"], _b_amplify, lambda a: f"Amplify {a.get('gain_db')} dB"),
    "audacity_compressor": ("Dynamic range compressor (applies to the selection).",
                            {"threshold_db": {"type": "number", "description": "threshold, dB"},
                             "ratio": {"type": "number", "description": "compression ratio, e.g. 3"},
                             "attack_ms": {"type": "number"}, "release_ms": {"type": "number"},
                             "makeup_db": {"type": "number", "description": "make-up gain, dB"}}, [],
                            _b_compressor, lambda a: f"Compressor {a.get('ratio', 2.5)}:1, threshold {a.get('threshold_db', -18)} dB"),
    "audacity_limiter": ("Peak limiter (applies to the selection): output ceiling, e.g. -1 dB.",
                         {"threshold_db": {"type": "number"}, "ceiling_db": {"type": "number"}}, [],
                         _b_limiter, lambda a: f"Limiter, ceiling {a.get('ceiling_db', -1)} dB"),
    "audacity_eq_curve": ("Filter Curve EQ from frequency/gain points (applies to the selection).",
                          {"points": {"type": "array", "description": "curve points",
                                      "items": {"type": "object", "properties": {
                                          "hz": {"type": "number"}, "db": {"type": "number"}}}}},
                          ["points"], _b_eq, lambda a: f"EQ curve ({len(a.get('points') or [])} points)"),
    "audacity_bass_treble": ("Bass and treble shelving EQ plus overall gain.",
                             {"bass_db": {"type": "number"}, "treble_db": {"type": "number"}, "gain_db": {"type": "number"}},
                             [], _b_bass_treble, lambda a: f"Bass {a.get('bass_db', 0)} dB, treble {a.get('treble_db', 0)} dB"),
    "audacity_high_pass": ("High-pass filter (removes rumble and low end).",
                           {"frequency_hz": {"type": "number"}, "rolloff_db": {"type": "number", "description": "6/12/24/36/48 dB/oct"}},
                           ["frequency_hz"], _b_highpass, lambda a: f"High-pass {a.get('frequency_hz')} Hz"),
    "audacity_low_pass": ("Low-pass filter (removes hiss and top end).",
                          {"frequency_hz": {"type": "number"}, "rolloff_db": {"type": "number"}},
                          ["frequency_hz"], _b_lowpass, lambda a: f"Low-pass {a.get('frequency_hz')} Hz"),
    "audacity_fade_in": ("Fade in at the start of the project.",
                         {"seconds": {"type": "number"}}, ["seconds"], _b_fade_in,
                         lambda a: f"Fade in {a.get('seconds')} s"),
    "audacity_fade_out": ("Fade out at the end of the project.",
                          {"seconds": {"type": "number"}}, ["seconds"], _b_fade_out,
                          lambda a: f"Fade out {a.get('seconds')} s"),
    "audacity_truncate_silence": ("Truncate silent pauses in the selection.",
                                  {"threshold_db": {"type": "number"}, "min_silence_s": {"type": "number"},
                                   "keep_s": {"type": "number"}}, [], _b_truncate,
                                  lambda a: f"Truncate silence below {a.get('threshold_db', -40)} dB"),
    "audacity_export": ("Export the project to a file (format by extension: .wav .flac .mp3 .ogg).",
                        {"path": {"type": "string"}, "channels": {"type": "integer"}}, ["path"], _b_export,
                        lambda a: f"Export to {Path(str(a.get('path', ''))).name}"),
}


def ollama_tools():
    out = []
    for name, (desc, props, req, _b, _l) in TOOLS.items():
        out.append({"type": "function", "function": {
            "name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}})
    return out


def normalize_step(name, args):
    """Turn a tool call into a plan step, or return None if it is not whitelisted."""
    name = (name or "").strip()
    if not name.startswith("audacity_") and ("audacity_" + name) in TOOLS:
        name = "audacity_" + name
    if name not in TOOLS:
        return None
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {}
    args = args if isinstance(args, dict) else {}
    try:
        label = TOOLS[name][4](args)
    except Exception:
        label = name
    try:
        cmds = TOOLS[name][3](args)
        err = ""
    except BridgeError as e:
        cmds, err = [], str(e)
    return {"tool": name, "args": args, "label": label, "commands": cmds,
            "state": "error" if err else "pending", "result": err}


# ------------------------------------------------------------------ pipe
class AudacityPipe:
    """Persistent connection to the mod-script-pipe pipes. Thread-safe."""

    def __init__(self):
        self.lock = threading.RLock()
        self.wfd = None
        self.rfd = None
        self.buf = b""

    @staticmethod
    def pipes_exist():
        return os.path.exists(TO_PIPE) and os.path.exists(FROM_PIPE)

    @property
    def connected(self):
        return self.wfd is not None

    def connect(self):
        with self.lock:
            if self.wfd is not None:
                return True
            if not self.pipes_exist():
                return False
            # Audacity opens .from for writing first (waits for a reader), then .to for reading
            try:
                r = os.open(FROM_PIPE, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                return False
            w = None
            deadline = time.time() + 2.0
            while w is None:
                try:
                    w = os.open(TO_PIPE, os.O_WRONLY | os.O_NONBLOCK)
                except OSError as e:
                    if e.errno not in (errno.ENXIO, errno.ENOENT) or time.time() > deadline:
                        os.close(r)
                        return False
                    time.sleep(0.05)
            os.set_blocking(w, True)
            try:   # race guard: Audacity recreates the pipes after a client disconnects
                ok = (os.fstat(r).st_ino == os.stat(FROM_PIPE).st_ino and
                      os.fstat(w).st_ino == os.stat(TO_PIPE).st_ino)
            except OSError:
                ok = False
            if not ok:
                os.close(w)
                os.close(r)
                return False
            self.wfd, self.rfd, self.buf = w, r, b""
            return True

    def close(self):
        with self.lock:
            for fd in (self.wfd, self.rfd):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            self.wfd = self.rfd = None
            self.buf = b""

    def alive(self):
        """Liveness check without sending commands: if Audacity exited, the read pipe hits EOF."""
        with self.lock:
            if self.wfd is None:
                return self.connect()
            if not self.pipes_exist():
                self.close()
                return False
            try:
                r, _, _ = select.select([self.rfd], [], [], 0)
                if r:
                    chunk = os.read(self.rfd, 65536)
                    if chunk == b"" and self._writer_gone():
                        self.close()
                        return False
                    self.buf += chunk
            except OSError:
                self.close()
                return False
            return True

    def _writer_gone(self):
        # empty read = no writer; make sure Audacity really stopped accepting commands
        try:
            w = os.open(TO_PIPE, os.O_WRONLY | os.O_NONBLOCK)
            os.close(w)
            return False
        except OSError:
            return True

    def command(self, cmd, timeout=60.0):
        """Send one command and return (ok, reply text)."""
        with self.lock:
            if not self.connect():
                raise BridgeError("Audacity is not connected: start Audacity 3 with mod-script-pipe enabled")
            try:
                os.write(self.wfd, (cmd.strip() + "\n").encode())
            except OSError as e:
                self.close()
                raise BridgeError(f"Audacity pipe closed ({e.strerror})")
            deadline = time.time() + timeout
            idle_eofs = 0
            while True:
                if b"BatchCommand finished:" in self.buf:
                    head, _, tail = self.buf.partition(b"BatchCommand finished:")
                    if b"\n\n" in tail or tail.endswith(b"\n") and len(tail.split(b"\n")) > 2:
                        status, _, rest = tail.partition(b"\n")
                        self.buf = rest.lstrip(b"\n")
                        text = head.decode(errors="replace").strip()
                        st = status.decode(errors="replace").strip()
                        return st.startswith("OK"), (text + ("\n" if text else "") + "BatchCommand finished: " + st).strip()
                left = deadline - time.time()
                if left <= 0:
                    # Drop any partial reply so the next command is not desynchronised.
                    self.buf = b""
                    raise BridgeError(f"no reply from Audacity in {int(timeout)} s (a dialog may be open)")
                r, _, _ = select.select([self.rfd], [], [], min(left, 0.5))
                if r:
                    chunk = os.read(self.rfd, 65536)
                    if chunk == b"":
                        idle_eofs += 1
                        if idle_eofs > 20 and self._writer_gone():
                            self.close()
                            raise BridgeError("Audacity exited while running the command")
                        time.sleep(0.05)
                        continue
                    self.buf += chunk


# ------------------------------------------------------------------ process / pipes / launch
def audacity3_running():
    """True if an Audacity 3.x (scripting) process is running, not Debian Audacity 4."""
    return bool(audacity3_pids())


def audacity3_pids():
    pids = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return pids
    for proc in entries:
        if not proc.name.isdigit():
            continue
        try:
            exe = os.readlink(str(proc / "exe"))
        except OSError:
            exe = ""
        try:
            cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            cmd = ""
        blob = exe + " " + cmd
        if "/usr/bin/audacity" in exe and "/opt/audacity3" not in blob and "audacity3" not in blob:
            continue
        if any(s in blob for s in ("/opt/audacity3/", "audacity3", "/usr/local/bin/audacity3")):
            pids.append(int(proc.name))
    return pids


def clean_stale_pipes():
    """Unlink leftover FIFOs only when no Audacity 3 process is running."""
    if audacity3_running():
        return False
    removed = False
    for path in (TO_PIPE, FROM_PIPE):
        if os.path.exists(path):
            try:
                os.unlink(path)
                removed = True
            except OSError:
                pass
    return removed


def wait_for_pipes(timeout=30.0, pipe=None):
    """Wait until the scripting pipes accept a connection."""
    client = pipe or AudacityPipe()
    deadline = time.time() + timeout
    while time.time() < deadline:
        if client.connect() or client.alive():
            return True
        time.sleep(0.2)
    return bool(client.connect())


def find_audacity():
    """Return the Audacity 3.x launcher (scripting build), never Debian Audacity 4."""
    env = os.environ.get("OLLAMA_KDE_AUDACITY3") or os.environ.get("OLLAMA_KDE_AUDACITY")
    candidates = ([env] if env else []) + [
        "/usr/local/bin/audacity3", "audacity3", "/opt/audacity3/AppRun",
    ]
    seen = set()
    for cand in candidates:
        if not cand or cand in seen:
            continue
        seen.add(cand)
        if os.path.isabs(cand) and os.path.isfile(cand) and os.access(cand, os.X_OK):
            exe = cand
        else:
            exe = shutil.which(cand)
        if not exe:
            continue
        resolved = str(Path(exe).resolve())
        if resolved == "/usr/bin/audacity" or resolved.endswith("/usr/bin/audacity"):
            continue
        return exe
    return None


def system_audacity_major():
    try:
        out = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "audacity"], capture_output=True,
                             text=True, timeout=5).stdout
        return int(out.split(":")[-1].split(".")[0]) if out else None
    except Exception:
        return None

def script_pipe_enabled():
    try:
        s = CFG.read_text(errors="replace")
    except Exception:
        return None
    import re
    m = re.search(r"^\[Module\]\n((?:(?!\[).*\n?)*)", s, re.M)
    if not m:
        return False
    v = re.search(r"^mod-script-pipe=(\d)", m.group(1), re.M)
    return bool(v and v.group(1) == "1")


def launch_audacity(wait=30.0, pipe=None):
    """Start Audacity 3 if needed, clean stale FIFOs first, and optionally wait for the pipe.

    Returns (exe, started) where started is True if this call created a new process.
    """
    exe = find_audacity()
    if not exe:
        raise BridgeError("Audacity 3 not found (expected /usr/local/bin/audacity3)")
    started = False
    if not audacity3_running():
        clean_stale_pipes()
        env = os.environ.copy()
        if not env.get("DISPLAY") and os.path.exists("/tmp/.X11-unix/X0"):
            env["DISPLAY"] = ":0"
        subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        started = True
    if wait:
        if not wait_for_pipes(wait, pipe):
            raise BridgeError("Audacity 3 started but mod-script-pipe did not come up; "
                              "enable it under Edit > Preferences > Modules")
    return exe, started


def plan_summary(plan):
    lines = []
    for i, st in enumerate(plan.get("steps", []), 1):
        mark = {"ok": "✓", "error": "✗", "skipped": "–"}.get(st.get("state"), "•")
        res = f" → {st['result'][:120]}" if st.get("state") in ("ok", "error") and st.get("result") else ""
        lines.append(f"{i}. {mark} {st.get('label') or st.get('tool')}{res}")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    p = AudacityPipe()
    print("pipes exist:", p.pipes_exist(), "connect:", p.connect())
    for c in (sys.argv[1:] or ["Help: Command=Help"]):
        ok, txt = p.command(c)
        print(f">>> {c}\nok={ok}\n{txt[:2000]}\n")
