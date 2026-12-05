**Their words:**

Changes committed. Give me the detailed plan for Phase 2

**What I did:**

- I re-read Phase 2 in `../sayonce-plan.md` and job 1, job 5 and sections 7.2–7.6 of `../sayonce-approach.md`.
- I wrote the detailed plan to `../sayonce-phase-2.md`. It covers:
  - the decision cue detector and the nudge on `UserPromptSubmit`, with a turn record per session that never stores the prompt text;
  - the `PreToolUse` allow for one plain `sayonce` call;
  - the `PostToolUse` marker scan (layer 2), which corrects the session stamp;
  - the overlap check with exit 3 and `--supersedes`, `--merge`, `--distinct`;
  - the remember skill;
  - the tests, the secret notes and the two-session exit run.
- I asked four questions: where the cue detector lives, what `--merge` means, an `order` field so a replacement keeps the old line's place, and whether always-on rules overlap every scope. I wrote no code.

**Files changed:**

- `../sayonce-phase-2.md` (new, outside the repo)

**Where it stands:**

Phase 1 is committed. Phase 2 is waiting for their answers to Q1–Q4 and their go-ahead.
