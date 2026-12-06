"""Which kept rules mattered in which of your sessions (Phase 9a: retire rules that never matter).

Per person, in the git-ignored local/usage.json: ids and numbers only, never rule text or what
was typed. A rule is *seen* in a session when it was delivered (a pause, a keyword, a folder rule
Claude Code loaded), its check matched a tool call, it was breached or overridden, or a path or
command it names was used. An always-on rule is in context every session, so its delivery says
nothing: only its other uses count, and one that names neither a path nor a command is never
suggested.

A rule not seen in your last UNUSED_AFTER_SESSIONS sessions is suggested for ending. Claude asks;
nothing here ends a rule.
"""
import json
import os
import re

from . import UNUSED_AFTER_SESSIONS
from . import instructions, match, state, store

HOWS = ("delivered", "matched", "breached", "overridden", "named")

# Command words recognised in a rule's wording. A bare word counts alone only for package
# managers: "make", "git", "go" and friends are too common in prose without a subcommand.
_TOOLS = ("npm", "pnpm", "yarn", "bun", "npx", "uv", "pip", "poetry", "make", "just", "rake", "bundle",
          "git", "pytest", "python", "python3", "node", "cargo", "docker", "kubectl", "terraform",
          "ruff", "eslint", "jest", "vitest", "gradle", "mvn")
_BARE_OK = {"npm", "pnpm", "yarn", "bun", "npx", "uv", "pip", "poetry"}
_STOP = {"not", "instead", "and", "or", "with", "to", "for", "because", "but", "so", "when", "if",
         "the", "a", "an", "is", "are", "was", "in", "on", "here", "there", "first", "only", "again",
         "sure", "each", "every", "all", "any", "it", "them", "this", "that", "these", "those", "your",
         "our", "their", "some", "more", "less", "one", "use", "using", "of", "by", "as", "at",
         "over", "into", "from", "than", "about", "like", "via"}
_GIT_SUBCOMMANDS = {"status", "add", "commit", "push", "pull", "merge", "rebase", "checkout", "switch",
                    "branch", "log", "diff", "reset", "stash", "tag", "fetch", "clone", "cherry-pick",
                    "revert", "mv", "rm", "restore", "bisect", "blame", "show"}
_PHRASE = re.compile(r"(?<![\w./-])(%s)((?:[ \t]+[\w:./@=-]+){0,2})" % "|".join(_TOOLS))
_BACKTICK = re.compile(r"`([^`\n]+)`")


def _file(paths):
    return os.path.join(paths.local, "usage.json")


def load(paths):
    try:
        with open(_file(paths), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data["sessions"] = int(data.get("sessions") or 0)
    data["rules"] = data.get("rules") if isinstance(data.get("rules"), dict) else {}
    return data


def _save(paths, gate, data):
    os.makedirs(paths.local, exist_ok=True)
    store.write_text(paths, _file(paths), json.dumps(data, indent=2, sort_keys=True) + "\n", gate)


def _entry(data, rule_id):
    """`first` is how many of your sessions had finished before sayonce met the rule here."""
    return data["rules"].setdefault(rule_id, {"first": max(data["sessions"] - 1, 0)})


def _change(paths, gate, change):
    """Read, change and write usage.json under its lock; `change` returns True if it changed."""
    with store.lock(paths, _file(paths)):
        data = load(paths)
        if change(data):
            _save(paths, gate, data)
        return data


# ---------------------------------------------------------------- what a rule names

def _phrases(text):
    out = []
    for m in _BACKTICK.finditer(text or ""):
        words = m.group(1).split()
        if words and words[0] in _TOOLS:
            out.append(" ".join(words))
    for m in _PHRASE.finditer(text or ""):
        words = [m.group(1)]
        for w in m.group(2).split():
            w = w.rstrip(".,;:)")
            if not w or w.lower() in _STOP:
                break
            words.append(w)
        if words[0] == "git" and (len(words) < 2 or words[1] not in _GIT_SUBCOMMANDS):
            continue
        if len(words) > 1 or words[0] in _BARE_OK:
            out.append(" ".join(words))
    return out


def named(rule):
    """(paths, commands) the rule names: in its wording, its scope and its check."""
    scope, check = rule.get("scope") or {}, rule.get("check") or {}
    texts = [rule.get("text") or "", rule.get("instead") or ""]
    found_paths = []
    for t in texts:
        found_paths.extend(p for p in instructions.path_tokens(t) if "/" in p or "." in p)
    for g in scope.get("paths") or []:
        segs = match._fixed_segments(g)
        if segs:
            found_paths.append("/".join(segs))
    if check.get("kind") == "path" and check.get("pattern"):
        segs = match._fixed_segments(check["pattern"])
        if segs:
            found_paths.append("/".join(segs))
    commands = list(scope.get("commands") or [])
    if check.get("kind") == "command" and check.get("pattern"):
        commands.append(check["pattern"])
    for t in texts:
        commands.extend(_phrases(t))
    clean = [" ".join(c.split()) for c in commands if c and c.strip()]
    return list(dict.fromkeys(p.strip("/") for p in found_paths if p.strip("/"))), list(dict.fromkeys(clean))


def names_something(rule):
    p, c = named(rule)
    return bool(p or c)


def _path_used(named_path, rel_path):
    return rel_path == named_path or rel_path.startswith(named_path + "/")


def _words_contain(text, phrase):
    return re.search(r"(?<![\w./-])%s(?![\w/-])" % re.escape(phrase), text) is not None


def _path_in(text, named_path):
    """The path, or something under it, as a word of the text."""
    return re.search(r"(?<![\w./-])(?:\./)?%s(?![\w.-])" % re.escape(named_path), text) is not None


def named_used(rules, command=None, rel_path=None, prompt=None):
    """The live rules whose named paths or commands this command, edit or prompt uses."""
    parts = match.split_command(command) if isinstance(command, str) else []
    out = []
    for r in rules:
        if r.get("status") not in ("active", "stale"):
            continue
        found_paths, commands = named(r)
        hit = False
        if rel_path:
            hit = any(_path_used(p, rel_path) for p in found_paths)
        if not hit and parts:
            hit = (any(match.command_match(c, part) for c in commands for part in parts)
                   or any(_path_in(part, p) for p in found_paths for part in parts))
        if not hit and isinstance(prompt, str) and prompt:
            hit = (any(_path_in(prompt, p) for p in found_paths)
                   or any(_words_contain(prompt.lower(), c.lower()) for c in commands))
        if hit:
            out.append(r)
    return out


# ---------------------------------------------------------------- recording

def count_session(paths, gate, sid, rules):
    """At SessionStart: count this session once (not again on resume or compaction), add entries
    for live rules not met before, drop entries for rules no longer live. True if newly counted."""
    if not sid:
        return False
    fresh = []

    def mark(data):
        if not data.get("counted"):
            data["counted"] = True
            fresh.append(True)
    state.update_session(paths, sid, gate, mark)
    live = {r["id"] for r in rules if r.get("status") in ("active", "stale")}

    def change(data):
        if fresh:
            data["sessions"] += 1
        for rule_id in live:
            _entry(data, rule_id)
        for rule_id in [i for i in data["rules"] if i not in live]:
            del data["rules"][rule_id]
        return True
    _change(paths, gate, change)
    return bool(fresh)


def note(paths, gate, sid, recs, how):
    """Record that these rules were used this way in this session (once per rule, way and
    session). The session record keeps every use (read by /sayonce:why); usage.json keeps the
    per-session counts of kept rules. A delivery of an always-on rule isn't a use (Q1)."""
    if not sid or not recs or how not in HOWS:
        return
    try:
        _note(paths, gate, sid, recs, how)
    except Exception as exc:  # counting never gets in the way of a hook
        state.log_error(paths, gate, "usage." + how, exc)


def _note(paths, gate, sid, recs, how):
    ids = [r["id"] for r in recs if r.get("id")
           and not (how == "delivered" and (r.get("scope") or {}).get("always"))]
    uses = state.load_session(paths, sid).get("uses") or {}
    if all(how in (uses.get(i) or []) for i in ids):
        return
    new = []

    def change_session(data):
        current = data.setdefault("uses", {})
        for rule_id in ids:
            hows = current.setdefault(rule_id, [])
            if how not in hows:
                hows.append(how)
                new.append(rule_id)
    state.update_session(paths, sid, gate, change_session)
    kept = [i for i in new if i.startswith("sy-")]
    if not kept:
        return

    def change(data):
        for rule_id in kept:
            entry = _entry(data, rule_id)
            entry[how] = int(entry.get(how) or 0) + 1
            entry["last_seen"] = data["sessions"]
        return True
    _change(paths, gate, change)


def note_ids(paths, gate, sid, ids, how, rules=None):
    if not sid or not ids:
        return
    by_id = {r["id"]: r for r in (rules if rules is not None else store.load_rules(paths))}
    note(paths, gate, sid, [by_id.get(i) or {"id": i} for i in ids], how)


def keep(paths, gate, rule_id):
    def change(data):
        _entry(data, rule_id)["kept"] = data["sessions"]
        return True
    _change(paths, gate, change)


# ---------------------------------------------------------------- suggesting

def _idle(data, entry):
    """Finished sessions since the rule was last seen, kept, or met (the current one isn't
    finished: it may still use the rule)."""
    marks = [entry.get(k) for k in ("first", "last_seen", "kept") if entry.get(k) is not None]
    return max(data["sessions"] - 1 - max(marks), 0) if marks else 0


def not_seen(paths, rules, data=None):
    """[(rule, entry, idle sessions)] for active rules not seen in your last N sessions."""
    data = data or load(paths)
    out = []
    for r in rules:
        if r.get("status") != "active" or not r.get("id", "").startswith("sy-"):
            continue
        entry = data["rules"].get(r["id"])
        if not entry:
            continue
        if (r.get("scope") or {}).get("always") and not names_something(r):
            continue
        idle = _idle(data, entry)
        if idle >= UNUSED_AFTER_SESSIONS:
            out.append((r, entry, idle))
    return out


def to_suggest(paths, gate, rules):
    """The not-seen rules to raise at this session start: each once, then again only after
    another N sessions (9a Q1). Marks them suggested."""
    picked = []

    def change(data):
        for r, entry, idle in not_seen(paths, rules, data):
            last = entry.get("suggested")
            if last is None or data["sessions"] - int(last) > UNUSED_AFTER_SESSIONS:
                data["rules"][r["id"]]["suggested"] = data["sessions"]
                picked.append(r)
        return bool(picked)
    _change(paths, gate, change)
    return picked


def describe(entry, sessions):
    """"delivered in 3 sessions · matched in 1 · last seen 13 sessions ago"."""
    parts = []
    for how in HOWS:
        n = int(entry.get(how) or 0)
        if n:
            parts.append("%s in %d session%s" % ("used by name" if how == "named" else how, n, "" if n == 1 else "s"))
    if entry.get("last_seen") is None:
        since = max(sessions - 1 - int(entry.get("first") or 0), 0)
        parts.append("never seen in %d session%s" % (since, "" if since == 1 else "s"))
    else:
        parts.append("last seen %d sessions ago" % (sessions - int(entry["last_seen"])))
    return " · ".join(parts)
