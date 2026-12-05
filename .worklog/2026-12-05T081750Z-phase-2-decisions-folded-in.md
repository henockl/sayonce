**Their words:**

Q1: yes, add cues.py to 7.1
Q2: Yes to your merge definition. But also:
  - Merge history entry records who, when and the quote of the change.
  - "why" is required again.
  - The scope is kept unless new scope flags are given
Q3: Yes, add "order" to 7.2
Q4: Yes, compare an everywhere rule with every rule. also compare two scoped rules when their scopes overlap. Rules with separate scopes are not to be compared.

Update the approach document with these and show me the phase 2 plan.

**What I did:**

- I updated `../sayonce-approach.md`:
  - `cues.py` added to 7.1;
  - which rules the overlap check compares, plus supersede and merge behaviour, in job 5;
  - the `order` field and the `superseded`/`merged` history entries in 7.2;
  - the `--supersedes`, `--merge` and `--distinct` rows in 7.3, and the `remember` synopsis, since `--distinct` can now be combined.
- I updated the Phase 2 bullets in `../sayonce-plan.md`.
- I updated `../sayonce-phase-2.md`: merge rules (new `why` required, scope kept unless flags are given, history with who, when, quote and previous wording), the scope comparison rule with examples and tests, and the questions replaced by the decisions taken. I showed them the plan. I wrote no code.

**Files changed:**

- `../sayonce-approach.md`, `../sayonce-plan.md`, `../sayonce-phase-2.md` (outside the repo)

**Where it stands:**

Phase 2 is planned with Q1–Q4 decided, and waiting for their go-ahead.
