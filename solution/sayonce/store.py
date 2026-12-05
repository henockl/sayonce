"""The rule ledger, and the only code in sayonce that writes files (approach 2, 7.2).

Every write goes through `write_text`, which refuses paths outside sayonce's own files and
passes the content through the secret gate. Records are scrubbed field by field before they
are serialised, then the serialised text is checked once more as a safety net.
"""
import datetime
import json
import os
import re
import tempfile

from . import (END_TYPES, END_TYPES_WITHOUT_VALUE, KINDS, QUOTE_MAX, SESSION_VARS, STATUSES,
               TEXT_MAX)
from .redact import Gate, SecretRefused

ID_RE = re.compile(r"^sy-(\d+)$")
JOURNAL_MAX = 200


class UsageError(Exception):
    """Bad input from the caller: exit code 2."""


# ---------------------------------------------------------------- paths

class Paths:
    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.store = os.path.join(self.root, ".claude", "sayonce")
        self.rules = os.path.join(self.store, "rules")
        self.archive = os.path.join(self.store, "archive")
        self.local = os.path.join(self.store, "local")
        self.sessions = os.path.join(self.local, "sessions")
        self.pending = os.path.join(self.local, "pending")
        self.journal = os.path.join(self.local, "journal.jsonl")
        self.errors = os.path.join(self.local, "errors.log")
        self.rules_dir = os.path.join(self.root, ".claude", "rules")
        self.render_main = os.path.join(self.rules_dir, "sayonce.md")
        self.render_dir = os.path.join(self.rules_dir, "sayonce")

    def allowed(self, path):
        """sayonce may write only its store and its generated rule files."""
        full = os.path.realpath(path)
        return (full.startswith(self.store + os.sep) or full == self.render_main
                or full.startswith(self.render_dir + os.sep))


# ---------------------------------------------------------------- the single write path

def write_text(paths, path, text, gate):
    """Atomically write `text` to `path` after the secret check. Raises SecretRefused."""
    if not paths.allowed(path):
        raise UsageError("sayonce does not write outside its own files: %s" % path)
    if gate.has_secret(text):
        raise SecretRefused("refused: the content still contains a secret after scrubbing")
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def append_line(paths, path, line, gate, keep=JOURNAL_MAX):
    """Append one line to a small log file, keeping the last `keep` lines."""
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    lines = (lines + [line])[-keep:]
    write_text(paths, path, "\n".join(lines) + "\n", gate)


def remove(paths, path):
    if not paths.allowed(path):
        raise UsageError("sayonce does not delete outside its own files: %s" % path)
    if os.path.exists(path):
        os.unlink(path)


def append_env_exports(env_file, exports, gate):
    """Add `export NAME=value` lines to Claude Code's CLAUDE_ENV_FILE (approach 7.6).

    The one file sayonce writes outside its own folder: Claude Code names it and owns it.
    Values are a session id and a folder path; they still pass the secret check.
    """
    import shlex
    text = "".join("export %s=%s\n" % (name, shlex.quote(value)) for name, value in exports)
    if gate.has_secret(text):
        raise SecretRefused("refused: environment export looks like a secret")
    with open(env_file, "a", encoding="utf-8") as f:
        f.write(text)


# ---------------------------------------------------------------- helpers

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def session_id(env=None):
    """Session id from SAYONCE_SESSION_ID, else CLAUDE_CODE_SESSION_ID, else None (P1)."""
    env = os.environ if env is None else env
    for name in SESSION_VARS:
        value = env.get(name)
        if value:
            return value
    return None


def _number(rule_id):
    m = ID_RE.match(rule_id or "")
    return int(m.group(1)) if m else None


def _rule_files(folder):
    if not os.path.isdir(folder):
        return []
    return [n for n in os.listdir(folder) if n.endswith(".json") and _number(n[:-5]) is not None]


# ---------------------------------------------------------------- ids

def claim_id(paths):
    """Allocate sy-<n> with an exclusive create, so two sessions never share an id."""
    os.makedirs(paths.rules, exist_ok=True)
    numbers = [_number(n[:-5]) for n in _rule_files(paths.rules) + _rule_files(paths.archive)]
    n = max(numbers) + 1 if numbers else 1
    while True:
        path = os.path.join(paths.rules, "sy-%d.json" % n)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            n += 1
            continue
        os.close(fd)
        if os.path.exists(os.path.join(paths.archive, "sy-%d.json" % n)):
            os.unlink(path)
            n += 1
            continue
        return "sy-%d" % n


# ---------------------------------------------------------------- reading

def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    if not text.strip():
        return None  # an id just claimed, not yet written
    try:
        rec = json.loads(text)
    except ValueError:
        return None
    return rec if isinstance(rec, dict) and rec.get("id") else None


def load_rules(paths, include_archive=False):
    folders = [paths.rules] + ([paths.archive] if include_archive else [])
    rules = []
    for folder in folders:
        for name in _rule_files(folder):
            rec = _load(os.path.join(folder, name))
            if rec:
                rules.append(rec)
    return sorted(rules, key=lambda r: _number(r["id"]) or 0)


def get_rule(paths, rule_id):
    for folder in (paths.rules, paths.archive):
        rec = _load(os.path.join(folder, "%s.json" % rule_id))
        if rec:
            return rec
    return None


# ---------------------------------------------------------------- building a record

def _limit(name, value, required=True):
    value = (value or "").strip()
    if required and not value:
        raise UsageError("--%s is required" % name)
    if len(value) > TEXT_MAX:
        raise UsageError("--%s is %d characters; the limit is %d" % (name, len(value), TEXT_MAX))
    return value


def parse_ends(spec, text=None):
    """'TYPE:VALUE' (or 'session' / 'manual') into the record's `ends` object."""
    if not spec:
        return None
    kind, _, value = spec.partition(":")
    kind, value = kind.strip(), value.strip()
    if kind not in END_TYPES:
        raise UsageError("--ends type must be one of: %s" % ", ".join(END_TYPES))
    if kind not in END_TYPES_WITHOUT_VALUE and not value:
        raise UsageError("--ends %s needs a value, as in %s:VALUE" % (kind, kind))
    if kind == "date":
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            raise UsageError("--ends date:VALUE needs a date as YYYY-MM-DD")
    return {"type": kind, "value": value or None,
            "text": (text or "").strip() or ("%s %s" % (kind.replace("_", " "), value)).strip()}


def build_rule(fields, gate, who, session):
    """Validate and scrub caller fields into a new record (without an id)."""
    text = _limit("text", fields.get("text"))
    why = _limit("why", fields.get("why"))
    kind = fields.get("kind") or "rule"
    if kind not in KINDS:
        raise UsageError("--kind must be one of: %s" % ", ".join(KINDS))
    paths_ = [p.strip() for p in fields.get("paths") or [] if p.strip()]
    commands = [c.strip() for c in fields.get("commands") or [] if c.strip()]
    keywords = [k.strip() for k in fields.get("keywords") or [] if k.strip()]
    if fields.get("always") and (paths_ or commands or keywords):
        raise UsageError("--always can't be combined with --path, --command or --keyword")
    always = not (paths_ or commands or keywords)
    instead = _limit("instead", fields.get("instead"), required=False) or None
    ends = parse_ends(fields.get("ends"), fields.get("ends_text"))
    if fields.get("ends_text") and not ends:
        raise UsageError("--ends-text needs --ends TYPE:VALUE")

    c = gate.clean
    quote = c(fields.get("quote") or "").strip() or None
    if quote and len(quote) > QUOTE_MAX:
        quote = quote[:QUOTE_MAX - 1].rstrip() + "…"
    if ends:
        ends = {"type": ends["type"], "value": c(ends["value"]) if ends["value"] else None,
                "text": c(ends["text"])}
    who = c((who or "user").strip()) or "user"
    at = now()
    entry = {"at": at, "event": "created", "by": who}
    if session:
        entry["session"] = session
    return {
        "kind": kind,
        "text": c(text),
        "why": c(why),
        "who": who,
        "when": at,
        "quote": quote,
        "scope": {"always": always, "paths": [c(p) for p in paths_],
                  "commands": [c(x) for x in commands], "keywords": [c(k) for k in keywords]},
        "ends": ends,
        "anchors": [c(a.strip()) for a in fields.get("anchors") or [] if a.strip()],
        "check": None,
        "instead": c(instead) if instead else None,
        "status": "active",
        "history": [entry],
    }


# ---------------------------------------------------------------- writing records

def _record_path(paths, rec):
    folder = paths.rules if rec.get("status") in ("active", "stale") else paths.archive
    return os.path.join(folder, "%s.json" % rec["id"])


def _serialise(rec):
    ordered = {"id": rec["id"]}
    ordered.update((k, v) for k, v in rec.items() if k != "id")
    return json.dumps(ordered, indent=2, ensure_ascii=False) + "\n"


def _journal(paths, gate, op, rule_id, prev):
    line = json.dumps({"at": now(), "op": op, "id": rule_id, "prev": prev}, ensure_ascii=False)
    append_line(paths, paths.journal, line, gate)


def save_rule(paths, rec, gate, op, prev=None):
    """Write a record where its status says it belongs, and journal the change."""
    if rec.get("status") not in STATUSES:
        raise UsageError("bad status: %r" % rec.get("status"))
    target = _record_path(paths, rec)
    write_text(paths, target, _serialise(rec), gate)
    for folder in (paths.rules, paths.archive):
        other = os.path.join(folder, "%s.json" % rec["id"])
        if other != target and os.path.exists(other):
            remove(paths, other)
    _journal(paths, gate, op, rec["id"], prev)
    return target


def add_rule(paths, fields, gate, who, session):
    rec = build_rule(fields, gate, who, session)
    rule_id = claim_id(paths)
    rec = dict(id=rule_id, **rec)
    try:
        save_rule(paths, rec, gate, "created")
    except BaseException:
        stub = os.path.join(paths.rules, "%s.json" % rule_id)
        if os.path.exists(stub) and _load(stub) is None:
            os.unlink(stub)
        raise
    return rec


def end_rule(paths, rule_id, because, gate, who, session):
    rec = get_rule(paths, rule_id)
    if not rec:
        raise UsageError("no rule %s" % rule_id)
    if rec.get("status") in ("ended", "superseded"):
        raise UsageError("%s has already %s" % (rule_id, rec["status"]))
    because = gate.clean(_limit("because", because))
    prev = json.loads(json.dumps(rec))
    rec["status"] = "ended"
    entry = {"at": now(), "event": "ended", "by": gate.clean(who or "user"), "because": because}
    if session:
        entry["session"] = session
    rec.setdefault("history", []).append(entry)
    save_rule(paths, rec, gate, "ended", prev)
    return rec
