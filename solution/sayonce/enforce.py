"""Job 6: a written rule that keeps getting broken is blocked (approach job 6, 7.2 `check`, 7.4).

For one tool call, `judge` finds the live rules whose check matches it and puts each on the
ladder:
- its end condition is met            -> the rule ends here; nothing is counted or blocked
- the user overrode it for this turn  -> allowed, history `overridden`, no counter
- not yet shown this session          -> the job 3 pause (context, never a breach)
- shown, below the threshold          -> breach counted, reminder as context
- shown, at the threshold or blocked  -> breach counted, deny; escalation recorded once

Counters are per person in local/ (state.py); escalation goes into the committed record.
"""

import os

from . import BREACH_THRESHOLD, EDIT_TOOLS, OVERLAP_SIMILAR, conditions, cues, match, project, render, state, store, usage

OVERRIDE_NOTE = 'The user can override this by saying so (for example "run it anyway").'


def _live_checked(rules):
    return [r for r in rules if r.get("status") in ("active", "stale") and r.get("check")]


def matches(rules, tool_name, tool_input, root):
    """[(rule, where)] for every live rule whose check matches this tool call."""
    found = []
    check_rules = _live_checked(rules)
    if not check_rules:
        return found
    if tool_name == "Bash":
        command = (tool_input or {}).get("command")
        if not isinstance(command, str):
            return found
        parts = match.split_command(command)
        for r in check_rules:
            if r["check"].get("kind") != "command":
                continue
            part = next((p for p in parts if match.command_match(r["check"]["pattern"], p)), None)
            if part is not None:
                found.append((r, None))  # the command itself is never quoted back
    elif tool_name in EDIT_TOOLS:
        target = (tool_input or {}).get("file_path") or (tool_input or {}).get("notebook_path")
        rel_path = project.rel(target, root) if target else None
        if not rel_path:
            return found
        for r in check_rules:
            kind = r["check"].get("kind")
            if kind == "path" and match.glob_match(r["check"]["pattern"], rel_path):
                found.append((r, "`%s`" % rel_path))
            elif kind == "content" and _in_scope(r, rel_path) and adds_text(
                    root, tool_name, tool_input, rel_path, r["check"]["pattern"]):
                found.append((r, "`%s`" % rel_path))  # the file is named; the content never is
    return found


def _in_scope(rec, rel_path):
    globs = (rec.get("scope") or {}).get("paths") or []
    return not globs or any(match.glob_match(g, rel_path) for g in globs)


def adds_text(root, tool_name, tool_input, rel_path, pattern):
    """True if this edit adds `pattern` (plain, case-sensitive): text already there isn't a breach."""
    if tool_name == "Edit":
        new, old = tool_input.get("new_string") or "", tool_input.get("old_string") or ""
        return new.count(pattern) > old.count(pattern)
    if tool_name == "Write":
        new = tool_input.get("content") or ""
        if pattern not in new:
            return False
        name = os.path.basename(rel_path)
        if name.startswith(".env"):
            return True  # never opened: sayonce doesn't read .env files
        try:
            with open(os.path.join(root, rel_path), encoding="utf-8", errors="replace") as f:
                before = f.read()
        except OSError:
            before = ""
        return new.count(pattern) > before.count(pattern)
    if tool_name == "NotebookEdit":
        return pattern in (tool_input.get("new_source") or "")
    return False


def _body(rec):
    """The rule as one line without its (who, date, id) tail."""
    return render.rule_line(rec)[2:].rsplit(" (", 1)[0]


def _turn(paths, sid):
    return (state.load_session(paths, sid).get("turn") or {}) if sid else {}


def judge(paths, gate, sid, tool_name, tool_input, who=None):
    """The ladder for one call. Returns a dict of lists: deny, pause, remind, overridden,
    ended (rule ids), escalated (rule ids announced now) and `handled` (every rule id seen)."""
    out = {"deny": [], "pause": [], "remind": [], "overridden": [], "ended": [], "escalated": [],
           "handled": []}
    found = matches(store.load_rules(paths), tool_name, tool_input, paths.root)
    if not found:
        return out
    shown = state.shown(paths, sid) if sid else set()
    turn = _turn(paths, sid)
    state.mark_matched(paths, sid, gate, [r["id"] for r, _ in found])
    usage.note(paths, gate, sid, [r for r, _ in found], "matched")
    for rec, where in found:
        out["handled"].append(rec["id"])
        # The end condition is re-checked before anything is counted or denied.
        verdict = conditions.evaluate(paths.root, rec)
        if verdict["outcome"] == "met":
            if store.auto_end(paths, rec["id"], verdict["reason"], gate):
                render.render_all(paths, gate)
            out["ended"].append((rec, verdict["reason"]))
            continue
        if turn.get("override") or rec["id"] in (turn.get("override_ids") or []):
            if sid and state.note_overridden(paths, sid, gate, rec["id"]):
                store.record_override(paths, rec["id"], gate, who or project.git_user_name(paths.root), sid)
            if sid:
                state.mark_shown(paths, sid, gate, [rec["id"]])
                usage.note(paths, gate, sid, [rec], "overridden")
            out["overridden"].append((rec, where))
            continue
        always = (rec.get("scope") or {}).get("always")
        if not always and rec["id"] not in shown:
            out["pause"].append((rec, where))
            continue
        count = state.add_breach(paths, rec["id"], gate)
        usage.note(paths, gate, sid, [rec], "breached")
        escalated = bool(rec["check"].get("escalated"))
        if escalated or count >= BREACH_THRESHOLD:
            if not escalated and store.escalate(paths, rec["id"], count, gate):
                out["escalated"].append(rec["id"])
                render.render_all(paths, gate)
            out["deny"].append((rec, where, count))
        else:
            out["remind"].append((rec, where, count))
    return out


def _for(where):
    """Edits name the file; commands are never quoted back (they may hold anything)."""
    return " for %s" % where if where else ""


def deny_line(rec, where, count):
    times = "once" if count == 1 else "%d times" % count
    return ("- blocked by a project rule (%s)%s: %s It has been broken %s. If the rule no "
            "longer applies, ask the user, then `sayonce end %s --because \"...\"`."
            % (rec["id"], _for(where), _body(rec), times, rec["id"]))


def remind_line(rec, where, count):
    left = BREACH_THRESHOLD - count
    later = "next time" if left <= 1 else "after %d more times" % left
    return ("sayonce: this goes against a project rule (%s)%s: %s It was not blocked this "
            "time; %s it will be. %s" % (rec["id"], _for(where), _body(rec), later, OVERRIDE_NOTE))


def override_line(rec, where):
    return ("sayonce: allowed by the user's override for this turn, though it goes against a "
            "project rule (%s)%s: %s" % (rec["id"], _for(where), _body(rec)))


def breach_and_escalate(paths, gate, rec):
    """Count one breach of a rule; escalate it once when it reaches the threshold.
    Returns (count, escalated_now)."""
    count = state.add_breach(paths, rec["id"], gate)
    check = rec.get("check") or {}
    escalated = False
    if check and not check.get("escalated") and count >= BREACH_THRESHOLD:
        escalated = bool(store.escalate(paths, rec["id"], count, gate))
        if escalated:
            render.render_all(paths, gate)
    return count, escalated


def correction_candidate(paths, sid, prompt, ids_in_prompt):
    """The one rule an "I told you" points at (Phase 7a, Q1), or None.

    Its id is in the prompt, or it is the single active checked rule clearly overlapping the
    prompt; either way it was shown or matched in this session's recent turns."""
    recent = state.recent(paths, sid) if sid else set()
    # An always-on rule is in Claude's context from launch (until compaction): shown every turn,
    # as the ladder already treats it. InstructionsLoaded may arrive after the first prompt.
    live = [r for r in store.load_rules(paths) if r.get("status") in ("active", "stale")
            and (r["id"] in recent or (r.get("scope") or {}).get("always"))]
    named = [r for r in live if r["id"] in ids_in_prompt]
    if len(named) == 1:
        return named[0]
    if named:
        return None
    # Scored per sentence that carries the correction, so a question after it doesn't dilute it.
    sentences = [s for s in cues.sentences(prompt or "") if cues.is_correction(s)] or [prompt or ""]
    close = [r for r in live if r.get("check")
             and max(match.score(r, {"text": s})[0] for s in sentences) >= OVERLAP_SIMILAR]
    return close[0] if len(close) == 1 else None
