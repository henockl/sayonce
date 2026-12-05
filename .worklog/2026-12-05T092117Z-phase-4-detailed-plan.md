**Their words:**

Good job. Changes committed. Proceed with the next phase

**What I did:**

- Their phase rule asks for a phase plan and a go-ahead first, so I took "Proceed with the next phase" as the request for the Phase 4 plan.
- I re-read Phase 4 in `../sayonce-plan.md`, job 2, 7.2 and 7.4 of `../sayonce-approach.md`, and U12.
- I wrote `../sayonce-phase-4.md`:
  - `conditions.py`, with a table of when each end condition is met or unknown, how the default branch is found, anchors and rename hints;
  - `SessionStart` evaluating rules, archiving ended ones, flagging stale ones and announcing once;
  - a `sayonce check` command;
  - tests on temporary git repos, and a headless run of the rule half of scenario 2 (a merge, a folder rename);
  - risks.
- I asked three questions:
  - whether to drop `--ends session` in favour of 7a's session-only rules;
  - whether to add an `ends.base` field, so a just-created branch doesn't count as merged;
  - whether anchors should be paths only for now, with automatic folder anchors.
- I wrote no code.

**Files changed:**

- `../sayonce-phase-4.md` (new, outside the repo)

**Where it stands:**

Phase 3 is committed. Phase 4 is waiting for their answers to Q1–Q3 and their go-ahead.
