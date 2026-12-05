**Their words:**

Proceed

**What I did:**

- I built the Phase 0 probe in `dev/probe/`: a throwaway plugin with one logging hook per event, a `bin/` CLI that prints session id variables and writes under `.claude/` on request, a script that builds test projects, and a README.
- I ran about ten headless Claude sessions with try-plugin's flags against throwaway test projects. The first project sat in my scratchpad, where Claude Code refuses to load CLAUDE.md and rules by design, so I moved the test projects to `sayonce-probe-projects/` next to the repo.
- A helper agent read the Claude Code skills page and reported its frontmatter fields to me (U19).
- Results: U1, U3, U4, U5, U9, U11, U19, U24, U25, U26, U27 hold; U7 holds headless; U6 only partly (context on an Edit arrives after the edit; Claude fixes it with a second edit); U13 holds for hook and CLI writes, but Claude's own Bash commands that name `.claude/` paths need approval; U28 holds at start, on resume and in subagents. I also found that the Bash tool already carries `CLAUDE_CODE_SESSION_ID`.
- I wrote everything into `DECISIONS.md`, with five proposed changes to the approach (P1–P5), not applied.
- I ran `./check`: two FAILs expected at this stage (empty `solution/`, README still the brief).
- Nothing committed.

**Files changed:**

- `dev/probe/.claude-plugin/plugin.json`, `dev/probe/hooks/hooks.json`, `dev/probe/probe.py`, `dev/probe/bin/sayonce-probe-cli`, `dev/probe/make-test-project`, `dev/probe/README.md` (new)
- `DECISIONS.md` (new)
- `../sayonce-probe-projects/p1`, `p2` (throwaway test projects, outside the repo)
- this log entry

**Where it stands:** not finished: waiting for their interactive check (U7 prompt, U20 trust dialog, U28 after `/clear`, U13 CLAUDE.md diff) and their decision on proposals P1–P5.
