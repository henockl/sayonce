"""The local state folder, .claude/sayonce/local/ (approach section 2).

Per-person and never committed: it ignores itself through its own .gitignore. Holds per-session
state (sessions/<session_id>.json), session-only rules waiting to be claimed (pending/), the
write journal, and the engine's error log (event name and exception type only).
"""
import json
import os
import re
import time

from . import SESSION_RETENTION_DAYS
from . import store

_SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")


def ensure(paths, gate):
    """Create the store folders and the self-ignoring local folder."""
    for folder in (paths.rules, paths.archive, paths.sessions, paths.pending):
        os.makedirs(folder, exist_ok=True)
    ignore = os.path.join(paths.local, ".gitignore")
    if not os.path.exists(ignore):
        store.write_text(paths, ignore, "*\n", gate)


def session_file(paths, session_id):
    safe = _SAFE_ID.sub("_", session_id or "unknown")[:80] or "unknown"
    return os.path.join(paths.sessions, "%s.json" % safe)


def load_session(paths, session_id):
    try:
        with open(session_file(paths, session_id), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_session(paths, session_id, data, gate):
    data = dict(data)
    data["session_id"] = session_id
    data["updated"] = store.now()
    store.write_text(paths, session_file(paths, session_id),
                     json.dumps(data, indent=2, ensure_ascii=False) + "\n", gate)


def touch_session(paths, session_id, gate, **fields):
    """Create or update a session's state file with the given top-level fields."""
    data = load_session(paths, session_id)
    data.setdefault("started", store.now())
    data.update(fields)
    save_session(paths, session_id, data, gate)
    return data


def prune(paths, days=SESSION_RETENTION_DAYS, now=None):
    """Drop session and pending files not touched for `days` days. Returns how many."""
    cutoff = (now or time.time()) - days * 86400
    removed = 0
    for folder in (paths.sessions, paths.pending):
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                store.remove(paths, path)
                removed += 1
    return removed


def log_error(paths, gate, event, exc):
    """Record that a handler failed: time, event and exception type only, never the input."""
    try:
        os.makedirs(paths.local, exist_ok=True)
        line = "%s %s %s" % (store.now(), event, type(exc).__name__)
        store.append_line(paths, paths.errors, line, gate)
    except Exception:
        pass
