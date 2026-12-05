**Their words:**

I've seen your `Found while building` list. As a small follow-up:
1. Deny reasons don't need to quote the command. You can name only the rule, why it exists and the alternative, without quoting the command.
2. Make the CLI refuse a `*` glued to a word in a check or command pattern, with a hint to use the plain form. Its also worth adding a test that `npm test` matches `npm test -- --watch` but not `npm testing`.
3. May be add a readme line explaining the "hook error"
Then proceed with the next phase plan.

**What I did:**

- Deny reasons, reminders, override notes and Bash pauses no longer quote the command; they name the rule, why and the alternative (edits still name the file). A test checks a unique flag never appears in the output; the Phase 3 test that pinned the quoted form now checks the opposite.
- `--command` and `--check-command` (also on `sayonce block`) refuse a `*` glued to a word, with a hint to use the plain form or `<cmd> *`. Tests: the refusal and hint, accepted forms, and `npm test` matching `npm test -- --watch` but not `npm testing`.
- The README is still the challenge brief until Phase 8, so the "hook error" line went into the Phase 8 README list in `../sayonce-plan.md`, worded ready to paste.
- Updated `DECISIONS.md` and `../sayonce-approach.md` (job 6) with the follow-up.
- 185 tests pass on Python 3.9.6 and 3.14.7.
- Wrote `../sayonce-phase-6.md` (learning from failures, then milestone M1) with four questions: who decides a pair is a lesson; whether learned rules carry a check; an edit in between voids the pair; when to run M1.
- I committed nothing.

**Files changed:**

- `solution/sayonce/enforce.py`, `hooks.py`, `store.py`; `tests/test_enforce.py`, `test_hooks.py`, `test_cli.py`, `test_match.py`; `DECISIONS.md`
- `../sayonce-plan.md`, `../sayonce-approach.md`, `../sayonce-phase-6.md` (new) (outside the repo)

**Where it stands:**

Phase 5 is committed; the follow-up is ready for their review and commit. Phase 6 is waiting for answers to Q1–Q4 and the go-ahead.
