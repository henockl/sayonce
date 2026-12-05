**Their words:**

1. MIT is fine
2. Yes, skip the icon
3. Nothing in mind yet. Lets go with the made-up web shop project for now.
4. 1.0.0 is okay.

**What I did:**

- Recorded the Phase 8 decisions. Copyright: `henockl`, since they didn't name one.
- Hardening:
  - `dev/bench`: 200 rules; worst p95 90 ms (SessionStart), per-call hooks 41–55 ms;
  - `dev/concurrency`: two sessions writing at once, 30 s and 60 s, both OK.
  - Both recorded as U11 and U15.
- MIT LICENSE; version 1.0.0 in `plugin.json` and the CLI.
- README rewritten:
  - what sayonce does, with the six jobs;
  - install and usage;
  - what it writes where, and every hook and why;
  - secrets, network, good to know;
  - extensions and how it was built.
- DECISIONS index added.
- 257 tests pass on both Pythons. `./check`: no FAIL; one WARN (uncommitted work log).
- Demo, outside the repo:
  - `../sayonce-demo/make-demo-shop N` builds the made-up Pebble Shop at moment N; moment 6's earlier breach is played through the real hooks;
  - `rehearse.py` rehearses the moments headless;
  - `demo-script.md` is the script.
- Rehearsal: moments 1, 2, 3, 5 and 6 pass. Moment 4 found a job-4 gap: a fix that only sets an environment variable (`MOCK_PAYMENTS=1 npm run e2e`) isn't paired. Recorded as open; asked them.
- I committed nothing.

**Files changed:**

- `README.md`, `LICENSE` (new), `DECISIONS.md`
- `solution/.claude-plugin/plugin.json`, `solution/sayonce/__init__.py`
- `dev/bench` (new), `dev/concurrency` (new)
- `../sayonce-phase-8.md`, `../sayonce-demo/` (outside the repo)

**Where it stands:**

The repo is ready to hand in, waiting for their commit and push. After the push: a clean install from GitHub. Open: the `needs_env` decision, and with it moment 4 of the demo.
