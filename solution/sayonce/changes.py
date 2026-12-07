"""Rule changes on a branch, for a PR description (Phase 9d): `sayonce changes --since REF`.

Compares the ledger (rules/ and archive/) at the merge-base of REF and HEAD with HEAD, or with the
files on disk under --worktree. Old versions are read through git (`ls-tree`, `cat-file`): nothing
is checked out, nothing is fetched.
"""
import json
import os
import subprocess

from . import render, store

LIVE = ("active", "stale")
GROUPS = (("added", "Added"), ("added_then_ended", "Added, then ended"),
          ("added_then_replaced", "Added, then replaced"), ("replaced", "Replaced"), ("ended", "Ended"),
          ("changed", "Changed"), ("blocked", "Blocked"), ("flagged_stale", "Flagged stale"),
          ("restored", "Restored"), ("overridden", "Overridden on this branch"))


def _git(root, args, data=None):
    try:
        out = subprocess.run(["git"] + args, cwd=root, input=data, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def _store_prefixes(paths):
    top = (_git(paths.root, ["rev-parse", "--show-toplevel"]) or b"").decode().strip()
    if not top:
        raise store.UsageError("sayonce changes needs a git repository")
    top = os.path.realpath(top)
    return [os.path.relpath(os.path.realpath(d), top).replace(os.sep, "/") for d in (paths.rules, paths.archive)]


def ledger_at(paths, commit):
    """{id: record} as committed at `commit`."""
    prefixes = _store_prefixes(paths)
    listing = _git(paths.root, ["ls-tree", "-r", "--name-only", commit, "--"] + prefixes)
    if listing is None:
        return {}
    names = [n for n in listing.decode("utf-8", "surrogateescape").splitlines() if n.endswith(".json")]
    if not names:
        return {}
    top = (_git(paths.root, ["rev-parse", "--show-toplevel"]) or b"").decode().strip()
    raw = _git(top, ["cat-file", "--batch"], ("".join("%s:%s\n" % (commit, n) for n in names)).encode())
    out, i = {}, 0
    while raw and i < len(raw):
        nl = raw.index(b"\n", i)
        header = raw[i:nl].split()
        i = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        body, i = raw[i:i + size], i + size + 1
        try:
            rec = json.loads(body.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("id"):
            out[rec["id"]] = rec
    return out


def ledger_on_disk(paths):
    return {r["id"]: r for r in store.load_rules(paths, include_archive=True)}


def uncommitted(paths):
    """True if rules/ or archive/ differ from HEAD (changed, added or deleted files)."""
    out = _git(paths.root, ["status", "--porcelain", "--untracked-files=all", "--"] + _store_prefixes(paths))
    return bool(out and out.strip())


def resolve_base(paths, ref):
    if _git(paths.root, ["rev-parse", "--verify", "-q", ref + "^{commit}"]) is None:
        raise store.UsageError("no such ref: %s" % ref)
    base = _git(paths.root, ["merge-base", ref, "HEAD"])
    if base is None:
        raise store.UsageError("%s and HEAD have no common history" % ref)
    return base.decode().strip()


# ---------------------------------------------------------------- describing

def _short(rec):
    return '"%s"' % render._sentence(rec.get("text") or "").rstrip(".")


def _scope(rec):
    scope = rec.get("scope") or {}
    if scope.get("always"):
        return "everywhere"
    bits = ["`%s`" % p for p in scope.get("paths") or []] + ["`%s`" % c for c in scope.get("commands") or []]
    bits += ["tasks about %s" % k for k in scope.get("keywords") or []]
    return ", ".join(bits) or "everywhere"


def _check(rec):
    c = rec.get("check") or {}
    return "%s `%s`" % ({"command": "forbids the command", "path": "forbids editing", "content": "forbids the text"}
                         .get(c.get("kind"), c.get("kind")), c.get("pattern")) if c else "no check"


def _ends(rec):
    return ((rec.get("ends") or {}).get("text") or "no end condition")


def _last(rec, event):
    return next((h for h in reversed(rec.get("history") or []) if h.get("event") == event), {})


def _added_line(rec):
    extra = ["applies %s" % ("everywhere" if _scope(rec) == "everywhere" else "to " + _scope(rec))]
    if rec.get("check"):
        extra.append(("blocked: " if rec["check"].get("escalated") else "") + _check(rec))
    if (rec.get("ends") or {}).get("text"):
        extra.append("until " + rec["ends"]["text"])
    return "%s %s. Why: %s (%s, %s; %s)" % (
        rec["id"], render._sentence(rec["text"]).rstrip("."), render._sentence(rec.get("why") or ""),
        rec.get("who") or "user", (rec.get("when") or "")[:10], "; ".join(extra))


def _ended_why(rec):
    h = _last(rec, "ended")
    because = render._sentence(h.get("because") or "").rstrip(".")
    if h.get("auto"):
        return "ended: %s" % because
    return "ended by %s: %s" % (h.get("by") or "someone", because)


def _changes(old, new):
    out = []
    if (old.get("text"), old.get("why")) != (new.get("text"), new.get("why")):
        if old.get("text") != new.get("text"):
            out.append("now reads %s (was %s)" % (_short(new), _short(old)))
        if old.get("why") != new.get("why"):
            out.append("reason now: %s" % render._sentence(new.get("why") or "").rstrip("."))
    if _scope(old) != _scope(new):
        out.append("applies %s (was %s)" % (_scope(new) if _scope(new) == "everywhere" else "to " + _scope(new),
                                            _scope(old)))
    oc, nc = dict(old.get("check") or {}), dict(new.get("check") or {})
    oc.pop("escalated", None)
    nc.pop("escalated", None)
    if oc != nc:
        out.append("%s (was: %s)" % (_check(new), _check(old)) if oc else _check(new) + " (new check)")
    if (old.get("ends") or {}) != (new.get("ends") or {}):
        out.append("until %s (was: %s)" % (_ends(new), _ends(old)))
    if old.get("instead") != new.get("instead"):
        out.append("instead: %s" % (new.get("instead") or "nothing"))
    op = {c.get("path") for c in old.get("project_checks") or []}
    np_ = {c.get("path") for c in new.get("project_checks") or []}
    if np_ - op:
        out.append("checked by %s" % ", ".join("`%s`" % p for p in sorted(np_ - op)))
    if op - np_:
        out.append("no longer checked by %s" % ", ".join("`%s`" % p for p in sorted(op - np_)))
    return out


def classify(before, after):
    """{group: [line]} for the rules that differ between two ledgers."""
    groups = {key: [] for key, _ in GROUPS}
    for rule_id in sorted(set(before) | set(after), key=lambda i: store.order_key({"id": i})):
        old, new = before.get(rule_id), after.get(rule_id)
        if not new:
            continue  # a rule file deleted outright: not something sayonce does
        status = new.get("status")
        if not old:
            if status in LIVE:
                groups["added"].append(_added_line(new))
            elif status == "ended":
                groups["added_then_ended"].append("%s %s: %s." % (rule_id, _short(new), _ended_why(new)))
            elif status == "superseded":
                groups["added_then_replaced"].append("%s %s: replaced by %s." % (
                    rule_id, _short(new), _last(new, "superseded").get("replaced_by") or "a newer rule"))
        else:
            was = old.get("status")
            if was in LIVE and status == "ended":
                groups["ended"].append("%s %s: %s." % (rule_id, _short(new), _ended_why(new)))
            elif was in LIVE and status == "superseded":
                groups["replaced"].append("%s %s: replaced by %s." % (
                    rule_id, _short(new), _last(new, "superseded").get("replaced_by") or "a newer rule"))
            elif was not in LIVE and status in LIVE:
                groups["restored"].append("%s %s: live again (was %s)." % (rule_id, _short(new), was))
            elif was in LIVE and status in LIVE:
                diffs = _changes(old, new)
                if diffs:
                    groups["changed"].append("%s %s: %s." % (rule_id, _short(new), "; ".join(diffs)))
                if not (old.get("check") or {}).get("escalated") and (new.get("check") or {}).get("escalated"):
                    h = _last(new, "escalated")
                    how = ("after %s breaches" % h["after"]) if h.get("after") else "by %s" % (h.get("by") or "someone")
                    groups["blocked"].append("%s %s: blocked %s." % (rule_id, _short(new), how))
                if was == "active" and status == "stale":
                    missing = ", ".join("`%s`" % m for m in _last(new, "stale").get("missing") or [])
                    groups["flagged_stale"].append("%s %s: %s no longer exists." % (rule_id, _short(new), missing or "what it refers to"))
                elif was == "stale" and status == "active":
                    groups["restored"].append("%s %s: no longer stale." % (rule_id, _short(new)))
        if status == "undone":
            continue
        fresh = (new.get("history") or [])[len((old or {}).get("history") or []):]
        overrides = [h for h in fresh if h.get("event") == "overridden"]
        if overrides:
            n = len(overrides)
            groups["overridden"].append("%s: %s, by %s." % (
                rule_id, {1: "once", 2: "twice"}.get(n, "%d times" % n),
                ", ".join(dict.fromkeys(h.get("by") or "someone" for h in overrides))))
    return groups


def report(paths, ref, worktree=False):
    base = resolve_base(paths, ref)
    before = ledger_at(paths, base)
    after = ledger_on_disk(paths) if worktree else ledger_at(paths, "HEAD")
    return {"since": ref, "base": base, "worktree": worktree, "groups": classify(before, after),
            "uncommitted_left_out": (not worktree) and uncommitted(paths)}


def markdown(rep):
    lines = ["### Project rules (sayonce) changed since %s" % rep["since"]]
    any_group = False
    for key, title in GROUPS:
        if rep["groups"][key]:
            any_group = True
            lines += ["", "**%s**" % title] + ["- " + line for line in rep["groups"][key]]
    if not any_group:
        lines = ["No project rule changes since %s." % rep["since"]]
    if rep["uncommitted_left_out"]:
        lines += ["", "Not included: uncommitted rule changes (`sayonce changes --since %s --worktree` "
                      "includes them)." % rep["since"]]
    return "\n".join(lines)
