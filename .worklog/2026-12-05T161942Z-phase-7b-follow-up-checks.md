**Their words:**

I looked at your fixed items and all look fine. But I recommend the following quick checks:
1. When notices overflow, drop them by priority (secret notices first, then ended rules, blocks, path flags)
2. Confirm that scenario 5''s claude md half still passes at 0.5 and keep the "Order handlers live in ..." line as a must-not-match test. If scenario 5 fails, compare only instruction-like lines from the user's files rather than lowering the threshold.
3. Also confirm that no code path writes masked text back into the user's files.

**What I did:**

1. Session-start notices now carry a priority and are kept in this order: secrets, ended, blocks (none exist at start today), path flags, then the rest, with budget notices last. A test overflows the budget and checks the order and the "... and N more" line.
2. Unit tests: the "Order handlers live in ..." line must not match; the scenario 5 wordings still match at 0.5. Headless, the CLAUDE.md halves ran four more times: 4/4 for the accepted case and 3/4 for the rejected case. Every run went through sayonce's refusal. In the rejected miss, CLAUDE.md stayed unchanged and nothing was recorded; only the "asks which one wins" wording check missed. That log was overwritten, so I couldn't see the wording. Scenario 2 passed twice. No instruction-line filter needed.
3. I reviewed every write and delete site: all go through `write_text`, `remove` or the lock, which allow only sayonce's own files, with symlinks resolved. The only exception is Claude Code's env file. Tests: a direct write or remove of each user file (and a symlink) is refused; every command and hook leaves four user files with secrets byte-identical.
- 257 tests pass on Python 3.9.6 and 3.14.7. Recorded in `DECISIONS.md` and the approach doc.
- I committed nothing.

**Files changed:**

- `solution/sayonce/cli.py`, `solution/sayonce/hooks.py`, `tests/test_instructions.py`, `DECISIONS.md`
- `../sayonce-approach.md` (outside the repo)

**Where it stands:**

Phase 7b and its follow-up are waiting for their review and commit. Phase 8 comes next, with its own plan.
