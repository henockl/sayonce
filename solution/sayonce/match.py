"""Text and scope matching (approach 7.1). Phase 2: the overlap check of job 5.

Overlap = normalised word overlap (Jaccard) between two rules whose scopes meet, with a lower
bar when the two point in opposite directions ("use X" vs "don't use X").
"""
import re

from . import OVERLAP_OPPOSITE, OVERLAP_SIMILAR, OVERLAP_MAX_CANDIDATES

_WORD = re.compile(r"[a-z0-9_]+(?:'[a-z]+)?")
_STOP = set("""
a an the to of in on for with and or but is are be been being it its this that these those
we our us you your i me my all any each by at as from into onto than then so was were has have
had do does did will would should must can could may might shall please always never just also
here there when where which who what how about over under via per one very more most only
not no don't dont avoid stop without instead rather
""".split())
_NEGATIONS = re.compile(r"^\s*(?:please\s+)?(?:don'?t|do not|never|avoid|stop|no)\b"
                        r"|\b(?:must not|mustn'?t|should not|shouldn'?t|do not|don'?t|never)\b", re.I)
_WILDCARD = re.compile(r"[*?\[{]")


def _stem(word):
    for suffix, repl in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: len(word) - len(suffix)] + repl
    return word


_IRREGULAR = {"using": "use", "used": "use", "uses": "use", "ran": "run", "running": "run",
              "wrote": "write", "written": "write", "writing": "write"}


def words(text):
    out = set()
    for w in _WORD.findall((text or "").lower()):
        if w in _STOP:
            continue
        out.add(_IRREGULAR.get(w) or _stem(w))
    return out


def negative(text):
    """True if the rule's main clause forbids rather than prescribes."""
    first_clause = re.split(r"[,;:(]", text or "", maxsplit=1)[0]
    return bool(_NEGATIONS.search(first_clause))


def normalise(rec):
    text = rec.get("text") or ""
    joined = " ".join(filter(None, [text, rec.get("instead")]))
    return words(joined), negative(text)


# ---------------------------------------------------------------- scopes

def _fixed_segments(glob):
    """The path segments before the first wildcard: 'src/api/**' -> ['src', 'api']."""
    glob = glob.strip().lstrip("./")
    m = _WILDCARD.search(glob)
    fixed = glob[: m.start()] if m else glob
    segs = [s for s in fixed.split("/") if s]
    if m and fixed and not fixed.endswith("/"):
        segs = segs[:-1]  # a partial segment such as 'src/foo*'
    return segs


def globs_meet(a, b):
    sa, sb = _fixed_segments(a), _fixed_segments(b)
    n = min(len(sa), len(sb))
    return sa[:n] == sb[:n]


def _first_word(pattern):
    parts = (pattern or "").strip().split()
    return parts[0].lower() if parts else ""


def scopes_meet(a, b):
    """Whether two rules can apply to the same work, so they are compared at all (Q4)."""
    a, b = a or {}, b or {}
    if a.get("always") or b.get("always"):
        return True
    if any(globs_meet(x, y) for x in a.get("paths") or [] for y in b.get("paths") or []):
        return True
    if any(_first_word(x) and _first_word(x) == _first_word(y)
           for x in a.get("commands") or [] for y in b.get("commands") or []):
        return True
    ka = {k.lower() for k in a.get("keywords") or []}
    return bool(ka & {k.lower() for k in b.get("keywords") or []})


# ---------------------------------------------------------------- overlap

def score(a, b):
    wa, na = normalise(a)
    wb, nb = normalise(b)
    if not wa or not wb:
        return 0.0, na != nb
    return len(wa & wb) / float(len(wa | wb)), na != nb


def overlaps(new, active):
    """Active rules the new one repeats or contradicts, best first (at most 3)."""
    found = []
    for rec in active:
        if rec.get("id") == new.get("id") or not scopes_meet(new.get("scope"), rec.get("scope")):
            continue
        s, opposite = score(new, rec)
        if s >= OVERLAP_SIMILAR or (opposite and s >= OVERLAP_OPPOSITE):
            found.append({"rule": rec, "score": round(s, 2),
                          "relation": "opposite" if opposite else "similar"})
    found.sort(key=lambda f: -f["score"])
    return found[:OVERLAP_MAX_CANDIDATES]


# ---------------------------------------------------------------- globs (job 3)

_GLOB_CACHE = {}


def _glob_regex(pattern):
    out, i, n = [], 0, len(pattern)
    while i < n:
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "{":
            end = pattern.find("}", i)
            if end == -1:
                out.append(re.escape(c))
                i += 1
            else:
                alts = pattern[i + 1:end].split(",")
                out.append("(?:%s)" % "|".join(_glob_regex(a) for a in alts))
                i = end + 1
        elif c == "[":
            end = pattern.find("]", i + 1)
            if end == -1:
                out.append(re.escape(c))
                i += 1
            else:
                body = pattern[i + 1:end]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[%s]" % body.replace("\\", "\\\\"))
                i = end + 1
        else:
            out.append(re.escape(c))
            i += 1
    return "".join(out)


def glob_match(pattern, rel_path):
    """Root-relative glob match: ** (any depth, including none), *, ?, {a,b}, [...]."""
    if not rel_path or rel_path.startswith("../") or rel_path.startswith("/"):
        return False
    pattern = pattern.strip().lstrip("/")
    while pattern.startswith("./"):
        pattern = pattern[2:]
    rx = _GLOB_CACHE.get(pattern)
    if rx is None:
        rx = _GLOB_CACHE[pattern] = re.compile(_glob_regex(pattern) + r"\Z")
    return bool(rx.match(rel_path))


# ---------------------------------------------------------------- Bash commands (jobs 3, 4, 6)

_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = ("time", "nohup", "command", "exec")
_SUDO_ARG_OPTIONS = ("-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U")


def _raw_parts(command):
    """Split on && || ; | & newlines ( ) $( and backticks, outside quotes."""
    parts, cur, quote, i, n = [], [], None, 0, len(command)
    while i < n:
        c = command[i]
        if quote:
            cur.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                cur.append(command[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            cur.append(c + command[i + 1])
            i += 2
            continue
        if c in "'\"":
            quote = c
            cur.append(c)
            i += 1
            continue
        if c == "&" and (i > 0 and command[i - 1] in "<>" or command[i + 1:i + 2] == ">"):
            cur.append(c)  # a redirect such as 2>&1 or &>file, not a separator
            i += 1
            continue
        if c in ";|&\n()`" or command.startswith("$(", i):
            parts.append("".join(cur))
            cur = []
            i += 2 if command.startswith("$(", i) or command[i:i + 2] in ("&&", "||") else 1
            continue
        cur.append(c)
        i += 1
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def _leading_assignments(words):
    """[(name, value)] set in front of the command: `A=1 cmd` and `env A=1 cmd`."""
    out = []
    rest = list(words)
    if rest and rest[0] == "env":
        rest = rest[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
    for w in rest:
        if not _ASSIGNMENT.match(w):
            break
        name, _, value = w.partition("=")
        out.append((name, value))
    return out


def _strip_wrappers(words):
    while words:
        w = words[0]
        if _ASSIGNMENT.match(w):
            words = words[1:]
        elif w == "env":
            words = words[1:]
            while words and (words[0].startswith("-") or _ASSIGNMENT.match(words[0])):
                words = words[1:]
        elif w == "sudo":
            words = words[1:]
            while words and words[0].startswith("-"):
                takes_arg = words[0] in _SUDO_ARG_OPTIONS
                words = words[2:] if takes_arg else words[1:]
        elif w in _WRAPPERS:
            words = words[1:]
        else:
            break
    return words


def split_command(command):
    """The simple commands inside a Bash command line, normalised ('npm test -- --watch')."""
    return [part for part, _ in split_command_env(command)]


def split_command_env(command):
    """split_command, with the variables each part sets in front of it: [(part, [(name, value)])].
    Matching ignores the variables (`A=1 npm test` is `npm test`); learning uses them (job 4)."""
    import shlex
    out = []
    for raw in _raw_parts(command or ""):
        try:
            words = shlex.split(raw)
        except ValueError:
            words = raw.split()
        assigned = _leading_assignments(words)
        words = _strip_wrappers(words)
        if not words or words[0] == "cd":
            continue
        if "/" in words[0]:
            words[0] = words[0].rsplit("/", 1)[-1] or words[0]
        out.append((" ".join(words), assigned))
    return out


def command_match(pattern, part):
    """`npm *` and `Bash(npm *)` alike; * spans spaces; no wildcard = exact or word prefix."""
    pattern = (pattern or "").strip()
    if pattern.startswith("Bash(") and pattern.endswith(")"):
        pattern = pattern[5:-1].strip()
    pattern = " ".join(pattern.split())
    if not pattern:
        return False
    if "*" not in pattern and "?" not in pattern:
        return part == pattern or part.startswith(pattern + " ")
    if pattern.endswith(" *") and part == pattern[:-2]:
        return True
    rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return bool(re.match(rx + r"\Z", part))


# ---------------------------------------------------------------- which rules apply

def _scoped_live(rules):
    return [r for r in rules if r.get("status") in ("active", "stale")
            and not (r.get("scope") or {}).get("always")]


def rules_for_path(rules, rel_path):
    return [r for r in _scoped_live(rules)
            if any(glob_match(g, rel_path) for g in (r.get("scope") or {}).get("paths") or [])]


def rules_for_command(rules, command):
    """[(rule, the part it matched)] for every part of a (possibly chained) command."""
    found, seen = [], set()
    parts = split_command(command)
    for r in _scoped_live(rules):
        for part in parts:
            if r["id"] not in seen and any(command_match(p, part)
                                           for p in (r.get("scope") or {}).get("commands") or []):
                found.append((r, part))
                seen.add(r["id"])
    return found


_PATHISH = re.compile(r"`[^`]+`|\b[\w.-]+/[\w./*-]*|\b[\w-]+\.(?:js|ts|tsx|py|go|rs|rb|json|ya?ml|toml|md|sh|sql|css)\b")
_COMMANDISH = re.compile(r"\b(?:npm|pnpm|yarn|bun|npx|make|git|pytest|python3?|uv|cargo|go|docker|kubectl|terraform)\b")


def mentions_path_or_command(text):
    """A rule that names a path or a command could be scoped (budget suggestions, Phase 7b)."""
    return bool(_PATHISH.search(text or "") or _COMMANDISH.search(text or ""))
