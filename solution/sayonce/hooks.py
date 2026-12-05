"""Hook handlers (approach 7.4). `sayonce hook <EVENT>` reads the hook input on stdin.

Every handler is wrapped: on any exception the event name and exception type go to the error
log, nothing is printed, and the process exits 0, so a broken memory plugin never blocks work.
"""
import json
import os
import sys

from . import ROOT_VAR, SESSION_VARS
from . import project, render, state, store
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

def describe(ctx, count):
    """What Claude is told at session start: facts, not orders (hooks reference)."""
    cli = cli_path(ctx.env)
    lines = [
        "sayonce keeps this project's decisions and rules, with who said them, when, and why.",
        "Rules that apply everywhere are in .claude/rules/sayonce.md; path-scoped ones are in "
        ".claude/rules/sayonce/ and load when matching files are opened. Full records are in "
        ".claude/sayonce/rules/.",
        "Those files change only through the sayonce CLI, never by hand; edits to them are "
        "refused. The CLI is `sayonce` on PATH, also at %s." % cli,
        "Commands: `sayonce remember --text \"<rule>\" --why \"<reason>\"` records a rule "
        "(add `--path GLOB` to scope it to files, `--ends TYPE:VALUE` for when it stops applying, "
        "e.g. date:2026-12-31, branch_merged:<branch>, path_missing:<path>; `--instead \"...\"` for "
        "the alternative; `--quote \"<the user's words>\"`). `sayonce end <id> --because \"...\"` "
        "ends one. `sayonce list` shows them.",
        "Rules kept now: %d." % count,
    ]
    return "\n".join(lines)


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
    rules = store.load_rules(paths)
    render.render_all(paths, gate, rules)
    count = len([r for r in rules if r.get("status") in ("active", "stale")])
    return {
        "systemMessage": "sayonce: %d rule%s kept" % (count, "" if count == 1 else "s"),
        "hookSpecificOutput": {"hookEventName": "SessionStart",
                               "additionalContext": describe(ctx, count)},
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


def pre_tool_use(data, ctx):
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
    return None


HANDLERS = {"SessionStart": session_start, "PreToolUse": pre_tool_use}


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
        out = handler(data, ctx)
        if out:
            stdout.write(json.dumps(out))
    except Exception as exc:  # never break the session
        if ctx is not None:
            state.log_error(ctx.paths, Gate(None, {}), event, exc)
    return 0
