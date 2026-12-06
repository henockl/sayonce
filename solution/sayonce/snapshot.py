"""A content snapshot of the working tree (Phase 9b, the user's change to the verification step).

/sayonce:project-check plants a violation to show a new check fails, then removes it. To show the
tree is back as it was, `git status` isn't enough: a file can be "modified" before and after with
different content, and `git checkout` would silently drop the user's own uncommitted changes. So
`sayonce snapshot` records, for every changed, staged or untracked file, a hash of its content and
of its staged version, plus HEAD. Files outside that set are identical to HEAD, so comparing two
snapshots over the union of their sets covers the whole tree.

Only paths and hashes are kept (local/snapshot.json, git-ignored). `.env` files are fingerprinted by
size and modification time, never read.
"""
import hashlib
import json
import os
import subprocess

from . import store


def _git(root, args):
    try:
        out = subprocess.run(["git"] + args, cwd=root, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def _changed(root):
    """Paths changed, staged, deleted or untracked relative to HEAD (both sides of a rename)."""
    raw = _git(root, ["status", "--porcelain=v1", "-z", "--untracked-files=all"])
    if raw is None:
        raise store.UsageError("sayonce snapshot needs a git repository")
    items = raw.decode("utf-8", "surrogateescape").split("\0")
    out, i = [], 0
    while i < len(items):
        entry = items[i]
        i += 1
        if len(entry) < 4:
            continue
        out.append(entry[3:])
        if entry[0] in "RC":  # the next item is the rename's source
            if i < len(items) and items[i]:
                out.append(items[i])
            i += 1
    return sorted(set(out))


def _staged(root, rels):
    if not rels:
        return {}
    raw = _git(root, ["ls-files", "-s", "-z", "--"] + rels) or b""
    out = {}
    for entry in raw.decode("utf-8", "surrogateescape").split("\0"):
        if "\t" in entry:
            meta, rel = entry.split("\t", 1)
            out[rel] = meta.split()[1]
    return out


def _content(root, rel):
    full = os.path.join(root, rel)
    if os.path.basename(rel).startswith(".env"):
        try:
            st = os.stat(full)
            return "env:%d:%d" % (st.st_size, st.st_mtime_ns)
        except OSError:
            return "missing"
    if os.path.isdir(full):
        return "dir"
    try:
        h = hashlib.sha256()
        with open(full, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return "missing"


def take(paths, gate):
    """{"head": sha or None, "files": {rel: "staged-blob|content-hash"}}. A file name that looks
    like a secret is kept masked (the same way each time, so comparing still works)."""
    root = paths.root
    # sayonce's own files (its store and generated rule files) change through its CLI during the
    # very steps being checked (a link, an override's history): they aren't the user's work.
    rels = [r for r in _changed(root) if not paths.allowed(os.path.join(root, r))]
    staged = _staged(root, rels)
    head = (_git(root, ["rev-parse", "-q", "--verify", "HEAD"]) or b"").decode().strip() or None
    return {"head": head, "files": {gate.scrub(rel)[0]: "%s|%s" % (staged.get(rel, "-"), _content(root, rel))
                                    for rel in rels}}


def _file(paths):
    return os.path.join(paths.local, "snapshot.json")


def save(paths, gate):
    snap = take(paths, gate)
    os.makedirs(paths.local, exist_ok=True)
    store.write_text(paths, _file(paths), json.dumps(snap, indent=2, sort_keys=True) + "\n", gate)
    return snap


def load(paths):
    try:
        with open(_file(paths), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        raise store.UsageError("no snapshot yet: run `sayonce snapshot` before changing anything")


def _excepted(rel, excepts):
    return any(rel == e or rel.startswith(e.rstrip("/") + "/") for e in excepts)


def compare(paths, gate, excepts=()):
    """(differences [(rel, how)], excepted files that had uncommitted changes before, head note)."""
    before = load(paths)
    now = take(paths, gate)
    excepts = [store._relative(paths.root, e, "--except") for e in excepts]
    old, new = before.get("files") or {}, now["files"]
    diffs, dirty_excepted = [], []
    for rel in sorted(set(old) | set(new)):
        if _excepted(rel, excepts):
            if rel in old:
                dirty_excepted.append(rel)
            continue
        if old.get(rel) == new.get(rel):
            continue
        if rel not in old:
            if new[rel].endswith("|missing"):
                how = "deleted since the snapshot"
            elif new[rel].startswith("-|"):
                how = "added since the snapshot"
            else:
                how = "changed since the snapshot"
        elif rel not in new:
            how = "back to the committed version (its uncommitted changes are gone)"
        else:
            how = "content differs from the snapshot"
        diffs.append((rel, how))
    head = None
    if before.get("head") != now["head"]:
        head = "HEAD moved from %s to %s" % ((before.get("head") or "none")[:10], (now["head"] or "none")[:10])
    return diffs, dirty_excepted, head
