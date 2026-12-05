**Their words:**

Proceed with Phase 3

**What I did:**

- I built scoping, per `../sayonce-phase-3.md`:
  - **`match.py`:** glob matching (`**`, `*`, `?`, braces, classes, root-relative); command splitting (`&&`, `||`, `;`, pipes, `&`, newlines, subshells, `$( )`, with `2>&1` kept as a redirect, and leading `cd`, `VAR=`, `env`, `sudo`, `time`, `nohup`, `command`, `exec` skipped); command patterns, including the `Bash(...)` form.
  - **Shown list:** kept per session; compaction resets it.
  - **The one-time pause:** on Edit, Write, NotebookEdit and Bash. All matching rules for one call, including every part of a chained command, come in one pause. It is never applied to plain `sayonce` calls, and the protected-path guard wins over it.
  - **`InstructionsLoaded`:** marks the rules in a natively loaded sayonce file as shown, matched by the file's path.
  - **`--path` normalisation:** their five rules.
  - **Session start:** one sentence saying a pause is context.
- I added glob and command tables as fixtures, plus tests for the pause, dedupe, compaction, the size limit, path normalisation and secrets. 131 tests pass on Python 3.9.6 and 3.14.7. Validate passes and `./check` fails only on the README.
- Scenario 3 ran headless on a fresh trial project:
  - the Write in `src/api/` was paused once, then written with zod validation;
  - the `web/` edit got nothing;
  - `npm test` was paused and never ran, and Claude ran `make check`;
  - the always-on file holds only the everywhere rule.
- With the probe plugin alongside, a Read of `src/api/orders.js` loaded the rule natively before the Write, and no pause followed.
- Finding: in the first run Claude opened the generated rule file itself, which isn't a native load, so the later Write got one harmless extra pause. Recorded in `DECISIONS.md` and left as is, since Read stays unhooked.
- I committed nothing.

**Files changed:**

- `solution/sayonce/` (`match`, `state`, `store`, `render`, `hooks`, `cli`), `solution/hooks/hooks.json`, `DECISIONS.md`
- `tests/fixtures/globs.json`, `tests/fixtures/commands.json`; extended match, state, store, hooks and secrets tests

**Where it stands:**

Phase 3 is done and waiting for their review and commit. Phase 4 (end conditions and staleness) needs its own plan and their go-ahead.
