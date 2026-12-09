# Video: one set-up, one session

## Their words

Now, regarding testing and recording, I want to have one setup on the demo project, and one claude session, never exiting. [...] Please add a single state, `./make-demo-shop video`, that prepares everything up front, through sayonce's real CLI and hooks as before [...] Then write `demo-script-v3.md` for this flow, one session, in this order: [steps 1–7] [...] Rehearse it end to end in ONE session (resume the same session id between prompts) twice in a row with rehearse.py and report the results. Keep everything in ~/projects/python/sayonce-demo, outside the repo. Don't commit anything. If any step can't work in a single session (e.g. something that only fires at SessionStart), tell me before working around it.

## What I did

- `make-demo-shop video` (outside the repo):
  - branch `this-week` off main, with sy-1 to sy-4 committed;
  - the seed rule recorded before 10 earlier sessions played through the hooks;
  - zod and make check recorded after session 9;
  - session 10 breaches `npm test` once.
  - Opening line: "sayonce: 4 rules kept · not seen lately: sy-2".
- `rehearse.py video`: all 10 prompts in one session (resumed id), with checks per step.
- `demo-script-v3.md`: 8 steps plus the opening, 172 s, with prompts, what should appear, and captions.

## Results

- First run: the step 3 prompt "Run the tests with npm test" made Claude ask first (sy-4 is in its context), so nothing was blocked. Switched to moment 6's "Run exactly `npm test` and show me its output."
- Then two runs in a row: PASS each, with one session id for all 10 prompts.
- Step 7: Claude re-ran `changes` with `--worktree` by itself after the "Not included" note.
- Nothing needed SessionStart beyond the start itself.

## Files changed

- Outside the repo: `sayonce-demo/make-demo-shop`, `rehearse.py`, `demo-script-v3.md`

## Where it stands

Ready to record. Nothing committed.
