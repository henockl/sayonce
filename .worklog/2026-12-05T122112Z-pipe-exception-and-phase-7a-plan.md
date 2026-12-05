**Their words:**

I think we should catch the pipe issue at least narrowly in the next phase, as an exception to p3, not a reversal.

- Only for successful commands that contain a pipe.
- Only on a short fixed list of strong signatures at the start of a line
  (command not found, No such file or directory, npm ERR!, ERR_PNPM, Traceback,
  ModuleNotFoundError, Cannot find module).
- Keep it as an inferred failure, redacted and reduced like any other.
- It becomes a lesson only through the existing pairing with a later success.
- No command rewriting (no pipefail) and no telling Claude to stop piping.

Also add a couple of tests:
- the two missed trial cases as positive.
- "0 errors" output, grep error, a log tail, as negative

Make the required amendments to the docs and proceed to the phase 7 plan

**What I did:**

- Recorded the piped-failure exception to P3 in `../sayonce-approach.md` (job 4), `DECISIONS.md` (Phase 7 decisions) and `../sayonce-plan.md` (7a builds); marked "learned command escalates" as done in Phase 6; set 7a's exit to its own checks and 7b's exit as the pre-hand-in full run.
- The plan splits Phase 7 so each review stays small, so I wrote the detailed plan for 7a only: `../sayonce-phase-7a.md` (Stop safety net, session-only rules, "I told you" breaches, content checks, piped failures with the requested positive and negative tests, the in-session git re-check, the SessionStart secret audit), with four questions.
- No code written.

**Files changed:**

- `DECISIONS.md`
- `../sayonce-approach.md`, `../sayonce-plan.md`, `../sayonce-phase-7a.md` (new) (outside the repo)

**Where it stands:**

Phase 6 and M1 are waiting for their commit and tag (unless already done). Phase 7a is waiting for answers to Q1–Q4 and the go-ahead; 7b's plan follows after 7a is committed.
