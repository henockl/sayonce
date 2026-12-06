"""The user's own instruction files: CLAUDE.md, CLAUDE.local.md, .claude/CLAUDE.md and
.claude/rules/**/*.md, except sayonce's renders (approach job 5, Phase 7b).

sayonce only reads them. Changes are proposed to Claude, who makes them with Edit so the user
sees and accepts the diff.
"""
import json
import os
import re

from . import conditions, project, store
from .redact import Gate

ROOT_FILES = ("CLAUDE.md", "CLAUDE.local.md", os.path.join(".claude", "CLAUDE.md"))
CLAUDE_MD_BUDGET = 200
ALWAYS_ON_BUDGET = 30

_EXTENSIONS = ("js", "ts", "tsx", "jsx", "mjs", "cjs", "py", "rb", "go", "rs", "java", "kt", "json", "yaml",
               "yml", "toml", "md", "sh", "sql", "css", "scss", "html", "vue", "svelte", "lock", "ini", "cfg")
_TOKEN = re.compile(r"`([^`\n]+)`|(?<![\w/.:-])((?:[\w.-]+/)+[\w.-]*|[\w-]+\.(?:%s))(?![\w/])" % "|".join(_EXTENSIONS))
_HEADING = re.compile(r"^\s*(#|<!--|```|~~~|---\s*$|\|)")
_LEAD = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def files(paths):
    """Root-relative paths of the user's instruction files that exist."""
    out = [rel for rel in ROOT_FILES if os.path.isfile(os.path.join(paths.root, rel))]
    if os.path.isdir(paths.rules_dir):
        for base, dirs, names in os.walk(paths.rules_dir):
            dirs.sort()
            for name in sorted(names):
                full = os.path.join(base, name)
                if name.endswith(".md") and not paths.allowed(full):
                    out.append(os.path.relpath(full, paths.root))
    return out


def _read(paths, rel):
    try:
        with open(os.path.join(paths.root, rel), encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""


def _frontmatter_paths(text):
    """`paths:` from a .claude/rules file's frontmatter (a YAML list or a JSON array)."""
    if not text.startswith("---"):
        return [], 0
    end = text.find("\n---", 3)
    if end < 0:
        return [], 0
    head = text[3:end]
    globs = []
    m = re.search(r"^paths:\s*(\[.*\])\s*$", head, re.M)
    if m:
        try:
            globs = [g for g in json.loads(m.group(1)) if isinstance(g, str)]
        except ValueError:
            globs = re.findall(r"[\"']([^\"']+)[\"']", m.group(1))
    else:
        block = re.search(r"^paths:\s*\n((?:\s*-\s*.+\n?)+)", head, re.M)
        if block:
            globs = [g.strip().strip("\"'") for g in re.findall(r"-\s*(.+)", block.group(1))]
    return globs, head.count("\n") + 2


def lines(paths):
    """[(rel, line_number, text, globs)] for rule-like lines (not headings, code or comments)."""
    out = []
    gate = Gate(paths.root)
    for rel in files(paths):
        text = _read(paths, rel)
        globs, skip = _frontmatter_paths(text) if rel.startswith(".claude" + os.sep + "rules") else ([], 0)
        fence = False
        for n, line in enumerate(text.splitlines(), 1):
            if n <= skip:
                continue
            if line.strip().startswith(("```", "~~~")):
                fence = not fence
                continue
            if fence or not line.strip() or _HEADING.match(line):
                continue
            # Masked here, so no notice, overlap report or review can echo a secret from the file.
            out.append((rel, n, gate.scrub(_LEAD.sub("", line).strip())[0], globs))
    return out


def as_rules(paths):
    """Instruction lines shaped like rules, for the overlap check (job 5)."""
    out = []
    for rel, n, text, globs in lines(paths):
        if len(text.split()) < 3:
            continue
        scope = {"always": False, "paths": globs} if globs else {"always": True}
        out.append({"id": "%s line %d" % (rel, n), "text": text, "why": "", "scope": scope,
                    "file": rel, "line": n, "status": "active"})
    return out


def path_tokens(text):
    """Path-like tokens in one line: backticked text or words with a `/` or a file extension.
    Not URLs, globs, flags or anything with spaces."""
    found = []
    for m in _TOKEN.finditer(text):
        token = (m.group(1) or m.group(2) or "").strip().rstrip(".,;:)")
        if (not token or " " in token or "://" in token or any(c in token for c in "*?{}[]<>$")
                or token.startswith(("-", "~", "@")) or token in (".", "..")):
            continue
        if m.group(1) and "/" not in token and not re.search(r"\.(?:%s)$" % "|".join(_EXTENSIONS), token):
            continue  # a backticked word such as `npm` or `make check` isn't a path
        token = token.lstrip("./") if token.startswith("./") else token
        if token.startswith("/") or ".." in token.split("/"):
            continue
        found.append(token.rstrip("/"))
    return list(dict.fromkeys(found))


def dismissed(paths):
    try:
        with open(os.path.join(paths.store, "dismissed.json"), encoding="utf-8") as f:
            data = json.load(f)
        return {(d.get("file"), d.get("path")) for d in data if isinstance(d, dict)}
    except (OSError, ValueError, TypeError):
        return set()


def dismiss(paths, gate, rel, token):
    path = os.path.join(paths.store, "dismissed.json")
    with store.lock(paths, path):
        current = sorted(dismissed(paths) | {(store.guard_path(gate, rel, "--file"), store.guard_path(gate, token, "--path"))})
        store.write_text(paths, path, json.dumps([{"file": f, "path": p} for f, p in current], indent=2) + "\n", gate)


def _deleted_in(root, token):
    out = project._git(["log", "--diff-filter=D", "--format=%h", "-n", "1", "--", token], root)
    return out.splitlines()[0] if out else None


def stale_paths(paths):
    """[{file, line, path, to, commit}] for paths named in instruction files that are gone and
    that git history shows renamed (`to` set) or deleted. Live, made-up or dismissed: never."""
    git = conditions.Git(paths.root)
    if not git.available:
        return []
    skip = dismissed(paths)
    out, seen = [], {}
    for rel, n, text, _globs in lines(paths):
        for token in path_tokens(text):
            if (rel, token) in skip or os.path.exists(os.path.join(paths.root, token)):
                continue
            if token not in seen:
                hint = conditions.rename_hint(paths.root, token, git)
                seen[token] = ({"to": hint[0], "commit": hint[1]} if hint else
                               ({"to": None, "commit": _deleted_in(paths.root, token)}))
            info = seen[token]
            if info.get("commit"):
                out.append(dict(info, file=rel, line=n, path=token))
    return out


def budgets(paths, rules):
    """Budget notices: always-on render lines, CLAUDE.md length, rules duplicating a line."""
    from . import match
    notes = []
    always = [r for r in rules if r.get("status") in ("active", "stale") and (r.get("scope") or {}).get("always")]
    if len(always) > ALWAYS_ON_BUDGET:
        named = [r for r in sorted(always, key=lambda r: r.get("when") or "")
                 if match.mentions_path_or_command(r.get("text") or "")]
        notes.append("The always-on rules file has %d rules (budget %d). Rules that name a path or a command "
                     "could be scoped with `--merge ID --path ...` or `--command ...`: %s."
                     % (len(always), ALWAYS_ON_BUDGET, ", ".join(r["id"] for r in named[:8]) or "none found"))
    for rel in ROOT_FILES:
        text = _read(paths, rel)
        count = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        if count > CLAUDE_MD_BUDGET:
            notes.append("%s has %d lines; the Claude Code docs recommend under %d. Moving folder-specific "
                         "parts into rules would shorten it." % (rel, count, CLAUDE_MD_BUDGET))
    file_rules = as_rules(paths)
    for r in rules:
        if r.get("status") not in ("active", "stale"):
            continue
        for f in match.overlaps(r, file_rules)[:1]:
            notes.append("%s repeats or contradicts %s (\"%s\"). Ask the user which one to keep; sayonce "
                         "doesn't change their files." % (r["id"], f["rule"]["id"], f["rule"]["text"][:120]))
    return notes
