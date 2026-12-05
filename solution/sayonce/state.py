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


def update_session(paths, session_id, gate, change):
    """Read, change and write a session's state under its lock, so two hooks of one session
    never lose each other's update."""
    path = session_file(paths, session_id)
    with store.lock(paths, path):
        data = load_session(paths, session_id)
        data.setdefault("started", store.now())
        change(data)
        save_session(paths, session_id, data, gate)
    return data


def touch_session(paths, session_id, gate, **fields):
    """Create or update a session's state file with the given top-level fields."""
    return update_session(paths, session_id, gate, lambda data: data.update(fields))


def start_turn(paths, session_id, gate, flagged, override=False, override_ids=()):
    """A new turn record (approach 7.6): start time, flags, ids. Never the prompt text."""
    turn = {"started": store.now(), "flagged": bool(flagged), "recorded": [],
            "override": bool(override), "override_ids": list(override_ids), "overridden": []}
    return update_session(paths, session_id, gate, lambda data: data.update(turn=turn))


def add_recorded(paths, session_id, gate, ids):
    """Add rule ids confirmed by a write marker (layer 2) to the current turn."""
    def change(data):
        turn = data.setdefault("turn", {"started": None, "flagged": False, "recorded": []})
        for rule_id in ids:
            if rule_id not in turn.setdefault("recorded", []):
                turn["recorded"].append(rule_id)
    return update_session(paths, session_id, gate, change)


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


# ---------------------------------------------------------------- rules shown this session (job 3)

def shown(paths, session_id):
    return set(load_session(paths, session_id).get("shown") or [])


def mark_shown(paths, session_id, gate, ids):
    def change(data):
        current = data.setdefault("shown", [])
        for rule_id in ids:
            if rule_id not in current:
                current.append(rule_id)
    return update_session(paths, session_id, gate, change)


def reset_shown(paths, session_id, gate):
    """After compaction the conversation no longer holds the rules: show them again."""
    return update_session(paths, session_id, gate, lambda data: data.update(shown=[]))


# ---------------------------------------------------------------- breach counters (job 6)

def _breaches_path(paths):
    return os.path.join(paths.local, "breaches.json")


def breaches(paths):
    try:
        with open(_breaches_path(paths), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def add_breach(paths, rule_id, gate):
    """Count one breach of a shown rule; returns the new count. Per person, never committed."""
    path = _breaches_path(paths)
    with store.lock(paths, path):
        data = breaches(paths)
        entry = data.setdefault(rule_id, {"count": 0})
        entry["count"] = int(entry.get("count", 0)) + 1
        entry["last"] = store.now()
        store.write_text(paths, path, json.dumps(data, indent=2) + "\n", gate)
    return entry["count"]


def note_overridden(paths, session_id, gate, rule_id):
    """True the first time a rule is overridden in the current turn (record history once)."""
    first = []

    def change(data):
        turn = data.setdefault("turn", {})
        done = turn.setdefault("overridden", [])
        if rule_id not in done:
            done.append(rule_id)
            first.append(True)
    update_session(paths, session_id, gate, change)
    return bool(first)
