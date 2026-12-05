**Their words:**

Proceed with Phase 1

**What I did:**

- I built the Phase 1 engine in `solution/sayonce/`: project root lookup (`SAYONCE_ROOT` first, then walking up), the secret gate, the rule ledger with ids, end and journal, local session state, rendering to `.claude/rules/`, the `SessionStart` hook and the edit guard, and the `remember` / `end` / `list` / `show` CLI with the write marker in both plain and `--json` mode.
- The first smoke run showed the gate masking the `SAYONCE_ROOT` export as a random token, because a long path looked random. Paths are now exempt from the entropy check; random keys, including ones that contain `/`, are still masked.
- I wrote 70 tests in `tests/` and `dev/run-tests`. They pass on Python 3.9.6 and 3.14.7. They include `DB_PASSWORD=postgres` being masked while `NODE_ENV=development`, `HOST=localhost`, `PORT=5432` and `DEBUG=true` are not; `SAYONCE_ROOT` set, set but missing, and unset; and every canary through every field leaving no trace.
- `claude plugin validate solution` passes with warnings (no license or icon, files in bin/). `./check` has one FAIL, the README brief, which Phase 8 is for.
- I ran a headless two-session demo on a trial project with try-plugin's flags:
  - Session 1 recorded a pnpm rule and a zod rule scoped to `src/api/**`, stamped with its session id. It declined to hand-edit the rules file and offered the CLI instead.
  - A forced Write to the rules file was denied with the guard's message.
  - Session 2 recalled the pnpm rule with who, when and why.
  - The scoped rule loaded only after a file in `src/api/` was read, not after `web/home.js`.
- I added a root `.gitignore` for Python caches. I committed nothing.

**Files changed:**

- `solution/sayonce/` (`__init__`, `project`, `redact`, `store`, `state`, `render`, `hooks`, `cli`), `solution/bin/sayonce`, `solution/hooks/hooks.json`, `solution/.claude-plugin/plugin.json`
- `.claude-plugin/marketplace.json`, `.gitignore`
- `tests/` (helpers and eight test files), `dev/run-tests`

**Where it stands:**

Phase 1 is done and waiting for their review and commit. Phase 2 (capture and overlap) needs its own plan and their go-ahead. The interactive Phase 0 checks U7, U13 and U20 are still open.
