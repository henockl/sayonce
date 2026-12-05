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

from . import MARKER_MAX_AGE_SECONDS, MAX_INJECT_CHARS, ROOT_VAR, SESSION_VARS
from . import conditions, cues, match, project, render, state, store
from .redact import Gate, SecretRefused

EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")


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
        "sayonce keeps this project's rules with who said them, when and why. They reach you "
        "automatically: everywhere-rules in .claude/rules/sayonce.md, folder rules when you work on "
        "matching files, command rules before matching commands; its files don't need to be opened "
        "and change only through the CLI (`sayonce`, also at %s)." % cli,
        "`sayonce remember --text \"<rule>\" --why \"<reason>\" --quote \"<user's words>\"` records "
        "one; add `--path GLOB` for some files, `--command PAT` for a command, `--ends TYPE:VALUE` "
        "(date:YYYY-MM-DD, branch_merged:<branch>, path_missing:<path>, manual) for when it stops "
        "applying, `--instead` only for an alternative the text doesn't state. `sayonce end <id> "
        "--because \"...\"`, `sayonce list`, `sayonce check`.",
        "Run each sayonce command on its own, nothing chained (no `;`, `&&`, pipes, redirects, `$?`): "
        "plain calls need no permission prompt.",
        "If `remember` exits with 3, a kept rule is similar or opposite: ask the user, then re-run "
        "with `--supersedes ID`, `--merge ID` (combined --text and --why) or `--distinct`.",
        "An edit or command paused by sayonce with a rule is context, not an error: retry it with "
        "the rule in mind.",
        "Rules kept now: %d." % count,
    ]
    text = "\n".join(fixed)
    if not notice_lines:
        return text
    room = MAX_INJECT_CHARS - len(text) - 40
    shown, used = [], 0
    for i, line in enumerate(notice_lines):
        if used + len(line) + 1 > room:
            shown.append("... and %d more: `sayonce check`." % (len(notice_lines) - i))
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
    if sid:
        state.touch_session(paths, sid, gate, source=data.get("source"))
        if data.get("source") == "compact":
            state.reset_shown(paths, sid, gate)
    report = None
    try:
        report = conditions.check_all(paths, gate)
    except Exception as exc:  # a broken condition never blocks the session
        state.log_error(paths, gate, "SessionStart.conditions", exc)
    rules = store.load_rules(paths)
    render.render_all(paths, gate, rules)
    count = len([r for r in rules if r.get("status") in ("active", "stale")])
    from .cli import notices
    lines = notices(report) if report else []
    summary = "sayonce: %d rule%s kept" % (count, "" if count == 1 else "s")
    if report:
        if report["ended"]:
            summary += " · ended: " + ", ".join(r["id"] for r, _ in report["ended"])
        if report["stale"]:
            summary += " · stale: " + ", ".join(r["id"] for r, _, _ in report["stale"])
        if report["needs_person"]:
            summary += " · to confirm: " + ", ".join(r["id"] for r, _ in report["needs_person"])
    return {
        "systemMessage": summary,
        "hookSpecificOutput": {"hookEventName": "SessionStart",
                               "additionalContext": describe(ctx, count, lines)},
    }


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


CLI_SUBCOMMANDS = ("remember", "end", "list", "show", "check")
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
    return words[1] in CLI_SUBCOMMANDS


def _allow(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "allow",
                                   "permissionDecisionReason": reason}}


def _pause(ctx, sid, items, before, retry):
    """One deny for every unseen rule in `items` [(rule, where)], worded as context (job 3).

    Never a breach. Rules that don't fit the size limit stay unshown for the next call."""
    shown = state.shown(ctx.paths, sid)
    items = [(r, where) for r, where in items if r["id"] not in shown]
    if not items:
        return None
    head = "sayonce: before this %s, project rules apply:" % before
    tail = "The %s was paused only so it can be done with these rules in mind; %s" % (before, retry)
    lines, ids, size = [], [], len(head) + len(tail) + 2
    for r, where in items:
        line = "- for %s: %s (%s)" % (where, render.rule_line(r)[2:].rsplit(" (", 1)[0], r["id"])
        if lines and size + len(line) + 1 > MAX_INJECT_CHARS:
            break
        lines.append(line[:MAX_INJECT_CHARS - len(head) - len(tail) - 4])
        ids.append(r["id"])
        size += len(line) + 1
    state.mark_shown(ctx.paths, sid, ctx.gate, ids)
    return _deny("\n".join([head] + lines + [tail]))


def pre_tool_use(data, ctx):
    sid = data.get("session_id")
    if data.get("tool_name") == "Bash":
        command = (data.get("tool_input") or {}).get("command")
        if is_plain_cli_call(command, cli_path(ctx.env)):
            return _allow("sayonce's own CLI; it reads and writes only this project's sayonce files")
        if not sid or not isinstance(command, str):
            return None
        found = match.rules_for_command(store.load_rules(ctx.paths), command)
        items = [(r, "`%s`" % part) for r, part in found]
        return _pause(ctx, sid, items, "command",
                      "retry it, or run what the rules say instead.") if items else None
    if data.get("tool_name") not in EDIT_TOOLS:
        return None
    tool_input = data.get("tool_input") or {}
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
    if rel_path and sid:
        found = match.rules_for_path(store.load_rules(ctx.paths), rel_path)
        if found:
            return _pause(ctx, sid, [(r, rel_path) for r in found], "edit", "retry it.")
    return None


# ---------------------------------------------------------------- InstructionsLoaded

def instructions_loaded(data, ctx):
    """Rules Claude Code loaded natively count as shown (P5: matched by the file's path)."""
    sid, path = data.get("session_id"), data.get("file_path")
    if not sid or not path or not render.is_rendered_file(ctx.paths, path):
        return None
    ids = render.ids_in_file(path)
    if ids:
        state.mark_shown(ctx.paths, sid, ctx.gate, ids)
    return None


# ---------------------------------------------------------------- UserPromptSubmit

NUDGE = ("sayonce: the user's message above may contain a lasting project decision or rule. If it "
         "does, record it with one plain `sayonce remember --text ... --why ... --quote \"<their words>\"` (add "
         "`--path` / `--ends` when it applies only to some files or until something happens). If it "
         "is a one-off request, nothing needs recording.")


def user_prompt_submit(data, ctx):
    found = cues.detect(data.get("prompt"))
    sid = data.get("session_id")
    if sid:
        state.ensure(ctx.paths, ctx.gate)
        state.start_turn(ctx.paths, sid, ctx.gate, found["flagged"])
    if not found["flagged"]:
        return None
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": NUDGE}}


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
    if not ids or not sid:
        return None
    state.add_recorded(ctx.paths, sid, ctx.gate, ids)
    for rule_id in ids:
        store.correct_session(ctx.paths, rule_id, sid, ctx.gate)  # layer 2 is the authority (P1)
    return None


HANDLERS = {"SessionStart": session_start, "PreToolUse": pre_tool_use,
            "UserPromptSubmit": user_prompt_submit, "PostToolUse": post_tool_use,
            "InstructionsLoaded": instructions_loaded}


def run(event, stdin=None, stdout=None, env=None):
    env = os.environ if env is None else env
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    ctx = None
    try:
        raw = stdin.read()
        if event == "PostToolUse" and "sayonce: " not in raw:
            return 0  # fast path: no write marker, nothing to do
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            data = {}
        handler = HANDLERS.get(event)
        if handler is None:
            return 0
        ctx = Context(project.hook_root(data, env), env)
        out = handler(data, ctx)
        if out:
            stdout.write(json.dumps(out))
    except Exception as exc:  # never break the session
        if ctx is not None:
            state.log_error(ctx.paths, Gate(None, {}), event, exc)
    return 0
