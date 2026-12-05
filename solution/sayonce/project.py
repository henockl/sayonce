"""Where the project is, and project-relative paths (approach section 1).

The root is the folder Claude was launched in. Hooks get it as CLAUDE_PROJECT_DIR.
SessionStart exports it as SAYONCE_ROOT for the CLI, which falls back to walking up from its
working directory when the variable is unset.
"""
import os
import subprocess

from . import ROOT_VAR

STORE_DIR = os.path.join(".claude", "sayonce")


def _real(path):
    return os.path.realpath(os.path.expanduser(path))


def hook_root(data, env=None):
    """Root for a hook: CLAUDE_PROJECT_DIR, else the hook input's cwd, else the process cwd."""
    env = os.environ if env is None else env
    return _real(env.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd())


def find_root(start=None, env=None):
    """Root for the CLI: SAYONCE_ROOT if it names a folder, else walk up from `start`."""
    env = os.environ if env is None else env
    named = env.get(ROOT_VAR)
    if named and os.path.isdir(named):
        return _real(named)
    start = _real(start or os.getcwd())
    folder = start
    while True:
        if os.path.isdir(os.path.join(folder, STORE_DIR)):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return git_toplevel(start) or start


def rel(path, root):
    """`path` relative to `root`, with forward slashes; None if it lies outside the root."""
    full = _real(path if os.path.isabs(path) else os.path.join(root, path))
    root = _real(root)
    if full == root:
        return "."
    if not full.startswith(root + os.sep):
        return None
    return os.path.relpath(full, root).replace(os.sep, "/")


def _git(args, cwd):
    try:
        out = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def git_toplevel(start):
    top = _git(["rev-parse", "--show-toplevel"], start)
    return _real(top) if top else None


def git_user_name(root):
    """Who said it: git user.name, else "user". Never the email (decision U21)."""
    return _git(["config", "user.name"], root) or "user"


def git_status(args, cwd):
    """Run git for its exit status: True (0), False (1), None (git missing, error, timeout)."""
    try:
        out = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return {0: True, 1: False}.get(out.returncode)
