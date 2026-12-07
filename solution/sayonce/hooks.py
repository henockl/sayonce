"""Hook handlers (approach 7.4). `sayonce hook <EVENT>` reads the hook input on stdin.

Every handler is wrapped: on any exception the event name and exception type go to the error
log, nothing is printed, and the process exits 0, so a broken memory plugin never blocks work.
"""
import calendar
import json
import os
import re
import shlex
import sys
import time

from . import EDIT_TOOLS, MARKER_MAX_AGE_SECONDS, MAX_INJECT_CHARS, ROOT_VAR, SESSION_VARS
from . import conditions, cues, enforce, failures, instructions, match, project, render, state, store, usage
from .redact import Gate, SecretRefused



class Context:
    """Per-call context; the secret gate is built only if a handler needs it."""

    def __init__(self, root, env):
        self.root, self.env = root, env
        self.paths = store.Paths(root)
        self._gate = None

    @property
    def gate(self):
        if self._gate is None:
            self._gate = Gate(self.root, self.env)
        return self._gate


def plugin_root(env):
    return env.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cli_path(env):
    return os.path.join(plugin_root(env), "bin", "sayonce")


# ---------------------------------------------------------------- SessionStart

def describe(ctx, count, notice_lines=()):
    """What Claude is told at session start: facts, not orders (hooks reference). Notices on
    what changed come first; the fixed description is kept short so they fit the budget."""
    cli = cli_path(ctx.env)
    fixed = [
        "sayonce keeps this project's rules (who, when, why) and delivers them itself: everywhere-rules "
        "in .claude/rules/sayonce.md, folder and command rules when they apply. Its files don't need to be opened and "
        "change only through its CLI (`sayonce`, also at %s)." % cli,
        "`sayonce remember --text \"<rule>\" --why \"<reason>\" --quote \"<user's words>\"` records one. "
        "Options: `--path GLOB`, `--command PAT`, `--ends date:YYYY-MM-DD|branch_merged:<branch>|"
        "path_missing:<path>|manual`, `--check-command PAT`/`--check-path GLOB`/`--check-content TEXT` "
        "(forbids it; blocked once broken twice), `--session` (this session only), `--instead` (only an "
        "alternative the text doesn't state). Also `end <id> --because \"...\"`, `list`, `check`, `review`, `changes --since <ref>` (for a PR description).",
        "Run each sayonce command alone, nothing chained (no `;`, `&&`, pipes, redirects, `$?`): plain "
        "calls need no permission prompt.",
        "Exit 3 means a similar or opposite kept rule: ask the user, then re-run with `--supersedes ID`, "
        "`--merge ID` (combined --text and --why) or `--distinct`; for a line in the user's CLAUDE.md, "
        "propose removing it first, then record.",
        "A pause by sayonce is context, not an error: retry with the rule in mind. A block: do what it "
        "says instead; the user can override.",
        "Rules kept now: %d." % count,
    ]
    text = "\n".join(fixed)
    if not notice_lines:
        return text
    # The header, the blank line and the '... and N more' line must fit too.
    room = MAX_INJECT_CHARS - len(text) - len("Since last session:\n\n\n") - len("... and 999 more: `sayonce review`.")
    shown, used = [], 0
    for i, line in enumerate(notice_lines):
        if used + len(line) + 1 > room:
            shown.append("... and %d more: `sayonce review`." % (len(notice_lines) - i))
            break
        shown.append(line)
        used += len(line) + 1
    return "Since last session:\n" + "\n".join(shown) + "\n\n" + text


def session_start(data, ctx):
    paths, gate, env = ctx.paths, ctx.gate, ctx.env
    state.ensure(paths, gate)
    sid = data.get("session_id")
    env_file = env.get("CLAUDE_ENV_FILE")
    if env_file:
        exports = ([(SESSION_VARS[0], sid)] if sid else []) + [(ROOT_VAR, paths.root)]
        try:
            store.append_env_exports(env_file, exports, gate)
        except (OSError, SecretRefused) as exc:
            state.log_error(paths, gate, "SessionStart.env", exc)
    state.prune(paths)
    state.prune_empty(paths, sid)
    if sid:
        state.touch_session(paths, sid, gate, source=data.get("source"))
        if data.get("source") == "compact":
            state.reset_shown(paths, sid, gate)
    audit = {"masked": [], "reported": []}
    try:
        audit = secret_audit(paths, gate)
    except Exception as exc:
        state.log_error(paths, gate, "SessionStart.audit", exc)
    report = None
    try:
        report = conditions.check_all(paths, gate)
    except Exception as exc:  # a broken condition never blocks the session
        state.log_error(paths, gate, "SessionStart.conditions", exc)
    rules = store.load_rules(paths)
    render.render_all(paths, gate, rules)
    count = len([r for r in rules if r.get("status") in ("active", "stale")])
    from . import cli as C
    items = C.notice_items(report) if report else []
    if sid and report and report["ended"]:
        state.note_event(paths, sid, gate, [r["id"] for r, _ in report["ended"]], "ended")
    unused = []
    try:
        if usage.count_session(paths, gate, sid, rules):
            unused = usage.to_suggest(paths, gate, rules)
    except Exception as exc:
        state.log_error(paths, gate, "SessionStart.usage", exc)
    if unused:
        items.append((C.NOTICE_UNUSED, C.unused_notice(unused)))
    if sid and data.get("source") == "compact":
        for r in state.session_rules(paths, sid):
            items.append((C.NOTICE_SESSION, "For this session only (%s): %s Why: %s" % (
                r["id"], render._sentence(r["text"]), render._sentence(r["why"]))))
    try:
        for p in instructions.stale_paths(paths):
            items.append((C.NOTICE_PATH, "%s line %d names `%s`, %s: propose the edit, or `sayonce dismiss "
                          "--file %s --path %s`." % (p["file"], p["line"], p["path"], "renamed to `%s` (%s)" % (
                              p["to"], p["commit"]) if p["to"] else "deleted (%s)" % p["commit"], p["file"], p["path"])))
        items.extend((C.NOTICE_BUDGET, n) for n in instructions.budgets(paths, rules))
    except Exception as exc:
        state.log_error(paths, gate, "SessionStart.instructions", exc)
    for where in audit["reported"]:
        items.append((C.NOTICE_SECRET, "A possible secret is in %s (your file; sayonce didn't change it). Tell "
                      "the user so they can remove it; don't repeat the value." % where))
    # When they don't all fit, the least important are dropped (sorted is stable: report order within a kind).
    lines = [line for _, line in sorted(items, key=lambda item: item[0])]
    summary = "sayonce: %d rule%s kept" % (count, "" if count == 1 else "s")
    if audit["masked"]:
        summary += " · masked a secret in %d kept file%s" % (len(audit["masked"]), "" if len(audit["masked"]) == 1 else "s")
    if audit["reported"]:
        summary += " · possible secret in " + ", ".join(audit["reported"])
    if report:
        if report["ended"]:
            summary += " · ended: " + ", ".join(r["id"] for r, _ in report["ended"])
        if report["stale"]:
            summary += " · stale: " + ", ".join(r["id"] for r, _, _ in report["stale"])
        if report["needs_person"]:
            summary += " · to confirm: " + ", ".join(r["id"] for r, _ in report["needs_person"])
    if unused:
        summary += " · not seen lately: " + ", ".join(r["id"] for r in unused)
    return {
        "systemMessage": summary,
        "hookSpecificOutput": {"hookEventName": "SessionStart",
                               "additionalContext": describe(ctx, count, lines)},
    }


def _kept_files(paths):
    for folder in (paths.store, paths.render_dir):
        for base, _dirs, names in os.walk(folder):
            for name in names:
                if not name.startswith(".tmp-") and not name.endswith(".lock"):
                    yield os.path.join(base, name)
    if os.path.isfile(paths.render_main):
        yield paths.render_main


def _user_files(paths):
    root = paths.root
    for rel in ("CLAUDE.md", "CLAUDE.local.md", os.path.join(".claude", "CLAUDE.md")):
        if os.path.isfile(os.path.join(root, rel)):
            yield rel
    if os.path.isdir(paths.rules_dir):
        for base, _dirs, names in os.walk(paths.rules_dir):
            for name in names:
                full = os.path.join(base, name)
                if name.endswith(".md") and not paths.allowed(full):
                    yield os.path.relpath(full, root)


def secret_audit(paths, gate):
    """Everything sayonce keeps passes the detector again (7a): a hit is masked in place. The
    user's own CLAUDE.md and rules are only reported (file and line), never changed."""
    masked, reported = [], []
    for path in _kept_files(paths):
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        if gate.has_secret(text):
            store.write_text(paths, path, gate.scrub(text)[0], gate)
            rel = os.path.relpath(path, paths.root)
            masked.append(rel)
            state.log_note(paths, gate, "SessionStart.audit", "masked a secret in %s" % rel)
    for rel in _user_files(paths):
        try:
            with open(os.path.join(paths.root, rel), encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    if gate.has_secret(line):
                        reported.append("%s line %d" % (rel, n))
        except (OSError, UnicodeDecodeError):
            continue
    return {"masked": masked, "reported": reported}


# ---------------------------------------------------------------- PreToolUse

def is_protected(rel_path):
    """sayonce's store and generated rule files (approach 7.5, decision P4)."""
    p = (rel_path or "").lower()
    return (p == ".claude/sayonce" or p.startswith(".claude/sayonce/")
            or p == ".claude/rules/sayonce.md" or p.startswith(".claude/rules/sayonce/"))


def _deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


CLI_SUBCOMMANDS = ("remember", "end", "list", "show", "check", "block", "undo", "dismiss", "review", "keep", "link", "snapshot", "why", "changes")
_OUTSIDE_QUOTES_BAD = set(";&|<>()`$\n\r")
_IN_DOUBLE_BAD = set("`$\n\r")


def _shell_is_plain(command):
    """No shell features that could run anything besides the one command (approach 7.4)."""
    quote = None
    escaped = False
    for ch in command:
        if escaped:
            escaped = False
            continue
        if quote == "'":
            if ch == "'":
                quote = None
            continue
        if ch == "\\":
            escaped = True
            continue
        if quote == '"':
            if ch == '"':
                quote = None
            elif ch in _IN_DOUBLE_BAD:
                return False
            continue
        if ch in "'\"":
            quote = ch
        elif ch in _OUTSIDE_QUOTES_BAD:
            return False
    return quote is None and not escaped


def is_plain_cli_call(command, cli):
    """One plain `sayonce <remember|end|list|show> ...` call and nothing else (U7)."""
    if not isinstance(command, str) or not command.strip() or not _shell_is_plain(command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if words and os.path.basename(words[0]) in ("python3", "python"):
        words = words[1:]
    if len(words) < 2:
        return False
    head = words[0]
    if head != "sayonce" and os.path.realpath(head) != os.path.realpath(cli):
        return False
    if words[1] == "replay":  # showing or setting the request is plain; a replay itself asks (10b Q6)
        return any(w in ("--show", "--set-prompt") or w.startswith("--set-prompt=") for w in words[2:])
    return words[1] in CLI_SUBCOMMANDS


def _allow(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "allow",
                                   "permissionDecisionReason": reason}}


def _fit(lines, room):
    """Keep whole lines while they fit `room` characters; the first one is cut if it must."""
    kept, size = [], 0
    for line in lines:
        if kept and size + len(line) + 1 > room:
            break
        kept.append(line[:room])
        size += len(line) + 1
    return kept


def _pause_lines(items, room):
    """Pause lines [(rule, where)] that fit, and the ids they show (job 3)."""
    lines, ids, size = [], [], 0
    for r, where in items:
        line = "- %s%s (%s)" % ("for %s: " % where if where else "",
                                render.rule_line(r)[2:].rsplit(" (", 1)[0], r["id"])
        if lines and size + len(line) + 1 > room:
            break
        lines.append(line[:room])
        ids.append(r["id"])
        size += len(line) + 1
    return lines, ids


def _events(ctx, sid, items, what, tool, shown_ids=None):
    """Events for `sayonce why` (9c): items are (rule, where, ...) tuples; `where` is a file or None."""
    for item in items:
        rec, where = item[0], item[1] if len(item) > 1 else None
        if shown_ids is None or rec["id"] in shown_ids:
            state.note_event(ctx.paths, sid, ctx.gate, [rec["id"]], what, tool,
                             where if isinstance(where, str) else None)


def guard_tool_call(ctx, data, scoped, before, retry):
    """Job 6's ladder, then job 3's one-time pause for scoped rules not yet shown, as ONE
    output (approach 7.4). `scoped` is [(rule, where)] from the scope match."""
    sid = data.get("session_id")
    verdict = enforce.judge(ctx.paths, ctx.gate, sid, data.get("tool_name"),
                            data.get("tool_input") or {})
    handled = set(verdict["handled"])
    shown = state.shown(ctx.paths, sid) if sid else set()
    pauses = verdict["pause"] + [(r, w) for r, w in scoped
                                 if r["id"] not in handled and r["id"] not in shown]
    if not sid:
        pauses = []
    else:
        tool = data.get("tool_name")
        _events(ctx, sid, verdict["deny"], "blocked", tool)
        _events(ctx, sid, verdict["remind"], "reminded", tool)
        _events(ctx, sid, verdict["overridden"], "overridden", tool)
        _events(ctx, sid, [(r, None) for r, _ in verdict["ended"]], "ended", tool)
    notes = (["sayonce: %s ended: %s.%s" % (r["id"], why, render.project_check_note(r)) for r, why in verdict["ended"]]
             + [enforce.override_line(r, w) for r, w in verdict["overridden"]]
             + [enforce.remind_line(r, w, n) for r, w, n in verdict["remind"]])
    out = None
    if verdict["deny"]:
        head = "sayonce: this %s was not run: it is blocked by project rules." % before
        tail = "Do what the rule says instead. " + enforce.OVERRIDE_NOTE
        blocks = _fit([enforce.deny_line(r, w, n) for r, w, n in verdict["deny"]],
                      MAX_INJECT_CHARS - len(head) - len(tail) - 4)
        room = MAX_INJECT_CHARS - len(head) - len(tail) - sum(len(b) + 1 for b in blocks) - 60
        extra, ids = _pause_lines(pauses, room) if pauses and room > 200 else ([], [])
        if extra:
            extra = ["Also, before this %s, these project rules apply:" % before] + extra
            state.mark_shown(ctx.paths, sid, ctx.gate, ids)
            usage.note(ctx.paths, ctx.gate, sid, [r for r, _ in pauses if r["id"] in ids], "delivered")
            _events(ctx, sid, pauses, "paused", data.get("tool_name"), set(ids))
        out = _deny("\n".join([head] + blocks + extra + [tail]))
    elif pauses:
        head = "sayonce: before this %s, project rules apply:" % before
        tail = "The %s was paused only so it can be done with these rules in mind; %s" % (before, retry)
        room = MAX_INJECT_CHARS - len(head) - len(tail) - 4
        lines, ids = _pause_lines(pauses, room)
        state.mark_shown(ctx.paths, sid, ctx.gate, ids)
        usage.note(ctx.paths, ctx.gate, sid, [r for r, _ in pauses if r["id"] in ids], "delivered")
        _events(ctx, sid, pauses, "paused", data.get("tool_name"), set(ids))
        out = _deny("\n".join([head] + lines + [tail]))
    elif notes:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                      "additionalContext": "\n".join(_fit(notes, MAX_INJECT_CHARS))}}
    if out:  # it may quote the command or path, which may hold a secret
        spec = out["hookSpecificOutput"]
        for key in ("permissionDecisionReason", "additionalContext"):
            if key in spec:
                spec[key] = ctx.gate.scrub(spec[key])[0]
    if verdict["escalated"]:
        out = out or {}
        out["systemMessage"] = "; ".join(
            "sayonce: %s is now blocked after %d breaches" % (i, enforce.BREACH_THRESHOLD)
            for i in verdict["escalated"]) + "."
    return out


def _named(ctx, rules, **used):
    """Rules whose named paths or commands this call or prompt uses (9a); [] if that fails."""
    try:
        return usage.named_used(rules, **used)
    except Exception as exc:
        state.log_error(ctx.paths, ctx.gate, "usage.named", exc)
        return []


def pre_tool_use(data, ctx):
    sid = data.get("session_id")
    tool_input = data.get("tool_input") or {}
    if data.get("tool_name") == "Bash":
        command = tool_input.get("command")
        if is_plain_cli_call(command, cli_path(ctx.env)):
            return _allow("sayonce's own CLI; it reads and writes only this project's sayonce files")
        if not isinstance(command, str):
            return None
        rules = store.load_rules(ctx.paths)
        if sid:
            usage.note(ctx.paths, ctx.gate, sid, _named(ctx, rules, command=command), "named")
        found = match.rules_for_command(rules, command) if sid else []
        return guard_tool_call(ctx, data, [(r, None) for r, _ in found], "command",
                               "retry it, or run what the rules say instead.")
    if data.get("tool_name") not in EDIT_TOOLS:
        return None
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not target:
        return None
    rel_path = project.rel(target, ctx.root)
    if rel_path and is_protected(rel_path):
        return _deny(
            "sayonce: %s is generated from sayonce's rule store and changes only through the "
            "sayonce CLI. To change a rule, end it with `sayonce end <id> --because \"...\"` and "
            "record the new one with `sayonce remember --text \"...\" --why \"...\"`. "
            "`sayonce list` shows the ids." % rel_path)
    if not rel_path:
        return None
    rules = store.load_rules(ctx.paths)
    if sid:
        usage.note(ctx.paths, ctx.gate, sid, _named(ctx, rules, rel_path=rel_path), "named")
    found = match.rules_for_path(rules, rel_path) if sid else []
    out = guard_tool_call(ctx, data, [(r, rel_path) for r in found], "edit", "retry it.")
    if ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision") != "deny":
        failures.note_edit(ctx.paths, ctx.gate, sid, rel_path)  # job 4: did the code change?
    return out


# ---------------------------------------------------------------- InstructionsLoaded

def instructions_loaded(data, ctx):
    """Rules Claude Code loaded natively count as shown (P5: matched by the file's path)."""
    sid, path = data.get("session_id"), data.get("file_path")
    if not sid or not path or not render.is_rendered_file(ctx.paths, path):
        return None
    ids = render.ids_in_file(path)
    if ids:
        state.mark_shown(ctx.paths, sid, ctx.gate, ids)
        usage.note_ids(ctx.paths, ctx.gate, sid, ids, "delivered")
        state.note_event(ctx.paths, sid, ctx.gate, ids, "loaded")
    return None


# ---------------------------------------------------------------- UserPromptSubmit

NUDGE = ("sayonce: the user's message above may contain a lasting project decision or rule. If it "
         "does, record it with one plain `sayonce remember --text ... --why ... --quote \"<their words>\"` (add "
         "`--path` / `--ends` when it applies only to some files or until something happens). If it "
         "is a one-off request, nothing needs recording.")


SESSION_HINT = (" If it is meant only for this session (\"for this session\", \"for now\", \"today\"), add "
                "`--session`: it is then kept for this session only, never in the project's rules.")


def correction(ctx, sid, prompt, found):
    """"I told you…" (job 6, Phase 7a): one breach on the one rule it clearly points at."""
    rec = enforce.correction_candidate(ctx.paths, sid, prompt, found["override_ids"])
    if not rec:
        return ("sayonce: the user says something was done again against what they asked. If it is a "
                "kept rule, follow it and name its id; if it isn't kept yet, record it."), None, False
    count, escalated = enforce.breach_and_escalate(ctx.paths, ctx.gate, rec)
    usage.note(ctx.paths, ctx.gate, sid, [rec], "breached")
    state.note_event(ctx.paths, sid, ctx.gate, [rec["id"]], "corrected")
    line = ("sayonce: the user says %s was broken again; counted as a breach (%d so far)%s. Follow it: %s"
            % (rec["id"], count, ", and it is now blocked" if escalated else "", enforce._body(rec)))
    msg = ("sayonce: %s is now blocked after %d breaches." % (rec["id"], count)) if escalated else None
    return line, msg, True


def keyword_rules(ctx, sid, prompt):
    """Task keywords (job 3, 3e): a rule with --keyword W comes with a prompt naming W, once."""
    if not isinstance(prompt, str):
        return []
    shown = state.shown(ctx.paths, sid)
    found = []
    for r in store.load_rules(ctx.paths):
        words = (r.get("scope") or {}).get("keywords") or []
        if (r.get("status") in ("active", "stale") and r["id"] not in shown and words and any(
                re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(w), prompt, re.I) for w in words)):
            found.append(r)
    if not found:
        return []
    state.mark_shown(ctx.paths, sid, ctx.gate, [r["id"] for r in found])
    usage.note(ctx.paths, ctx.gate, sid, found, "delivered")
    state.note_event(ctx.paths, sid, ctx.gate, [r["id"] for r in found], "keyword")
    return ["sayonce: a project rule applies to this task: %s (%s)" % (render.rule_line(r)[2:].rsplit(" (", 1)[0], r["id"])
            for r in found]


def user_prompt_submit(data, ctx):
    prompt = data.get("prompt")
    found = cues.detect(prompt)
    sid = data.get("session_id")
    if sid:
        state.ensure(ctx.paths, ctx.gate)
        state.start_turn(ctx.paths, sid, ctx.gate, found["flagged"], found["override"],
                         found["override_ids"])
    lines, msg, identified = [], None, False
    if found["correction"] and sid:
        line, msg, identified = correction(ctx, sid, prompt, found)
        lines.append(line)
    if found["flagged"] and not identified:  # an identified rule is already kept: nothing to record
        lines.append(NUDGE + (SESSION_HINT if found["session"] else ""))
    if sid:
        lines.extend(keyword_rules(ctx, sid, prompt))
        usage.note(ctx.paths, ctx.gate, sid, _named(ctx, store.load_rules(ctx.paths), prompt=prompt), "named")
    if not lines:
        return None
    out = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                  "additionalContext": ctx.gate.scrub("\n".join(lines))[0][:MAX_INJECT_CHARS]}}
    if msg:
        out["systemMessage"] = msg
    return out


# ---------------------------------------------------------------- PostToolUse

MARKER_RE = re.compile(r"sayonce: (\w+) (s[yp]-\d+)")


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            for s in _strings(v):
                yield s
    elif isinstance(value, list):
        for v in value:
            for s in _strings(v):
                yield s


def _age_seconds(stamp):
    try:
        return time.time() - calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None


def pending_ids(tool_response):
    """Session-only rules written without a session id: `sayonce: pending sp-N` (7.6)."""
    ids = []
    for text in _strings(tool_response):
        for verb, rule_id in MARKER_RE.findall(text):
            if verb == "pending" and rule_id.startswith("sp-") and rule_id not in ids:
                ids.append(rule_id)
    return ids


GIT_RECHECK = ("merge", "pull", "checkout", "switch", "mv", "rm", "rebase", "reset")


def git_changed(command):
    for part in match.split_command(command):
        words = part.split()
        if len(words) >= 2 and words[0] == "git" and words[1] in GIT_RECHECK:
            return True
    return False


def confirmed_ids(paths, tool_response):
    """Rule ids named by fresh write markers in a Bash result (approach 7.3, 7.6)."""
    ids = []
    for text in _strings(tool_response):
        for _verb, rule_id in MARKER_RE.findall(text):
            if not rule_id.startswith("sy-") or rule_id in ids:
                continue  # sp- (session-only, pending) ids arrive in Phase 7a
            rec = store.get_rule(paths, rule_id)
            history = (rec or {}).get("history") or []
            age = _age_seconds(history[-1].get("at")) if history else None
            if age is not None and -5 <= age < MARKER_MAX_AGE_SECONDS:
                ids.append(rule_id)
    return ids


def post_tool_use(data, ctx):
    if data.get("tool_name") != "Bash":
        return None
    sid = data.get("session_id")
    ids = confirmed_ids(ctx.paths, data.get("tool_response"))
    if ids and sid:
        state.add_recorded(ctx.paths, sid, ctx.gate, ids)
        for rule_id in ids:
            store.correct_session(ctx.paths, rule_id, sid, ctx.gate)  # layer 2 is the authority (P1)
    if sid:
        for rule_id in pending_ids(data.get("tool_response")):
            state.claim_pending(ctx.paths, sid, ctx.gate, rule_id)  # layer 2 claims it (7.6)
    command = (data.get("tool_input") or {}).get("command")
    if not sid or not isinstance(command, str) or is_plain_cli_call(command, cli_path(ctx.env)):
        return None
    lines, msg = [], None
    pair = failures.take_pair(ctx.paths, ctx.gate, sid, command)
    line = failures.proposal(pair, store.load_rules(ctx.paths)) if pair else None
    if line:
        lines.append(line)
    output = "\n".join(_strings(data.get("tool_response")))
    failures.record_inferred(ctx.paths, ctx.gate, sid, command, output)  # exception to P3
    if git_changed(command):
        report = conditions.check_all(ctx.paths, ctx.gate)
        render.render_all(ctx.paths, ctx.gate)
        from .cli import notices
        changed = {"ended": report["ended"], "stale": [x for x in report["stale"] if x[0]["id"] in report["newly_stale"]],
                   "restored": report["restored"], "needs_person": [], "manual": []}
        news = notices(changed)
        if news:
            lines.extend("sayonce: " + n for n in news)
            ids = [r["id"] for r, _ in report["ended"]]
            state.note_event(ctx.paths, sid, ctx.gate, ids, "ended", "Bash")
            stale = report["newly_stale"]
            msg = "sayonce:" + (" ended: " + ", ".join(ids) if ids else "") + (" · stale: " + ", ".join(stale) if stale else "")
    if not lines and not msg:
        return None
    out = {}
    if lines:
        out["hookSpecificOutput"] = {"hookEventName": "PostToolUse",
                                     "additionalContext": ctx.gate.scrub("\n".join(lines))[0][:MAX_INJECT_CHARS]}
    if msg:
        out["systemMessage"] = msg
    return out


def post_tool_use_failure(data, ctx):
    """Job 4: keep a redacted unpaired failure (U9: Bash failures arrive here only)."""
    if data.get("tool_name") != "Bash":
        return None
    sid = data.get("session_id")
    command = (data.get("tool_input") or {}).get("command")
    if not sid or not isinstance(command, str) or is_plain_cli_call(command, cli_path(ctx.env)):
        return None
    state.ensure(ctx.paths, ctx.gate)
    failures.record_failure(ctx.paths, ctx.gate, sid, command, data.get("error"))
    return None


STOP_REASON = ("sayonce: this turn had what looks like a lasting project decision, and nothing was "
               "recorded. Record it with `sayonce remember --text ... --why ...` (add `--session` if it is "
               "meant only for this session), or say in one line why it isn't a decision.")


def recorded_this_turn(paths, sid, turn):
    if turn.get("recorded") or turn.get("held"):
        return True  # layer 2, or a refused `remember` that Claude was told to take to the user
    started = turn.get("started") or ""
    for rec in store.load_rules(paths, include_archive=True):  # layer 1
        for h in rec.get("history") or []:
            if h.get("session") == sid and (h.get("at") or "") >= started:
                return True
    return False


def stop(data, ctx):
    """The safety net (job 1, 7.6): one nudge per flagged turn with nothing recorded."""
    sid = data.get("session_id")
    if not sid or data.get("stop_hook_active"):
        return None
    turn = state.load_session(ctx.paths, sid).get("turn") or {}
    if not turn.get("flagged") or turn.get("stop_nudged") or recorded_this_turn(ctx.paths, sid, turn):
        return None
    state.update_session(ctx.paths, sid, ctx.gate,
                         lambda d: d.setdefault("turn", {}).update(stop_nudged=True))
    return {"decision": "block", "reason": STOP_REASON}


HANDLERS = {"SessionStart": session_start, "Stop": stop, "PreToolUse": pre_tool_use,
            "UserPromptSubmit": user_prompt_submit, "PostToolUse": post_tool_use,
            "InstructionsLoaded": instructions_loaded, "PostToolUseFailure": post_tool_use_failure}


def run(event, stdin=None, stdout=None, env=None):
    env = os.environ if env is None else env
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    ctx = None
    try:
        raw = stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            data = {}
        handler = HANDLERS.get(event)
        if handler is None:
            return 0
        ctx = Context(project.hook_root(data, env), env)
        cfg = None
        if env.get("SAYONCE_REPLAY"):  # replay mode (10b): only inside a replay's own copy
            from . import replay
            cfg = replay.config_for(ctx.root, env)
        out = replay.hook(event, data, ctx, cfg) if cfg else handler(data, ctx)
        if out:
            stdout.write(json.dumps(out))
    except Exception as exc:  # never break the session
        if ctx is not None:
            state.log_error(ctx.paths, Gate(None, {}), event, exc)
    return 0
