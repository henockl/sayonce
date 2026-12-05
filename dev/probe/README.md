# sayonce probe

Throwaway research plugin used in Phase 0 to test the design's assumptions before writing
sayonce itself. It is not part of the plugin (`solution/`) and is never loaded by it.
Results are in `DECISIONS.md` at the top of the repo.

## What it does

- `hooks/hooks.json` registers one hook per event sayonce uses. Each calls `probe.py <EVENT>`,
  which appends one JSON line to `<project>/.probe-log/events.jsonl`: field names and a few
  chosen values. It never logs environment variable values, only names, plus the plugin's
  path variables and `SAYONCE_SESSION_ID`.
- `SessionStart` appends `export SAYONCE_SESSION_ID=<session_id>` to `$CLAUDE_ENV_FILE` and
  writes `.claude/sayonce-probe/hello.json`.
- `bin/sayonce-probe-cli` prints the session id variables, its path, the working directory and
  the names of `CLAUDE*` variables, and ends with a fake write marker. `sayonce-probe-cli write`
  also writes a file and a path-scoped rule under `.claude/`.
- `<project>/.probe-config.json` switches on test behaviours (see the top of `probe.py`):
  inject context on Edit/Write, deny a command with an alternative, allow plain CLI calls,
  write a rule file when a prompt arrives.

## Rerun

```bash
dev/probe/make-test-project ~/somewhere/probe-project     # NOT inside a session scratchpad:
                                                           # Claude Code won't load CLAUDE.md there
cd ~/somewhere/probe-project
CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 ENABLE_CLAUDEAI_MCP_SERVERS=false \
  claude --setting-sources project,local --plugin-dir "$(cd -P ../path/to/sayonce/dev/probe && pwd)"
# then read .probe-log/events.jsonl
```

Run from inside another Claude Code session, also unset that session's `CLAUDE_CODE_*`,
`CLAUDECODE`, `CLAUDE_PID` and `CLAUDE_EFFORT` variables first, so the nested session starts clean.
