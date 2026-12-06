# Phase 9a: retire rules that never matter

## Their words

I accept all your recommendations for the three questions. Proceed.

## What I did

- Recorded the three 9a answers in DECISIONS.md and the 9a plan.
- New `solution/sayonce/usage.py`:
  - per-person counts in `local/usage.json` (ids and numbers only);
  - a session counted once (not again on resume or compaction);
  - uses (delivered, matched, breached, overridden, named) recorded once per rule per session;
  - what paths and commands a rule names;
  - which rules weren't seen in your last 10 finished sessions;
  - suggesting each once, then again after another 10 sessions.
- Wired it into SessionStart, UserPromptSubmit, PreToolUse, InstructionsLoaded and the enforcement ladder. Counting fails open.
- CLI:
  - `sayonce keep ID` (local, a plain call);
  - a "not seen" section in `review` (text and JSON);
  - a new notice priority after "other" and before "budget", with the notice capped at 5 ids.
- The review skill lists the new section. README and DECISIONS ("Phase 9a: found while building") updated.
- New `tests/test_usage.py` (27 tests).

## Results

- 295 tests pass on Python 3.9.6 and 3.14.7.
- `./check` passes; plugin validation passes with the two warnings from before.
- `dev/bench`: worst p95 94.9 ms with 200 rules.
- Headless `m9a.py`: the end and keep branches both pass.
- The six demo moments all pass.

## Files changed

- solution/sayonce/usage.py (new), hooks.py, enforce.py, cli.py, __init__.py
- solution/skills/review/SKILL.md
- tests/test_usage.py (new)
- README.md, DECISIONS.md
- Outside the repo: the 9a plan, the headless check script

## Where it stands

9a done, not committed; waiting for the user's review. Next: the 9b detailed plan.
