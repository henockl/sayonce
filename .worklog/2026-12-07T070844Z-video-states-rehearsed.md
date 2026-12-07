# Video: shop states and rehearsals

## Their words

The answer is Yes for all of your 5 questions.

## What I did

- Recorded Q1–Q5 in DECISIONS.md and the video plan.
- `make-demo-shop` (outside the repo):
  - clips 7 and 8 reuse state 6;
  - state 2 adds a seed-script rule and 10 earlier sessions played through sayonce's real hooks;
  - state 6 commits `.claude/` (replay copies HEAD);
  - new state 9: the week's rules recorded through the CLI on branch `this-week`, with the redesign merged into main so the checkout rule ends by its condition.
- `rehearse.py`:
  - a resumable session helper;
  - clip 2 checks the unused notice and "Keep it.";
  - clip 6 is one conversation ending in `/sayonce:why`;
  - new clips 7 (replay), 8 (project check, "Run it anyway."), 9 (PR description).
- The m10 check tolerates state 6's commit.
- Script updated to what the rehearsals showed.

## Results

- First run: 7/9. Clip 6: my check wanted the word "override". Clip 8: my rehearsal answered "Yes" where the skill rightly asks for "run it anyway". Both fixed in the rehearsal.
- Then two full runs in a row: 9/9 each.

## Files changed

- DECISIONS.md
- Outside the repo: `sayonce-demo/make-demo-shop`, `rehearse.py`, `demo-script.md`; the video plan; the m10 check script

## Where it stands

Video states and rehearsals done. Waiting for the push, then the rehearsal against the GitHub install. Two small sayonce wording fixes proposed, not made.
