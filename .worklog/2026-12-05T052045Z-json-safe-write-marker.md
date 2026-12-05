**Their words:**

Plan looks good. There was a mistake in the approach document that I fixed. Every CLI printing `sayonce: <verb> <id>` as its first line in both plain and --json mode actually breaks the JSON that the skills and the tests read. As a result, I've edited section 7.3 and 7.5 to corret this. Reread those sections and update Phase 1 and Phase 2. Otherwise, I approve the plan.

**What I did:**

- I re-read sections 7.3–7.5 of `../sayonce-approach.md`: the marker is now the first line in plain mode and a top-level `"marker"` field in `--json` mode, found with one regex anywhere in the output, and accepted only if the rule or pending file exists and its latest history entry is under a minute old.
- I updated `../sayonce-plan.md`: Phase 1's marker step and its tests (marker in both modes, `--json` output still parses), and Phase 2's layer 2 step (the regex, the existence and freshness check) and its tests (`--json` output, rejection of stale or unknown ids).
- I noted to them that section 7.6's layer 2 text still says "lines", which reads slightly off now that the `--json` marker is a field. I didn't edit their document.
- No code written, nothing committed.

**Files changed:**

- `../sayonce-plan.md` (outside the repo)
- this log entry

**Where it stands:** overall plan approved. Next: I give the detailed Phase 0 plan and wait for their go-ahead.
