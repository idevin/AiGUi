"""Local project index for AiGUi: tree-sitter symbols, SQLite graph, hybrid search, read-only tools.

Everything is local. The index database lives in ~/AIGUI/data/index/<sha256(root)[:16]>.sqlite.
Optional pieces degrade gracefully: without tree-sitter the chunker falls back to line windows,
without sqlite-vec or an Ollama embedding model search uses SQLite FTS5 only.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import re
import sqlite3
import struct
import sys
import threading
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _cand in (HERE / "vendor", HERE.parent / "vendor"):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

try:
    import pathspec  # system package python3-pathspec / pathspec
except Exception:  # pragma: no cover
    pathspec = None

OLLAMA = os.environ.get("OLLAMA_CHAT_URL", "http://127.0.0.1:11434").rstrip("/")

SKIP_DIRS = {
    "node_modules", ".venv", "venv", "env", "build", "dist", "target", "__pycache__",
    ".git", ".hg", ".svn", ".idea", ".vscode", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".tox", ".cache", ".next", ".nuxt", "coverage", "build-deb", "vendor", "site-packages",
    ".gradle", "Pods", ".terraform",
}
MAX_FILE_BYTES = 1_500_000
WINDOW_LINES = 60
WINDOW_OVERLAP = 10
MAX_CHUNK_LINES = 120
REPO_MAP_CHARS = 2800          # ~700 tokens, leaves room in a 4k context
TOOL_OUTPUT_CHARS = 12000
EMBED_BATCH = 16

LANG_BY_EXT = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "tsx",
    ".qml": "javascript",  # QML: JS grammar fallback
    ".php": "php",
    ".go": "go",
    ".rs": "rust",
    ".c": "c", ".h": "c",
    ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp",
    ".java": "java",
    ".sh": "bash", ".bash": "bash", ".zsh": "bash",
    ".md": "markdown", ".markdown": "markdown",
}
GRAMMAR_MODULES = {
    "python": ("tree_sitter_python", "language"),
    "javascript": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "php": ("tree_sitter_php", "language_php"),
    "go": ("tree_sitter_go", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "c": ("tree_sitter_c", "language"),
    "cpp": ("tree_sitter_cpp", "language"),
    "java": ("tree_sitter_java", "language"),
    "bash": ("tree_sitter_bash", "language"),
}
TEXT_EXTS = set(LANG_BY_EXT) | {
    ".txt", ".rst", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".xml", ".html", ".htm", ".css", ".scss", ".sql", ".csv", ".tsv", ".lua", ".rb", ".kt",
    ".swift", ".cs", ".vue", ".svelte", ".cmake", ".mk", ".gradle", ".properties", ".env.example",
}
TEXT_NAMES = {"makefile", "dockerfile", "readme", "license", "cmakelists.txt", "gemfile", "rakefile"}

IMPORT_RE = re.compile(
    r"^\s*(?:import\s+[\w.]+|from\s+[\w.]+\s+import\s+.+|#include\s*[<\"][^\">]+[\">]"
    r"|use\s+[\w:]+|require(?:_relative)?\s*\(?\s*['\"][^'\"]+['\"]"
    r"|import\s+.*\s+from\s+['\"][^'\"]+['\"]|import\s+['\"][^'\"]+['\"])",
    re.M,
)
MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def index_dir(data_dir: Path) -> Path:
    d = Path(data_dir) / "index"
    d.mkdir(parents=True, exist_ok=True)
    return d


def index_path_for(root, data_dir) -> Path:
    rp = str(Path(root).resolve())
    h = hashlib.sha256(rp.encode("utf-8")).hexdigest()[:16]
    return index_dir(data_dir) / f"{h}.sqlite"


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def looks_binary(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return b"\x00" in f.read(8192)
    except OSError:
        return True


def lang_of(path: Path):
    ext = path.suffix.lower()
    if ext in LANG_BY_EXT:
        return LANG_BY_EXT[ext]
    if ext in TEXT_EXTS or path.name.lower() in TEXT_NAMES:
        return "text"
    return None


# ---------------------------------------------------------------- tree-sitter
_LANG_CACHE = {}


def _load_grammar(lang):
    if lang in _LANG_CACHE:
        return _LANG_CACHE[lang]
    res = None
    spec = GRAMMAR_MODULES.get(lang)
    if spec:
        try:
            ts = importlib.import_module("tree_sitter")
            mod = importlib.import_module(spec[0])
            language = ts.Language(getattr(mod, spec[1])())
            parser = ts.Parser(language)
            tags = getattr(mod, "TAGS_QUERY", None)
            query = None
            if tags:
                try:
                    query = ts.Query(language, tags)
                except Exception:
                    query = None
            res = (ts, language, parser, query)
        except Exception:
            res = None
    _LANG_CACHE[lang] = res
    return res


def tree_sitter_available() -> bool:
    return _load_grammar("python") is not None


def _captures(ts, query, root):
    try:
        cur = ts.QueryCursor(query)
        return cur.captures(root)
    except Exception:
        return {}


def extract_symbols(text: str, lang: str):
    """Return (symbols, calls, parser_used).

    symbols: [{name, kind, start, end}] 1-based inclusive lines
    calls:   [{name, line}]
    """
    lines = text.splitlines()
    symbols, calls = [], []
    if lang == "markdown":
        heads = []
        for i, ln in enumerate(lines, 1):
            m = MD_HEADING.match(ln)
            if m:
                heads.append((i, m.group(2).strip(), len(m.group(1))))
        for j, (ln_no, title, level) in enumerate(heads):
            end = len(lines)
            for ln2, _t, lvl2 in heads[j + 1:]:
                if lvl2 <= level:
                    end = ln2 - 1
                    break
            symbols.append({"name": title, "kind": "section", "start": ln_no, "end": max(ln_no, end)})
        return symbols, calls, False

    g = _load_grammar(lang)
    if g is None or g[3] is None:
        if lang == "bash":
            for i, ln in enumerate(lines, 1):
                m = re.match(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{", ln)
                if m:
                    symbols.append({"name": m.group(1), "kind": "function", "start": i, "end": i})
            _fill_ends(symbols, len(lines))
        return symbols, calls, False
    ts, _language, parser, query = g
    src = text.encode("utf-8", errors="replace")
    try:
        tree = parser.parse(src)
    except Exception:
        return symbols, calls, False
    caps = _captures(ts, query, tree.root_node)
    # definitions: a capture "definition.X" marks the node; its name is in a sibling "@name" capture
    defs = []
    for cap, nodes in caps.items():
        if cap.startswith("definition."):
            kind = cap.split(".", 1)[1]
            for n in nodes:
                defs.append((n, kind))
    name_nodes = {}
    for cap, nodes in caps.items():
        if cap == "name":
            for n in nodes:
                name_nodes[(n.start_byte, n.end_byte)] = n
    for node, kind in defs:
        name = None
        try:
            nn = node.child_by_field_name("name")
        except Exception:
            nn = None
        if nn is not None:
            name = src[nn.start_byte:nn.end_byte].decode("utf-8", "replace")
        else:
            for (sb, eb), n in name_nodes.items():
                if node.start_byte <= sb and eb <= node.end_byte:
                    name = src[sb:eb].decode("utf-8", "replace")
                    break
        if not name:
            continue
        name = name.strip()
        # Module-level assignment tags are noisy (locals like "get", "resolve"): keep only constants.
        if kind == "constant" and not (name.isupper() or (len(name) > 3 and name.replace("_", "").isupper())):
            continue
        symbols.append({"name": name, "kind": kind,
                        "start": node.start_point[0] + 1, "end": node.end_point[0] + 1})
    for cap, nodes in caps.items():
        if cap.startswith("reference."):
            for n in nodes:
                nm = None
                try:
                    f = n.child_by_field_name("function")
                except Exception:
                    f = None
                target = f if f is not None else n
                # pick identifier text: last identifier-like token
                txt = src[target.start_byte:target.end_byte].decode("utf-8", "replace")
                m = re.findall(r"[A-Za-z_][\w]*", txt)
                if m:
                    nm = m[-1] if ("." in txt or "::" in txt or "->" in txt) else m[0]
                if nm:
                    calls.append({"name": nm, "line": n.start_point[0] + 1})
    # dedupe and sort
    seen = set()
    uniq = []
    for s in sorted(symbols, key=lambda s: (s["start"], s["end"])):
        key = (s["name"], s["kind"], s["start"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(s)
    return uniq, calls, True


def _fill_ends(symbols, total):
    symbols.sort(key=lambda s: s["start"])
    for i, s in enumerate(symbols):
        if s["end"] <= s["start"]:
            s["end"] = (symbols[i + 1]["start"] - 1) if i + 1 < len(symbols) else total


def extract_imports(text: str):
    out = []
    for m in IMPORT_RE.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        out.append((m.group(0).strip()[:200], line))
    return out


def make_chunks(lines, symbols):
    """Chunk by top-level/symbol ranges; fallback to overlapping line windows."""
    total = len(lines)
    chunks = []
    if not symbols:
        return _windows(1, total)
    # use symbols that are not fully contained in an earlier larger symbol? keep all but
    # prefer outer symbols: drop symbols contained in another symbol to avoid duplicates
    outer = []
    for s in sorted(symbols, key=lambda s: (s["start"], -s["end"])):
        if outer and s["start"] >= outer[-1]["start"] and s["end"] <= outer[-1]["end"]:
            continue
        outer.append(s)
    cursor = 1
    for s in outer:
        if s["start"] > cursor:
            chunks.extend(_windows(cursor, s["start"] - 1))
        start, end = s["start"], min(s["end"], total)
        if end - start + 1 > MAX_CHUNK_LINES:
            chunks.extend(_windows(start, end))
        else:
            chunks.append((start, end, s))
        cursor = max(cursor, end + 1)
    if cursor <= total:
        chunks.extend(_windows(cursor, total))
    return chunks


def _windows(start, end):
    out = []
    if end < start:
        return out
    i = start
    step = max(1, WINDOW_LINES - WINDOW_OVERLAP)
    while i <= end:
        j = min(end, i + WINDOW_LINES - 1)
        out.append((i, j, None))
        if j >= end:
            break
        i += step
    return out


# ---------------------------------------------------------------- file walking
class IgnoreRules:
    def __init__(self, root: Path):
        self.root = root
        self.specs = []  # (base_dir, spec)
        self._load(root)

    def _load(self, d: Path):
        gi = d / ".gitignore"
        if pathspec is None or not gi.is_file():
            return
        try:
            lines = gi.read_text(encoding="utf-8", errors="replace").splitlines()
            self.specs.append((d, pathspec.PathSpec.from_lines("gitignore", lines)))
        except Exception:
            pass

    def ignored(self, p: Path, is_dir: bool) -> bool:
        for base, spec in self.specs:
            try:
                rel = p.relative_to(base)
            except ValueError:
                continue
            s = rel.as_posix() + ("/" if is_dir else "")
            if spec.match_file(s):
                return True
        return False


def iter_project_files(root):
    root = Path(root).resolve()
    rules = IgnoreRules(root)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        d = Path(dirpath)
        keep = []
        for name in sorted(dirnames):
            if name.startswith(".") or name in SKIP_DIRS:
                continue
            sub = d / name
            if sub.is_symlink() or rules.ignored(sub, True):
                continue
            rules._load(sub)
            keep.append(name)
        dirnames[:] = keep
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            p = d / fn
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                if rules.ignored(p, False):
                    continue
                size = p.stat().st_size
            except OSError:
                continue
            if size > MAX_FILE_BYTES:
                continue
            lang = lang_of(p)
            if lang is None or looks_binary(p):
                continue
            yield p, p.relative_to(root).as_posix(), lang


# ---------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY, rel TEXT UNIQUE NOT NULL, sha TEXT, size INTEGER, lang TEXT, mtime REAL);
CREATE TABLE IF NOT EXISTS symbols (
  id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, name TEXT NOT NULL, kind TEXT,
  start_line INTEGER, end_line INTEGER);
CREATE INDEX IF NOT EXISTS symbols_name ON symbols(name);
CREATE TABLE IF NOT EXISTS edges (
  id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, src_symbol INTEGER, dst_name TEXT NOT NULL,
  kind TEXT NOT NULL, line INTEGER);
CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst_name);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, symbol TEXT, start_line INTEGER, end_line INTEGER,
  text TEXT NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, symbol, rel, tokenize='unicode61');
"""


class ProjectIndex:
    def __init__(self, root, data_dir, embed_model: str = ""):
        self.root = Path(root).resolve()
        self.db_path = index_path_for(self.root, data_dir)
        self.embed_model = embed_model or ""
        self.vec_ok = False
        self.embed_dim = 0
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self.db = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self._init_vec()
        self.set_meta("root", str(self.root))

    # ---- meta
    def set_meta(self, k, v):
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (k, str(v)))
            self.db.commit()

    def get_meta(self, k, default=""):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
        return row[0] if row else default

    def _init_vec(self):
        try:
            import sqlite_vec
            self.db.enable_load_extension(True)
            sqlite_vec.load(self.db)
            self.db.enable_load_extension(False)
            self.vec_ok = True
        except Exception:
            self.vec_ok = False
        dim = self.get_meta("embed_dim")
        if dim:
            self.embed_dim = int(dim)

    def _ensure_vec_table(self, dim):
        if not self.vec_ok:
            return False
        if self.embed_dim and self.embed_dim != dim:
            self.db.execute("DROP TABLE IF EXISTS chunks_vec")
            self.embed_dim = 0
        if not self.embed_dim:
            self.db.execute(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(chunk_id INTEGER PRIMARY KEY, embedding float[{int(dim)}])")
            self.embed_dim = dim
            self.set_meta("embed_dim", dim)
        return True

    def close(self):
        self._cancel.set()
        try:
            self.db.close()
        except Exception:
            pass

    # ---- indexing
    def cancel(self):
        self._cancel.set()

    def index(self, progress=None, embed=True):
        """Full incremental index. progress(done, total, stage). Returns stats dict."""
        self._cancel.clear()
        t0 = time.time()
        files = list(iter_project_files(self.root))
        total = len(files)
        known = {rel: (fid, sha) for fid, rel, sha in
                 self.db.execute("SELECT id, rel, sha FROM files").fetchall()}
        seen = set()
        changed = []
        parsers = set()
        for i, (p, rel, lang) in enumerate(files, 1):
            if self._cancel.is_set():
                break
            seen.add(rel)
            try:
                sha = file_sha(p)
            except OSError:
                continue
            if rel in known and known[rel][1] == sha:
                if progress and (i % 25 == 0 or i == total):
                    progress(i, total, "Scanning")
                continue
            used = self._index_file(p, rel, lang, sha)
            if used:
                parsers.add(lang)
            changed.append(rel)
            if progress:
                progress(i, total, "Indexing")
        # removed files
        removed = [rel for rel in known if rel not in seen]
        for rel in removed:
            self._delete_file(known[rel][0])
        self.db.commit()
        embedded = 0
        if embed and self.embed_model:
            embedded = self.embed_missing(progress)
        self.set_meta("indexed_at", time.time())
        self.set_meta("parser", "tree-sitter" if tree_sitter_available() else "regex")
        n_files = self.db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        n_symbols = self.db.execute("SELECT COUNT(*) FROM symbols").fetchone()[0]
        n_chunks = self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        n_vec = 0
        if self.vec_ok and self.embed_dim:
            try:
                n_vec = self.db.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0]
            except Exception:
                n_vec = 0
        return {"files": n_files, "symbols": n_symbols, "chunks": n_chunks, "changed": len(changed),
                "removed": len(removed), "embedded": embedded, "embeddedVectors": n_vec,
                "searchMode": self.search_mode(),
                "embedModel": self.embed_model,
                "elapsed_s": round(time.time() - t0, 2),
                "cancelled": self._cancel.is_set(), "vec": self.vec_ok}

    def reindex_path(self, path):
        p = Path(path)
        try:
            rel = p.resolve().relative_to(self.root).as_posix()
        except Exception:
            return False
        with self._lock:
            row = self.db.execute("SELECT id, sha FROM files WHERE rel=?", (rel,)).fetchone()
            if not p.exists():
                if row:
                    self._delete_file(row[0])
                    self.db.commit()
                return True
            lang = lang_of(p)
            if lang is None or looks_binary(p):
                return False
            sha = file_sha(p)
            if row and row[1] == sha:
                return False
            self._index_file(p, rel, lang, sha)
            self.db.commit()
        return True

    def _delete_file(self, fid):
        ids = [r[0] for r in self.db.execute("SELECT id FROM chunks WHERE file_id=?", (fid,))]
        self.db.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE file_id=?)", (fid,))
        if self.vec_ok and self.embed_dim and ids:
            q = ",".join("?" * len(ids))
            try:
                self.db.execute(f"DELETE FROM chunks_vec WHERE chunk_id IN ({q})", ids)
            except Exception:
                pass
        self.db.execute("DELETE FROM chunks WHERE file_id=?", (fid,))
        self.db.execute("DELETE FROM symbols WHERE file_id=?", (fid,))
        self.db.execute("DELETE FROM edges WHERE file_id=?", (fid,))
        self.db.execute("DELETE FROM files WHERE id=?", (fid,))

    def _index_file(self, p: Path, rel: str, lang: str, sha: str) -> bool:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            st = p.stat()
        except OSError:
            return False
        with self._lock:
            row = self.db.execute("SELECT id FROM files WHERE rel=?", (rel,)).fetchone()
            if row:
                self._delete_file(row[0])
            cur = self.db.execute("INSERT INTO files(rel, sha, size, lang, mtime) VALUES (?,?,?,?,?)",
                                  (rel, sha, st.st_size, lang, st.st_mtime))
            fid = cur.lastrowid
            symbols, calls, used = extract_symbols(text, lang)
            sym_ids = []
            for s in symbols:
                c = self.db.execute(
                    "INSERT INTO symbols(file_id, name, kind, start_line, end_line) VALUES (?,?,?,?,?)",
                    (fid, s["name"], s["kind"], s["start"], s["end"]))
                sym_ids.append((c.lastrowid, s))
                self.db.execute("INSERT INTO edges(file_id, src_symbol, dst_name, kind, line) VALUES (?,?,?,?,?)",
                                (fid, c.lastrowid, rel, "defines", s["start"]))
            for imp, line in extract_imports(text):
                self.db.execute("INSERT INTO edges(file_id, src_symbol, dst_name, kind, line) VALUES (?,?,?,?,?)",
                                (fid, None, imp, "imports", line))
            for call in calls:
                src_sym = None
                best = None
                for sid, s in sym_ids:
                    if s["start"] <= call["line"] <= s["end"]:
                        if best is None or (s["end"] - s["start"]) < (best[1]["end"] - best[1]["start"]):
                            best = (sid, s)
                if best:
                    src_sym = best[0]
                self.db.execute("INSERT INTO edges(file_id, src_symbol, dst_name, kind, line) VALUES (?,?,?,?,?)",
                                (fid, src_sym, call["name"], "calls", call["line"]))
            lines = text.splitlines()
            for start, end, sym in make_chunks(lines, symbols):
                body = "\n".join(lines[start - 1:end])
                if not body.strip():
                    continue
                name = sym["name"] if sym else ""
                c = self.db.execute(
                    "INSERT INTO chunks(file_id, symbol, start_line, end_line, text) VALUES (?,?,?,?,?)",
                    (fid, name, start, end, body))
                self.db.execute("INSERT INTO chunks_fts(rowid, text, symbol, rel) VALUES (?,?,?,?)",
                                (c.lastrowid, body, name, rel))
        return used

    # ---- embeddings
    def embed_texts(self, texts, keep_alive="30s"):
        # Short keep-alive so the embedding model leaves VRAM for the chat model.
        body = json.dumps({"model": self.embed_model, "input": texts, "keep_alive": keep_alive}).encode()
        req = urllib.request.Request(OLLAMA + "/api/embed", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read().decode())
        embs = data.get("embeddings")
        if not embs or len(embs) != len(texts):
            raise RuntimeError("unexpected embedding response")
        return embs

    def embed_missing(self, progress=None) -> int:
        if not (self.vec_ok and self.embed_model):
            return 0
        self._sync_embed_model_meta()
        if self.embed_dim:
            try:
                have = {r[0] for r in self.db.execute("SELECT chunk_id FROM chunks_vec")}
            except Exception:
                have = set()
        else:
            have = set()
        rows = self.db.execute("SELECT id, text FROM chunks").fetchall()
        todo = [(i, t) for i, t in rows if i not in have]
        done = 0
        for k in range(0, len(todo), EMBED_BATCH):
            if self._cancel.is_set():
                break
            batch = todo[k:k + EMBED_BATCH]
            try:
                embs = self.embed_texts([t[:6000] for _i, t in batch])
            except Exception:
                return done  # embedding model unavailable -> FTS only
            dim = len(embs[0])
            with self._lock:
                if not self._ensure_vec_table(dim):
                    return done
                for (cid, _t), e in zip(batch, embs):
                    self.db.execute("INSERT OR REPLACE INTO chunks_vec(chunk_id, embedding) VALUES (?, ?)",
                                    (cid, struct.pack(f"{dim}f", *e)))
                self.db.commit()
            done += len(batch)
            if progress:
                progress(min(k + EMBED_BATCH, len(todo)), len(todo), "Embedding")
        if done:
            self.unload_embedding_model()
        return done

    def unload_embedding_model(self):
        """Ask Ollama to drop the embedding model from memory (keep_alive 0)."""
        if not self.embed_model:
            return
        try:
            body = json.dumps({"model": self.embed_model, "keep_alive": 0}).encode()
            req = urllib.request.Request(OLLAMA + "/api/generate", data=body,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
        except Exception:
            pass

    # ---- search
    @staticmethod
    def _fts_query(q: str) -> str:
        toks = re.findall(r"[\w]+", q)
        if not toks:
            return '""'
        return " OR ".join(f'"{t}"' for t in toks[:12])

    def fts_search(self, query, limit=20):
        try:
            rows = self.db.execute(
                "SELECT rowid, bm25(chunks_fts) AS s FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY s LIMIT ?",
                (self._fts_query(query), limit)).fetchall()
        except sqlite3.Error:
            return []
        return [r[0] for r in rows]

    def vec_search(self, query, limit=20):
        if not (self.vec_ok and self.embed_model and self.embed_dim):
            return []
        try:
            emb = self.embed_texts([query])[0]
            if len(emb) != self.embed_dim:
                return []
            rows = self.db.execute(
                "SELECT chunk_id, distance FROM chunks_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                (struct.pack(f"{self.embed_dim}f", *emb), limit)).fetchall()
            return [r[0] for r in rows]
        except Exception:
            return []

    def hybrid_ready(self) -> bool:
        """True when vectors exist for the currently selected embedding model."""
        if not (self.vec_ok and self.embed_model and self.embed_dim):
            return False
        stored = self.get_meta("embed_model")
        if stored and stored != self.embed_model:
            return False
        try:
            n = self.db.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0]
        except Exception:
            return False
        return n > 0

    def search_mode(self) -> str:
        return "hybrid" if self.hybrid_ready() else "text-only"

    def _sync_embed_model_meta(self):
        """Drop stored vectors if the embedding model changed, so they are rebuilt."""
        if not self.embed_model:
            return
        stored = self.get_meta("embed_model")
        if stored and stored != self.embed_model:
            with self._lock:
                try:
                    self.db.execute("DROP TABLE IF EXISTS chunks_vec")
                except Exception:
                    pass
                self.embed_dim = 0
                self.db.execute("DELETE FROM meta WHERE key='embed_dim'")
                self.db.commit()
        if stored != self.embed_model:
            self.set_meta("embed_model", self.embed_model)

    def search(self, query, limit=8):
        fts = self.fts_search(query, 30)
        vec = self.vec_search(query, 30) if self.hybrid_ready() or (self.vec_ok and self.embed_model and self.embed_dim) else []
        scores = dict(reciprocal_rank_fusion([fts, vec], k=60))
        # symbol name boost
        toks = [t.lower() for t in re.findall(r"[A-Za-z_][\w]*", query)]
        ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        out = []
        for cid, sc in ordered:
            row = self.db.execute(
                "SELECT c.id, f.rel, c.symbol, c.start_line, c.end_line, c.text FROM chunks c "
                "JOIN files f ON f.id=c.file_id WHERE c.id=?", (cid,)).fetchone()
            if not row:
                continue
            boost = 0.0
            sym = (row[2] or "").lower()
            if sym and sym in toks:
                boost = 0.05
            out.append({"chunk_id": row[0], "rel": row[1], "symbol": row[2] or "", "start": row[3],
                        "end": row[4], "text": row[5], "score": sc + boost,
                        "via": ("fts+vec" if cid in fts and cid in vec else "fts" if cid in fts else "vec")})
        out.sort(key=lambda d: d["score"], reverse=True)
        return out[:limit]

    # ---- repo map
    def repo_map(self, budget_chars=REPO_MAP_CHARS) -> str:
        syms = self.db.execute(
            "SELECT s.id, s.name, s.kind, s.start_line, f.rel FROM symbols s JOIN files f ON f.id=s.file_id").fetchall()
        if not syms:
            files = [r[0] for r in self.db.execute("SELECT rel FROM files ORDER BY rel LIMIT 200")]
            return "\n".join(files)
        by_name = defaultdict(list)
        info = {}
        for sid, name, kind, line, rel in syms:
            info[sid] = (name, kind, line, rel)
            by_name[name].append(sid)
        edges = []
        for src, dst in self.db.execute(
                "SELECT src_symbol, dst_name FROM edges WHERE kind='calls'").fetchall():
            targets = by_name.get(dst)
            if not targets or len(targets) > 5:
                continue
            for t in targets:
                if src is None:
                    continue
                if src != t:
                    edges.append((src, t))
        nodes = list(info)
        rank = _pagerank(nodes, edges)
        ordered = sorted(nodes, key=lambda n: rank.get(n, 0), reverse=True)
        # group by file, files ordered by best symbol rank
        file_best = {}
        for n in ordered:
            rel = info[n][3]
            file_best.setdefault(rel, rank.get(n, 0))
        files_sorted = sorted(file_best, key=lambda r: file_best[r], reverse=True)
        chosen = set()
        out_lines = []
        used = 0
        for rel in files_sorted:
            block = [f"{rel}:"]
            file_syms = [n for n in ordered if info[n][3] == rel][:25]
            file_syms.sort(key=lambda n: info[n][2])
            for n in file_syms:
                name, kind, line, _ = info[n]
                block.append(f"  {kind} {name} (line {line})")
            text = "\n".join(block)
            if used + len(text) + 1 > budget_chars:
                break
            out_lines.append(text)
            used += len(text) + 1
        return "\n".join(out_lines)

    def stats(self):
        return {
            "files": self.db.execute("SELECT COUNT(*) FROM files").fetchone()[0],
            "symbols": self.db.execute("SELECT COUNT(*) FROM symbols").fetchone()[0],
            "chunks": self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
            "edges": self.db.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
            "vec": self.vec_ok,
            "embed_dim": self.embed_dim,
            "db": str(self.db_path),
        }


def _pagerank(nodes, edges, damping=0.85, iters=30):
    n = len(nodes)
    if n == 0:
        return {}
    rank = {x: 1.0 / n for x in nodes}
    out = defaultdict(list)
    nodeset = set(nodes)
    for a, b in edges:
        if a in nodeset and b in nodeset:
            out[a].append(b)
    for _ in range(iters):
        new = {x: (1 - damping) / n for x in nodes}
        dangling = 0.0
        for a in nodes:
            outs = out.get(a)
            if not outs:
                dangling += rank[a]
            else:
                share = damping * rank[a] / len(outs)
                for b in outs:
                    new[b] += share
        if dangling:
            add = damping * dangling / n
            for x in nodes:
                new[x] += add
        rank = new
    return rank


# ---------------------------------------------------------------- sandbox + tools
def safe_resolve(root, rel) -> Path:
    root = Path(root).resolve()
    rel = (rel or "").strip()
    if rel.startswith("file://"):
        rel = rel[7:]
    p = Path(rel)
    cand = p.resolve() if p.is_absolute() else (root / p).resolve()
    if cand != root and root not in cand.parents:
        raise PermissionError(f"path is outside the project: {rel}")
    # block hidden/.git through traversal names
    parts = cand.relative_to(root).parts if cand != root else ()
    if any(part == ".git" for part in parts):
        return _deny(rel)
    return cand


def _deny(rel):
    raise PermissionError(f"access denied: {rel}")


def _cap(text: str, limit=TOOL_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[output truncated at {limit} characters]"


PROJECT_TOOLS = [
    {"type": "function", "function": {
        "name": "search_code",
        "description": "Hybrid search (full-text + semantic) over the attached project. Returns the most relevant code chunks with file paths and line ranges.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to look for, e.g. 'ComfyUI client' or 'attachFolder'"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a file in the attached project, optionally a line range (1-based, inclusive).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Path relative to the project root"},
            "start_line": {"type": "integer"},
            "end_line": {"type": "integer"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "List files and folders in a directory of the attached project.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Directory relative to the project root ('' for root)"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "find_symbol",
        "description": "Find definitions of functions, classes, methods by name (substring match).",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "callers_of",
        "description": "List places that call a function or method with this name.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "grep",
        "description": "Search the project files for a regular expression and return matching lines.",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"},
            "path": {"type": "string", "description": "Optional subdirectory or file to limit the search"}},
            "required": ["pattern"]}}},
]
PROJECT_TOOL_NAMES = {t["function"]["name"] for t in PROJECT_TOOLS}


class ProjectTools:
    def __init__(self, index: ProjectIndex):
        self.index = index
        self.root = index.root

    def run(self, name, args) -> str:
        args = args or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {"query": args}
        try:
            fn = getattr(self, "t_" + name, None)
            if fn is None or name not in PROJECT_TOOL_NAMES:
                return f"Unknown tool: {name}"
            return _cap(fn(args))
        except PermissionError as e:
            return f"Error: {e}"
        except Exception as e:
            return f"Error: {e.__class__.__name__}: {e}"

    def t_search_code(self, a):
        q = str(a.get("query") or "")
        hits = self.index.search(q, limit=int(a.get("limit") or 6))
        if not hits:
            return "No results."
        out = []
        for h in hits:
            snippet = h["text"]
            if len(snippet) > 1800:
                snippet = snippet[:1800] + "\n…"
            label = f"{h['rel']}:{h['start']}-{h['end']}" + (f" [{h['symbol']}]" if h["symbol"] else "")
            out.append(f"### {label}\n{snippet}")
        return "\n\n".join(out)

    def t_read_file(self, a):
        p = safe_resolve(self.root, str(a.get("path") or ""))
        if not p.is_file():
            return f"Not a file: {a.get('path')}"
        if looks_binary(p):
            return "Binary file, not shown."
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = int(a.get("start_line") or 1)
        end = int(a.get("end_line") or min(len(lines), start + 399))
        start = max(1, start)
        end = min(len(lines), max(start, end))
        body = "\n".join(f"{i:5d}  {lines[i - 1]}" for i in range(start, end + 1))
        rel = p.relative_to(self.root).as_posix()
        return f"{rel} (lines {start}-{end} of {len(lines)}):\n{body}"

    def t_list_dir(self, a):
        p = safe_resolve(self.root, str(a.get("path") or ""))
        if not p.is_dir():
            return f"Not a directory: {a.get('path')}"
        rows = []
        for c in sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
            if c.name.startswith(".") or c.name in SKIP_DIRS:
                continue
            rows.append(("[dir]  " if c.is_dir() else "       ") + c.name)
        rel = p.relative_to(self.root).as_posix() or "."
        return f"{rel}:\n" + "\n".join(rows[:500])

    def t_find_symbol(self, a):
        name = str(a.get("name") or "")
        rows = self.index.db.execute(
            "SELECT s.name, s.kind, f.rel, s.start_line, s.end_line FROM symbols s JOIN files f ON f.id=s.file_id "
            "WHERE s.name LIKE ? ORDER BY (s.name = ?) DESC, f.rel, s.start_line LIMIT 40",
            (f"%{name}%", name)).fetchall()
        if not rows:
            return f"No symbol matching '{name}'."
        return "\n".join(f"{kind} {n} — {rel}:{s}-{e}" for n, kind, rel, s, e in rows)

    def t_callers_of(self, a):
        name = str(a.get("name") or "")
        rows = self.index.db.execute(
            "SELECT f.rel, e.line, s.name FROM edges e JOIN files f ON f.id=e.file_id "
            "LEFT JOIN symbols s ON s.id=e.src_symbol WHERE e.kind='calls' AND e.dst_name=? "
            "ORDER BY f.rel, e.line LIMIT 60", (name,)).fetchall()
        if not rows:
            return f"No callers of '{name}' found in the index."
        return "\n".join(f"{rel}:{line}" + (f" in {src}" if src else "") for rel, line, src in rows)

    def t_grep(self, a):
        pattern = str(a.get("pattern") or "")
        try:
            rx = re.compile(pattern)
        except re.error as e:
            return f"Invalid regex: {e}"
        base = safe_resolve(self.root, str(a.get("path") or ""))
        out = []
        files = []
        if base.is_file():
            files = [(base, base.relative_to(self.root).as_posix(), lang_of(base))]
        else:
            for p, rel, lang in iter_project_files(self.root):
                if base == self.root or base in p.parents:
                    files.append((p, rel, lang))
        for p, rel, _lang in files:
            try:
                for i, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if rx.search(ln):
                        out.append(f"{rel}:{i}: {ln.strip()[:240]}")
                        if len(out) >= 200:
                            return "\n".join(out) + "\n[more matches omitted]"
            except OSError:
                continue
        return "\n".join(out) if out else "No matches."


def ollama_models(timeout=3):
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=timeout) as r:
            data = json.loads(r.read().decode())
        return [m.get("name", "") for m in data.get("models", [])]
    except Exception:
        return []


def pick_embedding_model(preferred=""):
    """Auto prefers qwen3-embedding:0.6b, then other local embedding models."""
    if preferred == "__none__":
        return ""
    names = ollama_models()
    if preferred and preferred in names:
        return preferred
    if preferred and preferred != "Auto":
        base = preferred.split(":")[0]
        for n in names:
            if n.split(":")[0] == base:
                return n
    # Auto
    preferred_order = (
        "qwen3-embedding:0.6b",
        "qwen3-embedding",
        "nomic-embed-text",
        "mxbai-embed-large",
        "all-minilm",
    )
    for cand in preferred_order:
        if cand in names:
            return cand
        for n in names:
            if n.split(":")[0] == cand:
                return n
    return ""


def reciprocal_rank_fusion(rankings, k=60):
    """Merge ranked id lists. rankings: iterable of lists of ids (best first)."""
    scores = defaultdict(float)
    for ranking in rankings:
        for rank, cid in enumerate(ranking):
            scores[cid] += 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)


class ProjectWatcher:
    """Watch an attached project and reindex changed files (debounced), by content hash."""

    def __init__(self, index: "ProjectIndex", on_change=None, debounce=0.8):
        self.index = index
        self.on_change = on_change
        self.debounce = debounce
        self._observer = None
        self._pending = set()
        self._timer = None
        self._lock = threading.Lock()

    def start(self):
        try:
            from watchdog.observers import Observer
            from watchdog.events import FileSystemEventHandler
        except Exception:
            return False
        watcher = self

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):
                if getattr(event, "is_directory", False):
                    return
                watcher._note(getattr(event, "src_path", ""))
                dest = getattr(event, "dest_path", "")
                if dest:
                    watcher._note(dest)

        try:
            obs = Observer()
            obs.daemon = True
            obs.schedule(Handler(), str(self.index.root), recursive=True)
            obs.start()
            self._observer = obs
            return True
        except Exception:
            self._observer = None
            return False

    def _note(self, path):
        if not path:
            return
        with self._lock:
            self._pending.add(path)
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.debounce, self._flush)
            self._timer.daemon = True
            self._timer.start()

    def _flush(self):
        with self._lock:
            paths = list(self._pending)
            self._pending.clear()
            self._timer = None
        changed = 0
        for p in paths:
            try:
                if self.index.reindex_path(p):
                    changed += 1
            except Exception:
                continue
        if changed and self.index.embed_model:
            try:
                self.index.embed_missing()
            except Exception:
                pass
        if changed and self.on_change:
            try:
                self.on_change(changed)
            except Exception:
                pass

    def stop(self):
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        obs = self._observer
        self._observer = None
        if obs is not None:
            try:
                obs.stop()
            except Exception:
                pass
