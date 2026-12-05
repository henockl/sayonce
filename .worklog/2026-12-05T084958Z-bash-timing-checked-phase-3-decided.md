**Their words:**

1. Yes, but first please check that the bash timing is real (i.e. ran senario 3 with context only for a command rule). If the rule arrives too late, extend the one-time pause to bash. Make sure to note the following:
- same conditions as Edit
- never for plain 'sayonce ...' calls
- all rules matching one command (including each part of a chained command) go in a single pause
2. yes, rely on native loading for read. May be it is a good idea to put a sentence in the readme on why read is left to claude code
3. Yes:
  - a trailing slash or an existing folder becomes `<path>/**`
  - an existing file stays as it is
  - a plain name that doesn't exist yet is stored as both `<path>` and `<path>/**`
  - an absolute path inside the root is made relative
  - a path outside the root, or one containing `..`, is refused

Dont forget to update the approach document and may be the decisions md file as well.

**What I did:**

- I checked the Bash timing with a throwaway scratchpad plugin that gave a context-only rule ("make check, not npm test") on Bash. I ran it twice headless on a small test project in `../sayonce-probe-projects/timing`. Both times `npm test` ran first and Claude mentioned the rule only afterwards. The context is too late, so the one-time pause extends to Bash.
- I updated `../sayonce-approach.md`:
  - job 3: the pause on Edit, Write, NotebookEdit and Bash, with their three conditions; Read left to native loading, and why;
  - 7.3: `--path` normalisation;
  - 7.4 and 7.5: the PreToolUse rows and constants;
  - section 5: a new U29 entry for the timing check.
- I added a "Phase 3 decisions" section to `DECISIONS.md`: U29, the Bash pause, Read left to Claude Code, and path normalisation, each with the alternatives considered.
- I updated `../sayonce-plan.md`: the Phase 3 section, and a README sentence for Phase 8 on why Read is left to Claude Code.
- I updated `../sayonce-phase-3.md` with the decisions, the Bash pause wording, the normalisation rules, and the tests for chained commands and plain `sayonce` calls.
- I wrote no Phase 3 code.

**Files changed:**

- `DECISIONS.md`
- `../sayonce-approach.md`, `../sayonce-plan.md`, `../sayonce-phase-3.md` (outside the repo)

**Where it stands:**

Phase 3 is planned with Q1–Q3 decided and the timing confirmed. It is waiting for their go-ahead.
