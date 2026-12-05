**Their words:**

Changes committed. Proceed

**What I did:**

- Their phase rule asks for a phase plan and a go-ahead before implementing, so I took "Proceed" as the request for the Phase 3 plan.
- I re-read Phase 3 in `../sayonce-plan.md`, job 3 and job 6 (the command split) in `../sayonce-approach.md`, and the Phase 0 findings U4, U5 and U6.
- I wrote `../sayonce-phase-3.md`:
  - glob matching, command splitting and command patterns in `match.py`;
  - a shown list per session, reset on compaction;
  - the one-time pause for unseen path rules on Edit, Write and NotebookEdit;
  - `InstructionsLoaded` marking natively loaded rules;
  - tests, a headless scenario 3 run, and risks.
- I asked three questions:
  - whether to extend the one-time pause to Bash, because context arrives after a command runs;
  - whether to rely on native loading on Read, to avoid showing rules twice;
  - whether to normalise `--path` folders to `folder/**`.
- I wrote no code.

**Files changed:**

- `../sayonce-phase-3.md` (new, outside the repo)

**Where it stands:**

Phase 2 is committed. Phase 3 is waiting for their answers to Q1–Q3 and their go-ahead.
