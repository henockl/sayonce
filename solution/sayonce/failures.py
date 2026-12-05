"""Job 4: learn from what went wrong (approach job 4; U9, U10).

A failed Bash command is kept, redacted, as an unpaired failure of its session: the exit code,
the command's skeleton (program and bare words; values, quoted strings and flag values dropped)
and the first meaningful error line. Never the full command or output. A later successful
command of the same session that shares the failure's goal is a pair, proposed to Claude as a
fact; Claude records the lesson (`--kind learned`).
"""

import os
import re
import shlex
import time

from . import match, project, state, store
from .redact import is_common_value, name_looks_secret

WINDOW_SUCCESSES = 3       # a failure pairs only with one of the next 3 successes...
WINDOW_SECONDS = 600       # ...within 10 minutes
MAX_UNPAIRED = 5
ERROR_LINE_MAX = 160
MAX_WORDS = 5              # program and bare words kept in a skeleton; later words are values

_EXIT = re.compile(r"\AExit code (\d+)\b")
_SKIP = re.compile(r"^\s*(?:>\s|npm (?:ERR|error) (?:code|errno|path|syscall|A complete log)\b|"
                   r"Traceback \(most recent call last\):|ELIFECYCLE|\s*at\s)")
_ERRORISH = re.compile(r"error|not found|no such file|cannot find|modulenotfound|enoent|missing|"
                       r"unknown|denied|failed|refused|invalid", re.I)
_BARE = re.compile(r"\A[\w][\w./:@+-]*\Z")

# Prefixes that only choose how something runs: swapping them is a tool swap (approach 4b).
_RUNNERS = (("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("pnpm", "exec"), ("yarn", "exec"),
            ("bun", "x"), ("npx",), ("bunx",), ("pnpx",), ("npm", "run"), ("pnpm", "run"),
            ("yarn", "run"), ("bun", "run"), ("npm",), ("pnpm",), ("yarn",), ("bun",),
            ("python3", "-m"), ("python", "-m"), ("python3",), ("python",), ("node",), ("deno", "run"),
            ("deno",))
_ALIASES = {"pip3": "pip", "uv pip": "pip"}

# Task runners (Phase 8, user's rule): `npm run X`, `pnpm X`, `pnpm run X`, `yarn X`, `make X`,
# `just X`, `rake X` and `bundle exec rake X` all run "task X". A failure and a later success pair
# when X is the same and the runner differs. Makefiles and package.json are never read.
_TASK_RUNNERS = ((("bundle", "exec", "rake"), "bundle exec rake"), (("npm", "run"), "npm"),
                 (("pnpm", "run"), "pnpm"), (("yarn", "run"), "yarn"), (("pnpm",), "pnpm"),
                 (("yarn",), "yarn"), (("make",), "make"), (("just",), "just"), (("rake",), "rake"))
_NOT_TASKS = {"run", "exec", "dlx"}


def task(pattern):
    """(runner, X) when the command runs task X through a task runner, else None."""
    words = (pattern or "").split()
    for prefix, runner in _TASK_RUNNERS:
        if tuple(words[:len(prefix)]) == prefix and len(words) > len(prefix):
            name = words[len(prefix)]
            return None if name in _NOT_TASKS else (runner, name)
    return None


def parse(error):
    """(exit code, first meaningful error line) from PostToolUseFailure's `error`, or None if it
    isn't a command's own failure (a hook denial, an interruption)."""
    if not isinstance(error, str):
        return None
    m = _EXIT.match(error)
    if not m:
        return None
    lines = [l.strip() for l in error.splitlines()[1:] if l.strip()]
    useful = [l for l in lines if not _SKIP.match(l)]
    pick = next((l for l in useful if _ERRORISH.search(l)), None) or (useful or lines or [""])[0]
    if len(pick) > ERROR_LINE_MAX:
        pick = pick[:ERROR_LINE_MAX - 1].rstrip() + "…"
    return int(m.group(1)), pick


def shorten_paths(text, root):
    """The project root becomes `.` and the home folder `~`: an error line may end up in a
    committed rule, and absolute paths name the person's account."""
    root = os.path.realpath(root)
    home = os.path.expanduser("~")
    for full, short in ((root + os.sep, "./"), (root, "."), (os.path.realpath(home) + os.sep, "~/"),
                        (home + os.sep, "~/")):
        text = text.replace(full, short)
    return text


def _words(part):
    try:
        return shlex.split(part)
    except ValueError:
        return part.split()


def shape(part):
    """One simple command -> {runner, core, flags, pattern}.

    `pattern` is the program and the bare words before the first flag (a word prefix, as Phase 5
    requires); `core` is that without runner prefixes, so `npm test`, `pnpm test` and
    `pnpm run test` share the core ['test']."""
    words = _words(part)
    bare = []
    for w in words:
        if w == "-m" and bare and bare[-1] in ("python", "python3"):
            bare.append(w)
            continue
        if w.startswith("-") or not _BARE.match(w) or len(bare) >= MAX_WORDS:
            break
        bare.append(w)
    flags = sorted({w.split("=", 1)[0] for w in words if w.startswith("--") and len(w) > 2})
    pattern = " ".join(bare)
    rest = list(bare)
    if len(rest) >= 2 and " ".join(rest[:2]) in _ALIASES:
        rest = [_ALIASES[" ".join(rest[:2])]] + rest[2:]
    elif rest and rest[0] in _ALIASES:
        rest = [_ALIASES[rest[0]]] + rest[1:]
    runner = []
    changed = True
    while changed and rest:
        changed = False
        for prefix in _RUNNERS:
            if tuple(rest[:len(prefix)]) == prefix and len(rest) > len(prefix):
                runner.extend(prefix)
                rest = rest[len(prefix):]
                changed = True
                break
    return {"runner": " ".join(runner), "core": rest, "flags": flags, "pattern": pattern}


def skeleton(command):
    """[shape(part)] for every part of a (possibly chained) command; each shape also holds the
    variables set in front of that part (`env`: [(name, value)]), used only to pair (needs_env)."""
    out = []
    for part, assigned in match.split_command_env(command or ""):
        if part:
            s = shape(part)
            s["env"] = assigned
            out.append(s)
    return out


def env_shown(name, value):
    """How a variable may be kept (Phase 8, user's condition 1): `NAME=value` only when the name
    doesn't look secret and the value is a common one (numbers, true/false, environment names,
    localhost); otherwise the name alone, marked "(value not stored)"."""
    if not name_looks_secret(name) and is_common_value(value or ""):
        return "%s=%s" % (name, value), True
    return "%s (value not stored)" % name, False


def _exists(root, word):
    if not word or word.startswith("/") or ".." in word.split("/"):
        return False
    return os.path.exists(os.path.join(root, word))


def _same_runner(a, b):
    """`pnpm run` is `pnpm`, `python3` is `python`: the same way of running it."""
    def canon(r):
        r = r.replace("python3", "python")
        for pm in ("npm", "pnpm", "yarn", "bun", "deno"):
            if r == pm + " run":
                return pm
        return r
    return canon(a) == canon(b)


def pair_kind(failure, success_parts, root):
    """How a success answers a failure: tool_swap, path_fix, setup_first, or None."""
    f = failure["shape"]
    if not f["core"] and not f["runner"]:
        return None
    for i, s in enumerate(success_parts):
        if s["pattern"] == f["pattern"]:
            had = set(f.get("env") or [])
            if i == 0 and [n for n, _ in s.get("env") or [] if n not in had]:
                return "needs_env"  # the same command, with variables added in front (Phase 8)
            if i > 0:
                return "setup_first"
            if failure.get("files"):
                return "needs_file"  # same command, after an untracked file appeared (Q3)
            return None  # the same command again: the code or the world changed, not the command
        if s["core"] and s["core"] == f["core"]:
            if _same_runner(s["runner"], f["runner"]):
                if i > 0:
                    return "setup_first"
                return "needs_file" if failure.get("files") else None  # the same command, written differently
            return "tool_swap"
        if (_same_runner(s["runner"], f["runner"]) and len(s["core"]) == len(f["core"]) and s["core"]
                and s["core"][0] == f["core"][0]):
            diff = [(a, b) for a, b in zip(f["core"], s["core"]) if a != b]
            if (len(diff) == 1 and ("/" in diff[0][1] or "." in diff[0][1])
                    and _exists(root, diff[0][1]) and not _exists(root, diff[0][0])):
                return "path_fix"
        ft, st = task(f["pattern"]), task(s["pattern"])
        if ft and st and ft[1] == st[1] and ft[0] != st[0]:
            return "tool_swap"  # the same task through another runner: npm run e2e -> make e2e
    return None


# ---------------------------------------------------------------- session state

# ---------------------------------------------------------------- piped failures (exception to P3)

# The fixed list (DECISIONS.md, Phase 7). A signature counts only at the start of a line, after
# at most three "<program>: " prefixes such as "sh: jest: " or "/usr/bin/python3: ".
# "No module named" is `python -m`'s spelling of ModuleNotFoundError.
_SIGNATURES = ("command not found", "No such file or directory", "npm ERR!", "ERR_PNPM", "Traceback",
               "ModuleNotFoundError", "No module named", "Cannot find module")
_PIPED = re.compile(r"^[ \t]?(?:[^\s:]+(?: line \d+)?: ){0,3}(%s)" % "|".join(re.escape(x) for x in _SIGNATURES),
                    re.M)


def first_pipe(command):
    """Index of the first `|` (not `||`) outside quotes, or None."""
    quote, i, n = None, 0, len(command)
    while i < n:
        c = command[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 2
                continue
            if c == quote:
                quote = None
        elif c == "\\":
            i += 2
            continue
        elif c in "'\"":
            quote = c
        elif c == "|":
            if command[i + 1:i + 2] == "|":
                i += 2
                continue
            return i
        i += 1
    return None


def piped_failure(command, output):
    """For a successful command with a pipe: (the failing part, its error line) if the output
    shows one of the fixed signatures at the start of a line; else None."""
    if not isinstance(command, str) or not isinstance(output, str):
        return None
    cut = first_pipe(command)
    if cut is None:
        return None
    m = _PIPED.search(output)
    if not m:
        return None
    before = match.split_command(command[:cut])
    if not before:
        return None
    line = output[m.start():].splitlines()[0].strip()
    return before[-1], line


def record_inferred(paths, gate, sid, command, output):
    found = piped_failure(command, output)
    if not found:
        return None
    part, line = found
    return record_failure(paths, gate, sid, part, "Exit code 0\n" + line, inferred=True)


def record_failure(paths, gate, sid, command, error, inferred=False):
    """Keep a redacted unpaired failure for this session. Returns it, or None if skipped."""
    parsed = parse(error)
    parts = skeleton(command)
    if not parsed or not parts or not sid:
        return None
    code, line = parsed
    line = shorten_paths(line, paths.root)
    shape_ = parts[-1]  # in a chain, the last part is the one whose failure ended it
    if not shape_["pattern"]:
        return None
    clean = {"runner": gate.clean(shape_["runner"]), "core": [gate.clean(w) for w in shape_["core"]],
             "flags": [gate.clean(w) for w in shape_["flags"]], "pattern": gate.clean(shape_["pattern"]),
             "env": sorted({gate.clean(n) for n, _ in shape_.get("env") or []})}  # names only, never values
    entry = {"at": time.time(), "exit": None if inferred else code, "inferred": bool(inferred),
             "shape": clean, "pattern": clean["pattern"],
             "error_line": gate.clean(line), "seen": 0, "code_changed": False, "files": []}

    def change(data):
        items = [f for f in data.get("failures") or [] if f.get("pattern") != entry["pattern"]]
        items.append(entry)
        data["failures"] = items[-MAX_UNPAIRED:]
    state.update_session(paths, sid, gate, change)
    return entry


def note_edit(paths, gate, sid, rel_path):
    """An edit before a success: a git-tracked file cancels pairing (the code was fixed); an
    untracked or ignored file is remembered by name only, to be named in the proposal."""
    if not sid or not rel_path or not state.load_session(paths, sid).get("failures"):
        return
    tracked = project.git_status(["ls-files", "--error-unmatch", "--", rel_path], paths.root)
    name = gate.clean(rel_path)

    def change(data):
        for f in data.get("failures") or []:
            if tracked is False:
                if name not in f["files"]:
                    f["files"].append(name)
            else:  # tracked, or no git to tell: treat it as a code change
                f["code_changed"] = True
    state.update_session(paths, sid, gate, change)


def take_pair(paths, gate, sid, command):
    """On a success: the first unpaired failure it answers, consumed; or None. Failures past
    their window are dropped."""
    parts = skeleton(command)
    if not sid or not parts:
        return None
    found = []

    def change(data):
        keep, now = [], time.time()
        for f in reversed(data.get("failures") or []):  # the latest failure first
            if now - f.get("at", 0) > WINDOW_SECONDS:
                continue
            kind = None
            if not found and not f.get("code_changed"):
                kind = pair_kind(f, parts, paths.root)
            if kind:
                found.append((f, kind))  # a pair consumes its failure
                continue
            f["seen"] = f.get("seen", 0) + 1
            if f["seen"] < WINDOW_SUCCESSES and not f.get("code_changed"):
                keep.append(f)
        data["failures"] = list(reversed(keep))
    if not state.load_session(paths, sid).get("failures"):
        return None
    state.update_session(paths, sid, gate, change)
    if not found:
        return None
    failure, kind = found[0]
    pair = {"failure": failure, "kind": kind,
            "worked": gate.clean(" && ".join(p["pattern"] for p in parts if p["pattern"]))}
    if kind == "needs_env":
        had = set(failure["shape"].get("env") or [])
        shown = [env_shown(n, v) for n, v in parts[0].get("env") or [] if n not in had]
        pair["env"] = [gate.clean(text) for text, _ in shown]
        if all(full for _, full in shown):
            pair["worked"] = gate.clean(" ".join(t for t, _ in shown) + " " + parts[0]["pattern"])
    return pair


def _q(text):
    return (text or "").replace('"', "'").replace("`", "'")


def _env_proposal(f, failed, error, pair):
    """A command that works only with variables set in front of it (Phase 8). No check is offered:
    checks compare commands without their variables, so one would also stop the working command.
    A command rule reaches Claude just before the command instead."""
    names = ", ".join(pair.get("env") or [])
    text = "Run %s with %s set" % (failed, names)
    instead = "run %s" % pair["worked"] if "(value not stored)" not in names else \
        "set %s first, then run %s" % (names, failed)
    return ("sayonce: in this project `%s` failed (%s) and worked with %s set in front. Unless it was "
            "a one-off, record it and tell the user in one line: `sayonce remember --kind learned --text "
            "\"%s\" --why \"%s fails here without it: %s\" --command \"%s\" --instead \"%s\"`. "
            "No --check-command: checks ignore variables, so one would also stop the working command."
            % (failed, error, names, _q(text), _q(failed), _q(error), _q(failed), _q(instead)))


def proposal(pair, rules):
    """The one line Claude gets: the fact, and a ready `sayonce remember` call."""
    f, kind, worked = pair["failure"], pair["kind"], pair["worked"]
    failed = f["pattern"]
    for r in rules:  # already learned
        scope = r.get("scope") or {}
        if r.get("status") in ("active", "stale") and failed in (scope.get("commands") or []):
            return None
    error = f["error_line"] or ("exit code %d" % f["exit"] if f.get("exit") is not None else "it failed")
    files = ", ".join(f.get("files") or [])
    if kind == "needs_env":
        return _env_proposal(f, failed, error, pair)
    if kind == "setup_first":
        text = "Before %s, run the setup first: %s" % (failed, worked)
    elif kind == "needs_file":
        text = "%s needs %s to exist first" % (failed, files)
    else:
        text = "Use %s, not %s" % (worked, failed)
    line = ("sayonce: in this project `%s` failed (%s) and `%s` worked." % (failed, error, worked))
    if f.get("files"):
        line += (" Before it worked, %s was created or changed (not tracked by git); if the lesson "
                 "depends on it, name it in the rule, but never copy its contents."
                 % ", ".join("`%s`" % n for n in f["files"]))
    if failed in worked:
        line += (" The check matches only commands that start with `%s`, so `%s` is not affected."
                 % (failed, worked))
    line += (" Unless it was a one-off, record it and tell the user in one line: "
             "`sayonce remember --kind learned --text \"%s\" --why \"%s fails here: %s\" "
             "--command \"%s\" --check-command \"%s\" --instead \"run %s\"`."
             % (_q(text), _q(failed), _q(error), _q(failed), _q(failed), _q(worked)))
    return line
