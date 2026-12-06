---
name: review
description: Review what sayonce keeps for this project and what needs attention (stale rules, outdated paths in CLAUDE.md, overlaps, budgets, rules close to a block, rules waiting for a person, rules not seen lately).
disable-model-invocation: true
---

# Review sayonce's rules

Run `sayonce review` on its own (no chaining), then summarise it for the user in a few lines,
most important first. For each item, propose the next step and ask before changing anything:

- **stale rule**: update it (`sayonce remember ... --merge ID`) or end it (`sayonce end ID --because ...`).
- **path in the user's file** (CLAUDE.md, `.claude/rules/`): propose the Edit with the new path
  (the user accepts the diff), or `sayonce dismiss --file F --path P` if it should stay.
- **overlap**: ask which wins, then `--supersedes`, `--merge` or `--distinct`.
- **budget**: suggest scoping the named rules (`--merge ID --path ...`), or moving parts of CLAUDE.md.
- **one breach from a block**: mention it; nothing to do unless the rule is out of date.
- **waiting for a person**: ask whether the event happened; if so, `sayonce end ID --because ...`.
- **not seen in your last 10 sessions**: say that ending a rule ends it for the whole team, and ask
  for each: end it (`sayonce end ID --because ...`) or keep it (`sayonce keep ID`). Never end one
  without the user's answer.

If something was changed by mistake, `sayonce undo` reverses the user's latest sayonce write.
If the report says nothing to review, say so in one line.
