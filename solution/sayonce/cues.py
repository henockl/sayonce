"""Cheap cue detection on the user's prompt (approach job 1; later also jobs 6 and session-only).

No model calls: word patterns only. The result is a flag and the cue kinds that fired; the
prompt text itself is never returned or kept. The session's Claude makes the final call on
whether a flagged message really holds a lasting decision.
"""
import re

PROMPT_LIMIT = 4000

# A sentence with one of these is flagged on its own.
_STRONG = [re.compile(p, re.I) for p in (
    r"\bfrom now on\b", r"\bgoing forward\b", r"\bfrom here on\b", r"\bhenceforth\b",
    r"\bdon'?t ever\b", r"\bnever ever\b",
    r"\bwe (?:always |never |usually )?(?:use|don'?t|do not|prefer|stick with|keep)\b",
    r"\bwe(?:'ve| have)? (?:decided|agreed|switched|moved|settled)\b",
    r"\bwe(?:'re| are) (?:dropping|moving to|switching to|standardi[sz]ing on)\b",
    r"\blet'?s (?:go with|stick with|not)\b",
    r"\b(?:the|our) (?:rule|convention|policy|standard) (?:is|here is)\b",
    r"\bleave\b[^.!?]{1,60}\balone\b",
    r"\bstop (?:using|adding|doing|writing|putting|calling|creating)\b",
    r"^\s*(?:no|nope),? (?:use|we|don'?t|do not|always|never)\b",
    r"^\s*prefer\b", r"\bwe prefer\b",
)]

# "always" / "never" count as strong unless they describe something ("it always fails").
_ALWAYS_NEVER = re.compile(r"(?:^|\b(\w+)\W+)(always|never)\b", re.I)
_DESCRIPTIVE_SUBJECTS = {"i", "it", "this", "that", "which", "he", "she", "they", "you",
                         "loop", "function", "test", "build", "code", "thing"}

# These need a second signal: a reason, a project word, or another weak cue.
_WEAK = {
    "dont": re.compile(r"\b(?:don'?t|do not|must not|mustn'?t|should not|shouldn'?t)\b(?! (?:worry|bother|mind)\b)", re.I),
    "lets": re.compile(r"\blet'?s\b", re.I),
    "will": re.compile(r"\bwe'?ll\b|\bwe will\b", re.I),
    "use": re.compile(r"\buse\b", re.I),
    "prefer": re.compile(r"\bprefer\b", re.I),
    "must": re.compile(r"\b(?:must|should|needs? to|has to|have to)\b", re.I),
    "avoid": re.compile(r"\bavoid\b", re.I),
    "instead": re.compile(r"\binstead of\b|\brather than\b|, not \w", re.I),
    "until": re.compile(r"\buntil\b|\btill\b", re.I),
    "keep": re.compile(r"\bkeep\b|\bfrozen\b|\bfreeze\b", re.I),
    "every": re.compile(r"\bevery\b|\beach time\b|\bwhenever\b", re.I),
    "sure": re.compile(r"\bmake sure\b|\bbe sure to\b", re.I),
}

_REASON = re.compile(
    r"\bbecause\b|\bsince\b|\bthe reason\b|\bso that\b|\botherwise\b|\bdue to\b|\bfor (?:gdpr|compliance|security|legal)\b"
    r"|\bso (?:don'?t|do not|we|never|always|use)\b|\bas (?:it|they|that|the)\b", re.I)
_PROJECT_WORD = re.compile(r"`[^`]+`|\b[\w-]+/[\w./*-]*|\b[\w-]+\.(?:js|ts|tsx|jsx|py|rb|go|rs|java|json|ya?ml|toml|md|sh|sql|css|html)\b", re.I)
_SMALL_TALK = re.compile(r"\b(?:thanks|thank you|thx|great|nice|awesome|helpful|love|cool|perfect|lol|disappoint)\b", re.I)

# Weak cues pointing at the code in front of us are one-off requests ("use a set here").
_LOCAL = re.compile(r"\bhere\b|\bthis (?:function|file|one|loop|case|line|method|class)\b", re.I)

_FENCE = re.compile(r"```.*?(?:```|$)", re.S)
_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")


def _sentences(prompt):
    text = _FENCE.sub(" ", prompt[:PROMPT_LIMIT])
    lines = [l for l in text.splitlines() if not l.lstrip().startswith(">")]
    for part in _SPLIT.split("\n".join(lines)):
        part = part.strip()
        if part:
            yield part


def _always_never(sentence):
    for m in _ALWAYS_NEVER.finditer(sentence):
        before = (m.group(1) or "").lower()
        if before not in _DESCRIPTIVE_SUBJECTS:
            return True
    return False


def sentence_kinds(sentence):
    """The cue kinds that fire in one sentence; empty if it isn't a decision."""
    if sentence.endswith("?"):
        return []
    if _SMALL_TALK.search(sentence) and len(sentence.split()) < 10:
        return []
    if any(p.search(sentence) for p in _STRONG) or _always_never(sentence):
        return ["decision"]
    weak = [name for name, p in _WEAK.items() if p.search(sentence)]
    if not weak or _LOCAL.search(sentence):
        return []
    if len(weak) >= 2 or _REASON.search(sentence) or _PROJECT_WORD.search(sentence):
        return ["decision"]
    return []


# A user override for this turn (job 6, Phase 5): the user lets a blocked rule be broken once.
_OVERRIDE = re.compile(r"\banyway\b|\bthis time\b|\bignore (?:the|that|this) rule\b|\boverrid(?:e|ing)\b", re.I)
_RULE_ID = re.compile(r"\bsy-\d+\b")

# Meant only for this session (Phase 7a): "for this session" flags on its own; the softer ones
# ("for now", "today") only add the session hint to a sentence that is already flagged.
_SESSION_STRONG = re.compile(r"\b(?:for|during|just for|only for) (?:this|the rest of (?:this|the)) session\b|"
                             r"\bjust this session\b", re.I)
_SESSION_SOFT = re.compile(r"\bfor now\b|\btoday\b|\bfor the moment\b", re.I)

# The user says a rule was broken again (job 6, Phase 7a). Not a bare "again" ("do it again").
_CORRECTION = re.compile(r"\bI (?:already |just )?(?:told|asked) you\b|\bI(?:'ve| have)? already (?:said|told|asked)\b|"
                         r"\bhow many times\b|\b(?:like|as) I (?:said|told you)\b|"
                         r"\bagain[,:;]? (?:don'?t|do not|stop|never)\b|\b(?:did|doing) it again\b", re.I)


def detect(prompt):
    """{'flagged', 'kinds', 'override', 'override_ids'} for a user prompt. Nothing of the text
    itself is returned except rule ids."""
    empty = {"flagged": False, "kinds": [], "override": False, "override_ids": [],
             "session": False, "correction": False}
    if not isinstance(prompt, str) or not prompt.strip():
        return empty
    head = prompt[:PROMPT_LIMIT]
    override = bool(_OVERRIDE.search(head))
    ids = sorted(set(_RULE_ID.findall(head)))
    if prompt.lstrip().startswith("/"):
        return dict(empty, override=override, override_ids=ids)
    kinds, session = set(), False
    for sentence in _sentences(prompt):
        found = sentence_kinds(sentence)
        if _SESSION_STRONG.search(sentence) and not sentence.endswith("?"):
            found = ["decision"]
        if found and (_SESSION_STRONG.search(sentence) or _SESSION_SOFT.search(sentence)):
            session = True
        kinds.update(found)
    correction = bool(_CORRECTION.search(head))
    return {"flagged": "decision" in kinds, "kinds": sorted(kinds), "override": override,
            "override_ids": ids, "session": session, "correction": correction}


def sentences(prompt):
    return list(_sentences(prompt))


def is_correction(text):
    return bool(_CORRECTION.search(text or ""))
