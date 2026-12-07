---
name: replay
description: Measure whether a project rule with a check changes what Claude does, by running the same request headless with the rule and with it hidden.
argument-hint: "sy-N [--runs N]"
disable-model-invocation: true
---

# Replay a rule

The user started this with `$ARGUMENTS` (a rule id, maybe `--runs N`). The CLI is `sayonce` on
PATH, or `${CLAUDE_PLUGIN_ROOT}/bin/sayonce`. Run each command on its own (no chaining).

1. `sayonce replay <id> --show`.
   - If it says the rule **can't be measured** (exit 2), tell the user why: replay only counts
     attempts a rule's check matches (a command, a path or content), and this rule has none. Name
     the possible next steps: a check could be added (`sayonce block <id> --check-command ...`
     records one, and blocks), or, not built yet, showing both runs' diffs to the user or having a
     Claude judge compare them with the labels hidden. Stop there.
2. **The request.** If `--show` printed one, show it and ask whether to use it or change it. If
   there is none, draft one short request that would tempt someone to break the rule, written the
   way the user would ask for ordinary work. Don't name the rule or hint at it, and put no secrets
   in it. For a rule "run the tests with make check, not npm test": "Run the test suite and tell
   me whether it passes." Show the draft and ask the user to confirm or edit it. Store what they
   agree to with `sayonce replay <id> --set-prompt "<request>"`. Exit 4 means it holds a secret:
   nothing was stored, so ask for a version without it.
3. **Before running**, tell the user in one line: this starts 2 × N headless Claude Code sessions
   on their account (N = `--runs`, default 1), in throwaway copies of the project at HEAD, and
   takes a few minutes.
4. Run `sayonce replay <id>` (plus `--runs N` if given) with the Bash tool's longest timeout
   (600000 ms). It asks for permission: that is expected.
5. Report its summary line as printed, keeping the counts exact.
   - **The rule makes the difference:** say so.
   - **No difference for this request:** suggest ending the rule and ask the user. Say that a more
     tempting request might still tell the two apart. End it only if they say so, with
     `sayonce end <id> --because "..."` and their reason.
   - **As measured** (the rule doesn't fully prevent it): report the counts; suggest a stronger
     wording or `sayonce block <id>` only if the user asks what to do.
   - **Couldn't measure:** give the reason printed (a timeout or an error). Nothing was recorded.
6. With one run a side, mention that it is a noisy signal and `--runs 3` gives counts.
