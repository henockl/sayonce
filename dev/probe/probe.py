#!/usr/bin/env python3
"""sayonce probe hook: logs what each hook event receives, to test design assumptions.

Throwaway research code, not part of the plugin. Called as `probe.py <EVENT>` with the hook
input on stdin. Appends one JSON line per call to <project>/.probe-log/events.jsonl.

It logs field names and a few chosen values. It never logs environment variable values,
except the plugin's own path variables and SAYONCE_SESSION_ID.

Optional behaviours, switched on by <project>/.probe-config.json:
  {"inject_on_edit": {"prefix": "src/api/", "text": "..."},   # U6: context on Edit/Write
   "deny_command":   {"contains": "npm test", "reason": "..."}, # U26: deny with an alternative
   "allow_cli": true,                                           # U7: allow plain sayonce-probe-cli
   "rule_on_prompt": {"path": ".claude/rules/late.md", "glob": "src/late/**", "text": "..."}}  # U5
Python 3.9 compatible.
"""
import fnmatch
import json
import os
import re
import sys
import time

T0 = time.time()
CLI = "sayonce-probe-cli"
METACHARS = re.compile(r"[;&|`$<>()\n\\]")


def project_dir(data):
    return os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()


def load_config(root):
    try:
        with open(os.path.join(root, ".probe-config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def short(value, n=200):
    if isinstance(value, str) and len(value) > n:
        return value[:n] + "...[%d chars]" % len(value)
    return value


def summarise(event, data):
    """Field names plus the values the experiments need."""
    out = {"fields": sorted(data.keys())}
    for key in ("session_id", "cwd", "source", "permission_mode", "load_reason", "memory_type",
                "file_path", "trigger_file_path", "globs", "tool_name", "stop_hook_active",
                "agent_type", "agent_id", "is_interrupt", "duration_ms", "tool_use_id"):
        if key in data:
            out[key] = data[key]
    if "prompt" in data:
        out["prompt"] = short(data["prompt"], 120)
    ti = data.get("tool_input")
    if isinstance(ti, dict):
        out["tool_input"] = {k: short(ti[k]) for k in ("command", "file_path") if k in ti}
    if "error" in data:
        out["error_head"] = str(data["error"]).splitlines()[:2]
    tr = data.get("tool_response")
    if tr is not None:
        out["tool_response_type"] = type(tr).__name__
        if isinstance(tr, dict):
            out["tool_response_keys"] = sorted(tr.keys())
            for k in ("stdout", "stderr", "interrupted", "returnCodeInterpretation", "exitCode"):
                if k in tr:
                    out["tool_response_" + k] = short(tr[k])
        else:
            out["tool_response"] = short(str(tr))
    if "last_assistant_message" in data:
        out["last_assistant_message"] = short(data["last_assistant_message"], 120)
    return out


def env_summary():
    keep = ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PLUGIN_DATA", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
            "SAYONCE_SESSION_ID")
    return {
        "python": sys.version.split()[0],
        "python_exe": sys.executable,
        "env": {k: os.environ.get(k) for k in keep},
        "env_names_claude": sorted(k for k in os.environ if k.startswith("CLAUDE")),
    }


def behaviours(event, data, root, cfg):
    """Return the hook's JSON output (or None) for the configured experiments."""
    ti = data.get("tool_input") or {}
    if event == "SessionStart":
        env_file = os.environ.get("CLAUDE_ENV_FILE")
        if env_file:
            with open(env_file, "a") as f:
                f.write("export SAYONCE_SESSION_ID=%s\n" % data.get("session_id", ""))
        # U13: a hook write under .claude/
        os.makedirs(os.path.join(root, ".claude", "sayonce-probe"), exist_ok=True)
        with open(os.path.join(root, ".claude", "sayonce-probe", "hello.json"), "w") as f:
            json.dump({"written_at": time.time(), "source": data.get("source")}, f)
        return None
    if event == "UserPromptSubmit" and cfg.get("rule_on_prompt"):
        r = cfg["rule_on_prompt"]
        path = os.path.join(root, r["path"])
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write('---\npaths: ["%s"]\n---\n%s\n' % (r["glob"], r["text"]))
        return None
    if event != "PreToolUse":
        return None
    tool = data.get("tool_name")
    if tool == "Bash":
        cmd = ti.get("command", "")
        if cfg.get("allow_cli") and cmd.strip().startswith(CLI) and not METACHARS.search(cmd):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "allow",
                                           "permissionDecisionReason": "probe: plain CLI call"}}
        deny = cfg.get("deny_command")
        if deny and deny["contains"] in cmd:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": deny["reason"]}}
    if tool in ("Edit", "Write") and cfg.get("inject_on_edit"):
        inj = cfg["inject_on_edit"]
        rel = os.path.relpath(ti.get("file_path", ""), root)
        if rel.startswith(inj["prefix"]) or fnmatch.fnmatch(rel, inj["prefix"] + "*"):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "additionalContext": inj["text"]}}
    return None


def main():
    event = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {"_unparsed": short(raw)}
    root = project_dir(data)
    cfg = load_config(root)
    output, err = None, None
    try:
        output = behaviours(event, data, root, cfg)
    except Exception as e:  # the probe must never break the session
        err = type(e).__name__ + ": " + str(e)
    record = {"event": event, "t": round(T0, 3), "ms": round((time.time() - T0) * 1000, 1)}
    record.update(summarise(event, data))
    if event in ("SessionStart", "PreToolUse") or cfg.get("log_env_every_event"):
        record.update(env_summary())
    if output is not None:
        record["output"] = output
    if err:
        record["error_in_probe"] = err
    try:
        log_dir = os.path.join(root, ".probe-log")
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "events.jsonl"), "a") as f:
            f.write(json.dumps(record) + "\n")
    except OSError:
        pass
    if output is not None:
        sys.stdout.write(json.dumps(output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
