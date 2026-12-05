**Their words:**

1. Yes, drop the session end type.
2. Yes to `ends.base`. Check both the local branch and origin/<branch>. No fetching; the README says a remote merge is seen after a pull. A squash merge, or a deleted branch with no merge commit naming it, becomes a manual check: the SessionStart notice asks the user, and the rule stays active until answered.
3. Yes, paths only. Anchors from a path scope use only the fixed part up to the first wildcard (`src/**/*.test.ts` anchors `src`). A pattern with no fixed part, such as `**/*.md`, gets no anchor.

Don't forget to update the approach document and the decisions. Proceed with phase 4 plan.

**What I did:**

- I updated `../sayonce-approach.md`:
  - job 2: the `session` end type dropped; `branch_merged` with `ends.base`, local or `origin/` branch, no fetching, and the manual check; anchors as paths from fixed scope parts;
  - 7.2: `ends.base` added and `session` removed.
- I updated `../sayonce-plan.md` (Phase 4, plus the README sentence on pulls for Phase 8), `../sayonce-phase-4.md`, and `DECISIONS.md` (Phase 4 decisions).
- I built Phase 4:
  - `conditions.py`: end conditions, default branch, `ends.base`, merge-commit fallback, "needs a person" for squash merges, anchors, and rename hints from git history;
  - `SessionStart` ends met rules once, flags or restores stale ones, re-renders, puts the notices first within the 2,000-character budget, and lists the rules to confirm or end by hand in `systemMessage`;
  - `sayonce check`, added to the plain-call allow list;
  - `remember` refuses `--ends session`, `file_contains`/`file_lacks`, git conditions outside git, and paths outside the root; anchors must be existing paths, and folder anchors are added from the scope automatically;
  - clearer default wording for end conditions;
  - a shorter fixed session-start description.
- I fixed two problems found along the way:
  - A usage error echoed the caller's input, a secret included, to stderr; every usage error now passes the secret gate.
  - Limiting `git log` to the old path hid renames.
- 159 tests pass on Python 3.9.6 and 3.14.7. Validate passes; `./check` fails only on the README. `SessionStart` takes about 57 ms.
- Scenario 2 ran headless:
  - session A recorded both rules, with `ends.base` and anchors;
  - before the merge, `check` changed nothing;
  - after a scripted merge and `git mv`, session B reported the checkout rule ended and the v1 rule stale with the v2 rename, and asked what to do.
- I committed nothing.

**Files changed:**

- `solution/sayonce/` (new `conditions.py`; changed `__init__`, `project`, `store`, `cli`, `hooks`, `render`), `DECISIONS.md`
- new `tests/test_conditions.py`; extended hooks, cli, store and secrets tests
- `../sayonce-approach.md`, `../sayonce-plan.md`, `../sayonce-phase-4.md` (outside the repo)

**Where it stands:**

Phase 4 is done and waiting for their review and commit. Phase 5 (enforcement, job 6) needs its own plan and their go-ahead.
