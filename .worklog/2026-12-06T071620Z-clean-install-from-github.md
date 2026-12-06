# Clean install from GitHub

## Their words

Changes pushed. Proceed

## What I did

- Installed sayonce with the README's command, `claude plugin install sayonce --marketplace henockl/sayonce`, in a throwaway config directory. It installed 1.0.0, identical to the pushed `solution/`.
- Found that `--marketplace` is a flag of the terminal command. Inside a session, the route is `/plugin marketplace add henockl/sayonce` then `/plugin install sayonce@sayonce`. `/plugin` can't run headless, so that form wasn't run. The README now gives both.
- On fresh Pebble Shops, installed sayonce from GitHub at local scope (no `--plugin-dir`, user settings untouched) and ran the six demo moments headless. All six pass.
- Moment 4 first showed a MISS that turned out to be a false alarm in the rehearsal check: it matched `ECONNREFUSED` in `cat scripts/e2e.js` output. The failing command hadn't run. Fixed the check to look for the error line itself and reran moment 4: PASS.
- Recorded this in DECISIONS.md, the approach doc and the Phase 8 plan.

## Files changed

- README.md (Install section)
- DECISIONS.md (Phase 8: found while building)
- Outside the repo: the approach doc, the Phase 8 plan, the demo rehearsal script

## Where it stands

Phase 8 step 5 done: the GitHub install runs one moment per job. `./check` all good. Not committed; waiting for the user's review.
