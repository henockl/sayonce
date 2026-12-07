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

    def change(data):
        data["turn_no"] = int(data.get("turn_no") or 0) + 1
        data["turn"] = turn
    return update_session(paths, session_id, gate, change)


def mark_held(paths, session_id, gate):
    """`remember` was refused (overlap or secret) and Claude was told to ask the user: the turn's
    decision is being handled, so the Stop hook doesn't nudge (Phase 10a)."""
    def change(data):
        data.setdefault("turn", {"started": None, "flagged": False, "recorded": []})["held"] = True
    return update_session(paths, session_id, gate, change)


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


EMPTY_GRACE_SECONDS = 60


def had_turn(data):
    """True once a prompt was submitted in this session (a turn was started)."""
    return bool(int(data.get("turn_no") or 0))


def is_empty(data):
    """A record no session really used: no turn, no SessionStart, no session-only rule. On
    `--resume`, Claude Code fires InstructionsLoaded under a temporary session id first, which
    leaves such a record behind (found in Phase 10)."""
    return not had_turn(data) and not data.get("source") and not data.get("session_rules")


def prune_empty(paths, current=None, now=None):
    """Delete empty session records other than `current`, once they are a minute old (a session
    that is just starting gets InstructionsLoaded before SessionStart). Returns how many."""
    cutoff = (now or time.time()) - EMPTY_GRACE_SECONDS
    removed = 0
    if not os.path.isdir(paths.sessions):
        return 0
    for name in os.listdir(paths.sessions):
        path = os.path.join(paths.sessions, name)
        if not name.endswith(".json") or name[:-5] == current:
            continue
        try:
            if os.path.getmtime(path) >= cutoff:
                continue
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and is_empty(data):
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


def log_note(paths, gate, event, note):
    """A line in the error log naming what happened (a file name, never a value)."""
    try:
        store.append_line(paths, paths.errors, "%s %s %s" % (store.now(), event, note), gate)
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
        _touch(data, ids)
    return update_session(paths, session_id, gate, change)


def _touch(data, ids):
    touched = data.setdefault("touched", {})
    for rule_id in ids:
        touched[rule_id] = int(data.get("turn_no") or 0)


def mark_matched(paths, session_id, gate, ids):
    """A rule's check matched a tool call in this turn (for "I told you", Phase 7a)."""
    if session_id and ids:
        update_session(paths, session_id, gate, lambda data: _touch(data, ids))


RECENT_TURNS = 3


def recent(paths, session_id):
    """Rule ids shown or matched in this session's last RECENT_TURNS turns (this one included)."""
    data = load_session(paths, session_id)
    now = int(data.get("turn_no") or 0)
    return {i for i, n in (data.get("touched") or {}).items() if now - int(n) < RECENT_TURNS}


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


# ---------------------------------------------------------------- session-only rules (7.6)

def claim_session_id(paths, gate):
    """Allocate sp-<n>, unique in this project's local folder."""
    counter = os.path.join(paths.local, "sp-next")
    with store.lock(paths, counter):
        try:
            with open(counter, encoding="utf-8") as f:
                n = int(f.read().strip() or 1)
        except (OSError, ValueError):
            n = 1
        store.write_text(paths, counter, "%d\n" % (n + 1), gate)
    return "sp-%d" % n


def add_session_rule(paths, session_id, gate, rule):
    def change(data):
        data.setdefault("session_rules", []).append(rule)
        turn = data.setdefault("turn", {})
        turn.setdefault("recorded", []).append(rule["id"])
    update_session(paths, session_id, gate, change)


def session_rules(paths, session_id):
    return list(load_session(paths, session_id).get("session_rules") or []) if session_id else []


def drop_session_rule(paths, session_id, gate, rule_id):
    found = []

    def change(data):
        keep = []
        for r in data.get("session_rules") or []:
            (found if r.get("id") == rule_id else keep).append(r)
        data["session_rules"] = keep
    if session_id:
        update_session(paths, session_id, gate, change)
    return bool(found)


def _pending_path(paths, rule_id):
    return os.path.join(paths.pending, "%s.json" % _SAFE_ID.sub("_", rule_id))


def write_pending(paths, gate, rule):
    store.write_text(paths, _pending_path(paths, rule["id"]), json.dumps(rule, ensure_ascii=False) + "\n", gate)


def claim_pending(paths, session_id, gate, rule_id):
    """PostToolUse saw `sayonce: pending sp-N`: move it into this session (layer 2)."""
    path = _pending_path(paths, rule_id)
    try:
        with open(path, encoding="utf-8") as f:
            rule = json.load(f)
    except (OSError, ValueError):
        return None
    add_session_rule(paths, session_id, gate, rule)
    store.remove(paths, path)
    return rule


def drop_pending(paths, gate, rule_id):
    path = _pending_path(paths, rule_id)
    if os.path.exists(path):
        store.remove(paths, path)
        return True
    return False


# ---------------------------------------------------------------- what happened to rules (9c)

EVENT_KINDS = ("paused", "loaded", "keyword", "reminded", "blocked", "overridden", "corrected", "ended")
EVENTS_MAX = 100


def note_event(paths, session_id, gate, ids, what, tool=None, file=None):
    """Record what happened to these rules in this turn, for `sayonce why` (9c). One event per
    rule, kind and turn; at most EVENTS_MAX a session. Never the command text (Q1)."""
    if not session_id or not ids or what not in EVENT_KINDS:
        return
    try:
        def change(data):
            turn = int(data.get("turn_no") or 0)
            events = data.setdefault("events", [])
            seen = {(e.get("id"), e.get("what"), e.get("turn")) for e in events}
            for rule_id in ids:
                if (rule_id, what, turn) in seen:
                    continue
                event = {"id": rule_id, "what": what, "turn": turn}
                if tool:
                    event["tool"] = tool
                if file:
                    event["file"] = gate.scrub(file)[0]
                events.append(event)
            del events[:-EVENTS_MAX]
        current = load_session(paths, session_id)
        turn = int(current.get("turn_no") or 0)
        have = {(e.get("id"), e.get("what"), e.get("turn")) for e in current.get("events") or []}
        if all((i, what, turn) in have for i in ids):
            return
        update_session(paths, session_id, gate, change)
    except Exception as exc:  # explaining never gets in the way of a hook
        log_error(paths, gate, "event." + what, exc)


def previous_session(paths, current=None):
    """The most recently started of this person's session records other than `current`."""
    best = None
    if not os.path.isdir(paths.sessions):
        return None
    for name in os.listdir(paths.sessions):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(paths.sessions, name), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        sid = data.get("session_id")
        if not sid or sid == current or not had_turn(data):
            continue  # a record that never had a turn isn't a session the user worked in
        key = data.get("started") or ""
        if best is None or key > best[0]:
            best = (key, sid)
    return best[1] if best else None
