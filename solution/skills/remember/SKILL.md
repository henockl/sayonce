---
name: remember
description: Record a lasting project decision, rule or constraint with sayonce, with who said it, when and why. Use when the user states how things are done in this project from now on (a tool to use or avoid, a convention, something to leave alone until an event), corrects a standing practice, or asks you to remember a rule. Not for one-off requests.
argument-hint: "[the decision, in the user's words]"
---

# Record a project decision with sayonce

sayonce keeps this project's rules in `.claude/sayonce/` and renders them into
`.claude/rules/sayonce.md` and `.claude/rules/sayonce/`. Those files change only through its
CLI: never edit them by hand (edits are refused). The CLI is `sayonce` on PATH, or
`${CLAUDE_PLUGIN_ROOT}/bin/sayonce`.

If arguments were given, they are the decision to record: $ARGUMENTS

## 1. Decide whether it is a lasting rule

Record it only if it should still hold in a later session: "from now on", "we use", "never",
"leave X alone until Y". A request for this task only ("use a set here", "skip the lint for
now") is not a rule; don't record it.

## 2. Fill the fields

Run the command on its own, with nothing chained (no `;`, `&&`, pipes, redirects or `$?`):
a plain call runs without a permission prompt, and errors are reported anyway.

```
sayonce remember --text "<the rule, as an instruction>" --why "<the user's reason>" \
  --quote "<the user's exact words>" [--path GLOB]... [--ends TYPE:VALUE --ends-text "..."] \
  [--instead "..."] [--check-command PAT | --check-path GLOB] [--block] [--kind decision|rule|constraint]
```

- `--text`: one sentence, as an instruction: "Use pnpm, not npm."
- `--why`: the reason the user gave. If they gave none, ask for it in one short question.
- `--quote`: the user's own words, exactly as they said them.
- `--path`: only when the rule is about some files, e.g. `--path "src/api/**"`. With no
  scope it applies everywhere.
- `--ends`: when it holds only until something happens: `date:2026-12-31`,
  `branch_merged:<branch>`, `path_missing:<path>`, `manual`. Add `--ends-text` in words.
- `--instead`: what to do instead of the forbidden thing, only when the text doesn't already
  say it. Never the forbidden thing itself:
  for "use pnpm, not npm" there is no `--instead`; for "don't edit src/gen, change the
  schema" it is `--instead "change schema/*.graphql and run codegen"`.

- `--check-command` / `--check-path`: when the rule forbids a command or editing some files, so
  sayonce can stop it if it keeps being broken: `--check-command "npm test"` (matches
  `npm test` and `npm test -- --watch`, also inside chained commands; add `*` only to match
  more, since `npm test*` also matches `npm testing`), `--check-path "src/gen/**"`. Without a
  check a rule is never blocked.
- `--check-content "TEXT"`: when the rule forbids some text in code, e.g. `--check-content
  "console.log("` with `--path "src/**"`. Plain text, case-sensitive, at least 3 characters.
- `--block`: only when the user explicitly asks for a block ("block that", "never let it run
  X"). Otherwise the check blocks from the 2nd time the rule is broken.

If the user means it only for now ("for this session", "for now", "today"), add `--session`
(with only `--text`, `--why`, `--instead`, `--quote`): it is kept for this session only, never in
the project's rules, and ends with `/clear`. `sayonce end sp-N` drops it.

Never put a secret value (a key, token, password or `.env` value) in any field; describe it
instead ("the staging API key"). If it exits with 4 on a path (`--path`, `--anchor`,
`--check-path`, a path end condition), part of the path looks like a secret: if that part is a
generated name (a build hash, an upload id), retry with the glob the message suggests; if it really
is a secret, leave that path out and tell the user why.

## 3. If it exits with 3

A kept rule is similar or opposite; nothing was written. The output lists the rules. Choose:

- `--supersedes ID`: the new rule replaces the old one (the old one is archived, and the new
  line takes its place). Use this when the user has changed their mind ("we've switched to bun").
- `--merge ID`: one rule combining both. Give the combined `--text` and a `--why`; the old
  rule keeps its id, author and date, and its scope unless you pass scope flags.
- `--distinct`: they are different rules; keep both.

If the user's new statement plainly reverses the old rule, supersede it and tell them. Otherwise
show them the rules and ask which they want.

If it names a line in the user's own file (`CLAUDE.md line 4`, `.claude/rules/x.md line 2`),
sayonce never changes that file. Propose an Edit that removes the line (the user sees and accepts
the diff), then run `remember` again. If the user rejects the edit, record nothing: ask which one
wins. Use `--distinct` only if the user says both should stand.

To be used with a task rather than a place, add `--keyword WORD` (e.g. `--keyword migration`): the
rule comes with any prompt naming that word. `sayonce undo` reverses the user's latest sayonce
change if something was recorded by mistake.

## 4. To block an existing rule

When the user asks to block a rule that is already kept: `sayonce block ID` (escalates its
check), or `sayonce block ID --check-command PAT` if it has none.

## 5. When sayonce proposes a lesson

After a command fails and a different one works, sayonce may say so and give a ready
`sayonce remember --kind learned ...` command. Run it as given (adjust the wording if needed)
(keep its `--check-command` when it has one: a check matches only commands that start with its pattern; don't add one where the proposal leaves it out) unless it was clearly a one-off, then tell the user in one line, e.g. "Learned sy-7: use pnpm
test, not npm test (npm test fails here)." They can end it with `sayonce end sy-7`. If it names a
file such as `.env`, the lesson may mention the file by name; never copy its contents.

## 6. Tell the user

One line: what was recorded and where, e.g. "Recorded sy-4: use pnpm, not npm (everywhere)."
