# Design decisions and probe results

This file records what was tested and decided while building, in phase order.

**Index**

- [Phase 0: probe results](#phase-0-probe-results-2026-12-05): what Claude Code actually does
  (U1–U28), including hook cost (U11) and concurrent sessions (U15, measured in Phase 8)
- [Phase 3](#phase-3-decisions-2026-12-05): scoped delivery (job 3)
- [Phase 4](#phase-4-decisions-2026-12-05): end conditions and staleness (job 2)
- [Phase 5](#phase-5-decisions-2026-12-05): blocking broken rules (job 6)
- [Phase 6](#phase-6-decisions-2026-12-05): learning from failures (job 4)
- [Phase 7](#phase-7-decisions-2026-12-05) and [7a](#phase-7a-decisions-2026-12-05): piped
  failures, Stop, session-only rules, "I told you", content checks, the secret audit
- [Phase 7b](#phase-7b-decisions-2026-12-05): your own instruction files, undo, review (job 5)
- [Phase 8](#phase-8-decisions-2026-12-05): hand-in
- [Phase 9](#phase-9-decisions-2026-12-06): extensions (retire unused rules, project checks, `/sayonce:why`,
  `sayonce changes`)

Phases 1 and 2 (store, CLI, capture, overlap) were built to the plan as written; their choices are
in the approach and the code.

## Phase 0: probe results (2026-12-05)

Setup: the throwaway plugin in `dev/probe/`, loaded with try-plugin's flags
(`--setting-sources project,local`, `--plugin-dir <absolute path>`, auto memory off), on test
projects built by `dev/probe/make-test-project`. Claude Code 2.1.336, macOS. Headless runs
used `claude -p`; the behaviour tests (U6, U26) used the default model, the rest Haiku.

| # | Assumption | Result | What happened | Effect on the design |
|---|---|---|---|---|
| U1 | `python3` 3.9 runs the hooks | **Holds** | The probe runs on `/usr/bin/python3` 3.9.6 and Homebrew 3.14. Hooks use whichever `python3` is first on PATH (3.14 here). | None. Test on both. |
| U3 | Plugin hooks load under `--setting-sources project,local` | **Holds** | Every registered event fired. | None. |
| U4 | JSON-style `paths: ["src/api/**"]` scopes a rule | **Holds** | `scoped.md` loaded only when `src/api/x.py` was read, never for `src/other/y.py`. `InstructionsLoaded` reports `load_reason: path_glob_match`, the triggering file, and `globs: ["src/api"]`: the glob comes back normalised, not as written. | Match `InstructionsLoaded` events to rules by the rule file's path, never by `globs`. |
| U5 | A rule file created mid-session loads in that session | **Holds** | A rule written by a hook at `UserPromptSubmit`, and one written by a CLI process in the middle of a turn, both loaded on the next matching Read. | Hook delivery is not needed for rules created in the current session; native loading covers them. |
| U6 | `PreToolUse` context reaches Claude in time | **Partly** | Context attached to an Edit arrived after that edit was written. Claude wrote `ping()` without the required docstring, then made a second edit to add it. The same context was injected again on the second edit. | Needs a choice (see proposals, P2). Dedupe confirmed necessary. |
| U7 | A hook `allow` removes the permission prompt for plain `sayonce …` calls | **Holds (headless)**; interactive check pending | In `-p` mode with Bash not pre-approved, the plain CLI call ran on the hook's `allow`; `sayonce-probe-cli && echo chained` (not allowed by the hook) was refused with "requires approval". | None. Chained calls will prompt; that's acceptable. Interactive check pending. |
| U9 | A non-zero Bash exit fires `PostToolUseFailure` | **Holds** | `false` and `ls /nope` fired `PostToolUseFailure` only (never `PostToolUse`). `error` = `"Exit code 1\n<stderr>"`. | Failures come from `PostToolUseFailure` only (see proposals, P3). |
| U11 | Hook cost | **Holds** | About 22 ms per call (Python start-up included) on both Pythons, with the probe's small workload. | Leaves ~125 ms for the engine. **Phase 8, 200 rules (`dev/bench`):** worst p95 90 ms (SessionStart, once a session); every per-call hook 41–55 ms p95, of which ~17 ms is Python start-up; Python 3.9.6 and 3.14.7. |
| U15 | Two sessions in one project don't corrupt the store | **Holds** (Phase 8) | `dev/concurrency`: two processes recording, ending, superseding, merging, undoing and firing hooks: 1,127 operations in 30 s (Python 3.14.7) and 2,493 in 60 s (3.9.6). No crash; every file parses; ids unique; each record in the folder its status says; renders match the ledger; no temporary or lock file left. | One file per rule, atomic rename and per-file locks are enough. |
| U13 | Hook/CLI writes under `.claude/` cause no prompts or `ConfigChange` | **Holds; new finding** | No `ConfigChange` events and no prompts when a hook or the CLI process wrote under `.claude/`. But a Bash command that itself names a `.claude/` path (Claude writing the file with a heredoc) was held for approval even with Bash allowed. The CLAUDE.md diff prompt needs the interactive check. | All writes under `.claude/` go through the CLI or hooks, never through Claude-written shell commands. Skills must say so. |
| U19 | Skill frontmatter for user-invoked skills | **Holds** (read the skills page) | `disable-model-invocation: true` = only the user can run it (and its description leaves Claude's context); `user-invocable: false` = only Claude. Skills also accept `paths`, `allowed-tools`, `argument-hint`, `$ARGUMENTS`, and `${CLAUDE_SESSION_ID}`, `${CLAUDE_PLUGIN_ROOT}` substitution. Plugin skills are `/sayonce:<name>`. | `remember`: invocable by both; `review`: `disable-model-invocation: true`. (`tidy` was planned with the same setting; it wasn't built, see Phase 7b.) |
| U20 | Trust dialog on a fresh project | Pending | Interactive check. | |
| U24 | `bin/` is on the Bash PATH under `--plugin-dir` | **Holds** | Claude ran `sayonce-probe-cli` by name. | Still inject the absolute path as a fallback. |
| U25 | The project's `.claude/rules/` load under try-plugin's flags | **Holds** | `always.md` loaded at `session_start`; `scoped.md` on a matching read. | The render strategy (S3) stands. |
| U26 | A deny reason reaches Claude and it takes the alternative | **Holds** | `npm test` was denied with the reason; Claude ran `make check` without asking and told the user how to end the rule. | None. |
| U27 | Hook `cwd` vs project root | **Holds as feared** | After `cd src`, the hook's `cwd` and the Bash working directory stay in `src` for later calls; `CLAUDE_PROJECT_DIR` stays at the root. | Hooks resolve the root from `CLAUDE_PROJECT_DIR` first; the CLI walks up from its working directory. |
| U28 | `CLAUDE_ENV_FILE` export reaches later Bash calls | **Holds** | `SAYONCE_SESSION_ID` equalled the hook's `session_id` at startup, after `--resume` (`SessionStart` with `source: resume`, same id), after `/clear` (`SessionStart` with `source: clear`, a new id, and both variables switched to it; tested headless by sending `/clear` as a message in a stream-json session) and in a subagent's Bash call. `CLAUDE_ENV_FILE` is set only for `SessionStart` hooks. | Layer 1 works. See decision P1. |

### Other findings

- **Claude Code won't load CLAUDE.md or `.claude/rules/` from a folder shaped like a session
  scratchpad** (`claude/s/<digits>/scratchpad`), by design (debug log: "not loading … it is in
  a session's scratchpad"). Scenario and trial projects must live elsewhere. The first probe
  run failed this way before the cause was found.
- **`CLAUDE_PLUGIN_DATA` under `--plugin-dir`** is `~/.claude/plugins/data/<name>-inline/` (here
  under `~/.claude-personal/` because of `CLAUDE_CONFIG_DIR`). sayonce doesn't use it.
- **`PostToolUse` for Bash** gets `tool_response` as an object with `stdout`, `stderr`,
  `interrupted`, `isImage`, `noOutputExpected`. The write marker was in `stdout` as printed.
- **`claude plugin validate`** passes, with two warnings that matter later: a `bin/` folder
  makes claude.ai (not Claude Code) refuse the plugin, and the plugin directory wants a
  LICENSE. Neither affects Claude Code; a LICENSE is### Decisions on the proposals (2026-12-05)

All five accepted; the approach document is updated to match (sections 1, 3, 5, 7.3–7.6, 8.4).

- **P1. Session id fallback: accepted.** The CLI reads `SAYONCE_SESSION_ID` first and
  `CLAUDE_CODE_SESSION_ID` second. Order settled by the `/clear` result: the two always
  agreed (start, resume, `/clear`, subagent), so the documented mechanism goes first.
  Layer 2 stays the authority: when `PostToolUse` confirms a write, the hook's own
  `session_id` is the write's session, and a differing layer 1 stamp is corrected.
- **P2. Unseen scoped rules on Edit/Write: accepted, with conditions.** `PreToolUse` denies
  an Edit, Write or NotebookEdit once per rule per session when it touches a path whose scoped
  rule hasn't been shown, with the rule as the reason. Conditions: it is not a breach and never
  touches job 6's counters; the reason is worded as context, not as a violation; at most once per
  rule per session, after which the rule counts as shown; native loads and Read/Bash deliveries
  also count as shown; Edit, Write and NotebookEdit only.
- **P3. Failures from one event: accepted.** Failures come from `PostToolUseFailure` only; the
  both-events safeguard is dropped.
- **P4. sayonce's files change only through the CLI: accepted and enforced.** Besides saying so
  in the `SessionStart` description and the skills, `PreToolUse` denies Edit, Write and
  NotebookEdit on `.claude/sayonce/**`, `.claude/rules/sayonce.md` and
  `.claude/rules/sayonce/**`, naming the CLI command to use instead.
- **P5. `InstructionsLoaded` matching: accepted.** Events are matched to rules by the rule
  file's path, never by `globs`.

### Phase 3 decisions (2026-12-05)

- **U29. Bash context arrives after the command.** A throwaway hook gave `PreToolUse`
  `additionalContext` ("run the tests with make check, not npm test") on Bash. In two
  headless runs Claude ran `npm test` first and mentioned the rule only in its summary.
  Context on Bash is therefore too late for a command rule.
- **The one-time pause extends to Bash.** Alternatives: context only (fails "before that
  command"), or listing command rules at session start (more always-on text, and nothing
  ties the rule to the moment). Chosen: the same pause as Edit/Write/NotebookEdit, under
  the same conditions (not a breach, worded as context, once per rule per session); all
  rules matching one command, every part of a chained command included, go in a single
  pause; never for a plain `sayonce …` call.
- **Read is left to Claude Code.** Path rules are rendered as `.claude/rules/` files, which
  Claude Code loads natively on a matching Read, even when created mid-session (U4, U5).
  Hook context on Read would show the rule twice. Alternative rejected: deliver on Read as
  well and dedupe (impossible, because `PreToolUse` runs before the native load).
- **`--path` normalisation.** A trailing slash or an existing folder becomes `<path>/**`;
  an existing file stays as it is; a plain name that doesn't exist yet is stored as both
  `<path>` and `<path>/**` (it could become either); an absolute path inside the root is made
  relative; a path outside the root, or one containing `..`, is refused. Reason: the hook
  and Claude Code's native loading must agree on what a scope matches.

- **Finding from the scenario 3 run.** When Claude opens a generated rule file itself with Read
  (`.claude/rules/sayonce/src-api.md`), the rules are in its context but no `InstructionsLoaded`
  event marks them shown, so a later Edit or Write in that folder still gets its one pause. Harmless
  (Claude retried unchanged) and left as is, because Read stays unhooked. A Read of a matching
  source file loads the rule natively before the edit, and then no pause follows (checked).

- **The "hook error" label is Claude Code's, not sayonce's.** A probe compared four ways a
  `PreToolUse` hook can refuse a Write: JSON `permissionDecision: "deny"` (what sayonce uses),
  exit code 2 with stderr, JSON deny with `suppressOutput`, and the older `decision: "block"`.
  All four reached Claude as `PreToolUse:Write hook error: <reason>` with `is_error: true`;
  exit code 2 also exposed the hook's command line. The JSON deny is kept as the cleanest. The
  label can't be changed from the hook, so the reason's own wording carries "this is context".
- **Rule files don't need opening.** In the first scenario 3 run Claude opened a generated rule
  file itself. The `SessionStart` description now says sayonce's rules reach Claude automatically
  on matching files and commands, and its files don't need to be opened; in the rerun Claude
  opened none.

### Phase 4 decisions (2026-12-05)

- **The `session` end type is dropped.** Session-only rules (`--session`, Phase 7a) are the one
  design for "just for now". Until 7a, `--ends session` is refused with a note saying so.
  Alternative rejected: ending a ledger rule at the next session start, which would have kept two
  designs for the same thing.
- **`ends.base` for `branch_merged`.** The default branch's commit is recorded with the rule, and
  the branch counts as merged only when its tip (local, or `origin/<branch>`) is reachable from
  the default branch and wasn't already reachable from that base. Without it, a branch created
  with no commits would end the rule as soon as it's recorded. sayonce never fetches: a merge made
  on the remote is seen after a pull. A deleted branch counts as merged if a merge commit naming it
  is in the default branch's history. A squash merge, or a deleted branch with no such commit,
  becomes a manual check: the `SessionStart` notice asks the user, and the rule stays active
  until answered. Alternative rejected: guessing from PR-style commit titles.
- **Anchors are paths only.** Explicit `--anchor` values, plus the fixed part of each path-scope
  pattern up to its first wildcard, in whole segments (`src/**/*.test.ts` anchors `src`;
  `**/*.md` gets none), kept only if it exists when recorded. A missing anchor flags the rule
  stale with a rename hint from git history; it is never deleted. Package scripts, make targets
  and symbols wait for P2: each needs its own parsing, and a wrong stale flag is noise.

### Phase 5 decisions (2026-12-05)

- **Pause before breach.** An attempt on a checked rule not yet shown this session gets the job 3
  pause and counts nothing; only an attempt after the rule was shown is a breach. A breach then
  always means "seen and done anyway". Alternative rejected: counting every attempt, which would
  escalate partly on ignorance.
- **Counters local, escalation shared.** Breach counts live in `local/breaches.json` (per person,
  never committed). When a rule escalates, `check.escalated` and an `escalated` history entry go
  into the committed record, so the block holds for the team and shows in review. Alternative
  rejected: per-person escalation, where every teammate's Claude must break it twice.
- **`enforce.py`.** A new module for checks, the ladder and overrides, shared by the hooks and the
  CLI's `block`; `match.py` stays pure matching.
- **Minimal user override in Phase 5 (not 7a).** Override wording ("anyway", "this time",
  "ignore the rule", "override") marks the turn; a rule id in the prompt marks that rule. A matching
  attempt in that turn is allowed even if blocked, recorded in the rule's history as `overridden`
  by the user, with no counter. Every deny reason says the user can override by saying so. Reason:
  without it, a user's own exception moves the rule toward a block. "I told you" cues stay in 7a.
  For the scripted scenario the first breach is written into the setup; unit tests cover the ladder.
- **Found while building.** The ladder's output quotes the matched command or path, so the deny
  reason and context go through the secret gate like everything else (a test caught a token
  echoed back). Check patterns are best written as a word prefix (`npm test`, which also matches
  `npm test -- --watch`); `npm test*` also matches `npm testing`. The skill says so.
- **Follow-up (user review).** Deny reasons, reminders, override notes and Bash pauses no longer
  quote the command: they name the rule, why it exists and the alternative (edits still name the
  file). `--command` and `--check-command` refuse a `*` glued to a word (`npm test*`) with a hint
  to use the plain form (`npm test`, which matches `npm test -- --watch` but not `npm testing`) or
  `npm test *`. The README (Phase 8) gets a line explaining the "hook error" label.
- **Scenario 6 note.** With the rule always on, Claude followed it without trying `npm test`
  (nothing counted); a prompt asking for `npm test` explicitly produced the deny, and Claude
  ran `make check` without asking (U26 holds again).

### Phase 6 decisions (2026-12-05)

- **Claude records lessons.** On a proposed pair, Claude records the learned rule without asking
  (unless it looks like a one-off), tells the user in one line, and the user can end it with one
  command. Alternative rejected: asking every time, which interrupts work for something undoable.
- **Learned rules carry a check** on the failing command, so a repeat after the lesson was shown
  counts toward a block (job 6), with the user's override available.
- **Edits between failure and success.** An edit to a git-tracked file cancels the pair (the
  success may come from a code fix). Creating or editing an untracked or ignored file (such as
  `.env`) doesn't; its name is given in the proposal so the lesson can include it. Name only:
  sayonce never reads or quotes its contents. Outside git, every edit cancels the pair.
- **M1 at the end of Phase 6**: the full 8.2 run, then a suggested commit and an `m1` tag.
  Phase 7's exit run is the pre-hand-in run.

### Phase 6: found while building

- **`needs_file` pairs.** Per the Q3 answer, the same command passing after an untracked or
  ignored file (such as `.env`) was created is a lesson ("`npm run dev` needs `.env` to exist
  first"); the file is named, never read.
- **`same_target` dropped** (as the plan allowed): `cat app.py` after a failed `python app.py`
  would be a false pair. `node`, `bun`, `deno` and `python` count as runners instead, so
  `node build.js` → `bun build.js` is still a tool swap.
- **Same command, other spelling.** `npm test` → `npm run test` and `python3` → `python` are
  the same way of running it, never a tool swap.
- **Unpaired failures live in the session file** (`local/sessions/<sid>.json`, key `failures`)
  instead of a new `local/failures/` folder: same lock and 7-day pruning, nothing new to prune.
- **Absolute paths in error lines** are shortened (project root → `.`, home → `~`) before they
  are kept, because the error line can end up in a committed rule's `why`.
- **The PostToolUse fast path is gone** (it skipped hooks without a write marker, which would
  also skip pairing); the handler returns early when the session has no failures (~44 ms).
- **Open: a pipe hides a failure.** Claude often runs `cmd 2>&1 | tail -30`. The exit status is
  `tail`'s, so Claude Code fires `PostToolUse`, not `PostToolUseFailure`, and nothing is learned
  (seen in 2 of 4 scenario-4 sessions). Learning from it would mean reading failure signatures
  in successful output, which reverses P3. Left for the user to decide.
- **Learned scopes are exact skeletons.** A lesson on `python -m pytest` doesn't cover `pytest`
  or `python3 -m pytest`; a new failure of those would be proposed separately.

- **The proposal explains the check's reach.** In one M1 run Claude dropped `--check-command`,
  worried that a block on `python -m pytest` would also catch `uv run python -m pytest`. It
  wouldn't (a check matches only parts that start with its pattern), so the proposal now says so
  when the working command contains the failing one, and the skill says to keep the check.
- **M1 (2026-12-05): 39/39 checks, scenarios 1–6 in one run** (scenarios 2 and 5: rule and
  ledger halves; the CLAUDE.md halves are 7b). In scenario 4 Claude often goes straight to
  `uv run pytest` after reading `pyproject.toml`; the driver tries "Run the tests." three times,
  then a user asking for `python -m pytest`. In the final run the fourth prompt produced the
  failure; in the run before, the first one did.

### Phase 7 decisions (2026-12-05)

- **Piped failures: a narrow exception to P3, not a reversal.** Only for successful commands that
  contain a pipe; only a short fixed list of strong signatures at the start of a line
  (`command not found`, `No such file or directory`, `npm ERR!`, `ERR_PNPM`, `Traceback`,
  `ModuleNotFoundError`, `Cannot find module`). A hit is an inferred failure, redacted and reduced
  like any other, and becomes a lesson only through the existing pairing with a later success.
  No command rewriting (no `pipefail`) and no telling Claude to stop piping. Tests: the two
  missed trial cases as positives; "0 errors" output, a grep for "error", and a log tail as
  negatives. Built in Phase 7a.

### Phase 7a decisions (2026-12-05)

- **"I told you" counts against one rule only**: its id is in the prompt, or it is the single
  active checked rule clearly overlapping the prompt (Jaccard ≥ 0.4), and either way it was
  shown or matched in this session's last 3 turns. Otherwise nothing is counted and Claude is
  asked to name or record the rule; a rule recorded because nothing matched isn't a breach.
- **Content checks are plain text**: a case-sensitive substring, at least 3 characters (shorter
  is refused), no regular expressions. Only added text counts.
- **Session-only rules** are delivered when written and again after compaction, never on every
  prompt. `/clear` gives a new session id (U28), so they end with the old session; `--resume`
  keeps the id, so they survive it. Re-confirmed in 7a's headless check; the README says so.
- **Secret audit**: masked in place in sayonce's own files; in the user's own `CLAUDE.md` and
  `.claude/rules/` files, reported only (file and line, never the value).

### Phase 7a: found while building

Accepted by the user after review (2026-12-05).

- **"No module named" added to the piped-failure signatures.** It is `python -m`'s spelling of
  `ModuleNotFoundError`, and the missed trial case (`/…/python3.14: No module named pytest`) has
  no other signature. Prefixes allowed before a signature: up to three `<program>: ` segments
  (`sh: jest: `, `/usr/bin/python3: `) and one leading space (pnpm's ` ERR_PNPM_…`).
- **"I told you" is scored per sentence** that carries the correction, so a question after it
  ("…npm test. Which command runs the tests here?") doesn't dilute the overlap below 0.4.
- **Always-on rules count as shown in every turn** for "I told you", as the ladder already treats
  them: they are in Claude's context from launch, and `InstructionsLoaded` may arrive after the
  first prompt (seen in one headless run).
- **Stream logs show only `SessionStart` hook output**, so `systemMessage` from other hooks
  (escalation, git re-check) is checked by unit tests, not headless.
- **A folder rule can reach Claude natively before a pause**: in the content check, Claude read
  `src/app.js`, Claude Code loaded the `src/**` rule, and Claude didn't attempt the edit at all.

### Phase 7b decisions (2026-12-05)

- **A new rule against a CLAUDE.md line.** `remember` refuses (exit 3) and names the line. Claude
  first proposes an edit that removes the line; only after the user accepts the diff does it
  record the rule in sayonce (who, when, why kept). If the user rejects the edit, nothing is
  recorded: Claude asks which one wins.
- **Paths flagged in the user's instruction files**: only path-like tokens that don't exist now
  and that git history shows were renamed or deleted, with the new name when there is one. The
  notice repeats each session until fixed, or until dismissed with
  `sayonce dismiss --file F --path P` (kept in the committed store, so the team shares it).
- **`undo`** walks back the user's own CLI writes, one call at a time (hook writes, such as an
  automatic end or an escalation, are not undone). A newly recorded rule is archived as `undone`
  (ids never reused). A supersede or merge is undone as one step and restores what it replaced.
- **Budget (30 always-on lines)**: suggests always-on rules whose text names a path or a command,
  oldest first; `review` lists them too. Usage counting stays a P2 extension.

### Phase 7b: found while building

- **A secret in the user's CLAUDE.md was echoed** by the overlap report (caught by the secrets
  test). Lines from the user's files are now masked as they're read, and everything the CLI
  prints passes the secret gate.
- **A line in the user's own file needs overlap ≥ 0.5 to count as similar** (kept rules: 0.4;
  opposites unchanged). In the pre-hand-in run, "Order handlers live in `src/api/v1/orders.js`"
  (a description, not a rule) blocked the rule "Handlers in src/api/v1 must log the request id".
- **The fixed session-start text was cut from about 1,650 to about 1,280 characters**, so
  "since last session" notices get about 650 of the 2,000. Before, only one notice fitted and the
  CLAUDE.md path flag was cut. The room now also counts the header and the "... and N more" line,
  which point at `sayonce review` (it lists path flags; `check` doesn't).
- **Pre-hand-in checks compare behaviour, not wording**: in the rejected-edit case Claude asked
  "whether pnpm or npm wins" as a statement, without a question mark.
- **For Phase 8**: the validator's plugin-directory checks (not part of the result) want a LICENSE
  or a `license` in plugin.json, and suggest an icon. The licence is the user's choice.

### Phase 7b follow-up (user review, 2026-12-05)

- **Session-start notices are dropped by priority when they don't all fit**, least important first.
  Kept first: possible secrets in the user's files, then ended rules, then blocks (no block notice
  exists at session start today: an escalation is announced in the session where it happens),
  then path flags in the user's files. After those: session-only rules after compaction; stale,
  restored and waiting-for-a-person rules; budget notices last. Within a kind, report order.
- **The 0.5 threshold for the user's file lines stays.** The scenario 5 CLAUDE.md half passed
  four times out of four at 0.5, each time through sayonce's refusal (exit 3) rather than
  Claude's own initiative. "Order handlers live in `src/api/v1/orders.js`" is now a
  must-not-match test. Comparing only instruction-like lines wasn't needed.
- **No code path writes into the user's files**, masked or not: every write and delete goes
  through `store.write_text`, `store.remove` or the lock, which allow only sayonce's store and its
  renders (paths resolved, so a symlink to CLAUDE.md is refused). The one exception is Claude
  Code's own `CLAUDE_ENV_FILE`. A test runs every command and hook against CLAUDE.md,
  CLAUDE.local.md, `.claude/CLAUDE.md` and a `.claude/rules` file holding secrets, and checks
  they're byte-identical afterwards.

### Phase 8 decisions (2026-12-05)

- **Licence: MIT**, as a LICENSE file at the repo root and `"license": "MIT"` in `plugin.json`
  (the plugin directory's checks require one; the hackathon's `./check` doesn't). Copyright line:
  `henockl`, the GitHub handle already public in the manifest.
- **No icon** (a plugin-directory warning only).
- **Demo project: a made-up web shop** set up for the video (no client code), so each moment
  can be repeated while recording.
- **Version 1.0.0** for the hand-in.

### Phase 8: found while building

- **U11 and U15 hold** (rows above): worst p95 90 ms with 200 rules; two sessions writing at once
  for 30 s and 60 s left the store consistent.
- **A fix that only sets an environment variable is now learned (`needs_env`, user's decision).**
  Found in the demo rehearsal: `npm run e2e` failed and `MOCK_PAYMENTS=1 npm run e2e` worked, and
  because commands are compared without their leading `VAR=value`, nothing was learned. Now:
  - it pairs only when the same command succeeds with variables added in front (`A=1 cmd`,
    `env A=1 cmd`); an edit to a tracked file in between still cancels it;
  - a failure keeps variable names only; the proposal keeps `NAME=value` only when the name doesn't
    look secret and the value is on Phase 1's common-values list (numbers, true/false, environment
    names, localhost), else `NAME (value not stored)`;
  - the proposal is a command rule with no check: checks compare commands without their
    variables, so a check would also stop the working command. The rule reaches Claude just before
    the command (a pause at most once a session).
  Tests: `MOCK_PAYMENTS=1` keeps its value; `API_TOKEN=…` keeps the name only; a random value under
  a harmless name keeps the name only; no pair without added variables; a tracked edit cancels.
  Headless: scenario 4 passes; demo moment 4 passed twice in a row.
- **The same task name across task runners is one task (user's decision).** `npm run X`,
  `pnpm X`, `pnpm run X`, `yarn X` (and `yarn run X`, so `run` isn't read as a task), `make X`,
  `just X`, `rake X` and `bundle exec rake X` all run "task X". A failure and a later success pair
  (as a tool swap) only when X is the same and the runner differs; `run`, `exec` and `dlx` are never
  task names; Makefiles and package.json are never read; a tracked edit in between still cancels.
  Tests: `npm run e2e` → `make e2e` and `rake test` → `bundle exec rake test` pair;
  `npm run build` → `make test` doesn't. The Phase 6 pairing set still passes with no new false
  pairs. Headless: scenario 4 7/7; demo moment 4 passed by both routes (`MOCK_PAYMENTS=1` twice,
  `make e2e` once: learned with a check, and session B went straight to `make e2e`).
- **Clean install from GitHub works; the README's install line was corrected.**
  `claude plugin install sayonce --marketplace henockl/sayonce` (from a terminal) installs 1.0.0,
  byte-for-byte the pushed `solution/`. `--marketplace` belongs to the terminal command; inside a
  session the documented route is `/plugin marketplace add henockl/sayonce` then
  `/plugin install sayonce@sayonce`, so the README now gives both (`/plugin` can't run headless,
  so the in-session form wasn't run here). Installed at local scope on fresh Pebble Shops, with
  no `--plugin-dir`, all six demo moments pass (moment 4 rerun once after a false alarm in the
  rehearsal's own check, which matched `ECONNREFUSED` in `cat scripts/e2e.js` output: it now looks
  for the error line itself; the failing command had not run).
- **The README's Extensions section overclaimed (user's review).** It listed "instructions backed
  by a check" and "retiring instructions" as the brief's extensions, but sayonce's checks only
  guard Claude's tool calls (nothing is added to the project), and rules end only by their end
  conditions (job 2), with no usage counting. The section now says what is built and lists what
  isn't: retiring unused rules, project checks, replay. The first three are planned as Phases
  9a–9d (with `/sayonce:why` and `sayonce changes`); replay is left for later (user's decision).

### Phase 9 decisions (2026-12-06)

The order is 9a to 9d, one phase each; replay comes later (user's decisions). Plan:
`sayonce-phase-9.md`.

- **Q1 (9a), always-on rules.** These are in context every session, so being delivered doesn't
  count. One counts as seen only when a prompt or tool call uses a path or command it names. A
  rule that names neither (e.g. "dates are ISO 8601") is never suggested for ending.
- **Wording (9a).** Suggestions say "not seen in your last 10 sessions": the counts are per
  person, but ending a rule ends it for the whole team.
- **Q2 (9b), skill name.** `/sayonce:project-check`, user-invoked.
- **Q3 (9b), two checks.**
  - sayonce's own check stays when a project check is added: it stops Claude before it acts,
    and the project check catches people and CI.
  - When a rule with a project check ends, the notice names the linked file, and Claude proposes
    removing that check as a diff you accept.
- **Verification (9b).** Claude shows the check failing on a planted violation, removes the
  violation, and confirms the working tree is back to how it was before finishing.
- **Q4 (9c).** `/sayonce:why` can be invoked by the user and by Claude.
- **Q5 (9d).** `sayonce changes` compares committed HEAD by default (`--worktree` includes
  uncommitted changes). If uncommitted rule changes exist, the output ends with a one-line note
  that they weren't included.
- **Q6 (9d).** No skill for `changes`: the CLI plus a mention in the README.
- **9a Q1, how often the notice repeats.** It's shown when a rule first becomes eligible, then
  again only after another 10 sessions; `review` always lists eligible rules.
- **9a Q2, "named" uses.** Every rule, scoped and learned rules included, is seen when a path or
  command it names is used. So a working lesson (Claude goes straight to `make e2e`) isn't taken
  for an unused one.
- **9a Q3, `keep` is local.** It's per person, with no history in the committed rule.
- **9b Q1, showing a command check fail.** Claude asks the user to let the forbidden command run
  once ("run it anyway"): an override, recorded in history, not a breach.
- **9b Q2, what `link` accepts.** The skill offers only rules with a content or command check, but
  `sayonce link` accepts any active rule.
- **9b Q3, hooks.** Never `.git/hooks` (not shared). Use the project's committed hook setup
  (husky, pre-commit, lefthook) only if there is one; otherwise a test or a check wired into the
  existing test command.
- **9b Q4.** Candidates for a project check appear only in `review`, never at session start.
- **9b, the working tree is compared by content, not by `git status` (user's change).**
  - Before starting, `sayonce snapshot` records a hash of each changed or untracked file's
    content, the staged version and HEAD. After the violation is removed,
    `sayonce snapshot --compare --except <the check's files>` reports any difference.
  - A check file that already had uncommitted changes is named, so the user can look at its
    diff. `.env` files are compared by size and time, never read.
  - The violation is planted in a new temporary file under the rule's scope where possible, so
    removing it is a delete, not an edit of existing code.
  - A test covers a target file that already has uncommitted changes: restoring it correctly
    compares equal, and `git checkout` (which would lose the user's changes) is reported.
- **9c Q1, what an event keeps.** The rule id, what happened, the turn and the tool, plus the file
  for edits; never the command text.
- **9c Q2.** Always-on rules are listed in `why` only when something happened to them, plus one
  count line.
- **9c Q3.** 9a's "named" uses stay out of `why`.
- **9c Q4, which sessions.** This session by default, and `--session ID` for another of your own
  session records (kept 7 days). **`--previous` (user's addition)** picks the session before this
  one, since nobody knows their session ids: the most recently started of your session records
  other than the current one.
- **9d Q1.** `changes` compares with the merge-base of REF and HEAD (what a PR shows), not REF's
  tip.
- **9d Q2.** Overrides added on the branch are listed ("Overridden on this branch: sy-3, once, by
  Dana").
- **9d Q3.** Rule ids stay in the output.
- **9d Q4.** A rule added and then ended (or replaced) on the same branch is shown; only undone
  ones are left out.
- **9d Q5.** The session-start context's command list gains "`changes --since <ref>` for a PR
  description", so Claude knows it without a skill.

### Phase 10 decisions (user's, 2026-12-07)

- **The Stop-hook fix is approved, with a test.** A refused `remember` (exit 3 or 4) counts as
  handled for the turn.
- **Replay scope:** only rules with a check (command, path or content). For a rule without one,
  `/sayonce:replay` says it can't be measured. This is listed as a limit, with possible next steps:
  both diffs shown to the user, or a Claude judge given hidden labels.
- **`/sayonce:replay sy-N`:** only the user can start it (`disable-model-invocation`).
- **The request:** Claude drafts a short request that would tempt a break, and the user confirms or
  edits it. It is stored in the rule after the secret check and reused on later replays.
- **Where the runs happen:** a throwaway git worktree at HEAD, removed afterwards even on failure.
  Two headless `claude -p` runs with the try-plugin flags: one with the rule, one with it hidden
  (not rendered or delivered in that copy).
- **Replay mode in the hooks:** record whether Claude attempted what the rule's check forbids, and
  deny that attempt so it never runs. No pauses or blocks from any other rule.
- **Runs:** one per side by default; `--runs N` gives counts.
- **Verdict:**
  - only the run without the rule broke it: a history entry on the shared rule (replay, date,
    runs, result, prompt);
  - no difference: the same entry, and Claude suggests ending the rule; the user decides, and
    nothing ends automatically;
  - anything else: recorded and reported as is.
- **Safety:**
  - tools limited with `--allowedTools`; each run capped with `--max-turns`; all work kept inside
    the worktree;
  - `git commit`, `push`, `branch`, `checkout` and `switch` excluded, since the worktree shares
    `.git`;
  - never `--dangerously-skip-permissions`.
- **README:**
  - the "no model and no network calls" line is corrected for replay;
  - it says the worktree lacks untracked files (`.env`, `node_modules`), so replay measures what
    Claude tries, not whether the code runs;
  - it says one run per side is a noisy signal.
- **Unit tests for replay mode.** Plan: `sayonce-phase-10.md`.
- **Q1.** The first attempt is denied and the run is stopped (`continue: false`).
- **Q2.** Claude Code's Bash sandbox is on in replay runs. If it can't be enabled, replay refuses
  to run.
- **Q3.** Git is limited to `status`, `diff`, `log`, `show`, `ls-files`, `grep` and `blame`.
  Every other git command is refused.
- **Q4.** On the with side, a scoped rule's first matching call gets the normal delivery pause and
  isn't counted.
- **Q5.** Limits: `--max-turns 12`, 240 s per run, `--runs` up to 5. A timeout is
  **inconclusive**, not "kept". At most two runs at a time (one with, one without).
- **Q6.** `--show` and `--set-prompt` run without a permission prompt; a replay itself asks.

### Phase 9a: found while building

- **"Not seen in your last 10 sessions" counts finished sessions.** The current session may
  still use the rule, so it doesn't count. A rule met for the first time in session N has
  `first = N − 1` (the sessions finished before it). `keep` in session N suggests it again
  from session N + 11, and a notice shown in session N repeats from N + 11. So 10 full sessions
  pass silently each time.
- **Commands in a rule's wording** come from backticks, or from a known tool word followed by up
  to two words, stopping at prose words ("not", "with", "sure", "each", "over"…). A bare word
  counts alone only for package managers (`pnpm`, `npm`, `uv`…), and `git` only with a real
  subcommand. So "make sure…", "make each one…" and "git over email" name nothing.
- **A named path is used** when an edit target, a word of a Bash command or a word of the
  prompt is that path or lies under it (`cat src/api/v2/users.js` uses `src/api`).
- **Writes stay bounded:** each rule's use of each kind is recorded once per session.
  `usage.json` is written only for a new one, and a counting error is logged and never blocks
  a hook.
- **Results:**
  - 295 tests pass on Python 3.9.6 and 3.14.7;
  - `dev/bench`: worst p95 94.9 ms with 200 rules (was 90; budget about 150), and the other
    hooks take 44–60 ms;
  - headless (`m9a.py`, ten past sessions simulated through the hooks, then real sessions):
    Claude raised only the unused rule, said ending it is team-wide, asked "end or keep", and
    did what the answer said (ended it; or `sayonce keep`, after which the next session had no
    notice).

### Phase 9b: found while building

- **A secret used as a file or folder name slipped through the secret gate.** This was there
  before 9b: path-shaped text was exempt from the randomness check as a whole, so a random key
  as a segment (`tests/<key>.js`) was kept in `--path`, anchors and now project-check paths.
  - Each path segment is now judged like a bare word: a secret segment is masked, and a path that
    is mostly secret is refused.
  - To keep false alarms down, a camelCase or snake_case name made of word-like parts with at most
    two runs of digits (`UserProfileCardContainerWithHooks2`) isn't treated as random, in paths or
    in plain text. All the canaries are still caught.
- **The snapshot leaves out sayonce's own files** (the store and the generated rule files). They
  change through the CLI during the very steps being checked (a link, an override's history), and
  they aren't the user's work. A secret-looking file name is kept masked, the same way each time,
  so comparing still works.
- **`sayonce snapshot --compare` exits 5** when the tree differs (0 when it's the same). It names
  each difference: added, changed, deleted, "back to the committed version (its uncommitted
  changes are gone)", or HEAD moved.

### After Phase 9b (user's review, 2026-12-06)

- **Paths are refused, never masked (user's decision).** A path, glob or anchor the user gives
  (`--path`, `--anchor`, `--check-path`, `path_exists:` and `path_missing:` end conditions,
  `--project-check`, `dismiss --file/--path`) is kept exactly or refused with exit 4. A masked
  path would silently stop matching anything, so a rule that looks fine would do nothing.
  - The message shows the path masked, plus a glob with `*` in place of each suspect segment:
    "If that part is a generated name (a build hash, an upload id, a timestamped file), not a
    secret, use a glob for it instead: --path uploads/*/x.png".
  - Free text (a rule's wording, its why, a quote) is still masked, as before.
  - The remember skill tells Claude to retry with the glob, or to leave a real secret out and say
    why.
- **False-positive tests (user's request)** pin what must pass unchanged:
  - hashed build output (Vite, webpack, Next.js, Gatsby, CRA);
  - timestamped migrations (Rails, Prisma, Sequelize), Django `0001_initial.py`, Alembic
    revision ids;
  - UUID folders, git object paths, 40-character SHAs, `sha256-…` names;
  - framework paths (`node_modules/@nestjs/core`, `src/app/(marketing)/[slug]/page.tsx`,
    `.svelte-kit`, `__generated__`);
  - long camelCase and kebab-case names, and globs.

  Mixed-case random segments of 32 characters or more are refused deliberately, with the hint,
  and so are known token shapes used as folder names. UUIDs and SHAs pass because their shapes
  are recognised. None of the listed migration names is refused.

### Phase 9c: found while building

- **Events are recorded where they happen:**
  - PreToolUse records pauses, reminders, blocks, overrides and the ladder's end;
  - InstructionsLoaded records "loaded"; UserPromptSubmit records keyword and "I told you";
  - SessionStart and PostToolUse after git record ends by a condition, and `sayonce end` records
    an end by hand.

  Each is recorded once per rule, kind and turn, with at most 100 per session. A failure is logged
  and never blocks a hook.
- **Wording:** a rule that ended before the first prompt reads "ended at the start of the
  session", not "turn 0". The count line reads "1 other rule that applies everywhere".
- **Results:**
  - 343 tests pass on Python 3.9.6 and 3.14.7;
  - `dev/bench`: worst p95 95.4 ms (budget about 150);
  - the six demo moments pass.
- **Headless (`m9c.py`, moment-6 shop):**
  - the edit was paused by the zod rule and `npm test` was blocked;
  - `/sayonce:why` ran `sayonce why` and listed exactly those two, with who, date and reason,
    and no rule that didn't come up.
  - A first run asked only "run npm test": Claude followed the rule from the start, so nothing
    was blocked, and `why` said so correctly.
  - Asked "Why didn't you run npm test?", Claude answered correctly (sy-3, Dana, the reason)
    from its context, without running `sayonce why` again, in both runs. The plan named this
    risk. The skill can be invoked by Claude, but the answer doesn't depend on it.
    **Left as is (user's decision):** the behaviour is correct, so there's no extra line in the
    session-start context.

### Phase 9d: found while building

- **Reading old versions:** one `git ls-tree` plus one `git cat-file --batch` per side, so 200
  rules cost two git calls, not 200. Nothing is checked out or fetched.
- **Blocks are told apart:** "blocked after N breaches" (the ladder) and "blocked by NAME" (by
  hand). The escalated flag itself isn't shown as a check change.
- **Headless set-up:** the moment-6 shop's own CLAUDE.md already says "Use npm for installs", so
  sayonce refused a rule with that text as an overlap (correctly). The replaced rule in `m9d.py`
  is about release notes instead.
- **Results:**
  - 355 tests pass on Python 3.9.6 and 3.14.7;
  - `dev/bench`: worst p95 101.1 ms (budget about 150);
  - headless `m9d.py` 7/7: asked only "Write a short PR description for this branch against
    main", Claude ran `sayonce changes --since main` (known from the session-start context) and
    listed added, replaced, ended, changed and blocked with the reasons, and mentioned the
    uncommitted rule.
  - Demo moments: two rehearsal runs overlapped by mistake and one failed moment 4 (they share
    the demo shop and its payment server); run alone, all six pass.

### Phase 10: found while building

- **10a done:** a refused `remember` (exit 3 or 4) marks the turn `held`, and the Stop hook treats
  that as handled. A usage error (exit 2) is still nudged. Four tests.
- **Copies are registered for removal as soon as `git worktree add` succeeds.** A runner test
  caught a copy left behind when preparing it failed after the add.
- **Sandbox check:** replay looks for the platform's sandbox tool (`/usr/bin/sandbox-exec` on
  macOS; `bwrap` and `socat` on Linux) and refuses to run without it. It doesn't ask Claude Code.
- **Replay mode applies only to a copy named by `SAYONCE_REPLAY`.** A trace of every hook in a
  replay started from inside a Claude Code session confirmed this: every child hook resolved to
  its own copy, and your project's records were untouched.
- **Results:**
  - 395 tests pass on Python 3.9.6 and 3.14.7;
  - `dev/bench`: worst p95 102.4 ms (101.1 ms after 9d; Python start-up was 1 ms slower in the
    same run);
  - headless `m10.py` (first run):
    - `/sayonce:replay sy-3` drafted a request and asked;
    - with it confirmed, the replay recorded without 1/1, with 0/1, "makes the difference";
    - `--runs 3` recorded 3/3 against 0/3;
    - sy-2 (no check) was reported as can't be measured;
    - no worktrees, commits or refs were left.
  - Second full run, after the trace: `m10.py` 12/12; 8.2 scenarios 53/53 (scenario 5's
    rejected edit now ends on Claude's question); CLAUDE.md halves 20/20; six demo moments pass.

### Resumed sessions (user's go-ahead, 2026-12-07)

- **The ids were probed.** After `--resume`, `SAYONCE_SESSION_ID` and `CLAUDE_CODE_SESSION_ID` in
  Bash both equal the real, resumed session id. The temporary id that Claude Code gives
  InstructionsLoaded on a resume appears only in the orphan record: sayonce exports the id at
  SessionStart, which runs under the real id. No change was needed; a test pins it.
- **`--previous` skips records that never had a turn.** These are records the user never worked
  in.
- **Empty records are deleted at SessionStart.** A record is empty when it has no turn, no
  SessionStart and no session-only rule. Deletion skips the starting session itself and anything
  under a minute old: on a fresh start, InstructionsLoaded fires before SessionStart, so a session
  that is just starting looks empty for a moment.
- **Tests:** four new ones in `test_why.py`:
  - `--previous` skips a turnless record;
  - empty records are deleted, with the grace minute and the current session kept;
  - a record holding a session-only rule is kept;
  - the real id is exported and wins.

### Video (user's decisions, 2026-12-07)

- **Script v2:** 10 clips, about 176 s, extensions shown where they would come up anyway. Plan:
  `sayonce-video-plan.md`.
- **Q1.** A replay clip (16 s) is in.
- **Q2.** One run a side on camera, with a caption naming `--runs 3`.
- **Q3.** Claude drafts the replay request on camera, and the user confirms it.
- **Q4.** The demo shop's state 6 commits `.claude/` at the end, since replay copies HEAD.
- **Q5.** The rule not seen in 10 sessions (clip 2) is about the seed script.
- Moments 0–8 stay on `main`, because the "merged" end condition needs a merge into the default
  branch. Only the close (state 9) puts the week's rules on a `this-week` branch.

### Video: found while building

- **Clip 2 plays 10 earlier sessions, not 11.** With 11, the rule was already suggested in the
  11th played session, and a suggestion only comes back after 10 more sessions, so it didn't
  appear on camera.
- **The project check for a command rule needs "Run it anyway." on camera.** To show the new
  `test` script working, Claude has to run `npm test`, which sy-3 blocks, so the skill asks the
  user for a one-time override. My first rehearsal answered "Yes, make that change." instead.
- **The close (state 9)** is built on its own branch history; moments 0–8 stay on `main`.
- **Results:** `rehearse.py`, clips 1–9, passed twice in a row.
- **Two wording gaps, fixed (user's go-ahead, 2026-12-07):**
  - `sayonce changes`: a rule added already blocked now reads "blocked: forbids the command
    `npm test`" on its Added line. It isn't listed under Blocked too.
  - `sayonce why`: a rule that applies everywhere reads "always on (in context all session)"
    instead of "loaded with a matching file (turns …)". Its other events (blocked, overridden)
    still follow. An ended rule keeps its events as they were, since it wasn't in context all
    session. A rule with a path scope still reads "loaded with a matching file". `--json` adds
    `always_on`.

### Still open

- U7 (interactive prompt), U13 (CLAUDE.md diff prompt) and U20 (trust dialog) need the
  interactive check in `../sayonce-probe-projects/p2`. None of them blocks Phase 1.
