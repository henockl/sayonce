**Their words:**

1. Yes. If I reject the CLAUDE.md edit, nothing should be recorded. Claude should ask me which one wins instead.
2. Yes, but add a way to dismiss a path flag
3. Yes, undo restores what a supersede or merge replaced
4. Yes

record the decisions and continue

**What I did:**

- Recorded the 7b decisions in `DECISIONS.md`, `../sayonce-approach.md` and `../sayonce-phase-7b.md`.
- Built 7b:
  - `instructions.py`: reads the user's files, never writes them, and masks secrets on read;
  - path flags with `sayonce dismiss`;
  - overlap of new rules with CLAUDE.md lines;
  - budget notices and task keywords;
  - `sayonce undo`, grouped by CLI call;
  - `sayonce review` and the `/sayonce:review` skill;
  - all CLI output now passes the secret gate.
- New tests in `test_instructions.py`, `test_undo.py`, `test_review.py`, plus 7b secret tests. The secret test caught a CLAUDE.md line echoed with a secret; fixed.
- Pre-hand-in run (extended `m1.py`): 49/53. Scenario 2 missed because a descriptive CLAUDE.md line was taken as overlapping a new rule; I raised the threshold for file lines to 0.5. The reject case missed one check: Claude didn't ask which one wins.
- I committed nothing.

**Files changed:**

- `solution/sayonce/` (`instructions` new; `cli`, `hooks`, `store`, `match`, `__init__`), `solution/skills/review/SKILL.md` (new), `solution/skills/remember/SKILL.md`
- tests: three new test files; secrets, hooks and instructions tests extended
- `DECISIONS.md`
- `../sayonce-approach.md`, `../sayonce-phase-7b.md`, `../sayonce-probe-projects/m1/m1.py` (outside the repo)

**Where it stands:**

The usage limit was reached mid-phase. Still to do:

- rerun scenario 2 and the reject case;
- the m7a checks;
- validate and `./check`;
- the final report with a commit message.
