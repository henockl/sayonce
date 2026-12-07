# Resumed sessions: real id, --previous, empty records

## Their words

Replay committed. Please check that SAYONCE_SESSION_ID and CLAUDE_CODE_SESSION_ID in Bash equal the real session id after --resume. Then fix, each with a test. The test should cover:
  - --previous skips records that never had a turn
  - empty records are deleted at session start
  - the real id wins, if the check found the temporary one
Run the full suite and ./check before I commit. You can then go to the video script

## What I did

- **Probed** a headless session, then resumed it, printing both variables from Bash. Both equalled the real, resumed id. The temporary id appeared only in the new orphan record. sayonce exports the id at SessionStart, which runs under the real id, so no change was needed.
- **`state.previous_session`** skips records that never had a turn (`had_turn`).
- **`state.prune_empty`**, called at SessionStart, deletes records with no turn, no SessionStart and no session-only rule. It skips the starting session and anything under a minute old.
- **Tests** (4, in `test_why.py`):
  - `--previous` skips a turnless record;
  - empty records are deleted, with the grace minute and the current session kept;
  - a record holding a session-only rule is kept;
  - the real id is exported and wins.
- DECISIONS.md: recorded under "Resumed sessions". Removed it and the already-fixed Stop-hook item from "Still open".

## Results

399 tests pass on Python 3.14.7 and 3.9.6. `./check`: All good (before this entry).

## Files changed

- solution/sayonce/state.py, solution/sayonce/hooks.py
- tests/test_why.py
- DECISIONS.md

## Where it stands

Ready for the user's commit. Next: the video plan.
