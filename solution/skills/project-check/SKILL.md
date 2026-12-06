---
name: project-check
description: Back a sayonce rule with a check in the project itself (a lint rule, a test, a hook or a changed script), so people and CI are held to it too, not only Claude.
argument-hint: "[rule id, e.g. sy-2]"
disable-model-invocation: true
---

# Back a rule with a project check

sayonce's own check on a rule stops Claude before it acts. This adds a check that lives in the
project, so the rule also holds for people and CI. Both stay. You write the check; the user accepts
it as a diff; sayonce records which file holds it. Run every `sayonce` command on its own (no
chaining). The CLI is `sayonce` on PATH, or `${CLAUDE_PLUGIN_ROOT}/bin/sayonce`.

## 1. Which rule

- With an id (`$ARGUMENTS`): `sayonce show ID --json`.
- Without one: `sayonce review --json`, and list the `project_check_candidates` (rules with a
  content or command check and no project check yet) in one line each. Ask which one, and stop
  until the user picks.

## 2. Before changing anything

- `sayonce snapshot`. It records the working tree by content, so you can show at the end that
  nothing else changed.
- Read how the project checks things: `package.json` scripts, linter configs (`eslint.config.*`,
  `.eslintrc*`, `pyproject.toml` `[tool.ruff]`, `.rubocop.yml`, …), the test runner and test
  folder, committed hook setups (`.husky/`, `.pre-commit-config.yaml`, `lefthook.yml`), the
  `Makefile`, CI workflows.

## 3. Choose one check

- **Content check** (text the rule forbids), in this order:
  1. a rule in the linter the project already uses (`no-restricted-syntax` or
     `no-restricted-imports`, ruff `banned-api`, a rubocop cop, …);
  2. otherwise, a small test in the project's own test runner that scans the source the rule
     covers for the forbidden text, with the rule's reason in its failure message;
  3. otherwise, a step in the project's committed hook setup.
- **Command check** (a command the rule forbids): make the command itself carry the rule. For
  example, the `test` script runs what the rule says instead, or refuses with the reason.
  Otherwise, a step in CI or the committed hook setup.
- Wire a new test or script into the project's existing test or check command where you can, so
  it runs without anyone remembering it.
- **Never** add a dependency without asking. **Never** write into `.git/hooks`: it isn't committed,
  so nobody else gets it.
- Keep the check as narrow as the rule's own check: the same text or command, the same scope.

## 4. Write it

Say in one or two sentences what you'll add and where, then make the change with Edit or Write, so
the user sees and accepts the diff. If they reject it, record nothing and ask what they'd prefer.

## 5. Show that it works

1. Run the check on the current code: it must pass. If it fails on existing code, stop and tell
   the user: the code already breaks the rule.
2. Show it failing:
   - **Content check:** plant the violation in a **new temporary file** under the rule's scope (a
     folder the check scans), for example `<folder>/sayonce-probe.<ext>`, with the forbidden text.
     Don't edit existing files. Run the check: it must fail with the rule's reason. Then delete
     the file.
   - **Command check:** the violation is running the forbidden command, and sayonce's own check
     will stop it. Tell the user, and ask them to let it run once ("run it anyway"). That's an
     override, recorded in history, not a breach. When they agree, run it and show it refusing or
     redirecting.
3. Run the check again: it passes.
4. `sayonce snapshot --compare --except <each file of the check>`. If it reports a difference, put
   that file back as it was at the snapshot (never with `git checkout` or `git restore`, which
   would drop the user's own uncommitted changes) and compare again. If a check file had
   uncommitted changes before, show the user that file's diff, so they can see their own changes
   are still there.

## 6. Record it

`sayonce link ID --project-check PATH --kind lint|test|hook|script`, once for each file that holds
the check (not for files you only wired it into). Then tell the user in two or three lines: what
was added, that it passed and failed as it should, that the tree is otherwise unchanged, and that
sayonce's own check stays.

When a rule with a project check ends, sayonce's notice names the file: propose removing it as a
diff, then `sayonce link ID --remove PATH`.
