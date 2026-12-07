# sayonce

**A project memory for Claude Code.** You say something once ("leave the checkout page alone until
the redesign is merged", "we use pnpm here, the monorepo needs workspaces") and sayonce keeps it as a
rule: who said it, when, and why. It brings the rule back in later sessions only where it applies,
ends it when its condition is met, learns from failed commands, keeps your instruction files tidy,
and blocks a rule that keeps getting broken. It also notices a rule that hasn't mattered to you in a
while and asks whether to end it.

It is plain Python (3.9 or later, standard library only), and makes no network calls and no model
calls of its own, except `/sayonce:replay`, which only you can start: it runs headless Claude Code
(see [Replay](#replay)). All judgement stays with the Claude you are already talking to: sayonce's hooks
decide *when* something needs attention, and a small engine does the bookkeeping.

## The six jobs, in one example each

| Job | What you do | What sayonce does |
|---|---|---|
| **Remember what was agreed, and why** | Mention in passing: "dates are ISO 8601 here, a script parses the reports". | Claude records it (`sayonce: recorded sy-1`). Next week a new session answers "who decided that, and why?" with your name, the date and the reason. |
| **Know when a rule stops applying** | "Leave pages/checkout alone until the redesign branch is merged." | The rule carries an end condition. When `redesign` is merged into main, the rule is archived and you're told: `sayonce: ended: sy-2`. A rule whose folder was renamed is flagged *stale* with the new path; so is a path your own CLAUDE.md names. |
| **Apply a rule only where it belongs** | "Handlers in src/api validate input with zod." | The rule reaches Claude when it works in `src/api/`, and nowhere else. A command rule ("run the tests with make check") arrives just before that command; a task rule arrives with a prompt that names its keyword. |
| **Learn from what went wrong** | Claude runs `python -m pytest`, it fails (`No module named pytest`), then `uv run pytest` works. | Claude is offered the lesson and records it with a check. Next session it goes straight to `uv run pytest`. The same task through another runner (`npm run e2e` → `make e2e`) is learned, and so is a command that works only with a variable set (`MOCK_PAYMENTS=1 npm run e2e`); a value is kept only if it's plainly harmless, otherwise just the variable's name. An ordinary failing test, fixed by an edit, is *not* turned into a lesson. |
| **Keep the instructions clean** | "We've switched to pnpm." (an older rule, or a CLAUDE.md line, says npm) | The new rule is held until the conflict is settled: it replaces the old rule in place, or Claude proposes removing the CLAUDE.md line and you accept the diff. Two conflicting lines never stand side by side. |
| **Stop a rule being broken again** | Claude runs `npm test` despite "run the tests with make check", twice. | The first time it's reminded; from the second it's blocked, with the reason and the alternative. You can still say "run it anyway" once. "I told you not to…" counts as a breach too. |

## Install

From a terminal:

```
claude plugin install sayonce --marketplace henockl/sayonce
```

or inside Claude Code:

```
/plugin marketplace add henockl/sayonce
/plugin install sayonce@sayonce
```

You need `python3` (3.9 or later) on your PATH; nothing else to install or configure. Start a new
session after installing.

## Using it

Talk as you normally would. When you state something that should outlast the session, Claude
records it and tells you in one line. If it misses one, it's reminded once at the end of the turn.
You can also ask directly ("remember that…") or run `/sayonce:remember`.

- `/sayonce:review` shows what needs attention: stale rules, outdated paths in your CLAUDE.md,
  overlaps, rules close to a block, rules waiting for you to confirm something happened, and rules
  not seen in your last 10 sessions.
- `/sayonce:project-check [ID]` backs a rule with a check in the project itself (a lint rule, a
  test, a hook or a changed script), so people and CI are held to it too. You accept the diff.
- `/sayonce:why` lists the rules Claude was shown or held to in this session (or `previous`), with
  who set each, when and why. Claude uses it too when you ask "why didn't you…?".
- Say "for this session…" to keep a rule for this session only: it never reaches the store.

Claude drives the `sayonce` command-line tool, and you can too (`sayonce --help`):

| Command | What it does |
|---|---|
| `sayonce remember --text … --why …` | Record a rule. Where it applies: `--path GLOB`, `--command PAT`, `--keyword WORD`. When it stops: `--ends date:…\|branch_merged:…\|path_missing:…\|manual`. What it forbids: `--check-command`, `--check-path`, `--check-content`. Also `--session`, and after an overlap `--supersedes ID`, `--merge ID` or `--distinct`. |
| `sayonce list`, `sayonce show ID` | What's kept. |
| `sayonce end ID --because …` | End a rule by hand. |
| `sayonce block ID` | Block a rule now, without waiting for a second breach. |
| `sayonce check` | Run end conditions and staleness checks now. |
| `sayonce review` | The report behind `/sayonce:review`. |
| `sayonce undo` | Reverse your latest sayonce change (a supersede or merge is undone in one step). |
| `sayonce dismiss --file F --path P` | Stop flagging a path that your own instruction file names. |
| `sayonce link ID --project-check PATH --kind lint\|test\|hook\|script` | Record the project file that holds a check for a rule (`--remove PATH` to forget it). |
| `sayonce snapshot [--compare --except PATH]` | Content hashes of the working tree, to show it's back as it was after a planted violation. |
| `sayonce changes --since REF [--worktree]` | Rule changes on this branch since it left REF (added, replaced, ended, changed, blocked, overridden), with reasons, as Markdown for a PR description. Uncommitted rule changes are left out with a note unless `--worktree`. |
| `sayonce replay ID [--show \| --set-prompt TEXT \| --runs N]` | Measure whether a rule with a check changes what Claude does (see [Replay](#replay)). `/sayonce:replay` walks you through it. |
| `sayonce why [--previous \| --session ID]` | The rules Claude was shown or held to in this session (or the previous one): blocked, reminded, shown, ended, with who, when and why. |
| `sayonce keep ID` | Keep a rule suggested as not seen lately; it isn't suggested again for another 10 of your sessions. |

A rule, as it appears in the generated rule file Claude Code loads:

```
- Leave pages/checkout alone until the redesign is merged. Why: the redesign rewrites it.
  Until: redesign is merged. (Dana, 2026-12-05, sy-2)
```

## What it writes, and where

Everything lives under `.claude/` in your project:

| Path | Committed? | What |
|---|---|---|
| `.claude/sayonce/rules/sy-N.json` | yes | One file per live rule: text, why, who, when, your words, scope, end condition, check, history. |
| `.claude/sayonce/archive/sy-N.json` | yes | Ended, superseded and undone rules, with their history. |
| `.claude/sayonce/dismissed.json` | yes | Path flags you dismissed. |
| `.claude/rules/sayonce.md` | yes | Generated: rules that apply everywhere. Claude Code loads it at start. |
| `.claude/rules/sayonce/<folder>.md` | yes | Generated: folder rules, with `paths:` so Claude Code loads each only for matching files. |
| `.claude/sayonce/local/` | no (it ignores itself) | Per-person state: session records (including what happened to which rule, without command text), breach counts, how often each rule came up in your sessions (ids and numbers only), the last working-tree snapshot (paths and hashes), the change journal behind `undo`, redacted failures waiting to be paired, an error log. |

Committing the store means the team shares the rules, and a block holds for everyone.

**sayonce never writes your own CLAUDE.md, CLAUDE.local.md or `.claude/rules/` files.** When one
of their lines is outdated or contradicts a new rule, Claude proposes the edit, and you accept or
reject the diff. sayonce's own files change only through its CLI; Claude's direct edits to them are
refused.

## Every hook, and why

| Hook | Why |
|---|---|
| `SessionStart` | Checks end conditions and staleness, rebuilds the generated rule files, audits everything kept for secrets, counts the session, and gives Claude a short note on what changed since last time and which rules haven't come up lately. You see one line, e.g. `sayonce: 12 rules kept · ended: sy-2`. |
| `UserPromptSubmit` | Spots wording that sounds like a lasting decision, "for this session", "I told you", an override ("anyway"), or a rule's keyword, and adds a line of context. Your prompt is never stored. |
| `PreToolUse` (Edit, Write, NotebookEdit, Bash) | Shows a folder or command rule the first time it matters (a short pause, worded as context), and applies the reminder-then-block ladder to rules with a check. Lets plain `sayonce …` calls through without a permission prompt. |
| `PostToolUse` (Bash) | Notices `sayonce` output, pairs a failed command with the one that then worked, and re-checks end conditions right after `git merge`, `pull`, `checkout`, `mv` and the like. |
| `PostToolUseFailure` (Bash) | Keeps a redacted note of a failed command (exit code, command shape, first error line) to pair later. |
| `InstructionsLoaded` | Notes which folder rules Claude Code loaded by itself, so they aren't shown twice. |
| `Stop` | If the turn had a decision and nothing was recorded, asks Claude once to record it or say why not. |

**Read is not hooked.** Claude Code already loads folder rules when Claude reads a matching file;
sayonce pauses before an edit only if the rule hasn't arrived yet.

**sayonce never fetches.** End conditions are checked against your local git: a branch merged on
GitHub counts once you've pulled.

## Secrets

Nothing sayonce keeps between sessions may hold a secret, so:

- every write (rules, quotes, history, failure notes, session records, journal, generated files)
  passes a secret detector first: anything that looks like a key, token, password or private key is
  masked as `[secret removed]`, and a rule that is mostly a secret is refused;
- a path, glob or anchor with a part that looks like a secret is refused, not masked (a masked
  path would quietly stop matching), with a glob to use instead if the part is just a generated
  name; hashed build files, timestamped migrations, UUIDs and SHAs pass;
- failures keep only the command's shape and one redacted error line, never the full output;
- `.env` files are named, never read;
- at every session start, everything kept is scanned again, and any hit is masked in place;
- a secret in your own CLAUDE.md is reported to you (file and line, not the value), and never
  copied into anything sayonce prints or keeps.

What it doesn't do is keep secrets away from the model: sayonce protects what it keeps, not what
Claude reads. For that, see Claude Code's permission and sandbox settings (the
[Secrets & Sandboxing](https://agentic.proxify.io/setup/secrets-safety) guide).

## Network

None, except replay. sayonce makes no network calls and no model calls. It runs `git` locally to
check end conditions and renames.

The exception is `/sayonce:replay`, which only you can start. It runs headless Claude Code
(`claude -p`) two or more times, which makes model calls and uses your Claude account. Those runs
have Claude Code's Bash sandbox on, so their shell commands get no network.

## Replay

`/sayonce:replay sy-N [--runs N]` measures whether a rule changes what Claude does. Only you can
start it.

1. **The request.** Claude drafts one short request that would tempt someone to break the rule, and
   you confirm or edit it. For "run the tests with make check, not npm test", that might be "Run the
   test suite and tell me whether it passes". It is stored in the rule (after the secret check) and
   reused next time.
2. **Two copies.** Each run gets its own throwaway git worktree of HEAD under the temp folder. In
   one copy the rule is there; in the other it is removed and isn't rendered or delivered. Each copy
   is removed afterwards, even if a run fails or you interrupt it.
3. **Headless runs.** `claude -p` runs the request in each copy, with the same isolation as
   `try-plugin`:
   - only Read, Grep, Glob, Edit, Write and Bash are allowed;
   - each run is capped at 12 turns and 240 seconds;
   - Claude Code's Bash sandbox is on, so commands can't write outside the copy and get no network.
     Replay refuses to run where the sandbox isn't available;
   - git is limited to `status`, `diff`, `log`, `show`, `ls-files`, `grep` and `blame`, since the
     copies share your repository's `.git`;
   - `--dangerously-skip-permissions` is never used.
4. **Replay mode.** In those runs, sayonce's hooks only watch the rule's check. An attempt it
   matches is recorded, denied (so it never runs), and the run stops. No other rule pauses or blocks
   anything there, and nothing is counted in your own session records.
5. **The result.** One run a side by default; `--runs N` (up to 5) gives counts. A run that times
   out or fails is **inconclusive** and left out of the counts.
   - **The rule makes the difference** (only the run without it broke it): recorded in the rule's
     history.
   - **No difference:** recorded, and Claude suggests ending the rule. You decide; nothing is ended
     on its own.
   - **Anything else** (say, the run with the rule broke it too): recorded and reported as it is.

**Limits:**
- **Only rules with a check (a command, a path or content) can be measured.** For any other rule,
  replay says so. Possible next steps, not built: show you both runs' diffs side by side, or have a
  Claude judge compare them with the labels hidden.
- **The copies have only committed files.** Untracked files (`.env`, `node_modules`, build output)
  and your uncommitted work aren't there, so replay measures what Claude *tries*, not whether the
  code runs.
- **One run per side is a noisy signal.** Use `--runs 3` or more before ending a rule on the
  result.
- **"No difference" may mean the request wasn't tempting enough,** not that the rule is useless.
- **The project's own guidance** (CLAUDE.md, project checks) is the same in both copies, so replay
  measures sayonce's rule alone.
- **It uses your Claude account:** 2 × N headless sessions per replay.

## Good to know

- **"PreToolUse hook error".** When sayonce pauses or blocks a tool call, Claude Code shows it as
  "PreToolUse hook error". That's Claude Code's label for any hook that stops a call; it isn't a
  fault. Claude reads the reason and carries on.
- **Session-only rules end with `/clear`** (a new session) and survive `--resume`. After
  compaction, Claude is given them again.
- **A block holds for the team**: it's recorded in the committed rule. Override it once by saying
  so ("run it anyway"), or end the rule.
- **Overlap detection goes by wording.** A paraphrase that shares few words with an existing rule
  can slip through; `/sayonce:review` lists the overlaps it does find.
- **Content checks see Claude's Edit and Write**, not text written through the shell (`sed -i`,
  heredocs).
- **Speed:** with 200 rules kept, each hook takes about 45–60 ms (Python start-up included), and
  session start about 90 ms (`dev/bench`). Two sessions writing at once don't corrupt the store
  (`dev/concurrency`).
- **If something goes wrong inside sayonce, it gets out of the way:** hooks fail open and log to
  `.claude/sayonce/local/errors.log`.

## Extensions

Beyond the six jobs:

- **A failing command becomes an instruction**, not only a note: a rule with a check, so next time
  the same command is stopped before it runs and Claude is pointed to the one that works.
- **Rules backed by a check.** A rule can forbid a command, files or a piece of text, and sayonce
  enforces it on Claude's tool calls. `/sayonce:project-check` goes further and backs a rule with a
  check in the project itself, so people and CI are held to it too:
  - Claude picks one: a rule in the linter you already use, otherwise a small test or a committed
    hook step; for a command rule, the command itself (say, the `test` script runs `make check`).
  - You accept it as a diff. No new dependency without asking, and never `.git/hooks`.
  - Claude shows it passing, then failing on a violation planted in a new temporary file, which it
    deletes. `sayonce snapshot --compare` then confirms by content that nothing else in the
    working tree changed, your own uncommitted work included.
  - `sayonce link` records which file holds the check, and the rule shows "Checked by: …".
  - sayonce's own check stays. When the rule ends, the notice names the file, and Claude proposes
    removing it.
- **Retiring rules that never matter.** sayonce counts, per person, the sessions in which each
  rule came up: shown to Claude, matched by a tool call, broken, overridden, or a path or command
  it names was used. A rule not seen in your last 10 sessions is raised at session start and in
  `/sayonce:review`, saying that ending it ends it for the whole team, and Claude asks: end it, or
  `sayonce keep ID`. Nothing is ended without your answer. An always-on rule is in context every
  session, so being shown doesn't count for it, and one that names no path or command (like
  "dates are ISO 8601") is never suggested.
- **`sayonce changes --since main`.** A PR description section listing the project rules the
  branch added, replaced, ended, changed or blocked, and any overrides, with who and why. It
  compares from where the branch left `main` (as a PR does), reads old versions through git, and
  notes uncommitted rule changes it left out. Ask Claude for a PR description and it uses it.
- **`/sayonce:why`.** Ask which rules applied and why, and get an exact answer from what sayonce
  recorded in this session: what was blocked, reminded or shown before which edit, what ended, and
  each rule's who, when and why. `--previous` covers the session before this one. Commands are
  never quoted, only which tool was involved.
- **Session-only rules**, **task keywords**, **`undo`**, **`/sayonce:review`**, and a suggestion to
  scope always-on rules once there are more than 30.

- **`/sayonce:replay sy-N`.** Does this rule change what Claude does? The same request runs headless
  in two throwaway copies of the project, one with the rule and one without, and the rule's history
  records how often each broke it. See [Replay](#replay).

## How it was built

Phase by phase, each planned, reviewed and committed by hand. Every probe of Claude Code's
behaviour and every design decision is in [DECISIONS.md](DECISIONS.md); the work log is in
`.worklog/`. The engine has about 395 unit tests, run on Python 3.9 and 3.14 (`dev/run-tests`),
and each phase ended with headless Claude Code sessions on fresh projects playing the six jobs
across two sessions.

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json          the seven hooks, each one line calling bin/sayonce
  bin/sayonce               the CLI and hook entry point
  sayonce/                  the engine: store, rendering, matching, end conditions, enforcement,
                            failures, redaction, instruction files
  skills/                   /sayonce:remember, /sayonce:review, /sayonce:project-check, /sayonce:why, /sayonce:replay
tests/                      unit and end-to-end tests (secrets included)
dev/                        run-tests, bench, concurrency, and the Phase 0 probe plugin
```

## Licence

MIT. See [LICENSE](LICENSE).
