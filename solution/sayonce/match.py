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
