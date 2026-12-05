**Their words:**

Proceed with Phase 2

**What I did:**

- I built capture and the overlap check, per `../sayonce-phase-2.md`:
  - `cues.py` spots decision wording in prompts.
  - `match.py` scores overlap and decides which scopes meet.
  - The store gains supersede, merge, `order`, session correction and a small lock.
  - The turn record is kept per session and never holds prompt text.
  - Three new hooks: `UserPromptSubmit` nudges, `PreToolUse` allows plain `sayonce` calls in Bash, and `PostToolUse` reads the write marker and corrects the session stamp.
  - `remember` exits with 3 on an overlap, with `--supersedes`, `--merge` and `--distinct`.
  - `skills/remember/SKILL.md`.
- I tuned against labelled fixtures:
  - The overlap "similar" bar went from 0.5 to 0.4: similar pairs score 0.4 to 1.0, unrelated ones 0.2 or less.
  - The cue detector catches 37 of 40 decisions, with no false positives in 60 other prompts. The fixtures were written alongside the detector, so real-world numbers will be lower.
- 113 tests pass on Python 3.9.6 and 3.14.7. `claude plugin validate` passes with the same warnings as before. `./check` fails only on the README. The new hooks take about 43 ms.
- Headless run on a fresh trial project, with Bash not pre-approved:
  - A deploy rule mentioned while fixing a typo was recorded unprompted; the turn record and the session stamp were right.
  - Small talk recorded nothing.
  - Session B recalled who, when and why.
  - "We've switched from pnpm to bun" superseded the pnpm line in place.
  - Restating the deploy rule added nothing.
  - A forced paraphrase got exit 3, and Claude asked which choice to make.
- The run showed Claude chaining `; echo "exit=$?"` onto its sayonce calls, which loses the automatic allow. I told it to run sayonce as one plain command, in the session-start text, the nudge and the skill; the last run had no refused commands. I also clarified when `--instead` applies.
- I committed nothing.

**Files changed:**

- `solution/sayonce/` (new `cues.py` and `match.py`; changed `__init__`, `store`, `state`, `render`, `hooks`, `cli`), `solution/hooks/hooks.json`, `solution/skills/remember/SKILL.md`
- `tests/fixtures/` (`cues.json`, `overlap.json`), new `tests/test_cues.py` and `tests/test_match.py`; extended cli, hooks, render, state, store and secrets tests

**Where it stands:**

Phase 2 is done and waiting for their review and commit. Phase 3 (scoping) needs its own plan and their go-ahead.
