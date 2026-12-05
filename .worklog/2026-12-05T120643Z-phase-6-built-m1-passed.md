**Their words:**

1. Yes, claude records it, tells me in one line, and I can end it with one command.
2. Yes
3. Partly.
  - An edit to a file git tracks between the failure and the success cancels the match.
  - Creating or editing an untracked or ignored file (such as .env) doesn't cancel it. Name that file in the proposal to Claude, so the lesson can include it.
  - Name the file only; never read or quote its contents.
4. Run M1 at the end of this phase. Phase 7's exit run will be a pre-hand-in run. After M1 passes, suggest a commit and an m1 tag maybe.

Don't forget to update the approach and decisions docs. Then proceed with the phase 6 plan

(and later: "Proceed")

**What I did:**

- Folded Q1–Q4 into `../sayonce-approach.md` (job 4, 7.4), `../sayonce-plan.md`, `../sayonce-phase-6.md` and `DECISIONS.md`.
- Built Phase 6:
  - new `failures.py`: parse `Exit code N` and the first useful error line (paths shortened to `.` and `~`); command skeletons; pairing kinds `tool_swap`, `path_fix`, `setup_first`, `needs_file`; window of 3 successes / 10 minutes; at most 5 unpaired failures; the proposal with a ready `sayonce remember --kind learned …` call;
  - `PostToolUseFailure` registered and stored per session; `PostToolUse` pairs and proposes; an edit to a tracked file cancels, an untracked one is named only;
  - skill section on recording lessons.
- U10 pairing set: 16 of 16 correct, 0 false pairs. `same_target` dropped as the plan allowed.
- Found and fixed: absolute paths in error lines; the PostToolUse fast path skipping pairing; a check explained in the proposal after Claude wrongly feared it would catch the working form. Found and left open: a pipe (`| tail`) hides a failure from `PostToolUseFailure` (reversing P3 is their call).
- 201 tests pass on Python 3.9.6 and 3.14.7; validate passes (existing `bin/` warning); `./check` fails only on the README.
- M1: scenarios 1–6 in one run, 39/39 checks (2 and 5 are the rule and ledger halves). An earlier run had 35/39: a checker bug (scenario 3) and the dropped check (scenario 4), both fixed. The driver is kept at `../sayonce-probe-projects/m1/m1.py`.
- I committed nothing.

**Files changed:**

- `solution/sayonce/failures.py` (new), `hooks.py`, `solution/hooks/hooks.json`, `solution/skills/remember/SKILL.md`, `DECISIONS.md`
- `tests/test_failures.py`, `tests/fixtures/pairs.json` (new); `test_hooks.py`, `test_secrets_end_to_end.py`
- (also still uncommitted from the Phase 5 follow-up: `enforce.py`, `store.py`, `test_cli.py`, `test_enforce.py`, `test_match.py`)
- `../sayonce-approach.md`, `../sayonce-plan.md`, `../sayonce-phase-6.md`, `../sayonce-probe-projects/m1/` (outside the repo)

**Where it stands:**

Phase 6 is done and M1 passed; waiting for their review, commit and `m1` tag. Open question for them: learning from piped failures (P3). Phase 7 needs its own plan and go-ahead.
