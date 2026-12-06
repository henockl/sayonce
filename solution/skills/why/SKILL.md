---
name: why
description: Explain which project rules sayonce showed you or held you to in this session (or the previous one), with who set each, when and why. Use when the user asks why you did or didn't do something, which rules applied, or who decided a rule you followed.
argument-hint: "[previous]"
---

# Which rules applied, and why

Run one of these on its own (no chaining). The CLI is `sayonce` on PATH, or
`${CLAUDE_PLUGIN_ROOT}/bin/sayonce`.

- This session: `sayonce why --session ${CLAUDE_SESSION_ID}`
- The session before this one (the user says "previous", "last time", "yesterday", or
  `$ARGUMENTS` is `previous`): `sayonce why --previous`

Then answer from its output only:

- Most important first: rules you were **held to** (blocked, reminded, overridden, or counted as
  broken when the user said so), then rules you were **shown**, then rules that **ended**.
- For each rule, keep its id, who set it, the date and the reason exactly as printed. Don't add
  reasons of your own.
- If the user asked about one action ("why didn't you run npm test?"), answer with the line for
  the rule behind it and quote its id; skip the rest unless asked.
- If a rule isn't in the output, sayonce didn't show it or hold you to it in that session: say so,
  rather than guessing. Rules that apply everywhere are only counted, not listed, unless something
  happened to them; `sayonce list` shows them all.
