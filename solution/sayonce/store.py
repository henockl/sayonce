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
import time

from . import (END_TYPES, END_TYPES_LATER, END_TYPES_WITHOUT_VALUE, KINDS, QUOTE_MAX, SESSION_VARS,
               STATUSES, TEXT_MAX)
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


def lock(paths, path, wait=1.0, stale=10.0):
    """A small exclusive lock (a lock file made with O_EXCL). Use as `with lock(...):`."""
    return _Lock(paths, path + ".lock", wait, stale)


class _Lock:
    def __init__(self, paths, path, wait, stale):
        if not paths.allowed(path):
            raise UsageError("sayonce does not lock outside its own files: %s" % path)
        self.path, self.wait, self.stale = path, wait, stale

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        deadline = time.time() + self.wait
        while True:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > self.stale:
                        os.unlink(self.path)
                        continue
                except OSError:
                    continue
                if time.time() > deadline:
                    raise TimeoutError("lock busy: %s" % os.path.basename(self.path))
                time.sleep(0.01)

    def __exit__(self, *exc):
        try:
            os.unlink(self.path)
        except OSError:
            pass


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


def order_key(rec):
    """Render position (approach 7.2): `order`, else the id number (records from Phase 1)."""
    n = _number(rec.get("id")) or 0
    return (rec.get("order") if isinstance(rec.get("order"), int) else n, n)


def active_rule(paths, rule_id):
    rec = get_rule(paths, rule_id)
    if not rec or rec.get("status") not in ("active", "stale"):
        raise UsageError("%s is not an active rule" % rule_id)
    return rec


def get_rule(paths, rule_id):
    for folder in (paths.rules, paths.archive):
        rec = _load(os.path.join(folder, "%s.json" % rule_id))
        if rec:
            return rec
    return None


# ---------------------------------------------------------------- --path normalisation (Phase 3, Q3)

_WILDCARDS = re.compile(r"[*?\[{]")


def _relative(root, raw, what):
    """A root-relative path from user input; refused if outside the root or using '..'."""
    real_root = os.path.realpath(root)
    p = (raw or "").strip().replace("\\", "/")
    if p.startswith("/"):
        full = os.path.realpath(p)
        if full != real_root and not full.startswith(real_root + os.sep):
            raise UsageError("%s %s is outside the project" % (what, raw))
        p = os.path.relpath(full, real_root).replace(os.sep, "/")
    while p.startswith("./"):
        p = p[2:]
    if ".." in p.split("/"):
        raise UsageError("%s %s points outside the project ('..' is not allowed)" % (what, raw))
    p = p.rstrip("/")
    if p in ("", "."):
        raise UsageError("%s %s is the whole project" % (what, raw))
    return p


PATH_END_TYPES = ("path_exists", "path_missing")


def guard_path(gate, value, flag):
    """A path, glob or anchor the user gave is kept exactly, or refused: never masked, because a
    masked path would silently stop matching anything. Refused (exit 4) when a segment looks like a
    secret, with a glob in its place as the hint (user's decision after Phase 9b)."""
    if not value:
        return value
    segments = value.split("/")
    bad = {i for i, seg in enumerate(segments) if seg and gate.has_secret(seg)}
    if not bad and not gate.has_secret(value):
        return value
    shown = gate.scrub(value)[0]
    msg = "refused: %s %s has a part that looks like a secret" % (flag, shown)
    if bad:
        msg += (". If that part is a generated name (a build hash, an upload id, a timestamped file), not "
                "a secret, use a glob for it instead: %s %s" % (flag, "/".join(
                    "*" if i in bad else seg for i, seg in enumerate(segments))))
    raise SecretRefused(msg)


def normalise_anchors(root, given):
    """--anchor values: existing root-relative paths (Phase 4, Q3)."""
    out = []
    for raw in given or []:
        if not (raw or "").strip():
            continue
        p = _relative(root, raw, "--anchor")
        if not os.path.exists(os.path.join(root, p)):
            raise UsageError("--anchor %s doesn't exist; anchors are paths the rule refers to" % raw)
        if p not in out:
            out.append(p)
    return out


def normalise_paths(root, given):
    """Root-relative path scopes that the hook and Claude Code's native loading agree on.

    A trailing slash or an existing folder becomes P/**; an existing file stays; a plain name
    that doesn't exist yet becomes both P and P/**; an absolute path inside the root is made
    relative; a path outside the root, or containing '..', is refused (approach 7.3)."""
    out = []
    real_root = os.path.realpath(root)
    for raw in given or []:
        p = (raw or "").strip().replace("\\", "/")
        if not p:
            continue
        if p.startswith("/"):
            full = os.path.realpath(p)
            if full != real_root and not full.startswith(real_root + os.sep):
                raise UsageError("--path %s is outside the project" % raw)
            p = os.path.relpath(full, real_root).replace(os.sep, "/")
            if raw.rstrip().endswith("/"):
                p += "/"
        while p.startswith("./"):
            p = p[2:]
        if ".." in p.split("/"):
            raise UsageError("--path %s points outside the project ('..' is not allowed)" % raw)
        if p.strip("/") in ("", "."):
            raise UsageError("--path %s is the whole project; leave out --path instead" % raw)
        if _WILDCARDS.search(p):
            forms = [p]
        elif p.endswith("/"):
            forms = [p.rstrip("/") + "/**"]
        elif os.path.isdir(os.path.join(real_root, p)):
            forms = [p + "/**"]
        elif os.path.isfile(os.path.join(real_root, p)):
            forms = [p]
        else:
            forms = [p, p + "/**"]
        out.extend(f for f in forms if f not in out)
    return out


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
    if kind == "session":
        raise UsageError("--ends session isn't supported: rules meant only for this session will "
                         "come as session-only rules; for now, end the rule with `sayonce end`")
    if kind in END_TYPES_LATER:
        raise UsageError("--ends %s isn't supported yet" % kind)
    if kind not in END_TYPES:
        raise UsageError("--ends type must be one of: %s" % ", ".join(END_TYPES))
    if kind not in END_TYPES_WITHOUT_VALUE and not value:
        raise UsageError("--ends %s needs a value, as in %s:VALUE" % (kind, kind))
    if kind == "date":
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            raise UsageError("--ends date:VALUE needs a date as YYYY-MM-DD")
    return {"type": kind, "value": value or None, "text": (text or "").strip() or _ENDS_WORDS[kind] % value}


# Default wording for an end condition when none is given ("Until: <text>.").
_ENDS_WORDS = {"date": "%s", "branch_merged": "%s is merged", "branch_exists": "branch %s exists",
               "tag_exists": "tag %s exists", "path_exists": "%s exists", "path_missing": "%s is removed",
               "manual": "someone ends it%.0s"}


def build_rule(fields, gate, who, session):
    """Validate and scrub caller fields into a new record (without an id)."""
    text = _limit("text", fields.get("text"))
    why = _limit("why", fields.get("why"))
    kind = fields.get("kind") or "rule"
    if kind not in KINDS:
        raise UsageError("--kind must be one of: %s" % ", ".join(KINDS))
    paths_ = [p.strip() for p in fields.get("paths") or [] if p.strip()]
    commands = [command_pattern(c.strip(), "--command") for c in fields.get("commands") or [] if c.strip()]
    keywords = [k.strip() for k in fields.get("keywords") or [] if k.strip()]
    if fields.get("always") and (paths_ or commands or keywords):
        raise UsageError("--always can't be combined with --path, --command or --keyword")
    always = not (paths_ or commands or keywords)
    instead = _limit("instead", fields.get("instead"), required=False) or None
    check = fields.get("check")
    ends = parse_ends(fields.get("ends"), fields.get("ends_text"))
    if ends and fields.get("ends_base") and ends["type"] == "branch_merged":
        ends["base"] = fields["ends_base"]
    if fields.get("ends_text") and not ends:
        raise UsageError("--ends-text needs --ends TYPE:VALUE")

    c = gate.clean
    quote = c(fields.get("quote") or "").strip() or None
    if quote and len(quote) > QUOTE_MAX:
        quote = quote[:QUOTE_MAX - 1].rstrip() + "…"
    if ends:
        base = ends.get("base")
        value = ends["value"]
        if value and ends["type"] in PATH_END_TYPES:
            value = guard_path(gate, value, "--ends %s:" % ends["type"])
        ends = {"type": ends["type"], "value": c(value) if value else None,
                "text": c(ends["text"])}
        if base:
            ends["base"] = base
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
        "scope": {"always": always, "paths": [guard_path(gate, p, "--path") for p in paths_],
                  "commands": [c(x) for x in commands], "keywords": [c(k) for k in keywords]},
        "ends": ends,
        "anchors": [guard_path(gate, a.strip(), "--anchor") for a in fields.get("anchors") or [] if a.strip()],
        "check": {"kind": check["kind"], "pattern": (guard_path(gate, check["pattern"], "--check-path")
                                                     if check["kind"] == "path" else c(check["pattern"])),
                  "escalated": bool(check.get("escalated"))} if check else None,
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


# Who is writing: "cli" when the CLI runs (cli.main sets it), else "hook". One id per process,
# so the entries of one CLI call (a supersede writes two records) undo together.
ACTOR = "hook"
CALL = "%x-%x" % (int(time.time() * 1000), os.getpid())


def _journal(paths, gate, op, rule_id, prev):
    line = json.dumps({"at": now(), "op": op, "id": rule_id, "prev": prev, "by": ACTOR, "call": CALL},
                      ensure_ascii=False)
    append_line(paths, paths.journal, line, gate)


def read_journal(paths):
    try:
        with open(paths.journal, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def undo(paths, gate, who):
    """Reverse the latest CLI write not yet undone (7.3, Phase 7b Q3). Returns [(id, op)]."""
    entries = read_journal(paths)
    done = {e.get("call") for e in entries if e.get("op") == "undo"}
    target = next((e.get("call") for e in reversed(entries)
                   if e.get("by") == "cli" and e.get("op") != "undo" and e.get("call") not in done), None)
    if not target:
        raise UsageError("nothing to undo: no earlier sayonce write of yours in this project")
    undone = []
    for e in reversed([e for e in entries if e.get("call") == target and e.get("op") != "undo"]):
        prev = e.get("prev")
        if prev is None:  # a create: archive it as undone, so its id is never reused
            rec = get_rule(paths, e["id"])
            if rec:
                rec["status"] = "undone"
                rec.setdefault("history", []).append({"at": now(), "event": "undone", "by": gate.clean(who or "user")})
                save_rule(paths, rec, gate, "undo", journal=False)
        else:
            save_rule(paths, prev, gate, "undo", journal=False)
        undone.append((e["id"], e.get("op")))
    append_line(paths, paths.journal, json.dumps({"at": now(), "op": "undo", "call": target, "by": ACTOR}), gate)
    return undone


def save_rule(paths, rec, gate, op, prev=None, journal=True):
    """Write a record where its status says it belongs, and journal the change."""
    if rec.get("status") not in STATUSES:
        raise UsageError("bad status: %r" % rec.get("status"))
    target = _record_path(paths, rec)
    write_text(paths, target, _serialise(rec), gate)
    for folder in (paths.rules, paths.archive):
        other = os.path.join(folder, "%s.json" % rec["id"])
        if other != target and os.path.exists(other):
            remove(paths, other)
    if journal:
        _journal(paths, gate, op, rec["id"], prev)
    return target


def _copy(rec):
    return json.loads(json.dumps(rec))


def add_rule(paths, fields, gate, who, session, supersedes=(), distinct_from=()):
    """Create a rule. With `supersedes`, the new rule replaces those rules (job 5): they are
    archived as superseded and the new rule inherits their render position (`order`)."""
    olds = [active_rule(paths, i) for i in supersedes]
    rec = build_rule(fields, gate, who, session)
    if olds:
        rec["history"][0]["supersedes"] = [o["id"] for o in olds]
    if distinct_from:
        rec["history"][0]["distinct_from"] = list(distinct_from)
    rule_id = claim_id(paths)
    rec = dict(id=rule_id, **rec)
    rec["order"] = min([order_key(o)[0] for o in olds] or [_number(rule_id)])
    try:
        save_rule(paths, rec, gate, "created")
    except BaseException:
        stub = os.path.join(paths.rules, "%s.json" % rule_id)
        if os.path.exists(stub) and _load(stub) is None:
            os.unlink(stub)
        raise
    for old in olds:
        prev = _copy(old)
        old["status"] = "superseded"
        entry = {"at": now(), "event": "superseded", "by": rec["history"][0]["by"],
                 "replaced_by": rule_id}
        if session:
            entry["session"] = session
        old.setdefault("history", []).append(entry)
        save_rule(paths, old, gate, "superseded", prev)
    return rec


SCOPE_FIELDS = ("always", "paths", "commands", "keywords")
KEPT_UNLESS_GIVEN = ("kind", "ends", "anchors", "instead", "check")


def merge_rule(paths, rule_id, fields, gate, who, session):
    """Rewrite an active rule in place with combined wording (job 5, decision Q2).

    Keeps id, who, when, the original quote and order. A new `why` is required. The scope is
    kept unless scope flags are given; other fields are replaced only when given. The history
    entry records who merged it, when, the quote of the change and the previous wording."""
    rec = active_rule(paths, rule_id)
    new = build_rule(fields, gate, who, session)
    prev = _copy(rec)
    rec["text"], rec["why"] = new["text"], new["why"]
    if any(fields.get(k) for k in SCOPE_FIELDS):
        rec["scope"] = new["scope"]
    for key in KEPT_UNLESS_GIVEN:
        given = fields.get("ends") if key == "ends" else fields.get(key)
        if given:
            rec[key] = new[key]
    entry = {"at": now(), "event": "merged", "by": new["who"]}
    if session:
        entry["session"] = session
    if new.get("quote"):
        entry["quote"] = new["quote"]
    entry["prev"] = {"text": prev["text"], "why": prev["why"], "scope": prev.get("scope")}
    rec.setdefault("history", []).append(entry)
    save_rule(paths, rec, gate, "merged", prev)
    return rec


def correct_session(paths, rule_id, session, gate):
    """Layer 2 is the authority (approach 7.6, P1): set the session on the rule's latest
    history entry. Not journaled: undo must never 'reverse' a stamp correction."""
    rec = get_rule(paths, rule_id)
    if not rec or not rec.get("history") or not session:
        return False
    last = rec["history"][-1]
    if last.get("session") == session:
        return False
    last["session"] = session
    save_rule(paths, rec, gate, "session", journal=False)
    return True


def auto_end(paths, rule_id, reason, gate):
    """End a rule whose end condition is met (job 2). Idempotent: None if already ended."""
    with lock(paths, os.path.join(paths.rules, rule_id + ".json")):
        rec = get_rule(paths, rule_id)
        if not rec or rec.get("status") not in ("active", "stale"):
            return None
        prev = _copy(rec)
        rec["status"] = "ended"
        rec.setdefault("history", []).append(
            {"at": now(), "event": "ended", "by": "sayonce", "because": gate.clean(reason), "auto": True})
        save_rule(paths, rec, gate, "ended", prev)
        return rec


def mark_stale(paths, rule_id, missing, hints, gate):
    rec = get_rule(paths, rule_id)
    if not rec or rec.get("status") != "active":
        return None
    prev = _copy(rec)
    rec["status"] = "stale"
    entry = {"at": now(), "event": "stale", "by": "sayonce", "missing": list(missing)}
    if hints:
        entry["hints"] = hints
    rec.setdefault("history", []).append(entry)
    save_rule(paths, rec, gate, "stale", prev)
    return rec


def restore(paths, rule_id, gate):
    rec = get_rule(paths, rule_id)
    if not rec or rec.get("status") != "stale":
        return None
    prev = _copy(rec)
    rec["status"] = "active"
    rec.setdefault("history", []).append({"at": now(), "event": "restored", "by": "sayonce"})
    save_rule(paths, rec, gate, "restored", prev)
    return rec


_GLUED_STAR = re.compile(r"\w\*")


def command_pattern(pattern, flag):
    """Refuse `npm test*`: a `*` glued to a word also matches `npm testing`."""
    m = _GLUED_STAR.search(pattern)
    if m:
        plain = pattern[:m.start() + 1].strip()
        raise UsageError(
            "%s %r: a '*' right after a word also matches longer words (\"%s*\" matches \"%sing\"). "
            "Use the plain form %r, which matches %r and %r, or %r for anything after it"
            % (flag, pattern, plain, plain, plain, plain, plain + " --watch", plain + " *"))
    return pattern


CONTENT_MIN = 3


def check_from(root, command=None, path=None, block=False, content=None):
    """A rule's check (approach 7.2): a command pattern, a path glob or a content substring."""
    if len([x for x in (command, path, content) if x]) > 1:
        raise UsageError("a rule has one check: --check-command, --check-path or --check-content")
    if content:
        if len(content.strip()) < CONTENT_MIN:
            raise UsageError("--check-content needs at least %d characters (plain text, case-sensitive): "
                             "a shorter pattern would match too much" % CONTENT_MIN)
        return {"kind": "content", "pattern": content, "escalated": bool(block)}
    if command:
        pattern = " ".join(command.split())
        if pattern.startswith("Bash(") and pattern.endswith(")"):
            pattern = pattern[5:-1].strip()
        if not pattern:
            raise UsageError("--check-command needs a pattern")
        command_pattern(pattern, "--check-command")
        return {"kind": "command", "pattern": pattern, "escalated": bool(block)}
    if path:
        forms = normalise_paths(root, [path])
        pattern = forms[0] if len(forms) == 1 else "{%s}" % ",".join(forms)
        return {"kind": "path", "pattern": pattern, "escalated": bool(block)}
    if block:
        raise UsageError("--block needs --check-command, --check-path or --check-content")
    return None


def set_check(paths, rule_id, check, gate, who, session, reason="asked by the user"):
    """`sayonce block`: add a check, or escalate the existing one (job 6)."""
    rec = active_rule(paths, rule_id)
    prev = _copy(rec)
    if check:
        rec["check"] = {"kind": check["kind"], "pattern": (guard_path(gate, check["pattern"], "--check-path")
                                                           if check["kind"] == "path" else gate.clean(check["pattern"])),
                        "escalated": True}
    elif rec.get("check"):
        rec["check"]["escalated"] = True
    else:
        raise UsageError("%s has no check yet: give --check-command or --check-path" % rule_id)
    entry = {"at": now(), "event": "escalated", "by": gate.clean(who or "user"), "reason": reason}
    if session:
        entry["session"] = session
    rec.setdefault("history", []).append(entry)
    save_rule(paths, rec, gate, "escalated", prev)
    return rec


def escalate(paths, rule_id, count, gate):
    """The ladder's own escalation: once, recorded in the committed rule (Phase 5, Q2)."""
    with lock(paths, os.path.join(paths.rules, rule_id + ".json")):
        rec = get_rule(paths, rule_id)
        if not rec or not rec.get("check") or rec["check"].get("escalated"):
            return None
        prev = _copy(rec)
        rec["check"]["escalated"] = True
        rec.setdefault("history", []).append(
            {"at": now(), "event": "escalated", "by": "sayonce", "after": count})
        save_rule(paths, rec, gate, "escalated", prev)
        return rec


def record_override(paths, rule_id, gate, who, session):
    """A user override let a matching attempt through: history, not a breach."""
    rec = get_rule(paths, rule_id)
    if not rec:
        return None
    prev = _copy(rec)
    entry = {"at": now(), "event": "overridden", "by": gate.clean(who or "user")}
    if session:
        entry["session"] = session
    rec.setdefault("history", []).append(entry)
    save_rule(paths, rec, gate, "overridden", prev)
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


# ---------------------------------------------------------------- project checks (Phase 9b)

PROJECT_CHECK_KINDS = ("lint", "test", "hook", "script")


def link_check(paths, rule_id, rel, kind, gate, who, session):
    """Record that a file of the project holds a check for this rule (`sayonce link`)."""
    if kind not in PROJECT_CHECK_KINDS:
        raise UsageError("--kind must be one of: %s" % ", ".join(PROJECT_CHECK_KINDS))
    rel = _relative(paths.root, rel, "--project-check")
    if not os.path.exists(os.path.join(paths.root, rel)):
        raise UsageError("%s doesn't exist: write the check first, then link it" % rel)
    rel = guard_path(gate, rel, "--project-check")
    rec = active_rule(paths, rule_id)
    prev = _copy(rec)
    checks = [c for c in rec.get("project_checks") or [] if c.get("path") != rel]
    checks.append({"path": rel, "kind": kind, "at": now(), "by": gate.clean(who or "user")})
    rec["project_checks"] = checks
    entry = {"at": now(), "event": "linked", "by": gate.clean(who or "user"), "path": rel, "kind": kind}
    if session:
        entry["session"] = session
    rec.setdefault("history", []).append(entry)
    save_rule(paths, rec, gate, "linked", prev)
    return rec


def unlink_check(paths, rule_id, rel, gate, who, session):
    """Forget a linked project check (the file itself is the user's: never touched)."""
    rec = get_rule(paths, rule_id)
    if not rec:
        raise UsageError("no rule %s" % rule_id)
    rel = guard_path(gate, _relative(paths.root, rel, "--remove"), "--remove")
    checks = rec.get("project_checks") or []
    keep = [c for c in checks if c.get("path") != rel]
    if len(keep) == len(checks):
        raise UsageError("%s has no project check at %s" % (rule_id, rel))
    prev = _copy(rec)
    rec["project_checks"] = keep
    entry = {"at": now(), "event": "unlinked", "by": gate.clean(who or "user"), "path": rel}
    if session:
        entry["session"] = session
    rec.setdefault("history", []).append(entry)
    save_rule(paths, rec, gate, "unlinked", prev)
    return rec
