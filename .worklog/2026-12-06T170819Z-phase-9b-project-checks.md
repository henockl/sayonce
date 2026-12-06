# Phase 9b: back a rule with a project check

## Their words

Questions 1 - 4, yes. For step d in the plan, I have one change proposal:
- Compare content, not just git status. Hash `git diff` plus the untracked files before starting, and compare again after removing the violation, excluding the check's own files.
- Plant the violation in a new temporary file under the rule's scope where possible, rather than editing existing code, so removing it is a delete.
In addition, add a test where the target file already has uncommitted changes. Make sure to update the decisions, and proceed with 9b

## What I did

- Recorded the Q1–Q4 answers and the change to the verification step in DECISIONS.md, the 9b plan and the approach doc.
- Store: `link_check` and `unlink_check` (a rule's `project_checks`, with history, journaled, undoable).
- CLI:
  - `sayonce link ID --project-check PATH --kind K` and `--remove PATH`;
  - `sayonce snapshot`, and `--compare --except` (exit 5 when the tree differs);
  - `show` lists project checks;
  - `review` lists candidates and missing checks;
  - `end` and supersede outputs name the check.
- Render: "Checked by: `PATH` (kind)." Every ended notice (SessionStart, check, after git, PreToolUse) names the check file and asks Claude to propose removing it.
- New `snapshot.py`:
  - content hashes of changed, staged and untracked files, plus HEAD;
  - sayonce's own files left out;
  - `.env` files fingerprinted by size and time, never read;
  - secret-looking file names masked.
- New skill `/sayonce:project-check` (user-invoked).
- Found and fixed an older gap: a secret used as a path segment passed the secret gate (paths were exempt from the randomness check). Each segment is now judged, and word-like camelCase names aren't treated as random.
- Tests: new `test_project_check.py` (link and snapshot, including a target file with uncommitted changes, restored correctly versus by `git checkout`), and path-segment cases in `test_redact.py`.

## Results

- 323 tests pass on Python 3.9.6 and 3.14.7. `./check` passes, and validation passes with the earlier warnings. `dev/bench` worst p95 is 92.0 ms.
- Headless `m9b.py`, on a shop with an uncommitted change of the user's in `src/cart/total.js`: 18/18.
  - The content rule got a test wired into `make check`, proved with a probe in a new file, and the tree was compared by content.
  - The command rule changed the `test` script after Claude asked for a one-time override (no breach).
  - Ending the rule led Claude to propose the diff, apply it on "yes", and unlink.
  - One false miss on the first run (my check expected the edit without an answer) was fixed in the script.
- The six demo moments all pass.

## Files changed

- solution/sayonce/snapshot.py (new), store.py, cli.py, render.py, hooks.py, redact.py, __init__.py
- solution/skills/project-check/SKILL.md (new)
- tests/test_project_check.py (new), tests/test_redact.py
- README.md, DECISIONS.md
- Outside the repo: the 9b plan, the approach doc, the headless check script

## Where it stands

9b done, not committed; waiting for the user's review. Next: the 9c plan (`/sayonce:why`).
