"""Persistent state of unfinished tasks (DATA/pending_tasks.json + DATA/task_checkpoints/).

Every running task (chat answer, translation, image/video/music generation, audio analysis,
folder indexing, model download) is recorded here when it starts, updated at checkpoints and
removed when it finishes, fails for good, is stopped by the user or its chat is deleted.
On the next start AiGUi reads the file and resumes whatever was left unfinished, e.g. after
quitting, a crash, SIGTERM or a reboot.
"""
import json
import os
import threading
from pathlib import Path

_LOCK = threading.RLock()


def pending_path(data_dir):
    return Path(data_dir) / "pending_tasks.json"


def checkpoint_dir(data_dir):
    return Path(data_dir) / "task_checkpoints"


def _atomic_write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_pending(data_dir):
    """Return the list of saved task records (empty when missing or unreadable)."""
    try:
        data = json.loads(pending_path(data_dir).read_text(encoding="utf-8"))
    except Exception:
        return []
    tasks = data.get("tasks") if isinstance(data, dict) else data
    return [t for t in (tasks or []) if isinstance(t, dict) and t.get("id")]


def save_pending(data_dir, tasks):
    """Atomically write the task list; remove the file when nothing is pending."""
    with _LOCK:
        path = pending_path(data_dir)
        tasks = list(tasks)
        if not tasks:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            return
        _atomic_write(path, {"version": 1, "tasks": tasks})


def checkpoint_path(data_dir, task_id):
    safe = "".join(ch for ch in str(task_id) if ch.isalnum() or ch in "-_")
    return checkpoint_dir(data_dir) / f"{safe}.json"


def save_checkpoint(data_dir, task_id, obj):
    with _LOCK:
        _atomic_write(checkpoint_path(data_dir, task_id), obj)


def load_checkpoint(data_dir, task_id):
    try:
        return json.loads(checkpoint_path(data_dir, task_id).read_text(encoding="utf-8"))
    except Exception:
        return None


def drop_checkpoint(data_dir, task_id):
    with _LOCK:
        try:
            checkpoint_path(data_dir, task_id).unlink()
        except FileNotFoundError:
            pass
