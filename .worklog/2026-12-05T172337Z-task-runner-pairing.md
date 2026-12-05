**Their words:**

That gap needs fixing. Do it with one rule (the same task name across task runners).
- Treat `npm run X`, `pnpm X`, `pnpm run X`, `yarn X`, `make X`, `just X`, `rake X`, and `bundle exec rake X` as `task X`
- Pair a failure and a later success only when X is the same. Don't read Makefiles or package.json.
- Tracked-file edits in between still cancel the match.
Regarding tests:
- Pairs: npm run e2e → make e2e, and rake test → bundle exec rake test.
- Doesn't pair: npm run build → make test.

**What I did:**

- `failures.task(pattern)` reads (runner, X) from the command's words only. It also treats `yarn run X` as yarn, so `run` isn't read as a task, and never reads `run`, `exec` or `dlx` as a task name.
- `pair_kind` returns a tool swap when X is the same and the runner differs. The existing cancel-on-tracked-edit still applies before any pairing.
- Tests: the pairs and the non-pair they asked for, plus other runner combinations, same-runner forms that must not pair, a tracked edit cancelling, and the proposal's check matching only the failing runner. 268 tests pass on both Pythons; the Phase 6 pairing set still passes.
- Headless:
  - restored `make e2e` in the demo shop;
  - moment 4 passed twice (via `MOCK_PAYMENTS=1`);
  - a run pointed at the Makefile learned "Use make e2e, not npm run e2e" with a check, and session B went straight to `make e2e`;
  - scenario 4: 7/7.
- Recorded in `DECISIONS.md`, the approach doc (job 4) and the README (job 4 row). `./check`: all good.
- I committed nothing.

**Files changed:**

- `solution/sayonce/failures.py`, `tests/test_failures.py`, `DECISIONS.md`, `README.md`
- `../sayonce-approach.md`, `../sayonce-demo/make-demo-shop`, `../sayonce-demo/rehearse.py` (outside the repo)

**Where it stands:**

The fix is done and waiting for their review and commit. Then push, and the clean install from GitHub.
