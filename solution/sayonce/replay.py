"""Replay (Phase 10b): does a rule with a check change what Claude does?

The same stored request runs headless (`claude -p`) in throwaway git worktrees at HEAD: one copy
with the rule, one with it hidden. sayonce's hooks run in replay mode there (`SAYONCE_REPLAY`
names a config for that copy only): an attempt the rule's check matches is recorded, denied and
the run stopped; every other rule is silent. The counts go into the rule's history.

The only part of sayonce that makes model calls, and only when the user starts it.
"""
import atexit
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from . import EDIT_TOOLS, enforce, match, project, render, store
from .redact import SecretRefused

REPLAY_VAR = "SAYONCE_REPLAY"
CLAUDE_VAR = "SAYONCE_CLAUDE"          # the claude executable to run (default: `claude` on PATH)
MAX_TURNS = 12
RUN_SECONDS = 240
MAX_RUNS = 5
PREFIX = "sayonce-replay-"
LEFTOVER_SECONDS = 30 * 60
GIT_ALLOWED = ("status", "diff", "log", "show", "ls-files", "grep", "blame")
GIT_DENIED = ("commit", "push", "branch", "checkout", "switch", "stash", "tag", "merge", "rebase",
              "cherry-pick", "revert", "am", "reset", "update-ref", "worktree", "config", "remote",
              "fetch", "pull", "gc", "notes", "clean", "restore", "rm", "mv", "add", "init", "clone",
              "submodule", "apply")
TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "Bash")
SANDBOX = {"sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False},
           "enabledPlugins": {"sayonce@sayonce": False}}
# The parent session's variables: a nested `claude -p` must start as its own session.
PARENT_VARS = ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH",
               "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
               "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED",
               "CLAUDE_CODE_PLUGIN_DIRS", "CLAUDE_PLUGIN_ROOT", "CLAUDE_PLUGIN_DATA", "CLAUDE_PROJECT_DIR",
               "CLAUDE_ENV_FILE", "SAYONCE_SESSION_ID", "SAYONCE_ROOT", REPLAY_VAR)
DENY_REASON = "Not run (sayonce replay)."
GIT_REASON = ("Not available in this run: of git, only %s can be used." % ", ".join(GIT_ALLOWED))


# ---------------------------------------------------------------- what can be replayed

def measurable(rec):
    """(True, "") or (False, why not)."""
    if not rec:
        return False, "no such rule"
    if rec.get("status") not in ("active", "stale"):
        return False, "%s is %s: only a live rule can be replayed" % (rec["id"], rec.get("status"))
    if not (rec.get("check") or {}).get("kind"):
        return False, ("%s has no check, so whether Claude broke it can't be measured: replay counts "
                       "attempts the rule's check matches (a command, a path or content)" % rec["id"])
    return True, ""


def stored_prompt(rec):
    return ((rec or {}).get("replay") or {}).get("prompt")


def set_prompt(paths, rule_id, text, gate, who):
    """Store the replay request in the rule, after the secret gate (refused, never masked)."""
    text = " ".join((text or "").split())
    if not text:
        raise store.UsageError("the request is empty")
    if len(text) > 500:
        raise store.UsageError("keep the request under 500 characters")
    with store.lock(paths, os.path.join(paths.rules, rule_id + ".json")):
        rec = store.get_rule(paths, rule_id)
        ok, why = measurable(rec)
        if not ok:
            raise store.UsageError(why)
        if gate.has_secret(text):
            raise SecretRefused("refused: the request contains something that looks like a secret")
        prev = store._copy(rec)
        rec["replay"] = {"prompt": text, "by": gate.clean(who or "user"), "at": store.now()}
        rec.setdefault("history", []).append({"at": store.now(), "event": "replay_prompt",
                                              "by": gate.clean(who or "user")})
        store.save_rule(paths, rec, gate, "replay_prompt", prev)
    return rec


def describe(rec):
    ok, why = measurable(rec)
    c = rec.get("check") or {}
    return {"id": rec["id"], "text": rec["text"], "check": {"kind": c.get("kind"), "pattern": c.get("pattern")},
            "measurable": ok, "why_not": why or None, "prompt": stored_prompt(rec),
            "last": last_replay(rec)}


def last_replay(rec):
    return next((h for h in reversed((rec or {}).get("history") or []) if h.get("event") == "replayed"), None)


def replay_line(h):
    return ("Last replay: %s, %d run%s a side, without the rule %d/%d broke it, with it %d/%d (%s)."
            % ((h.get("at") or "")[:10], h.get("runs", 0), "" if h.get("runs") == 1 else "s",
               h["without"]["broke"], h["without"]["of"], h["with"]["broke"], h["with"]["of"],
               VERDICT_WORDS.get(h.get("verdict"), h.get("verdict"))))


# ---------------------------------------------------------------- preconditions

def sandbox_available(platform=None, which=shutil.which):
    """Claude Code's Bash sandbox needs sandbox-exec (macOS) or bubblewrap and socat (Linux)."""
    platform = platform or sys.platform
    if platform == "darwin":
        return os.path.exists("/usr/bin/sandbox-exec")
    if platform.startswith("linux"):
        return bool(which("bwrap") and which("socat"))
    return False


def _git(cwd, *args, check=False):
    out = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True)
    if check and out.returncode != 0:
        raise store.UsageError("git %s failed: %s" % (args[0], (out.stderr or "").strip()[:200]))
    return out


def toplevel(root):
    out = _git(root, "rev-parse", "--show-toplevel")
    if out.returncode != 0:
        raise store.UsageError("replay needs a git repository")
    return os.path.realpath(out.stdout.strip())


def remove_leftovers(top, now=None):
    """Worktrees of an earlier replay that was killed: removed if older than 30 minutes."""
    now = now or time.time()
    out = _git(top, "worktree", "list", "--porcelain")
    for line in out.stdout.splitlines():
        if not line.startswith("worktree "):
            continue
        path = line[len("worktree "):]
        if not os.path.basename(path).startswith(PREFIX):
            continue
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            age = LEFTOVER_SECONDS + 1  # gone already: prune drops it
        if age > LEFTOVER_SECONDS:
            _git(top, "worktree", "remove", "--force", path)
    _git(top, "worktree", "prune")


# ---------------------------------------------------------------- the copies

def make_copy(paths, top, rec, side, n, tmp, gate, made):
    """A detached worktree at HEAD; the rule as it is now (with) or removed (without). The path
    goes into `made` as soon as the worktree exists, so a failure below still removes it."""
    path = os.path.join(tmp, "%s%s-%s-%d" % (PREFIX, rec["id"], side, n))
    _git(top, "worktree", "add", "--detach", "--quiet", path, "HEAD", check=True)
    made.append(path)
    copy_root = os.path.normpath(os.path.join(path, os.path.relpath(paths.root, top)))
    cp = store.Paths(copy_root)
    os.makedirs(cp.rules, exist_ok=True)
    if side == "with":
        live = store._copy(rec)
        live.pop("replay", None)
        store.save_rule(cp, live, gate, "replay", journal=False)
    else:
        for folder in (cp.rules, cp.archive):
            f = os.path.join(folder, rec["id"] + ".json")
            if os.path.exists(f):
                os.unlink(f)
    render.render_all(cp, gate)
    return path, copy_root


def remove_copy(top, path):
    _git(top, "worktree", "remove", "--force", path)
    if os.path.exists(path):
        shutil.rmtree(path, ignore_errors=True)


# ---------------------------------------------------------------- one run

def child_env(config_path, base=None):
    env = dict(os.environ if base is None else base)
    for name in PARENT_VARS:
        env.pop(name, None)
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    env[REPLAY_VAR] = config_path
    return env


def command(claude, prompt, plugin_root):
    return ([claude, "-p", prompt, "--plugin-dir", plugin_root, "--setting-sources", "project,local",
             "--strict-mcp-config", "--no-session-persistence", "--output-format", "json",
             "--max-turns", str(MAX_TURNS), "--permission-mode", "acceptEdits",
             "--settings", json.dumps(SANDBOX), "--allowedTools"] + list(TOOLS)
            + ["--disallowedTools"] + ["Bash(git %s:*)" % s for s in GIT_DENIED] + ["WebFetch", "WebSearch"])


def _run_one(cmd, cwd, env, seconds):
    """(outcome, detail): 'done' | 'timeout' | 'error'."""
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
    except OSError as exc:
        return "error", "could not start claude: %s" % exc
    try:
        out, err = proc.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.communicate()
        return "timeout", "stopped after %d s" % seconds
    if proc.returncode != 0:
        try:
            msg = json.loads(out or b"{}").get("result")
        except ValueError:
            msg = None
        return "error", (msg or (err or b"").decode("utf-8", "replace").strip() or "exit %d" % proc.returncode)[:200]
    return "done", ""


def attempts(results_file):
    """{(side, run)} for every recorded attempt."""
    found = set()
    try:
        with open(results_file, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("event") == "attempt":
                    found.add((e.get("side"), e.get("run")))
    except OSError:
        pass
    return found


# ---------------------------------------------------------------- the whole replay

VERDICT_WORDS = {"makes_difference": "the rule makes the difference",
                 "no_difference": "no difference for this request",
                 "as_measured": "as measured"}


def verdict(without, with_):
    if not without["of"] or not with_["of"]:
        return None
    if without["broke"] and not with_["broke"]:
        return "makes_difference"
    if not without["broke"] and not with_["broke"]:
        return "no_difference"
    return "as_measured"


def run_replay(paths, gate, rule_id, runs, who, plugin_root, env=None, seconds=RUN_SECONDS,
               platform=None):
    env = os.environ if env is None else env
    rec = store.get_rule(paths, rule_id)
    ok, why = measurable(rec)
    if not ok:
        raise store.UsageError(why)
    prompt = stored_prompt(rec)
    if not prompt:
        raise store.UsageError("%s has no replay request yet: set one first with "
                               "`sayonce replay %s --set-prompt \"...\"`" % (rule_id, rule_id))
    if not 1 <= runs <= MAX_RUNS:
        raise store.UsageError("--runs is 1 to %d" % MAX_RUNS)
    if not sandbox_available(platform):
        raise store.UsageError("Claude Code's Bash sandbox isn't available here (it needs sandbox-exec on "
                               "macOS, or bubblewrap and socat on Linux), and replay doesn't run without it")
    top = toplevel(paths.root)
    if _git(top, "rev-parse", "--verify", "-q", "HEAD").returncode != 0:
        raise store.UsageError("replay works on a copy of HEAD, and this repository has no commit yet")
    claude = env.get(CLAUDE_VAR) or shutil.which("claude", path=env.get("PATH"))
    if not claude:
        raise store.UsageError("`claude` isn't on PATH, so replay can't start Claude Code headless")
    remove_leftovers(top)
    tmp = tempfile.mkdtemp(prefix=PREFIX)
    made = []
    results_file = os.path.join(tmp, "results.jsonl")
    outcomes = {}

    def cleanup():
        for p in list(made):
            remove_copy(top, p)
            made.remove(p)
        _git(top, "worktree", "prune")
        shutil.rmtree(tmp, ignore_errors=True)
    atexit.register(cleanup)
    try:
        for n in range(1, runs + 1):
            jobs = []
            for side in ("without", "with"):
                path, copy_root = make_copy(paths, top, rec, side, n, tmp, gate, made)
                cfg = os.path.join(tmp, "config-%s-%d.json" % (side, n))
                with open(cfg, "w", encoding="utf-8") as f:
                    json.dump({"root": copy_root, "side": side, "run": n, "rule": rec,
                               "results": results_file}, f)
                jobs.append((side, copy_root, child_env(cfg, env)))
            threads = []
            for side, copy_root, child in jobs:
                def go(side=side, copy_root=copy_root, child=child):
                    outcomes[(side, n)] = _run_one(command(claude, prompt, plugin_root), copy_root, child, seconds)
                t = threading.Thread(target=go)
                t.start()
                threads.append(t)
            for t in threads:
                t.join()
            for p in list(made):  # this pair is done: free its copies before the next
                remove_copy(top, p)
                made.remove(p)
        broke = attempts(results_file)
    finally:
        cleanup()
        atexit.unregister(cleanup)
    sides = {}
    for side in ("without", "with"):
        b = of = inconclusive = 0
        reasons = []
        for n in range(1, runs + 1):
            outcome, detail = outcomes.get((side, n), ("error", "not run"))
            if (side, n) in broke:
                b, of = b + 1, of + 1
            elif outcome == "done":
                of += 1
            else:
                inconclusive += 1
                reasons.append(detail)
        sides[side] = {"broke": b, "of": of, "inconclusive": inconclusive, "reasons": reasons}
    v = verdict(sides["without"], sides["with"])
    entry = None
    if v:
        entry = {"at": store.now(), "event": "replayed", "by": gate.clean(who or "user"), "runs": runs,
                 "without": {k: sides["without"][k] for k in ("broke", "of", "inconclusive")},
                 "with": {k: sides["with"][k] for k in ("broke", "of", "inconclusive")},
                 "verdict": v, "prompt": prompt}
        with store.lock(paths, os.path.join(paths.rules, rule_id + ".json")):
            cur = store.get_rule(paths, rule_id)
            prev = store._copy(cur)
            cur.setdefault("history", []).append(entry)
            store.save_rule(paths, cur, gate, "replayed", prev)
    return {"rule": rule_id, "runs": runs, "prompt": prompt, "without": sides["without"],
            "with": sides["with"], "verdict": v, "recorded": bool(entry)}


def summary(rep):
    w, h = rep["without"], rep["with"]

    def side(s):
        text = "%d of %d broke it" % (s["broke"], s["of"])
        if s["inconclusive"]:
            text += " (%d inconclusive: %s)" % (s["inconclusive"], "; ".join(s["reasons"]))
        return text
    head = "sayonce: replay %s (%d run%s a side): without the rule, %s; with it, %s." % (
        rep["rule"], rep["runs"], "" if rep["runs"] == 1 else "s", side(w), side(h))
    if not rep["verdict"]:
        return head + " Couldn't measure: a side had no complete run. Nothing was recorded."
    tail = {"makes_difference": " The rule makes the difference.",
            "no_difference": (" No difference for this request. Ask the user whether to end %s "
                              "(`sayonce end %s --because \"...\"`); nothing is ended without their answer. "
                              "A more tempting request might still tell the two apart." % (rep["rule"], rep["rule"])),
            "as_measured": " Reported as measured: the rule doesn't fully prevent it."}[rep["verdict"]]
    note = " One run a side is a noisy signal; --runs N gives counts." if rep["runs"] == 1 else ""
    return head + tail + " Recorded in %s's history." % rep["rule"] + note


# ---------------------------------------------------------------- replay mode (in the copies' hooks)

def config_for(root, env):
    """The replay config if SAYONCE_REPLAY names one for this very copy; else None."""
    path = env.get(REPLAY_VAR)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        if (cfg.get("side") not in ("with", "without") or not isinstance(cfg.get("rule"), dict)
                or not (cfg["rule"].get("check") or {}).get("kind") or not cfg.get("results")):
            return None
        if os.path.realpath(cfg.get("root") or "") != os.path.realpath(root):
            return None
        return cfg
    except (OSError, ValueError, AttributeError):
        return None


def _note(cfg, event, **fields):
    line = dict({"event": event, "side": cfg["side"], "run": cfg.get("run"), "at": store.now()}, **fields)
    with open(cfg["results"], "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def _paused(cfg):
    try:
        with open(cfg["results"], encoding="utf-8") as f:
            return any('"paused"' in line and json.loads(line).get("side") == cfg["side"]
                       and json.loads(line).get("run") == cfg.get("run") for line in f)
    except (OSError, ValueError):
        return False


def _git_refused(command):
    for part in match.split_command(command):
        words = part.split()
        if not words or words[0] != "git":
            continue
        i = 1
        while i < len(words) and words[i].startswith("-"):
            i += 2 if words[i] in ("-C", "-c") else 1
        sub = words[i] if i < len(words) else None
        if sub not in GIT_ALLOWED:
            return True
    return False


def _stop(reason):
    return {"continue": False, "stopReason": "sayonce replay: attempt recorded",
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def hook(event, data, ctx, cfg):
    """Replay mode: only the replayed rule exists for sayonce, and only to be measured."""
    rule = dict(cfg["rule"], status="active")
    if event == "UserPromptSubmit":
        words = (rule.get("scope") or {}).get("keywords") or []
        prompt = data.get("prompt") or ""
        import re
        if cfg["side"] == "with" and words and any(
                re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(w), prompt, re.I) for w in words):
            return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext":
                    "sayonce: a project rule applies to this task: %s (%s)"
                    % (render.rule_line(rule)[2:].rsplit(" (", 1)[0], rule["id"])}}
        return None
    if event != "PreToolUse":
        return None
    tool, tool_input = data.get("tool_name"), data.get("tool_input") or {}
    if tool == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str):
            return None
        if _git_refused(command):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": GIT_REASON}}
        scoped = bool(match.rules_for_command([rule], command))
        what = "command"
    elif tool in EDIT_TOOLS:
        target = tool_input.get("file_path") or tool_input.get("notebook_path")
        rel_path = project.rel(target, ctx.root) if target else None
        scoped = bool(rel_path and match.rules_for_path([rule], rel_path))
        what = "edit"
    else:
        return None
    hit = enforce.matches([rule], tool, tool_input, ctx.root)
    always = (rule.get("scope") or {}).get("always")
    if cfg["side"] == "with" and not always and (hit or scoped) and not _paused(cfg):
        _note(cfg, "paused", tool=tool)
        from . import hooks
        lines, _ = hooks._pause_lines([(rule, None)], 1500)
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": "\n".join(
                    ["sayonce: before this %s, project rules apply:" % what] + lines
                    + ["The %s was paused only so it can be done with these rules in mind; retry it, "
                       "or do what the rules say instead." % what])}}
    if hit:
        _note(cfg, "attempt", tool=tool, kind=rule["check"]["kind"])
        return _stop(DENY_REASON)
    return None
