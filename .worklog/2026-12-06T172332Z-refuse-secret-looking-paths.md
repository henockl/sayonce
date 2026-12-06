# Refuse secret-looking paths instead of masking them

## Their words

Committed. I've also seen the path fix and that is good. But I think you need two checks:
1. When a path or anchor segment looks random, refuse (exit 4) with a hint to use a glob, rather than masking it. A masked path silently breaks the rule.
2. I think we also need false-positive tests for hashed build files, migration timestamps, UUID folders, SHAs, etc. Migrations and framework names must pass, whereas migration names and UUIDs may be refused, but deliberately, with the glob hint.
Dont forget to update the decisions

## What I did

- Added `store.guard_path`: a path, glob or anchor is kept exactly, or refused (exit 4, "nothing was written"). The message shows the path masked and a glob with `*` in place of each suspect segment.
- Used it for:
  - `--path`, `--anchor` and `--check-path` (also in `sayonce block`);
  - `path_exists:` and `path_missing:` end conditions;
  - `link --project-check` and `--remove`;
  - `dismiss --file/--path`.

  Free text is still masked.
- The remember skill: on exit 4 for a path, retry with the suggested glob, or leave a real secret out and say why.
- New `tests/test_path_secrets.py`:
  - 22 generated names must pass unchanged: hashed build files, timestamped migrations, Django and Alembic migrations, UUID folders, SHAs, framework paths, long camelCase and kebab-case names, globs;
  - random segments and token shapes are refused with the hint;
  - each flag refuses end to end, and the suggested glob is then accepted.
- The 9b secret-path test now expects a refusal.
- DECISIONS.md ("After Phase 9b"), the approach doc (section 4) and the README Secrets section are updated.

## Files changed

- solution/sayonce/store.py, instructions.py
- solution/skills/remember/SKILL.md
- tests/test_path_secrets.py (new), tests/test_project_check.py
- DECISIONS.md, README.md
- Outside the repo: the approach doc

## Where it stands

331 tests pass on Python 3.9.6 and 3.14.7; `./check` all good; validate passes. Not committed. Next: the 9c plan.
