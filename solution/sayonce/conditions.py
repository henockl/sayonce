"""End conditions and anchor checks (approach job 2).

Every condition gives one of: met (the rule ends), not_met, or needs_person (the engine can't
tell, so the notice asks the user and the rule stays active). sayonce never fetches: a merge
made on the remote is seen after a pull.
"""
import datetime
import os
import re

from . import project, store


class Git:
    """Cached git lookups for one evaluation pass."""

    def __init__(self, root):
        self.root = root
        self.available = project.git_toplevel(root) is not None
        self._cache = {}

    def _memo(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def resolve(self, ref):
        if not self.available or not ref:
            return None
        return self._memo(("rev", ref), lambda: project._git(
            ["rev-parse", "-q", "--verify", ref + "^{commit}"], self.root))

    def default_branch(self):
        """(name, commit) of origin/HEAD, else local main, else master; None if none exists."""
        def find():
            if not self.available:
                return None
            head = project._git(["symbolic-ref", "-q", "refs/remotes/origin/HEAD"], self.root)
            candidates = ([head] if head else []) + ["refs/heads/main", "refs/heads/master"]
            for ref in candidates:
                sha = self.resolve(ref)
                if sha:
                    return ref.replace("refs/heads/", "").replace("refs/remotes/", ""), sha
            return None
        return self._memo("default", find)

    def is_ancestor(self, a, b):
        return project.git_status(["merge-base", "--is-ancestor", a, b], self.root)

    def branch_tip(self, name):
        return self.resolve("refs/heads/" + name) or self.resolve("refs/remotes/origin/" + name)

    def branch_exists(self, name):
        if self.resolve("refs/heads/" + name):
            return True
        refs = project._git(["for-each-ref", "--format=%(refname)", "refs/remotes/"], self.root) or ""
        return any(r.split("/", 3)[-1] == name for r in refs.splitlines())

    def merge_naming(self, branch, default_sha, base=None):
        """Short commit of a merge in the default branch's history that names `branch`."""
        span = "%s..%s" % (base, default_sha) if base else default_sha
        log = project._git(["log", "--merges", "--format=%h %s", span], self.root) or ""
        rx = re.compile(r"(?<![\w.-])(?:origin/)?" + re.escape(branch) + r"(?![\w-])")
        for line in log.splitlines():
            sha, _, subject = line.partition(" ")
            if rx.search(subject):
                return sha
        return None

    def short(self, sha):
        return (sha or "")[:7]


def _today():
    return datetime.date.today()


def default_base(root):
    """The default branch's commit now, recorded as ends.base for branch_merged (Phase 4, Q2)."""
    found = Git(root).default_branch()
    return found[1] if found else None


def evaluate(root, rec, git=None, today=None):
    """{'outcome': met | not_met | needs_person | manual, 'reason': str or None}."""
    ends = rec.get("ends") or {}
    kind, value = ends.get("type"), ends.get("value")
    git = git or Git(root)
    today = today or _today()

    def result(outcome, reason=None):
        return {"outcome": outcome, "reason": reason}

    if not kind:
        return result("not_met")
    if kind == "manual":
        return result("manual", ends.get("text"))
    if kind == "date":
        try:
            until = datetime.date.fromisoformat(value)
        except (TypeError, ValueError):
            return result("needs_person", "its end date %r can't be read" % value)
        return result("met", "its end date %s has passed" % value) if today > until else result("not_met")
    if kind in ("path_exists", "path_missing"):
        exists = os.path.exists(os.path.join(root, value or ""))
        if exists == (kind == "path_exists"):
            return result("met", "%s %s" % (value, "now exists" if exists else "no longer exists"))
        return result("not_met")
    if kind in ("branch_merged", "branch_exists", "tag_exists"):
        if not git.available:
            return result("needs_person", "this folder isn't a git repository")
        if kind == "tag_exists":
            return result("met", "tag %s exists" % value) if git.resolve("refs/tags/" + value) else result("not_met")
        if kind == "branch_exists":
            return result("met", "branch %s exists" % value) if git.branch_exists(value) else result("not_met")
        found = git.default_branch()
        if not found:
            return result("needs_person", "no default branch (origin/HEAD, main or master) was found")
        default, default_sha = found
        base = git.resolve(ends.get("base")) if ends.get("base") else None
        tip = git.branch_tip(value)
        if tip:
            if not git.is_ancestor(tip, default_sha):
                return result("not_met")
            if base and git.is_ancestor(tip, base):
                return result("not_met")  # nothing of its own has been merged since it was recorded
            if base:
                return result("met", "branch %s was merged into %s (%s)" % (value, default, git.short(tip)))
        merge = git.merge_naming(value, default_sha, base)
        if merge:
            return result("met", "a merge of %s is in %s (%s)" % (value, default, merge))
        if tip:
            return result("not_met")
        return result("needs_person", "branch %s is gone and no merge commit in %s names it "
                                      "(a squash merge, perhaps)" % (value, default))
    return result("needs_person", "sayonce can't check %s conditions yet" % kind)


# ---------------------------------------------------------------- anchors

def missing_anchors(root, rec):
    return [a for a in rec.get("anchors") or [] if not os.path.exists(os.path.join(root, a))]


def rename_hint(root, path, git=None):
    """(new path, short commit) if git history shows `path`, or a folder holding it, renamed."""
    git = git or Git(root)
    if not git.available:
        return None
    # No pathspec: limiting the log to the old path hides the rename (git then sees a deletion).
    log = git._memo("renames", lambda: project._git(
        ["log", "-M", "--diff-filter=R", "--name-status", "--format=@%h", "-n", "500"], root) or "")
    sha = None
    for line in log.splitlines():
        if line.startswith("@"):
            sha = line[1:]
            continue
        bits = line.split("\t")
        if len(bits) != 3 or not bits[0].startswith("R"):
            continue
        old, new = bits[1], bits[2]
        if old == path:
            target = new
        elif old.startswith(path.rstrip("/") + "/"):
            rest = old[len(path.rstrip("/")):]
            if not new.endswith(rest):
                continue
            target = new[: len(new) - len(rest)]
        else:
            continue
        if os.path.exists(os.path.join(root, target)):
            return target, sha
    return None


def scope_anchors(root, globs):
    """The fixed part of each path pattern up to its first wildcard, in whole segments, if it
    exists now (Phase 4, Q3): src/**/*.test.ts -> src; **/*.md -> none."""
    out = []
    for g in globs or []:
        m = re.search(r"[*?\[{]", g)
        fixed = g[: m.start()] if m else g
        segs = [s for s in fixed.split("/") if s]
        if m and fixed and not fixed.endswith("/"):
            segs = segs[:-1]
        anchor = "/".join(segs)
        if anchor and anchor not in out and os.path.exists(os.path.join(root, anchor)):
            out.append(anchor)
    return out


# ---------------------------------------------------------------- one pass over the ledger

def check_all(paths, gate, today=None):
    """Evaluate every live rule: end met ones, flag or restore stale ones. Returns a report."""
    root = paths.root
    git = Git(root)
    report = {"ended": [], "stale": [], "restored": [], "needs_person": [], "manual": [], "newly_stale": []}
    for rec in store.load_rules(paths):
        if rec.get("status") not in ("active", "stale"):
            continue
        verdict = evaluate(root, rec, git, today)
        if verdict["outcome"] == "met":
            ended = store.auto_end(paths, rec["id"], verdict["reason"], gate)
            if ended:
                report["ended"].append((ended, verdict["reason"]))
            continue
        if verdict["outcome"] == "needs_person":
            report["needs_person"].append((rec, verdict["reason"]))
        elif verdict["outcome"] == "manual":
            report["manual"].append(rec)
        missing = missing_anchors(root, rec)
        if missing:
            hints = {}
            for a in missing:
                hint = rename_hint(root, a, git)
                if hint:
                    hints[a] = {"to": hint[0], "commit": hint[1]}
            if rec.get("status") == "active":
                rec = store.mark_stale(paths, rec["id"], missing, hints, gate) or rec
                report["newly_stale"].append(rec["id"])
            report["stale"].append((rec, missing, hints))
        elif rec.get("status") == "stale":
            restored = store.restore(paths, rec["id"], gate)
            if restored:
                report["restored"].append(restored)
    return report
