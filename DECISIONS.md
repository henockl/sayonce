# Design decisions and probe results

This file records what was tested and decided while building. Newest phase first.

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
| U11 | Hook cost | **Holds** | About 22 ms per call (Python start-up included) on both Pythons, with the probe's small workload. | Leaves ~125 ms for the engine. Re-measure with 200 rules in Phase 8. |
| U13 | Hook/CLI writes under `.claude/` cause no prompts or `ConfigChange` | **Holds; new finding** | No `ConfigChange` events and no prompts when a hook or the CLI process wrote under `.claude/`. But a Bash command that itself names a `.claude/` path (Claude writing the file with a heredoc) was held for approval even with Bash allowed. The CLAUDE.md diff prompt needs the interactive check. | All writes under `.claude/` go through the CLI or hooks, never through Claude-written shell commands. Skills must say so. |
| U19 | Skill frontmatter for user-invoked skills | **Holds** (read the skills page) | `disable-model-invocation: true` = only the user can run it (and its description leaves Claude's context); `user-invocable: false` = only Claude. Skills also accept `paths`, `allowed-tools`, `argument-hint`, `$ARGUMENTS`, and `${CLAUDE_SESSION_ID}`, `${CLAUDE_PLUGIN_ROOT}` substitution. Plugin skills are `/sayonce:<name>`. | `remember`: invocable by both; `review`, `tidy`: `disable-model-invocation: true`. |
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
- **Scenario 6 note.** With the rule always on, Claude followed it without trying `npm test`
  (nothing counted); a prompt asking for `npm test` explicitly produced the deny, and Claude
  ran `make check` without asking (U26 holds again).

### Still open

- U7 (interactive prompt), U13 (CLAUDE.md diff prompt) and U20 (trust dialog) need the
  interactive check in `../sayonce-probe-projects/p2`. None of them blocks Phase 1.
