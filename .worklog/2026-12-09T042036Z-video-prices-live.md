# Video: prices rule said live

## Their words

One more amend, do not pre-record the "prices in cents" rule.  I will say it live in step 2 ("Quick note: prices are always stored in cents as integers, because floats broke the order totals last year. Now, what does src/cart/total.js do?"). Step 2 must show a fresh `remembered` line, and step 7's PR description must include it.

## What I did

- `make-demo-shop video`: no prices rule. The prepared rules are now sy-1 seed, sy-2 zod, sy-3 make check; the opening line reads "sayonce: 3 rules kept · not seen lately: sy-1".
- `rehearse.py video`:
  - step 2 uses the user's prompt;
  - it checks that `sayonce: recorded sy-4` is printed in step 2, that sy-4 has its why, and that it's in `.claude/rules/sayonce.md`;
  - steps 3–6 now target sy-3;
  - step 7 checks for "cents".
- `demo-script-v3.md` updated to match.
- sayonce has no "remembered" line: `remember` prints "sayonce: recorded sy-N" plus a "kept:" line. Told the user; no change to sayonce.

## Results

Two runs in a row: PASS each, with one session id for all 10 prompts. Step 7 included sy-4 both times, via `--worktree`, and Claude noted the work isn't committed yet.

## Files changed

- Outside the repo: `sayonce-demo/make-demo-shop`, `rehearse.py`, `demo-script-v3.md`

## Where it stands

Ready to record. Nothing committed.
